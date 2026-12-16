"""The path points of a ``variational_tst_scan`` rate: one conformer, one ``opt`` and one ``freq`` calculation each.

A point of a MESS ``Variational`` barrier is a constrained geometry of the adduct with its projected frequencies. The
contract has one place for such a geometry: a freq calculation names its geometry by ``geometry_key``, and the key must
be a conformer geometry of the calculation's own species, whose primary calculation is an ``opt``. So each point is an
extra conformer of the adduct (``<adduct>_point_<k>``) whose primary is the ``opt`` the deposit's constrained
optimisation log states (``<adduct>_point_<k>_opt``: the log's final geometry, the frozen bond as a ``constraints``
entry, the log posted after the bundle) and a ``freq`` calculation (``<adduct>_point_<k>_freq``) on that geometry with
the projected frequencies exactly as the point's log prints them and the log inline. TCKDB's own test builds a path the
same way. No ``opt`` is declared for a point without its own constrained optimisation log (the checks refuse it).

``depends_on`` (a ``freq_on`` edge from the point's ``opt`` to its ``freq``) is sent only when the freq log states it:
its first step copies the checkpoint (``%oldchk=``) that the constrained optimisation log wrote (``%chk=``). The two
names are compared by their basenames, a missing ``.chk`` extension normalised. The evidence that the freq ran on the
optimisation's structure is the geometry match (1e-3 Angstrom, checked before this point is built); the checkpoint
name only decides whether the edge is stated. Otherwise the edge is left out and ``mess_path_point_freq_not_linked``
says so (naming only the basenames).

The coordinate of a point is the distance between the two ``path_coordinate`` atoms in the geometry sent for it.
"""

from __future__ import annotations

import math
import ntpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tckdb_core import artifact_wire
from tckdb_core.adapter_warnings import WarningSink
from tckdb_core.ess_logs import GaussianLog
from tckdb_core.outcomes import ArtifactPlanItem
from tckdb_core.uploader import coerce_artifact_filename
from tckdb_core.xyz import normalize_xyz_text, xyz_from_data, xyz_to_str
from tckdb_schemas.enums import (
    ArtifactKind,
    CalculationDependencyRole,
    CalculationGeometryRole,
    CalculationType,
    ConstraintKind,
)

from ._text import warn
from .checks import _ascii
from .errors import MessReadError
from .species import _OPT_IN_ROUTE, ArtifactGate, classify_log, log_level
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

__all__ = ["PathPointLogs", "PathPointsBuild", "build_path_points", "frozen_bond_of_logs"]

#: Decimals of the coordinate sent (the geometry text carries eight).
_COORDINATE_DECIMALS = 8


@dataclass(frozen=True)
class PathPointLogs:
    """The two logs of one path point: its projected-frequency job and its constrained optimisation."""

    ordinal: int
    projected_path: Path
    projected: GaussianLog
    constrained_path: Path
    constrained: GaussianLog


@dataclass(frozen=True)
class PathPointsBuild:
    """What the points add to the adduct's species block and to the kinetics entry.

    ``conformers`` and ``calculations`` (the ``freq`` calculation of every point) go into the block, ``calculations_all``
    lists every calculation the points add (each ``opt`` then ``freq``) for the bundle's per-calculation lookups,
    ``links`` are ``(freq key, ordinal, coordinate in angstrom)`` in ordinal order and ``artifact_plan`` the constrained
    optimisation logs posted after the bundle.
    """

    conformers: tuple[dict[str, Any], ...]
    calculations: tuple[dict[str, Any], ...]
    calculations_all: tuple[dict[str, Any], ...]
    links: tuple[tuple[str, int, float], ...]
    artifact_plan: tuple[ArtifactPlanItem, ...]


def _bond(pair: Sequence[int]) -> tuple[int, int]:
    return (min(pair), max(pair))


def frozen_bond_of_logs(logs: Mapping[int, GaussianLog]) -> tuple[int, int] | None:
    """The one bond every constrained optimisation log freezes, ``(low, high)``, when each states exactly that one.

    ``None`` when a log freezes none or several bonds, or two logs freeze different bonds: the logs then state no
    single path coordinate.
    """
    bonds = {tuple(_bond(b) for b in log.frozen_bonds) for log in logs.values()}
    if len(bonds) == 1 and len(next(iter(bonds))) == 1:
        return next(iter(bonds))[0]
    return None


