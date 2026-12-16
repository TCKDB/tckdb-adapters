"""Read a Gaussian 09/16 log into plain values (no producer, no upload).

``read_gaussian_log`` reads what a log states and nothing else: a value the log does not print is ``None`` (or an
empty tuple), never a default and never computed. It emits no warnings; a caller that needs a fact the log lacks
asks for it with ``require_normal_termination`` or ``require_geometry``, or checks the field itself.

Steps. A log holds one job step, or several: ``opt freq`` is run by Gaussian as two (the second is announced by a
``Link1:  Proceeding to internal job step number  N.`` line, as is a ``--Link1--`` job in the input). ``job_steps``
lists every step (its route, whether it terminated normally, its last ``SCF Done`` and whether it printed
frequencies). A log whose steps run at different levels (a composite such as CBS-QB3, or a ``--Link1--`` job that
changes the method or basis) is refused with ``log_steps_at_different_levels``: its values would belong to different
levels. Methods are compared through the routes, bases through the ``Standard basis:`` lines when both steps print
one (so a route's ``CBSB7`` and the generated step's ``6-311G(2d,d,p)`` agree) and through the routes' basis tokens
otherwise. A step whose route states no ``method/basis`` token (the generated ``Geom=AllCheck Guess=Read ... Freq``
step) is taken to run at the level of the others. So every step of a log that is read is at one level, and
the values below may come from different steps of it. They are taken as follows:

* ``banner``, ``version``, ``revision``, ``route``, ``charge`` and ``multiplicity``: the first step.
* ``geometry``: the last step that prints any orientation block; in it, the last ``Standard orientation`` block,
  else the last ``Input orientation`` block. A ``nosymm`` job prints Input orientation only. A step is never mixed
  with an earlier one: a later step that prints only Input orientation gives that block, not an earlier step's
  Standard one.
* ``frequencies_cm1``: every ``Frequencies --`` value of the last step that prints any, in order. Only the
  two-dash line is read: ``Freq=HPModes`` prints the same frequencies a second time in ``Frequencies ---`` lines, and
  ``Low frequencies ---`` lines list the unprojected low modes; neither is read. The values are what the line prints:
  a projected job prints the projected set (3N-7 for a constrained point, 3N-6 otherwise), a non-projected one
  the full set.
* ``zero_point_correction_hartree``, ``rotational_symmetry_number`` and ``point_group``: the last occurrence in the
  log. The point group is the ``Full point group`` line of the last geometry the log analyses.
* ``scf_energy_hartree`` and ``scf_method_label``: the last ``SCF Done`` line. For a double hybrid or a correlated
  method this is the SCF (reference) energy, not the total energy.
* ``electronic_energy_hartree``: the last step's last ``SCF Done`` energy, and only when that step printed no
  correlation energy (an ``E2 =``/``E2(...)=``/``EUMP2 =``/``E(CORR)=``/``CCSD(T)=`` style statement; a bare ``E2`` is a
  symmetry label) and the job is not ONIOM (whose ``SCF Done`` is a sub-calculation's); otherwise ``None``. This reader
  does not parse a correlated total.
* ``s_squared_before_annihilation`` and ``s_squared_after_annihilation``: the last ``S**2 before annihilation`` line.
* ``frozen_bonds``: the ``B i j F`` lines of the ``ModRedundant input section`` the log echoes, in order, once each
  (1-based atom numbers). Angle, dihedral and Cartesian freezes, and scans (``S``), are not read.
* ``checkpoint`` and ``old_checkpoint``: the ``%chk=`` and ``%oldchk=`` Link 0 lines of the first step, as written (the
  file name of the checkpoint the job writes, and of the one it copies from). ``None`` when the log prints none.
* ``normal_terminations``: the count of ``Normal termination of Gaussian`` lines, over all steps.
  ``require_normal_termination`` demands that every step terminated normally.

The module names no producer. Strings it raises are ASCII.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from tckdb_schemas.method_families import SPIN_PREFIXES

from tckdb_core.deck_spin import spin_from_deck
from tckdb_core.ess_logs.errors import EssLogReadCode, EssLogReadError
from tckdb_core.method_families import level_method_name, spin_prefix_in_doubt
from tckdb_core.route_level import (
    norm_basis,
    norm_method,
    route_head,
    route_method_basis,
    route_method_basis_readings,
    share_method_key,
)
from tckdb_core.software_release import split_version_banner
from tckdb_core.xyz import SYMBOL_BY_NUMBER

__all__ = ["GaussianLevel", "GaussianLog", "GaussianStep", "LogGeometry", "level_of_theory", "read_gaussian_log"]

_FLOAT = r"-?\d+\.\d+"

_IS_GAUSSIAN = (
    re.compile(r"^\s*Entering Gaussian System"),
    re.compile(r"^\s*This is part of the Gaussian\(R\) \d+ program"),
    re.compile(r"^\s*Gaussian \d+:\s+\S"),
)
_CITE = re.compile(r"^\s*(Gaussian \d+), Revision (\S+?),?\s*$")
_VERSION_LINE = re.compile(r"^\s*Gaussian (\d+):\s+\S*-G\d+Rev(\S+)(?:\s|$)")
_STEP = re.compile(r"^\s*Link1:\s+Proceeding to internal job step number")
_DASHES = re.compile(r"^\s*-{10,}\s*$")
#: The box a route is printed in is as wide as the route, so a short route (``# hf/sto3g``) has a short rule.
_ROUTE_RULE = re.compile(r"^\s*-{2,}\s*$")
#: A line that states a correlation energy beyond the SCF one (MP2 to MP4, double hybrids, CC, QCI, CI, TD). Each
#: form is the energy statement itself (a label, then ``=``): a bare ``E2`` or ``E2'`` is a symmetry label of a
#: frequency row (C5v, D5h, D6d, ...), not an energy.
_CORRELATION = re.compile(
    r"^\s*(?:E[234](?:\([^)]*\))?\s*=|(?:EUMP|EMP)\d\s*=|U?MP4(?:\([^)]*\))?\s*=|DE\(Corr\)\s*=|E\(CORR\)\s*=|"
    r"(?:CCSD|QCISD)(?:\(T\))?\s*=|E\(CIDS\)\s*=|E\(CISD\)\s*=|Total Energy, E\([^)]*\)\s*=)",
    re.IGNORECASE)
_STANDARD_BASIS = re.compile(r"^\s*Standard basis:\s*(\S.*?)\s*$")
_CHARGE_MULT = re.compile(r"^\s*Charge =\s*(-?\d+)\s+Multiplicity =\s*(\d+)\b")
_NORMAL_TERMINATION = re.compile(r"^\s*Normal termination of Gaussian")
_ORIENTATION = re.compile(r"^\s*(Standard|Input) orientation:\s*$")
_ATOM_ROW = re.compile(rf"^\s*(\d+)\s+(-?\d+)\s+(-?\d+)\s+({_FLOAT})\s*({_FLOAT})\s*({_FLOAT})\s*$")
_SCF_DONE = re.compile(rf"^\s*SCF Done:\s+E\(([^)]+)\)\s*=\s*({_FLOAT})\s+A\.U\.")
_FREQUENCIES = re.compile(r"^\s*Frequencies --(?!-)(.*)$")
_ZPE = re.compile(rf"^\s*Zero-point correction=\s*({_FLOAT})\s*\(Hartree/Particle\)")
_SYMMETRY_NUMBER = re.compile(r"^\s*Rotational symmetry number\s+(\d+)\.?\s*$")
_POINT_GROUP = re.compile(r"^\s*Full point group\s+(\S+)\s+NOp\s+\d+")
_S_SQUARED = re.compile(rf"^\s*S\*\*2 before annihilation\s+({_FLOAT}),\s+after\s+({_FLOAT})")
_MODREDUNDANT_HEADER = re.compile(r"^\s*The following ModRedundant input section has been read:")
_CHECKPOINT = re.compile(r"^\s*%(chk|oldchk)\s*=\s*(\S+)\s*$", re.IGNORECASE)
_FROZEN_BOND = re.compile(r"^\s*B\s+(\d+)\s+(\d+)\s+F\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class LogGeometry:
    """One orientation block of a log: atomic numbers, element symbols and Cartesian coordinates in Angstrom."""

    atomic_numbers: tuple[int, ...]
    symbols: tuple[str, ...]
    coordinates_angstrom: tuple[tuple[float, float, float], ...]
    #: ``standard`` or ``input``: which block of the log it is.
    orientation: str


@dataclass(frozen=True)
class GaussianStep:
    """One job step of a log: what that step alone states."""

    #: The step's route as printed (``None`` when the log is cut before it).
    route: str | None
    #: Whether a ``Normal termination of Gaussian`` line closes the step.
    normal_termination: bool
    #: The step's last ``SCF Done`` energy and the label inside its ``E(...)``.
    scf_energy_hartree: float | None
    scf_method_label: str | None
    #: Whether the step printed ``Frequencies --`` lines.
    printed_frequencies: bool
    #: The step's ``Standard basis:`` line (``6-311G(2d,d,p) (5D, 7F)``), the basis Gaussian expanded the route's
    #: name to; ``None`` when the step prints none (a general basis, or a log cut before the step's basis).
    standard_basis: str | None
    #: Whether the step printed a correlation energy line (MP2, double hybrid, CC, ...) besides the SCF one.
    printed_correlation_energy: bool


@dataclass(frozen=True)
class GaussianLog:
    """What a Gaussian log states. ``None`` or an empty tuple means the log does not state it."""

    #: The program line as Gaussian cites itself (``Gaussian 16, Revision C.01``), the form
    #: :func:`tckdb_core.software_release.split_version_banner` reads.
    banner: str | None
    #: ``banner`` split by ``split_version_banner("gaussian", banner)``: ``16`` and ``C.01``.
    version: str | None
    revision: str | None
    #: The route of the first step, its ``#`` line(s) joined as printed (Gaussian wraps a long route at a fixed
    #: width, inside a token; the pieces are joined with nothing between them).
    route: str | None
    charge: int | None
    multiplicity: int | None
    normal_terminations: int
    geometry: LogGeometry | None
    scf_energy_hartree: float | None
    #: The label inside ``E(...)`` of the SCF Done line, e.g. ``UB3LYP``.
    scf_method_label: str | None
    #: The total electronic energy of a calculation that is plain SCF (Hartree-Fock or Kohn-Sham): the last step's last
    #: ``SCF Done`` energy when that step printed no correlation energy line, else ``None`` (a double hybrid's or a
    #: correlated method's total is not read here).
    electronic_energy_hartree: float | None
    frequencies_cm1: tuple[float, ...]
    zero_point_correction_hartree: float | None
    rotational_symmetry_number: int | None
    point_group: str | None
    s_squared_before_annihilation: float | None
    s_squared_after_annihilation: float | None
    #: ``(i, j)`` 1-based atom numbers of each ``B i j F`` the input echoes.
    frozen_bonds: tuple[tuple[int, int], ...]
    #: Every job step, in order; one for a single-step log.
    job_steps: tuple[GaussianStep, ...]
    #: The first step's ``%chk=`` and ``%oldchk=`` Link 0 lines (the file names as written); ``None`` when absent.
    checkpoint: str | None = None
    old_checkpoint: str | None = None


@dataclass(frozen=True)
class GaussianLevel:
    """The level of theory a route states, through the core's own helpers (no rule of its own)."""

    #: The route's method as TCKDB's level reading names it (:func:`tckdb_core.method_families.level_method_name`): a
    #: ``u``, ``r`` or ``ro`` prefix is read through when the rest is a method in TCKDB's table and the name is not a
    #: functional that merely starts so (``ub3lyp`` -> ``b3lyp``, ``uhf`` -> ``hf``; ``rpbe`` and ``r2scan`` stay).
    method: str
    basis: str
    #: ``deck_spin``'s reading of the route; ``None`` when the route states no reference it can read.
    spin_treatment: str | None


