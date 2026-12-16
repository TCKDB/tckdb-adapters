"""The computed-reaction bundle of a barrierless MESS rate (``vrc_tst`` and ``phase_space_theory``).

:func:`build_barrierless_bundle` takes a :class:`~tckdb_mess.deposit.Deposit`, reads the files it names, runs
:func:`~tckdb_mess.checks.check_deposit_files` (a refusal raises), and builds one ``ComputedReactionUploadRequest`` for
the deposit's barrier: the fragments are the reactants, the well is the product, one kinetics entry carries the
high-pressure-limit rate and its ``barrierless`` treatment. It returns the payload and a
:class:`~tckdb_core.adapter_warnings.WarningSink` of everything the adapter left out, noticed or interpreted.
:func:`build_barrierless_request` returns the same and the artifact plan (the logs posted to the calculations after the
bundle is accepted) and the check report.

Pure apart from reading the files the deposit names: no upload, no sidecar, no idempotency key (those are
:mod:`tckdb_mess.uploader`'s). A ``variational_tst_scan`` deposit adds each path point to the adduct (a conformer whose
``opt`` is the point's constrained optimisation log, and a ``freq`` calculation of the projected frequencies; see
:mod:`tckdb_mess.path_points`) and links each as a ``reaction_path_point`` with its ordinal and its coordinate.

What goes where is ``docs/contract/MESS_MAPPING.md``. Two things are the adapter's interpretation, both marked in the
payload and in the warnings: the rate's Arrhenius parameters when the depositor states no fit
(``kinetics_fit_by_adapter``) and the ``sp`` calculation of a molecule, which reuses the last SCF energy of its
opt+freq log (``parameters_json.tckdb_origin``). Every file attached to the barrierless block is sent verbatim, and
only a file this package parses with a reader is attached.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tckdb_core import artifact_wire
from tckdb_core.adapter_warnings import AdapterWarning, WarningSink
from tckdb_core.barrierless import (
    BarrierlessBlock,
    BarrierlessError,
    BarrierlessFacts,
    BarrierlessFinding,
    BarrierlessFindingKind,
    barrierless_block,
    kinetics_artifact,
    symmetry_findings,
)
from tckdb_core.kinetics_block import (
    KineticsFitError,
    arrhenius_fields,
    mark_interpretation,
    source_calculation_links,
)
from tckdb_core.outcomes import ArtifactPlanItem
from tckdb_core.rules import calculations_by_key, geometry_anchor_refusals, kinetics_energy_level_assessment
from tckdb_schemas.enums import (
    ActivationEnergyUnits,
    KineticsArtifactKind,
    KineticsModelKind,
    PressureContext,
    PstTstLevel,
    RateTreatment,
    ScientificOriginKind,
)

from ._text import warn
from .checks import CheckReport, DepositFiles, check_deposit_files, read_deposit_files
from .deposit import Deposit, Level
from .errors import MessReadError
from .flux import read_flux_file
from .path_points import PathPointLogs, build_path_points, frozen_bond_of_logs
from .rate import (
    MAX_FIT_DEVIATION,
    TablePoints,
    compare_stated_fit,
    fit_table,
    a_unit_molecularity,
    a_unit_to_per_molecule,
    compare_stated_fit,
    fit_units_to_tckdb,
    rate_unit_to_tckdb,
    table_points,
)
from .species import ArtifactGate, SpeciesBuild, build_species
from .symmetry import SymmetryInputs, symmetry_inputs
from .varecof import facets_covered
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

#: Text that looks like an absolute path, as a generic pattern: a Unix path of two or more directories that starts a
#: word (``/home/...``, ``/scratch/x/...``), a Windows drive path (``C:\\...``, ``C:/...``) or a network path.
_ABSOLUTE_PATH = re.compile(
    r"(?<![\w./:~$-])/(?:[\w.+-]+/){2,}|(?<![\w./:~$-])/(?:home|Users|scratch\w*|root)(?:/|\b)"
    r"|(?<![\w])[A-Za-z]:[\\/]|\\\\[\w.-]+\\[\w$.-]+")
_MAX_LINES_NAMED = 20


def _absolute_path_lines(path: Path) -> list[int]:
    """The 1-based numbers of the lines of a text file that hold something that looks like an absolute path."""
    text = path.read_bytes().decode("utf-8", errors="replace")
    return [number for number, line in enumerate(text.splitlines(), 1) if _ABSOLUTE_PATH.search(line)]


__all__ = ["BarrierlessBundle", "PRODUCER_TAG", "build_barrierless_bundle", "build_barrierless_request"]

#: The producer tag of the sidecar warnings (``context.source`` is ``tckdb_mess_self_check``).
PRODUCER_TAG = "tckdb_mess"

#: ``TSTLevel`` as MESS writes it (and as its log prints it) to TCKDB's ``PstTstLevel``.
_TST_LEVELS = {"EJ": PstTstLevel.ej, "E": PstTstLevel.e, "T": PstTstLevel.t, "J=0": PstTstLevel.j0}

_BARRIERLESS_FINDING_KINDS = (
    BarrierlessFindingKind.FIELD_NOT_FOR_METHOD, BarrierlessFindingKind.SYMMETRY_INCOMPLETE,
    BarrierlessFindingKind.SYMMETRY_CONTRADICTION)


@dataclass(frozen=True)
class BarrierlessBundle:
    """What :func:`build_barrierless_request` returns.

    ``payload`` is the ``ComputedReactionUploadRequest`` body, ``warnings`` the findings in the sidecar's shape,
    ``artifact_plan`` the calculation logs to post once the bundle is accepted (the freq logs travel inside it),
    ``report`` the deposit checks' report (no refusals; its findings are in ``warnings`` too) and ``method`` the
    barrierless method.
    """

    payload: dict[str, Any]
    warnings: WarningSink
    artifact_plan: tuple[ArtifactPlanItem, ...]
    report: CheckReport
    method: str


def build_barrierless_bundle(deposit: Deposit) -> tuple[dict[str, Any], WarningSink]:
    """The computed-reaction payload of a deposit and its warnings (see :func:`build_barrierless_request`)."""
    built = build_barrierless_request(deposit)
    return built.payload, built.warnings


def build_barrierless_request(deposit: Deposit, *, content_encoding: str = artifact_wire.ZSTD,
                              artifact_gate: ArtifactGate | None = None) -> BarrierlessBundle:
    """Build the bundle of a deposit, its warnings and its artifact plan.

    ``content_encoding`` is how an inline file is encoded (``zstd``, the client's default frame, or ``identity``).
    ``artifact_gate`` decides, for each Gaussian log a calculation would carry (inline or posted after the bundle),
    whether it is attached (see :data:`tckdb_mess.species.ArtifactGate`); the uploader passes the configuration's
    ``artifacts`` rules. ``None`` attaches every log, which is what the bundle of an unconfigured build holds.

    :raises MessReadError: the files are malformed, or the deposit is refused by the checks (the first refusal), or
        a part of the bundle cannot be built from what the files state (the error's code and detail say which).
    """
    source = str(deposit.source)
    files = read_deposit_files(deposit)
    report = check_deposit_files(deposit, files)
    report.raise_if_refused()
    method = report.method
    mess, output = files.mess, files.output
    assert output is not None  # a MESS output that could not be used is a refusal of the report
    barrier = mess.barrier(report.barrier)
    well_name, product_name = barrier.well_partners[0], barrier.bimolecular_partners[0]
    product = mess.bimolecular_named(product_name)
    fragment_names = [fragment.name for fragment in product.fragments]
    if len(fragment_names) != 2:
        raise MessReadError(
            E.MODEL_INCONSISTENT, f"bimolecular {product_name} has {len(fragment_names)} fragments; a barrierless "
            "rate joins two", path=source)

    sink = WarningSink(PRODUCER_TAG)
    for finding in report.findings:
        sink.append(finding)
    for reader_findings in (mess.warnings, output.warnings,
                            *(getattr(parsed, "warnings", ()) for parsed in
                              (files.tst, files.mc_flux, files.divsur, files.structure) if parsed is not None)):
        for finding in reader_findings:
            sink.append(finding)

    builds, key_of = _species(deposit, files, [*fragment_names, well_name], sink, content_encoding, artifact_gate)
    reactant_keys = [key_of[name] for name in fragment_names]
    product_keys = [key_of[well_name]]
    variational = method == RateTreatment.variational_tst_scan.value
    coordinate: tuple[int, int] | None = None
    point_links: tuple[tuple[str, int, float], ...] = ()
    if variational:
        coordinate, point_links = _path_points(
            deposit, files, well_name, builds, key_of, sink, content_encoding, artifact_gate)

    table = table_points(mess, output, product_name, well_name)
    kinetics: dict[str, Any] = {
        "reactant_keys": reactant_keys, "product_keys": product_keys,
        "scientific_origin": ScientificOriginKind.computed.value,
        "model_kind": KineticsModelKind.modified_arrhenius.value,
        "pressure_context": PressureContext.high_p_limit.value}
    kinetics.update(_rate_fields(deposit, output.bimolecular_rate_unit, table, kinetics, sink))

    symmetry = None if variational else _symmetry(mess, barrier, files, method, sink)
    facts = _facts(deposit, files, barrier, method, symmetry, fragment_names, key_of, sink, content_encoding, coordinate)
    try:
        block: BarrierlessBlock = barrierless_block(facts)
        mismatches = symmetry_findings(block)
    except BarrierlessError as exc:
        raise MessReadError(E.DEPOSIT_VALUE_INVALID, exc.detail, path=source) from exc
    for finding in block.findings:
        _barrierless_finding(sink, finding, method)
    for finding in mismatches:
        _barrierless_finding(sink, finding, method)
    kinetics["barrierless"] = block.block

    ordered = [builds[key] for key in dict.fromkeys([*reactant_keys, *product_keys])]
    kinetics["source_calculations"] = source_calculation_links(
        reactant_energy_keys=[builds[key].energy_key for key in reactant_keys],
        product_energy_keys=[builds[key].energy_key for key in product_keys], path_points=point_links)
    level = _energy_level(kinetics["source_calculations"], list(builds.values()), ordered, sink)
    if level is not None:
        kinetics["energy_level_of_theory"] = level

    payload: dict[str, Any] = {}
    releases = {tuple(sorted(b.release.items())) for b in builds.values()}
    if len(releases) == 1:
        payload["software_release"] = dict(builds[next(iter(builds))].release)
    if deposit.mess_version is not None:
        payload["analysis_software_release"] = {"name": "mess", "version": deposit.mess_version}
    else:
        warn(sink, W.ANALYSIS_RELEASE_NOT_STATED,
             "analysis_software_release is not stated (the map gives no mess_version and MESS writes its version "
             "nowhere); it is left out", "analysis_software_release", method=method)
    payload.update({
        "species": [b.block for b in builds.values()],
        "reactant_keys": reactant_keys, "product_keys": product_keys,
        "kinetics": [kinetics]})

    refusals = geometry_anchor_refusals(payload, "computed_reaction")
    if refusals:
        raise MessReadError(
            E.MODEL_INCONSISTENT, "the payload would be refused by TCKDB: "
            + "; ".join(f"{code}: {detail}" for code, detail in refusals), path=source)
    plan = tuple(item for build in builds.values() for item in build.artifact_plan)
    return BarrierlessBundle(payload, sink, plan, report, method)


# ------------------------------------------------------------------------------------------------ species


def _species(deposit: Deposit, files: DepositFiles, names: Sequence[str], sink: WarningSink,
             content_encoding: str, artifact_gate: ArtifactGate | None = None) -> tuple[dict[str, SpeciesBuild], dict[str, str]]:
    """One build per distinct (SMILES, log) among the mapped ``names``, and the bundle key of each name."""
    by_identity: dict[tuple[str, Path], str] = {}
    key_of: dict[str, str] = {}
    builds: dict[str, SpeciesBuild] = {}
    for name in names:
        entry = deposit.species_named(name)
        identity = (entry.smiles, entry.log)
        key = by_identity.setdefault(identity, name)
        key_of[name] = key
        if key == name:
            builds[key] = build_species(key, name, entry.smiles, entry.log, files.logs.species[name], sink,
                                        content_encoding=content_encoding, artifact_gate=artifact_gate)
    return builds, key_of


# ------------------------------------------------------------------------------------------------ path points


def _path_points(deposit: Deposit, files: DepositFiles, well_name: str, builds: dict[str, SpeciesBuild],
                 key_of: Mapping[str, str], sink: WarningSink, content_encoding: str,
                 artifact_gate: ArtifactGate | None = None) -> tuple[tuple[int, int] | None, tuple[tuple[str, int, float], ...]]:
    """Add the path points to the adduct's block (in ``builds``) and return the coordinate and the links.

    The coordinate is the map's ``path_coordinate``, else the one bond every constrained optimisation log freezes,
    else none: the points then have no coordinate value, so no point calculation or link is sent and a finding says
    so. Nothing is inferred from a geometry.
    """
    block = deposit.variational_tst_scan
    assert block is not None  # the checks refuse a variational barrier whose map has no points
    coordinate = block.path_coordinate or frozen_bond_of_logs(files.logs.constrained)
    if coordinate is None:
        warn(sink, W.BARRIERLESS_FIELD_LEFT_OUT,
             f"variational_tst_scan: the {len(block.points)} path points are not sent (no point calculation, no "
             "reaction_path_point link): the map states no path_coordinate and the constrained optimisation logs state "
             "no single agreed frozen bond, so a point has no coordinate value to link it with",
             "path_coordinate, source_calculations", kind="path_points_need_coordinate",
             fields=["path_coordinate", "source_calculations"], method="variational_tst_scan", kept=[])
        return None, ()
    constrained_paths = {entry.ordinal: entry.log for entry in block.constrained_opt_logs}
    points = [PathPointLogs(entry.ordinal, entry.log, files.logs.points[entry.ordinal], constrained_paths[entry.ordinal],
                            files.logs.constrained[entry.ordinal]) for entry in block.points]
    adduct = key_of[well_name]
    built = build_path_points(adduct, well_name, points, coordinate, sink, content_encoding=content_encoding,
                              artifact_gate=artifact_gate)
    species = builds[adduct]
    species_block = dict(species.block)
    species_block["conformers"] = [*species.block["conformers"], *built.conformers]
    species_block["calculations"] = [*species.block["calculations"], *built.calculations]
    builds[adduct] = dataclasses.replace(
        species, block=species_block, calculations=(*species.calculations, *built.calculations_all),
        artifact_plan=(*species.artifact_plan, *built.artifact_plan))
    return coordinate, built.links


# ------------------------------------------------------------------------------------------------ the rate


def _rate_fields(deposit: Deposit, mess_unit: str, table: TablePoints, kinetics: dict[str, Any],
                 sink: WarningSink) -> dict[str, Any]:
    """The Arrhenius fields of the kinetics entry: the depositor's fit as stated, else the adapter's own."""
    source = str(deposit.source)
    unit = rate_unit_to_tckdb(mess_unit)
    if unit is None:
        raise MessReadError(E.NO_USABLE_RATE, f"the MESS rate unit {mess_unit!r} has no TCKDB unit (cm^3/sec and "
                            "1/sec are the two the adapter maps)", path=source)
    fit = deposit.rate_fit
    if fit is None:
        return _adapter_fit(deposit, unit, table, kinetics, sink)
    a_unit, ea_unit = fit_units_to_tckdb(fit.a_units, fit.ea_units)
    if a_unit is None or ea_unit is None:
        raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"rate.fit: the unit {fit.a_units if a_unit is None else fit.ea_units!r} "
                            "has no TCKDB unit", path=source)
    stated_order, mess_order = a_unit_molecularity(a_unit), a_unit_molecularity(unit)
    if stated_order is None or stated_order != mess_order:
        raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"rate.fit: a_units {fit.a_units!r} ({a_unit}) is not of the "
                            f"molecularity of the MESS rate ({unit}, {mess_unit}); a per-mole or per-molecule unit of "
                            "the same order is accepted", path=source)
    fields = arrhenius_fields(a=fit.a, a_units=a_unit, n=fit.n, t0_k=fit.t0_k, ea=fit.ea, ea_units=ea_unit,
                              tmin_k=fit.tmin_k, tmax_k=fit.tmax_k, field="kinetics[0]")
    needed = ("a", "a_units", "n", "reported_ea", "reported_ea_units", "tmin_k", "tmax_k")
    if fields.fields is None or any(name not in fields.fields for name in needed):
        why = "; ".join(f"{f.quantity}: {f.kind.value}" + (f" ({f.detail})" if f.detail else "") for f in fields.findings)
        raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"rate.fit cannot be sent whole: {why}", path=source)
    comparison = compare_stated_fit(fit, ea_unit, table, a_scale=a_unit_to_per_molecule(a_unit))
    if comparison.compared == 0:
        warn(sink, W.RATE_FIT_NOT_COMPARED,
             f"the stated rate fit ({fit.tmin_k:g} to {fit.tmax_k:g} K) covers none of the temperatures MESS printed a "
             f"high-pressure-limit rate for ({', '.join(f'{t:g}' for t, _ in table.points) or 'none'} K), so it could "
             "not be compared with the MESS table; it is sent as stated", "kinetics[0].a",
             tmin_k=fit.tmin_k, tmax_k=fit.tmax_k, table_temperatures_k=[t for t, _ in table.points])
        return fields.fields
    if comparison.max_relative_deviation > MAX_FIT_DEVIATION:
        warn(sink, W.RATE_FIT_DEVIATES,
             f"the stated rate fit differs from the MESS high-pressure-limit rate by {comparison.max_relative_deviation:.1%} "
             f"at {comparison.at_temperature_k:g} K (threshold {MAX_FIT_DEVIATION:.0%}, {comparison.compared} "
             "temperatures compared); it is sent as stated", "kinetics[0].a",
             max_relative_deviation=round(comparison.max_relative_deviation, 6),
             temperature_k=comparison.at_temperature_k, threshold=MAX_FIT_DEVIATION, compared=comparison.compared)
    return fields.fields


def _adapter_fit(deposit: Deposit, unit: str, table: TablePoints, kinetics: dict[str, Any],
                 sink: WarningSink) -> dict[str, Any]:
    source = str(deposit.source)
    try:
        fit = fit_table(table)
    except KineticsFitError as exc:
        raise MessReadError(E.NO_USABLE_RATE, f"the deposit states no rate fit and the adapter cannot fit the MESS "
                            f"table: {exc.detail}", path=source) from exc
    if fit.max_relative_deviation > MAX_FIT_DEVIATION:
        raise MessReadError(
            E.NO_USABLE_RATE, f"the deposit states no rate fit and the adapter's modified Arrhenius fit of the MESS "
            f"table deviates from it by {fit.max_relative_deviation:.1%} at its worst point (limit "
            f"{MAX_FIT_DEVIATION:.0%}); state a fit in the deposit map (rate.fit)", path=source)
    fields = arrhenius_fields(a=fit.a, a_units=unit, n=fit.n, t0_k=fit.t0_k, ea=fit.ea_kj_mol, ea_units=ActivationEnergyUnits.kj_mol.value,
                              tmin_k=fit.tmin_k, tmax_k=fit.tmax_k, field="kinetics[0]")
    if fields.fields is None or "a" not in fields.fields:
        raise MessReadError(E.NO_USABLE_RATE, "the adapter's fit has no usable prefactor", path=source)
    temperatures = [t for t, _ in fit.points]
    left_out = (f", leaving out {', '.join(f'{t:g}' for t in table.left_out)} K where MESS printed no rate"
                if table.left_out else "")
    sentence = (
        "The rate's a, n and reported_ea are a modified Arrhenius fit made by the adapter, not stated by MESS or the "
        "depositor: least squares on ln k to the high-pressure-limit rate coefficients of the MESS output at "
        f"{len(temperatures)} temperatures ({fit.tmin_k:g} to {fit.tmax_k:g} K{left_out}), t0 = 1 K, Ea in kJ/mol; the "
        f"largest deviation of the fit from a tabulated rate is {fit.max_relative_deviation:.1%}.")
    mark_interpretation(
        kinetics, sentence, str(W.KINETICS_FIT_BY_ADAPTER), sink,
        {"action": "rate_fitted_by_adapter", "temperatures_k": temperatures,
         "temperatures_left_out_k": list(table.left_out), "t0_k": 1.0,
         "max_relative_deviation": round(fit.max_relative_deviation, 6), "threshold": MAX_FIT_DEVIATION,
         "ea_units": ActivationEnergyUnits.kj_mol.value}, field="kinetics[0].a")
    return fields.fields


# ------------------------------------------------------------------------------------------------ the treatment


def _symmetry(mess, barrier, files: DepositFiles, method: str, sink: WarningSink) -> SymmetryInputs:
    """The symmetry inputs of the barrier. The facets are used only where the flux file's own faces are known:
    ``tst.inp`` with the ``mc_flux.inp`` that made the flux (without it ``facets_sampled`` is left unstated)."""
    vrc = method == RateTreatment.vrc_tst.value
    tst = files.tst if vrc and files.mc_flux is not None else None
    mc_flux = files.mc_flux if tst is not None else None
    divsur = files.divsur if vrc else None
    if tst is not None:
        try:
            facets_covered(tst, mc_flux)
        except MessReadError:  # the two files disagree: ``barrierless_field_not_stated`` says so; no facet count
            tst = mc_flux = None
    inputs = symmetry_inputs(mess, barrier, tst=tst, divsur=divsur, mc_flux=mc_flux)
    for finding in inputs.warnings:
        sink.append(finding)
    return inputs


def _level(level: Level | None) -> dict[str, str] | None:
    return None if level is None else {"method": level.method, "basis": level.basis}


def _identical_fragments(deposit: Deposit, fragment_names: Sequence[str], key_of: Mapping[str, str],
                         symmetry: SymmetryInputs, sink: WarningSink) -> bool | None:
    """Whether the two fragments are identical, when the map and the MESS input agree; otherwise ``None``.

    The map says so through one species and log (``same_as``); the MESS input through two ``Fragment`` blocks of equal
    content. ``False`` is sent only when the map and MESS agree and the two SMILES differ (the fragments cannot be the
    same species). Two fragments of one SMILES and different logs, or a map and a MESS input that disagree, state
    nothing: ``identical_fragments`` is left out (and the master-equation factor with it, which TCKDB reads against
    it), with a finding that says why. Nothing is refused.
    """
    first, second = fragment_names
    in_map = key_of[first] == key_of[second]
    in_mess = any(first in group and second in group for group in symmetry.identical_fragment_groups)
    same_smiles = deposit.species_named(first).smiles == deposit.species_named(second).smiles
    if in_map and in_mess:
        return True
    if not in_map and not in_mess and not same_smiles:
        return False
    if in_map:
        reason = "the map gives the fragments one species and log, and MESS does not read their blocks as equal"
    elif in_mess:
        reason = "the MESS blocks of the fragments are equal in content, and the map gives them different species or logs"
    else:
        reason = "the map gives the fragments the same SMILES and different logs, and MESS reads their blocks as different"
    warn(sink, W.IDENTICAL_FRAGMENTS_UNDECIDED,
         f"identical_fragments is not stated: {reason}; it is left out, and the master-equation symmetry factor with it",
         "identical_fragments", fragments=list(fragment_names), in_map=in_map, in_mess=in_mess, same_smiles=same_smiles)
    return None


def _facts(deposit: Deposit, files: DepositFiles, barrier, method: str, symmetry: SymmetryInputs | None,
           fragment_names: Sequence[str], key_of: Mapping[str, str], sink: WarningSink,
           content_encoding: str, coordinate: tuple[int, int] | None = None) -> BarrierlessFacts:
    """The facts of the ``barrierless`` block, as each file or the map states them, with the attached files."""
    attachments = _attachments(deposit, files, barrier, method, sink, content_encoding)
    if symmetry is None:  # a variational rate has no symmetry group of its own (the contract takes none for it)
        return BarrierlessFacts(
            method=RateTreatment.variational_tst_scan, path_coordinate_atom_indices=coordinate, files=attachments)
    numbers = [1 if f.kind == "Atom" else f.symmetry_factor for f in symmetry.fragments]
    common = dict(
        fragment_symmetry_numbers=None if any(n is None for n in numbers) else numbers,
        identical_fragments=_identical_fragments(deposit, fragment_names, key_of, symmetry, sink),
        master_equation_symmetry_factor=symmetry.master_equation_symmetry_factor)
    if method == RateTreatment.vrc_tst.value:
        block = deposit.vrc_tst
        facts = BarrierlessFacts(
            method=RateTreatment.vrc_tst,
            sampling_level_of_theory=_level(block.sampling_level) if block else None,
            correction_level=(_level(block.correction_level) if isinstance(block.correction_level, Level)
                              else block.correction_level) if block else None,
            dynamical_correction_factor=block.dynamical_correction_factor if block else None,
            facets_sampled=symmetry.facets_sampled, facets_total=symmetry.facets_total,
            files=attachments, **common)
    else:
        core = barrier.species.core.phase_space
        written = core.tst_level if core.tst_level is not None else files.mess_log_tst_level
        if written is not None and written not in _TST_LEVELS:
            raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"TST level {written!r} is none of {', '.join(_TST_LEVELS)}",
                                path=str(deposit.source))
        block = deposit.phase_space_theory
        facts = BarrierlessFacts(
            method=RateTreatment.phase_space_theory,
            potential_prefactor_au=core.potential_prefactor, potential_exponent=core.potential_power_exponent,
            tst_level=_TST_LEVELS[written] if written is not None else None,
            prefactor_source=block.prefactor_source if block else None,
            files=attachments, **common)
    return facts


def _attachments(deposit: Deposit, files: DepositFiles, barrier, method: str, sink: WarningSink,
                 content_encoding: str) -> list[dict[str, Any]]:
    """The ``KineticsArtifactIn`` entries of the files this package parses, verbatim, and a finding for each
    file the deposit names that is not sent."""
    source = str(deposit.source)
    entries: list[dict[str, Any]] = []

    def attach(path: Path, kind: KineticsArtifactKind, **kwargs: Any) -> None:
        try:
            entries.append(kinetics_artifact(path, kind, content_encoding=content_encoding, **kwargs))
        except BarrierlessError as exc:
            raise MessReadError(E.DEPOSIT_VALUE_INVALID, exc.detail, path=source) from exc
        lines = _absolute_path_lines(path)
        if lines:  # the file is sent as it is; the depositor can look before uploading
            warn(sink, W.FILE_CONTAINS_ABSOLUTE_PATH,
                 f"{path.name} (sent as {kind.value}) holds text that looks like an absolute path on {len(lines)} "
                 "line(s); it is sent verbatim and unchanged, so check it before uploading", None,
                 file=path.name, kind=kind.value, lines=lines[:_MAX_LINES_NAMED], line_count=len(lines))

    def not_sent(path: Path, reason: str, why: str, kind: KineticsArtifactKind | None = None) -> None:
        warn(sink, W.FILE_NOT_ATTACHED, f"{path.name} is named by the deposit but not sent: {why}", None,
             file=path.name, reason=reason, kind=kind.value if kind is not None else None)

    attach(deposit.mess_input, KineticsArtifactKind.mess_input)
    attach(deposit.mess_output, KineticsArtifactKind.mess_output)
    if method == RateTreatment.vrc_tst.value:
        block = deposit.vrc_tst
        core = barrier.species.core.rotd
        named = block.flux_file if block is not None else None
        flux = (deposit.mess_input.resolve().parent / core.file).resolve()  # the file MESS reads
        if named is not None and named.resolve() != flux:
            raise MessReadError(
                E.MODEL_INCONSISTENT, f"vrc_tst.flux_file {named} is not the file MESS reads ({flux} for {core.file} of "
                f"barrier {barrier.name}); the flux file sent is the one MESS read", path=source)
        if flux.is_file():
            read_flux_file(flux, units=core.units)  # a file is sent only after its reader accepts it
            attach(flux, KineticsArtifactKind.vrc_flux, mess_barrier_label=barrier.name)
        else:
            not_sent(flux, "not_on_disk", "the file MESS reads for this barrier is not on disk", KineticsArtifactKind.vrc_flux)
        if block is not None:
            for path, kind, parsed in (
                    (block.tst_input, KineticsArtifactKind.vrc_tst_input, files.tst),
                    (block.dividing_surfaces, KineticsArtifactKind.vrc_dividing_surfaces, files.divsur),
                    (block.structure_input, KineticsArtifactKind.vrc_structure_input, files.structure)):
                if path is not None and parsed is not None:  # read (and so accepted by its reader) already
                    attach(path, kind)
            if block.mc_flux_input is not None:
                not_sent(block.mc_flux_input, "no_kind", "TCKDB has no file kind for mc_flux.inp (it is read for the "
                         "facets it selects)")
            for path in block.raw_flux:
                not_sent(path, "no_reader", "this package has no reader for a raw VaReCoF flux file, and only a file "
                         "it parses is attached", KineticsArtifactKind.vrc_raw_flux)
            if block.sampling_template is not None:
                not_sent(block.sampling_template, "no_reader", "this package has no reader for a sampling template, "
                         "and only a file it parses is attached", KineticsArtifactKind.vrc_sampling_template)
    if deposit.mess_log is not None:
        not_sent(deposit.mess_log, "no_kind", "TCKDB has no file kind for a MESS log (it is read for the TST level)")
    for name, path in deposit.inputs:
        not_sent(path, "no_reader", f"the Gaussian input deck of {name} is not read by this package")
    return entries


def _barrierless_finding(sink: WarningSink, finding: BarrierlessFinding, method: str) -> None:
    """A finding of the core's barrierless builder as the MessWarning that reports it."""
    if finding.kind in _BARRIERLESS_FINDING_KINDS:
        warn(sink, W.BARRIERLESS_FIELD_LEFT_OUT, f"{method}: {finding.detail}", ", ".join(finding.fields),
             kind=finding.kind.value, fields=list(finding.fields), method=method,
             kept=list(finding.context.get("kept", ())))
    else:
        context = dict(finding.context)
        warn(sink, W.SYMMETRY_FACTOR_MISMATCH,
             f"{method}: master_equation_symmetry_factor {context.get('stated')} is not the product of its parts "
             f"({context.get('product')}); TCKDB warns of it too and the stated factor is sent as MESS states it "
             f"(TCKDB's code {finding.detail})", "master_equation_symmetry_factor",
             tckdb_code=finding.detail, **context)


# ------------------------------------------------------------------------------------------------ energy level


def _energy_level(links: list[dict[str, Any]], builds: list[SpeciesBuild], participants: list[SpeciesBuild],
                  sink: WarningSink) -> dict[str, Any] | None:
    """TCKDB's own rule for the kinetics ``energy_level_of_theory`` (the core's mirror of it), or ``None``.

    The level stated for each participant's energy is the level of the log the depositor's map names for it.
    """
    calculations = calculations_by_key(*(b.calculations for b in builds))
    multiplicities = {c["key"]: b.multiplicity for b in builds for c in b.calculations}
    electrons = {c["key"]: b.electrons for b in builds for c in b.calculations}
    assessment = kinetics_energy_level_assessment(
        links, calculations=calculations, stated_levels=[b.level for b in participants],
        multiplicities=multiplicities, electron_counts=electrons,
        stated_electron_counts=[b.electrons for b in participants])
    if assessment.level is not None and not assessment.one_electron_hf_calculations:
        return assessment.level
    for reason, keys in (("open_shell_spin_mixed", assessment.mixed_spin_calculations),
                         ("one_electron_hf_substitution", assessment.one_electron_hf_calculations),
                         ("qualifier_on_one_calculation_only", assessment.qualifier_differing_calculations),
                         ("method_refinement_differs", assessment.refinement_differing_calculations),
                         ("levels_differ", ())):
        if keys or reason == "levels_differ":
            warn(sink, W.ENERGY_LEVEL_NOT_DECLARED,
                 f"no energy_level_of_theory is declared on the kinetics entry ({reason.replace('_', ' ')}); TCKDB "
                 "will report the missing level provenance", "kinetics[0].energy_level_of_theory",
                 reason=reason, calculation_keys=list(keys))
            break
    return None