def build_path_points(
    adduct_key: str,
    label: str,
    points: Sequence[PathPointLogs],
    coordinate: tuple[int, int],
    sink: WarningSink,
    *,
    content_encoding: str = artifact_wire.ZSTD,
    artifact_gate: ArtifactGate | None = None,
) -> PathPointsBuild:
    """The conformers, calculations, links and logs of the path points of the adduct ``adduct_key``.

    ``label`` is the adduct's MESS name and ``coordinate`` the two atoms (1-based, the numbering of the point
    geometries) the path is along. The logs are read already, with a normal termination and a geometry, and checked
    against the MESS input and each other by :func:`tckdb_mess.checks.check_deposit`.

    :raises MessReadError: ``ess_log_not_usable``: a log with no charge or multiplicity, no single level of theory or a
        route that states a dispersion correction or a solvent model, a projected log that prints no frequencies,
        a constrained optimisation log with no optimisation step or no frozen bond; ``mess_deposit_value_invalid``:
        the coordinate names an atom the geometry lacks, or two atoms at no distance.
    """
    conformers: list[dict[str, Any]] = []
    freqs: list[dict[str, Any]] = []
    every: list[dict[str, Any]] = []
    links: list[tuple[str, int, float]] = []
    plan: list[ArtifactPlanItem] = []
    for point in sorted(points, key=lambda p: p.ordinal):
        built = _one_point(adduct_key, label, point, coordinate, sink, content_encoding, artifact_gate)
        conformers.append(built[0])
        every.extend((built[0]["calculation"], built[1]))
        freqs.append(built[1])
        links.append((built[1]["key"], point.ordinal, built[2]))
        plan.extend(built[3])
    return PathPointsBuild(tuple(conformers), tuple(freqs), tuple(every), tuple(links), tuple(plan))