def read_gaussian_log(
    source: str | os.PathLike[str],
    *,
    require_normal_termination: bool = False,
    require_geometry: bool = False,
) -> GaussianLog:
    """Read a Gaussian log from a path or from its text.

    ``source`` is a ``Path``/``os.PathLike`` or a string without a newline (a path), or a string with a newline (the
    log's text). Raises :class:`EssLogReadError`: ``not_a_gaussian_log`` for text with no Gaussian banner line,
    ``ess_log_file_unreadable`` for a path that cannot be read, ``geometry_malformed`` when the orientation block the
    geometry would come from is cut short or unreadable, and, only when asked, ``no_normal_termination`` and
    ``geometry_not_found``.
    """
    text, name = _load(source)
    lines = text.splitlines()
    if not any(pattern.match(line) for line in lines for pattern in _IS_GAUSSIAN):
        raise EssLogReadError(EssLogReadCode.NOT_A_GAUSSIAN_LOG, "no Gaussian banner line found", source=name)
    steps = _steps(lines)
    job_steps = tuple(_job_step(lines, start, stop) for start, stop in steps)
    _check_one_level(job_steps, name)

    terminations = sum(1 for line in lines if _NORMAL_TERMINATION.match(line))
    if require_normal_termination and not all(step.normal_termination for step in job_steps):
        unfinished = [str(n) for n, step in enumerate(job_steps, 1) if not step.normal_termination]
        raise EssLogReadError(
            EssLogReadCode.NO_NORMAL_TERMINATION,
            f"job step {', '.join(unfinished)} of {len(job_steps)} has no 'Normal termination of Gaussian' line",
            source=name,
        )
    geometry = _geometry(lines, steps, name)
    if require_geometry and geometry is None:
        raise EssLogReadError(
            EssLogReadCode.GEOMETRY_NOT_FOUND, "the log holds no Standard orientation or Input orientation block",
            source=name,
        )

    banner = _banner(lines)
    release = split_version_banner("gaussian", banner) if banner else {}
    charge, multiplicity = _charge_multiplicity(lines)
    scf = _last_match(lines, _SCF_DONE)
    s_squared = _last_match(lines, _S_SQUARED)
    zpe = _last_match(lines, _ZPE)
    symmetry = _last_match(lines, _SYMMETRY_NUMBER)
    group = _last_match(lines, _POINT_GROUP)
    checkpoints = _checkpoints(lines[steps[0][0]:steps[0][1]])
    return GaussianLog(
        banner=banner,
        version=release.get("version"),
        revision=release.get("revision"),
        route=job_steps[0].route,
        charge=charge,
        multiplicity=multiplicity,
        normal_terminations=terminations,
        geometry=geometry,
        scf_energy_hartree=float(scf.group(2)) if scf else None,
        scf_method_label=scf.group(1) if scf else None,
        electronic_energy_hartree=_electronic_energy(job_steps),
        frequencies_cm1=_frequencies(lines, steps),
        zero_point_correction_hartree=float(zpe.group(1)) if zpe else None,
        rotational_symmetry_number=int(symmetry.group(1)) if symmetry else None,
        point_group=group.group(1) if group else None,
        s_squared_before_annihilation=float(s_squared.group(1)) if s_squared else None,
        s_squared_after_annihilation=float(s_squared.group(2)) if s_squared else None,
        frozen_bonds=_frozen_bonds(lines),
        job_steps=job_steps,
        checkpoint=checkpoints.get("chk"),
        old_checkpoint=checkpoints.get("oldchk"),
    )


