"""One species of a barrierless bundle, built from its Gaussian log.

A species of a MESS deposit is a SMILES and a log the depositor's map names. Everything else a bundle states about it
comes from that log through the core's reader: the charge and multiplicity, the final geometry, the level of theory
(the route's one ``method/basis`` token and the reference it states), the program release, the frequencies and the
zero-point correction, the electronic energy.

A molecule gets an ``opt`` calculation (the conformer's own, with the log's final geometry as its output), a ``freq``
calculation (the log's frequencies, its output log inline) and an ``sp`` calculation that carries the log's last SCF
energy and is marked as reused from the ``opt`` (``tckdb_origin``; the adapter's second interpretation, documented in
``docs/contract/MESS_MAPPING.md``). A single atom has no geometry to optimise and no frequency: its one calculation is
its own ``sp`` (the contract requires a monatomic conformer's primary calculation to be one), not marked as reused.

Nothing here reads a MESS file or decides a rate; a log that cannot support the claims above is refused with a coded
:class:`~tckdb_mess.errors.MessReadError` that names the reason.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tckdb_core import artifact_wire
from tckdb_core.adapter_warnings import AdapterWarning, WarningSink
from tckdb_core.artifact_signature import output_log_program_of_file
from tckdb_core.composition import electron_count
from tckdb_core.ess_logs import GaussianLog, level_of_theory
from tckdb_core.kinetics_block import reused_result_origin
from tckdb_core.outcomes import ArtifactPlanItem
from tckdb_core.uploader import coerce_artifact_filename
from tckdb_core.validation import CHECK_SOURCE
from tckdb_core.warning_codes import CoreWarning
from tckdb_core.xyz import normalize_xyz_text, xyz_from_data, xyz_to_str
from tckdb_schemas.enums import (
    ArtifactKind,
    CalculationDependencyRole,
    CalculationGeometryRole,
    CalculationType,
)

from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E

__all__ = ["ArtifactGate", "PRODUCER", "SpeciesBuild", "build_species", "classify_log", "log_level", "software_release"]

#: Decides whether a log is attached to a calculation: ``gate(path, kind=..., calc_role=..., label=..., warnings=sink)``
#: returns ``False`` for a log that must not be attached (the upload is configured off, its kind is not asked for, the
#: file is missing or over the size cap) and puts the reason, where there is one worth reporting, into ``warnings``.
#: ``None`` attaches every log (the default of the builders: nothing is configured).
ArtifactGate = Callable[..., bool]

#: The name the reused-result marker gives as its producer.
PRODUCER = "tckdb-mess"

_OPT_IN_ROUTE = re.compile(r"(?<![a-z0-9])opt(?![a-z])", re.IGNORECASE)
#: Parts of a Gaussian route that change the level of theory and that this version does not read: a dispersion
#: correction (a solvent model is :data:`_SCRF`).
_UNREAD_ROUTE_PART = re.compile(r"empiricaldispersion|(?<![a-z])emp\s*=", re.IGNORECASE)
#: Any use of the ``SCRF`` keyword, with or without ``=`` or ``(``: a solvent model. Gaussian writes ``SCRF=Check`` into
#: the routes of the steps it generates after the first one (to read the reaction field back from the checkpoint); that
#: bare check states no solvent, and only there (a first step with it, or a ``SCRF`` with anything else, refuses).
_SCRF = re.compile(r"(?<![a-z0-9])scrf(?![a-z0-9])", re.IGNORECASE)
_SCRF_CHECK = re.compile(r"scrf\s*(?:=\s*\(?\s*check\s*\)?|\(\s*check\s*\))(?=\s|$)", re.IGNORECASE)


@dataclass(frozen=True)
class SpeciesBuild:
    """A built ``BundleSpeciesIn`` block and what the rest of the bundle needs to know about it.

    ``key`` is the species' bundle key; ``energy_key`` the key of the calculation that carries its energy (its ``sp``);
    ``calculations`` every calculation dict of the block (primary first), by key through :func:`tckdb_core.rules.calculations_by_key`.
    """

    key: str
    block: dict[str, Any]
    energy_key: str
    level: dict[str, Any]
    charge: int
    multiplicity: int
    electrons: int | None
    release: dict[str, Any]
    calculations: tuple[dict[str, Any], ...]
    artifact_plan: tuple[ArtifactPlanItem, ...]


def software_release(log: GaussianLog) -> dict[str, Any]:
    """The ``SoftwareReleaseRef`` of the program that wrote the log: what its banner states, nothing else."""
    release: dict[str, Any] = {"name": "gaussian"}
    if log.version:
        release["version"] = log.version
    if log.revision:
        release["revision"] = log.revision
    return release


def _refuse(path: Path, detail: str) -> MessReadError:
    return MessReadError(E.LOG_NOT_USABLE, detail, path=str(path))


def log_level(log: GaussianLog, log_path: Path, label: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The ``LevelOfTheoryRef`` and the ``SoftwareReleaseRef`` a log states.

    :raises MessReadError: ``ess_log_not_usable``: the route states no single method/basis token (or is an ONIOM one),
        or a job step's route states a dispersion correction or a solvent model, which this version does not read.
    """
    level = level_of_theory(log)
    if level is None:
        raise _refuse(log_path, f"{label}: the route states no single method/basis token (or is an ONIOM route), so "
                      "the log states no level of theory")
    for step_number, step in enumerate(log.job_steps, 1):
        if not step.route:
            continue
        solvent = any(not (step_number > 1 and _SCRF_CHECK.match(step.route, m.start()))
                      for m in _SCRF.finditer(step.route))
        if solvent or _UNREAD_ROUTE_PART.search(step.route):
            raise _refuse(log_path, f"{label}: the route of job step {step_number} states a dispersion correction or "
                          "a solvent model, which this version does not read into a level of theory")
    level_ref: dict[str, Any] = {"method": level.method, "basis": level.basis}
    if level.spin_treatment is not None:
        level_ref["spin_treatment"] = level.spin_treatment
    return level_ref, software_release(log)