def _one_point(adduct_key: str, label: str, point: PathPointLogs, coordinate: tuple[int, int], sink: WarningSink,
               content_encoding: str, artifact_gate: ArtifactGate | None = None
               ) -> tuple[dict[str, Any], dict[str, Any], float, list[ArtifactPlanItem]]:
    k = point.ordinal
    what = f"{label} path point {k}"
    conf_key, geom_key = f"{adduct_key}_point_{k}", f"{adduct_key}_point_{k}_geom"
    opt_key, freq_key = f"{adduct_key}_point_{k}_opt", f"{adduct_key}_point_{k}_freq"
    constrained, projected = point.constrained, point.projected

    for log, path, role in ((constrained, point.constrained_path, "constrained optimisation"),
                            (projected, point.projected_path, "projected frequency")):
        if log.charge is None or log.multiplicity is None:
            raise _refuse(path, f"{what}: the {role} log states no charge and multiplicity")
        if log.geometry is None:
            raise _refuse(path, f"{what}: the {role} log holds no geometry")
    if not constrained.frozen_bonds:
        raise _refuse(point.constrained_path, f"{what}: the constrained optimisation log states no frozen bond")
    if not any(step.route and _OPT_IN_ROUTE.search(step.route) for step in constrained.job_steps):
        raise _refuse(point.constrained_path, f"{what}: no job step of the constrained optimisation log is an "
                      "optimisation, so it states no opt calculation")
    if not projected.frequencies_cm1:
        raise _refuse(point.projected_path, f"{what}: the projected frequency log prints no frequencies, so it states no "
                      "freq calculation")

    geometry = constrained.geometry
    xyz_text = normalize_xyz_text(
        xyz_to_str(xyz_from_data(geometry.coordinates_angstrom, symbols=geometry.symbols)), f"{label} point {k}")
    distance = _distance(geometry.coordinates_angstrom, coordinate, point.constrained_path, what)

    opt_level, opt_release = log_level(constrained, point.constrained_path, what)
    freq_level, freq_release = log_level(projected, point.projected_path, what)

    opt: dict[str, Any] = {
        "key": opt_key, "type": CalculationType.opt.value, "software_release": opt_release,
        "level_of_theory": opt_level,
        "output_geometries": [{"geometry": {"xyz_text": xyz_text}, "role": CalculationGeometryRole.final.value}],
        "constraints": [
            {"constraint_index": index, "constraint_kind": ConstraintKind.bond.value, "atom1_index": a, "atom2_index": b}
            for index, (a, b) in enumerate(constrained.frozen_bonds, 1)]}
    freq: dict[str, Any] = {
        "key": freq_key, "type": CalculationType.freq.value, "software_release": freq_release,
        "level_of_theory": freq_level, "geometry_key": geom_key,
        "freq_n_imag": sum(1 for value in projected.frequencies_cm1 if value < 0),
        "freq_frequencies_cm1": list(projected.frequencies_cm1)}
    if projected.zero_point_correction_hartree is not None:
        freq["freq_zpe_hartree"] = projected.zero_point_correction_hartree
    if _same_checkpoint(projected.old_checkpoint, constrained.checkpoint):
        freq["depends_on"] = [{"parent_calculation_key": opt_key, "role": CalculationDependencyRole.freq_on.value}]
    else:
        warn(sink, W.PATH_POINT_FREQ_NOT_LINKED,
             f"{what}: the freq calculation is not declared to run on the constrained optimisation (no freq_on edge): "
             f"the projected log copies the checkpoint {_checkpoint_name(projected.old_checkpoint)!r} and the "
             f"constrained optimisation log writes {_checkpoint_name(constrained.checkpoint)!r}, so the logs do not "
             "state it",
             f"species.{adduct_key}.calculations.{freq_key}.depends_on", ordinal=k,
             old_checkpoint=_checkpoint_name(projected.old_checkpoint),
             checkpoint=_checkpoint_name(constrained.checkpoint))

    # The freq log goes inline when TCKDB takes it as an output_log (it reads the recorded frequencies against it),
    # the constrained optimisation log is posted after the bundle (as the equilibrium optimisation's is).
    recognised, kind = classify_log(point.projected_path, what, f"species.{adduct_key}.artifacts", sink)
    _, opt_kind = classify_log(point.constrained_path, what, f"species.{adduct_key}.artifacts", sink)

    def gated(path: Path, log_kind: str, role: str) -> bool:
        return artifact_gate is None or artifact_gate(path, kind=log_kind, calc_role=role, label=what, warnings=sink)

    plan: list[ArtifactPlanItem] = []
    if gated(point.projected_path, kind, "freq"):
        if recognised:
            freq["artifacts"] = [artifact_wire.file_entry(
                point.projected_path, kind, coerce_artifact_filename(point.projected_path.name, kind),
                content_encoding=content_encoding)]
        else:  # a projected log TCKDB would refuse as an output_log travels as an ancillary after the bundle
            plan.append(ArtifactPlanItem(freq_key, what, kind, point.projected_path))
    if gated(point.constrained_path, opt_kind, "opt"):
        plan.insert(0, ArtifactPlanItem(opt_key, what, opt_kind, point.constrained_path))
    conformer = {"key": conf_key, "label": f"{label} point {k}"[:64], "geometry": {"key": geom_key, "xyz_text": xyz_text},
                 "calculation": opt}
    return conformer, freq, distance, plan


def _checkpoint_name(name: str | None) -> str | None:
    """The basename of a checkpoint as the log prints it, ASCII only (an absolute path never reaches a sidecar)."""
    if not name:
        return None
    return _ascii(ntpath.basename(name.strip().strip('"')))


def _same_checkpoint(old: str | None, written: str | None) -> bool:
    """Whether two checkpoint names are the same file: basenames, a missing ``.chk`` normalised."""
    first, second = _checkpoint_name(old), _checkpoint_name(written)
    if not first or not second:
        return False
    return _with_chk(first) == _with_chk(second)


def _with_chk(name: str) -> str:
    return name if name.lower().endswith(".chk") else name + ".chk"


def _distance(coordinates: Sequence[Sequence[float]], coordinate: tuple[int, int], path: Path, what: str) -> float:
    first, second = coordinate
    if not (1 <= first <= len(coordinates) and 1 <= second <= len(coordinates)) or first == second:
        raise MessReadError(
            E.DEPOSIT_VALUE_INVALID, f"{what}: path_coordinate {list(coordinate)} does not name two atoms of the "
            f"{len(coordinates)}-atom geometry", path=str(path))
    value = round(math.dist(coordinates[first - 1], coordinates[second - 1]), _COORDINATE_DECIMALS)
    if not value > 0:
        raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"{what}: the two path_coordinate atoms are at no distance",
                            path=str(path))
    return value


def _refuse(path: Path, detail: str) -> MessReadError:
    return MessReadError(E.LOG_NOT_USABLE, detail, path=str(path))