def level_of_theory(log: GaussianLog) -> GaussianLevel | None:
    """The ``method/basis`` of the log's route and the spin treatment it states, or ``None``.

    ``None`` when the log has no route, or the route does not state exactly one ``method/basis`` token
    (:func:`tckdb_core.route_level.route_method_basis`), or the route is an ONIOM one (its method token is a layer
    list, not a method), or a reference prefix on the method is in doubt
    (:func:`tckdb_core.method_families.spin_prefix_in_doubt`). ``method`` is the route's method as TCKDB's level
    reading names it (:func:`tckdb_core.method_families.level_method_name`): ``ub3lyp`` gives ``b3lyp``, ``uhf`` and
    ``rohf`` give ``hf``, ``ub2plypd3`` gives ``b2plypd3``, while ``rpbe`` and ``r2scan`` stay as written.
    A head with no blank after the print-level letter (``#PB3LYP/6-31G(d)``, ``#pub3lyp/6-31G(d)``) can be read two ways
    (:func:`tckdb_core.route_level.route_head`); Gaussian's own ``SCF Done`` label (``E(UB3LYP)``, with its ``R``, ``U``
    or ``RO``) names the method it ran, and the reading whose method is that one is used. When the label is absent or
    matches no reading or both (an MP2 route prints the Hartree-Fock label), nothing settles the route and the result
    is ``None``.
    The spin treatment is :func:`tckdb_core.deck_spin.spin_from_deck`'s reading of the route and the log's
    multiplicity (``UB3LYP`` is ``unrestricted``); this module adds no rule to it.
    """
    pair = _level_pair(log)
    if pair is None or _is_oniom(log.route):
        return None
    if spin_prefix_in_doubt(pair[0]):
        return None
    method = level_method_name(pair[0])
    spin = spin_from_deck("gaussian", log.route, multiplicity=log.multiplicity, method=method)
    return GaussianLevel(method=method, basis=pair[1], spin_treatment=spin.value)


