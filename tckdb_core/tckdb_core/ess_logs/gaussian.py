"""Read a Gaussian 09/16 log into plain values (no producer, no upload).

``read_gaussian_log`` reads what a log states and nothing else: a value the log does not print is ``None`` (or an
empty tuple), never a default and never computed. It emits no warnings; a caller that needs a fact the log lacks
asks for it with ``require_normal_termination`` or ``require_geometry``, or checks the field itself.

Steps. A log holds one job step, or several: ``opt freq`` is run by Gaussian as two (the second is announced by a
``Link1:  Proceeding to internal job step number  N.`` line, as is a ``--Link1--`` job in the input). The values are
taken from steps as follows:

* ``banner``, ``version``, ``revision``, ``route``, ``charge`` and ``multiplicity``: the first step (the later steps
  of an ``opt freq`` carry a generated route, ``#P Geom=AllCheck Guess=TCheck ... Freq``, that states no method of
  its own choosing).
* ``geometry``: the last step that prints any orientation block; in it, the last ``Standard orientation`` block,
  else the last ``Input orientation`` block. A ``nosymm`` job prints Input orientation only. A step is never mixed
  with an earlier one: a later step that prints only Input orientation gives that block, not an earlier step's
  Standard one.
* ``frequencies_cm1``: every ``Frequencies --`` value of the last step that prints any, in order (a three-dash
  ``Frequencies ---`` line, which ``Freq=HPModes`` prints, is read alike; a ``Low frequencies ---`` line is not a
  frequency line and is never read). The values are what the line prints: a projected job prints the projected
  set (3N-7 for a constrained point, 3N-6 otherwise), a non-projected one the full set.
* ``zero_point_correction_hartree``, ``rotational_symmetry_number`` and ``point_group``: the last occurrence in the
  log. The point group is the ``Full point group`` line of the last geometry the log analyses.
* ``scf_energy_hartree`` and ``scf_method_label``: the last ``SCF Done`` line. For a correlated method this is the
  SCF (reference) energy, not the correlated total.
* ``s_squared_before_annihilation`` and ``s_squared_after_annihilation``: the last ``S**2 before annihilation`` line.
* ``frozen_bonds``: the ``B i j F`` lines of the ``ModRedundant input section`` the log echoes, in order, once each
  (1-based atom numbers). Angle, dihedral and Cartesian freezes, and scans (``S``), are not read.
* ``normal_terminations``: the count of ``Normal termination of Gaussian`` lines, over all steps.

The module names no producer. Strings it raises are ASCII.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from tckdb_core.deck_spin import spin_from_deck
from tckdb_core.ess_logs.errors import EssLogReadCode, EssLogReadError
from tckdb_core.method_families import MethodFamily, method_family
from tckdb_core.route_level import route_method_basis
from tckdb_core.software_release import split_version_banner
from tckdb_core.xyz import SYMBOL_BY_NUMBER

__all__ = ["GaussianLevel", "GaussianLog", "LogGeometry", "level_of_theory", "read_gaussian_log"]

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
_CHARGE_MULT = re.compile(r"^\s*Charge =\s*(-?\d+)\s+Multiplicity =\s*(\d+)\b")
_NORMAL_TERMINATION = re.compile(r"^\s*Normal termination of Gaussian")
_ORIENTATION = re.compile(r"^\s*(Standard|Input) orientation:\s*$")
_ATOM_ROW = re.compile(rf"^\s*(\d+)\s+(-?\d+)\s+(-?\d+)\s+({_FLOAT})\s*({_FLOAT})\s*({_FLOAT})\s*$")
_SCF_DONE = re.compile(rf"^\s*SCF Done:\s+E\(([^)]+)\)\s*=\s*({_FLOAT})\s+A\.U\.")
_FREQUENCIES = re.compile(r"^\s*Frequencies -{2,3}(.*)$")
_ZPE = re.compile(rf"^\s*Zero-point correction=\s*({_FLOAT})\s*\(Hartree/Particle\)")
_SYMMETRY_NUMBER = re.compile(r"^\s*Rotational symmetry number\s+(\d+)\.?\s*$")
_POINT_GROUP = re.compile(r"^\s*Full point group\s+(\S+)\s+NOp\s+\d+")
_S_SQUARED = re.compile(rf"^\s*S\*\*2 before annihilation\s+({_FLOAT}),\s+after\s+({_FLOAT})")
_MODREDUNDANT_HEADER = re.compile(r"^\s*The following ModRedundant input section has been read:")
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
    frequencies_cm1: tuple[float, ...]
    zero_point_correction_hartree: float | None
    rotational_symmetry_number: int | None
    point_group: str | None
    s_squared_before_annihilation: float | None
    s_squared_after_annihilation: float | None
    #: ``(i, j)`` 1-based atom numbers of each ``B i j F`` the input echoes.
    frozen_bonds: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class GaussianLevel:
    """The level of theory a route states, through the core's own helpers (no rule of its own)."""

    #: The route's method; a ``u``, ``ro`` or ``r`` prefix is dropped only where the rest is a method TCKDB's table
    #: knows (``ub3lyp`` -> ``b3lyp``, ``uhf`` -> ``hf``). A name whose remainder TCKDB does not know is kept
    #: as written (``r2scan``).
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

    terminations = sum(1 for line in lines if _NORMAL_TERMINATION.match(line))
    if require_normal_termination and terminations == 0:
        raise EssLogReadError(
            EssLogReadCode.NO_NORMAL_TERMINATION, "the log holds no 'Normal termination of Gaussian' line", source=name,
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
    return GaussianLog(
        banner=banner,
        version=release.get("version"),
        revision=release.get("revision"),
        route=_route(lines),
        charge=charge,
        multiplicity=multiplicity,
        normal_terminations=terminations,
        geometry=geometry,
        scf_energy_hartree=float(scf.group(2)) if scf else None,
        scf_method_label=scf.group(1) if scf else None,
        frequencies_cm1=_frequencies(lines, steps),
        zero_point_correction_hartree=float(zpe.group(1)) if zpe else None,
        rotational_symmetry_number=int(symmetry.group(1)) if symmetry else None,
        point_group=group.group(1) if group else None,
        s_squared_before_annihilation=float(s_squared.group(1)) if s_squared else None,
        s_squared_after_annihilation=float(s_squared.group(2)) if s_squared else None,
        frozen_bonds=_frozen_bonds(lines),
    )


def level_of_theory(log: GaussianLog) -> GaussianLevel | None:
    """The ``method/basis`` of the log's route and the spin treatment it states, or ``None``.

    ``None`` when the log has no route, or the route does not state exactly one ``method/basis`` token
    (:func:`tckdb_core.route_level.route_method_basis`), or the method cannot be told from a reference prefix.
    The spin treatment is :func:`tckdb_core.deck_spin.spin_from_deck`'s reading of the route and the log's
    multiplicity (``UB3LYP`` is ``unrestricted``); this module adds no rule to it.
    """
    pair = route_method_basis(log.route)
    if pair is None:
        return None
    base = _method_without_prefix(pair[0])
    if base is None:
        return None
    spin = spin_from_deck("gaussian", log.route, multiplicity=log.multiplicity, method=base)
    return GaussianLevel(method=base, basis=pair[1], spin_treatment=spin.value)


# ------------------------------------------------------------------------------------------------ internals


def _method_without_prefix(method: str) -> str | None:
    """The method with a ``ro``, ``u`` or ``r`` prefix dropped when TCKDB's table knows the rest, else as written.

    ``deck_spin`` finds a Gaussian route's reference by comparing the route's method with the level's, so the
    level's method must be the one without the prefix. A name whose remainder TCKDB's table does not know is kept
    whole when the table knows the whole (``r2scan``: ``2scan`` is nothing). ``None`` when neither is in the table:
    the prefix cannot be told from the method's own first letters, and nothing is guessed.
    """
    name = method.lower()
    for prefix in ("ro", "u", "r"):
        rest = name[len(prefix):]
        if name.startswith(prefix) and rest and method_family(rest) != MethodFamily.unclassified:
            return rest
    if method_family(name) != MethodFamily.unclassified:
        return name
    return None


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


def _route(lines: list[str]) -> str | None:
    """The first dashed box whose first line starts with ``#``, its lines joined (one leading space dropped each)."""
    for i, line in enumerate(lines[:-1]):
        if _DASHES.match(line) and lines[i + 1].lstrip().startswith("#"):
            pieces = []
            for inner in lines[i + 1:]:
                if _DASHES.match(inner):
                    break
                pieces.append(inner[1:] if inner.startswith(" ") else inner)
            else:
                return None  # the box is not closed: the log ends inside it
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