def classify_log(log_path: Path, label: str, field: str, sink: WarningSink) -> tuple[bool, str]:
    """Whether TCKDB takes the log as an ``output_log`` (its banner check) and the artifact kind to send it as.

    A log TCKDB would refuse is sent as ``ancillary`` (its content unchanged), with the core's warning on ``field``.
    """
    recognised = output_log_program_of_file(log_path) is not None
    kind = ArtifactKind.output_log.value if recognised else ArtifactKind.ancillary.value
    if not recognised:
        message = (f"The log {log_path.name} of {label} does not open with a program banner TCKDB recognises in its "
                   "first bytes, so TCKDB would refuse it as an output_log. It is sent as an ancillary artifact "
                   "instead, its content unchanged; the calculations get no output_log from it, and a record that "
                   "cites them for an energy role is reference tier.")
        sink.append(AdapterWarning(
            str(CoreWarning.OUTPUT_LOG_SIGNATURE_UNRECOGNIZED), message, field,
            {"action": "sent_as_ancillary", "label": label, "filename": log_path.name,
             "sent_as": coerce_artifact_filename(log_path.name, "ancillary"), "kind": kind}).to_dict(CHECK_SOURCE))
    return recognised, kind


def build_species(
    key: str,
    label: str,
    smiles: str,
    log_path: Path,
    log: GaussianLog,
    sink: WarningSink,
    *,
    content_encoding: str = artifact_wire.ZSTD,
    artifact_gate: ArtifactGate | None = None,
) -> SpeciesBuild:
    """The ``BundleSpeciesIn`` block of one species from its log.

    ``key`` is the bundle-local key (calculation, geometry and conformer keys derive from it), ``label`` the MESS name
    it is known by, ``smiles`` the map's statement. The log has been read with a normal termination and a geometry
    required, and checked against the MESS input by :func:`tckdb_mess.checks.check_deposit`.

    :raises MessReadError: ``ess_log_not_usable``: no charge or multiplicity, no single level of theory, a route that
        states a dispersion correction or a solvent model, or, for a molecule, no optimisation step or no frequencies;
        ``mess_log_energy_not_usable``: no usable electronic energy.
    """
    if log.charge is None or log.multiplicity is None:
        raise _refuse(log_path, f"{label}: the log states no charge and multiplicity")
    if log.geometry is None:  # the reader was asked for one; kept for a caller that was not
        raise _refuse(log_path, f"{label}: the log holds no geometry")
    if log.electronic_energy_hartree is None:
        raise MessReadError(E.LOG_ENERGY_NOT_USABLE, f"{label}: the log states no usable electronic energy",
                            path=str(log_path))
    level_ref, release = log_level(log, log_path, label)

    geometry = log.geometry
    xyz_text = normalize_xyz_text(
        xyz_to_str(xyz_from_data(geometry.coordinates_angstrom, symbols=geometry.symbols)), label)
    monatomic = len(geometry.symbols) == 1
    geom_key, conf_key = f"{key}_geom", f"{key}_conf0"
    opt_key, freq_key, sp_key = f"{key}_opt", f"{key}_freq", f"{key}_sp"

    def calc(calc_key: str, kind: CalculationType, **fields: Any) -> dict[str, Any]:
        built: dict[str, Any] = {"key": calc_key, "type": kind.value, "software_release": dict(release),
                                 "level_of_theory": dict(level_ref)}
        built.update(fields)
        return built

    plan: list[ArtifactPlanItem] = []
    if monatomic:
        primary = calc(sp_key, CalculationType.sp, sp_electronic_energy_hartree=log.electronic_energy_hartree)
        additional: list[dict[str, Any]] = []
        owners = [(sp_key, primary)]
    else:
        if not any(step.route and _OPT_IN_ROUTE.search(step.route) for step in log.job_steps):
            raise _refuse(log_path, f"{label}: no job step of the log is an optimisation, so it states no opt "
                          "calculation")
        if not log.frequencies_cm1:
            raise _refuse(log_path, f"{label}: the log prints no frequencies, so it states no freq calculation")
        primary = calc(opt_key, CalculationType.opt, output_geometries=[
            {"geometry": {"xyz_text": xyz_text}, "role": CalculationGeometryRole.final.value}])
        freq_fields: dict[str, Any] = {
            "geometry_key": geom_key,
            "depends_on": [{"parent_calculation_key": opt_key, "role": CalculationDependencyRole.freq_on.value}],
            "freq_n_imag": 0, "freq_frequencies_cm1": list(log.frequencies_cm1)}
        if log.zero_point_correction_hartree is not None:
            freq_fields["freq_zpe_hartree"] = log.zero_point_correction_hartree
        freq = calc(freq_key, CalculationType.freq, **freq_fields)
        reason = (f"the last SCF energy of the {opt_key} job's log, which the depositor's map names as the species' "
                  "log, is taken as the single-point energy; the adapter ran no separate single-point job")
        sp = calc(sp_key, CalculationType.sp, geometry_key=geom_key,
                  depends_on=[{"parent_calculation_key": opt_key,
                               "role": CalculationDependencyRole.single_point_on.value}],
                  sp_electronic_energy_hartree=log.electronic_energy_hartree,
                  parameters_json={"tckdb_origin": reused_result_origin("opt", reason, PRODUCER)})
        additional = [freq, sp]
        owners = [(opt_key, primary), (freq_key, freq), (sp_key, sp)]

    # The log: inline on the freq calculation when TCKDB recognises it as an output log (it reads the recorded
    # frequencies against it), posted after the bundle to every other calculation (the sp is cited for the rate's
    # energy roles, which TCKDB files as reference tier without an output log).
    recognised, kind = classify_log(log_path, label, f"species.{key}.artifacts", sink)
    for calc_key, built in owners:
        if artifact_gate is not None and not artifact_gate(
                log_path, kind=kind, calc_role=built["type"], label=label, warnings=sink):
            continue  # not attached, inline or after the bundle
        if recognised and built["type"] == CalculationType.freq.value:
            built["artifacts"] = [artifact_wire.file_entry(
                log_path, kind, coerce_artifact_filename(log_path.name, kind), content_encoding=content_encoding)]
        else:
            plan.append(ArtifactPlanItem(calc_key, label, kind, log_path))

    conformer: dict[str, Any] = {
        "key": conf_key, "label": label[:64],
        "geometry": {"key": geom_key, "xyz_text": xyz_text},
        "calculation": primary}
    block: dict[str, Any] = {
        "key": key,
        "species_entry": {"smiles": smiles, "charge": log.charge, "multiplicity": log.multiplicity},
        "conformers": [conformer],
        "calculations": additional}
    return SpeciesBuild(
        key=key, block=block, energy_key=sp_key, level=level_ref, charge=log.charge, multiplicity=log.multiplicity,
        electrons=electron_count(geometry.symbols, log.charge), release=release,
        calculations=tuple(built for _, built in owners), artifact_plan=tuple(plan))