def _level_pair(log: GaussianLog) -> tuple[str, str] | None:
    """The route's ``method/basis``; for a head that reads two ways, the reading the SCF label names (else ``None``)."""
    if not route_head(log.route).ambiguous:
        return route_method_basis(log.route)
    label = (log.scf_method_label or "").strip().lower()
    if not label:
        return None
    # Gaussian prints its own R, U or RO in front of the method it ran; the label is read with and without it.
    label_names = {label} | {label[len(prefix):] for prefix in SPIN_PREFIXES if label.startswith(prefix)}
    chosen = []
    for pair in route_method_basis_readings(log.route):
        method = pair[0].strip().lower()
        names = {method} | {method[len(prefix):] for prefix in SPIN_PREFIXES if method.startswith(prefix)}
        if any(share_method_key(name, other) for name in names for other in label_names):
            chosen.append(pair)
    return chosen[0] if len(chosen) == 1 else None


# ------------------------------------------------------------------------------------------------ internals


def _is_oniom(route: str | None) -> bool:
    return isinstance(route, str) and "oniom(" in route.lower()


def _levels_differ(a: GaussianStep, b: GaussianStep) -> str | None:
    """Why two steps run at different levels, or ``None`` when they do not (or the log cannot tell).

    Methods are compared through the routes that state exactly one ``method/basis`` token, with the spin prefix read
    as TCKDB reads it. Bases are compared through the ``Standard basis:`` lines when both steps print one (Gaussian's
    own expansion: a route's ``CBSB7`` and the generated step's ``6-311G(2d,d,p)`` are the same basis), and through the
    route's basis token otherwise.
    """
    pair_a, pair_b = route_method_basis(a.route), route_method_basis(b.route)
    if pair_a and pair_b and not (_is_oniom(a.route) or _is_oniom(b.route)):
        method_a, method_b = (norm_method(level_method_name(p[0])) for p in (pair_a, pair_b))
        if method_a != method_b:
            return f"method {method_a} against {method_b}"
        if a.standard_basis is None or b.standard_basis is None:
            if norm_basis(pair_a[1]) != norm_basis(pair_b[1]):
                return f"basis {norm_basis(pair_a[1])} against {norm_basis(pair_b[1])}"
    if a.standard_basis is not None and b.standard_basis is not None:
        if norm_basis(a.standard_basis) != norm_basis(b.standard_basis):
            return f"standard basis {a.standard_basis} against {b.standard_basis}"
    return None


def _check_one_level(job_steps: tuple[GaussianStep, ...], name: str) -> None:
    """Refuse a log whose steps run at different levels (see :func:`_levels_differ`)."""
    for number, step in enumerate(job_steps[1:], 2):
        for earlier_number, earlier in enumerate(job_steps[: number - 1], 1):
            why = _levels_differ(earlier, step)
            if why is not None:
                raise EssLogReadError(
                    EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS,
                    f"job step {earlier_number} and job step {number} run at different levels ({why})"
                    .encode("ascii", "replace").decode("ascii"),
                    source=name,
                )


def _job_step(lines: list[str], start: int, stop: int) -> GaussianStep:
    span = lines[start:stop]
    scf = _last_match(span, _SCF_DONE)
    return GaussianStep(
        route=_route(lines, start, stop),
        normal_termination=any(_NORMAL_TERMINATION.match(line) for line in span),
        scf_energy_hartree=float(scf.group(2)) if scf else None,
        scf_method_label=scf.group(1) if scf else None,
        printed_frequencies=any(_FREQUENCIES.match(line) for line in span),
        standard_basis=next((m.group(1) for line in span if (m := _STANDARD_BASIS.match(line))), None),
        printed_correlation_energy=_prints_correlation(span),
    )


def _checkpoints(span: list[str]) -> dict[str, str]:
    """The first ``%chk=`` and ``%oldchk=`` line of a step, by lower-case keyword."""
    found: dict[str, str] = {}
    for line in span:
        match = _CHECKPOINT.match(line)
        if match:
            found.setdefault(match.group(1).lower(), match.group(2))
    return found


def _prints_correlation(span: list[str]) -> bool:
    """Whether a step prints a correlation energy line.

    The route, title and input echo are not read: the scan starts after the step's charge line, or, in a log with no
    charge line, after the route box, or (no route either) at the step's first line.
    """
    start = 0
    for i, line in enumerate(span):
        if _CHARGE_MULT.match(line):
            start = i + 1
            break
    else:
        for i in range(len(span) - 1):
            if _ROUTE_RULE.match(span[i]) and span[i + 1].lstrip().startswith("#"):
                for j in range(i + 1, len(span)):
                    if _ROUTE_RULE.match(span[j]):
                        start = j + 1
                        break
                else:
                    return False  # the step ends inside its route box: nothing after it
                break
    return any(_CORRELATION.match(line) for line in span[start:])


def _electronic_energy(job_steps: tuple[GaussianStep, ...]) -> float | None:
    """The last step's SCF energy when that step is plain SCF; ``None`` for a correlated step or an ONIOM job."""
    last = job_steps[-1]
    if last.printed_correlation_energy or any(_is_oniom(step.route) for step in job_steps):
        return None
    return last.scf_energy_hartree


def _load(source: str | os.PathLike[str]) -> tuple[str, str]:
    if isinstance(source, str) and "\n" in source:
        return source, "<string>"
    path = Path(source)
    try:
        return path.read_text(encoding="utf-8", errors="replace"), str(path)
    except (OSError, ValueError) as exc:
        raise EssLogReadError(
            EssLogReadCode.FILE_UNREADABLE, f"cannot read the file ({type(exc).__name__})", source=str(path),
        ) from exc


def _steps(lines: list[str]) -> list[tuple[int, int]]:
    """``(start, stop)`` line indices of each job step; the first starts at 0, a later one at its Link1 line."""
    starts = [0] + [i for i, line in enumerate(lines) if _STEP.match(line)]
    stops = starts[1:] + [len(lines)]
    return list(zip(starts, stops))


def _last_match(lines: list[str], pattern: re.Pattern[str]) -> re.Match[str] | None:
    found = None
    for line in lines:
        match = pattern.match(line)
        if match:
            found = match
    return found


def _banner(lines: list[str]) -> str | None:
    for line in lines:
        match = _CITE.match(line)
        if match:
            return f"{match.group(1)}, Revision {match.group(2)}"
    for line in lines:
        match = _VERSION_LINE.match(line)
        if match:
            return f"Gaussian {match.group(1)}, Revision {match.group(2)}"
    return None


def _route(lines: list[str], start: int, stop: int) -> str | None:
    """The route of the step in ``lines[start:stop]``: the first ruled box whose first line starts with ``#``.

    Its lines are joined (one leading space dropped from each). The rule above and below the box is as wide as the
    route, so it can be short.
    """
    for i in range(start, stop - 1):
        if _ROUTE_RULE.match(lines[i]) and lines[i + 1].lstrip().startswith("#"):
            pieces = []
            for inner in lines[i + 1:stop]:
                if _ROUTE_RULE.match(inner):
                    break
                pieces.append(inner[1:] if inner.startswith(" ") else inner)
            else:
                return None  # the box is not closed: the step ends inside it
            return "".join(pieces).strip()
    return None


def _charge_multiplicity(lines: list[str]) -> tuple[int | None, int | None]:
    for line in lines:
        match = _CHARGE_MULT.match(line)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None, None


def _geometry(lines: list[str], steps: list[tuple[int, int]], name: str) -> LogGeometry | None:
    for start, stop in reversed(steps):
        blocks = [(i, m.group(1)) for i in range(start, stop) if (m := _ORIENTATION.match(lines[i]))]
        if not blocks:
            continue
        standard = [b for b in blocks if b[1] == "Standard"]
        index, kind = (standard or blocks)[-1]
        return _read_block(lines, index, kind.lower(), name)
    return None


def _read_block(lines: list[str], header: int, kind: str, name: str) -> LogGeometry:
    """Read the table after the ``... orientation:`` line at index ``header`` (four lines of rules and titles first)."""
    first = header + 5  # dashes, two title lines, dashes
    if first > len(lines) or not (_DASHES.match(lines[header + 1]) and _DASHES.match(lines[header + 4])
                                  if header + 4 < len(lines) else False):
        raise EssLogReadError(
            EssLogReadCode.GEOMETRY_MALFORMED, f"the {kind} orientation block has no table header", source=name,
            line=header + 1,
        )
    numbers: list[int] = []
    symbols: list[str] = []
    coords: list[tuple[float, float, float]] = []
    for offset in range(first, len(lines)):
        line = lines[offset]
        if _DASHES.match(line):
            if not numbers:
                break
            return LogGeometry(tuple(numbers), tuple(symbols), tuple(coords), kind)
        row = _ATOM_ROW.match(line)
        if not row:
            raise EssLogReadError(
                EssLogReadCode.GEOMETRY_MALFORMED, f"a row of the {kind} orientation block is not an atom line",
                source=name, line=offset + 1,
            )
        number = int(row.group(2))
        if number not in SYMBOL_BY_NUMBER:
            raise EssLogReadError(
                EssLogReadCode.GEOMETRY_MALFORMED, f"atomic number {number} is not an element", source=name,
                line=offset + 1,
            )
        numbers.append(number)
        symbols.append(SYMBOL_BY_NUMBER[number])
        coords.append((float(row.group(4)), float(row.group(5)), float(row.group(6))))
    raise EssLogReadError(
        EssLogReadCode.GEOMETRY_MALFORMED, f"the {kind} orientation block is cut short", source=name, line=header + 1,
    )


def _frequencies(lines: list[str], steps: list[tuple[int, int]]) -> tuple[float, ...]:
    for start, stop in reversed(steps):
        values: list[float] = []
        for i in range(start, stop):
            match = _FREQUENCIES.match(lines[i])
            if match:
                values.extend(float(v) for v in re.findall(_FLOAT, match.group(1)))
        if values:
            return tuple(values)
    return ()


def _frozen_bonds(lines: list[str]) -> tuple[tuple[int, int], ...]:
    found: list[tuple[int, int]] = []
    for i, line in enumerate(lines):
        if not _MODREDUNDANT_HEADER.match(line):
            continue
        for row in lines[i + 1:]:
            if not row.strip():
                break
            match = _FROZEN_BOND.match(row)
            if match:
                found.append((int(match.group(1)), int(match.group(2))))
    return tuple(dict.fromkeys(found))
