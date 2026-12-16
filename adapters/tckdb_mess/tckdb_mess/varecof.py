"""Readers for the VaReCoF inputs that shape a flux: ``tst.inp`` and ``divsur.inp``.

Source citations are to Auto-Mech/VaReCoF at commit ``1a70564ccbbf4a6ba2cfbc592050d141de9b14ee``
(``src/...``).

``tst.inp`` is read by ``multi`` (and by ``convert_multi`` and ``mc_flux`` through ``MultiInputFile``)
as ``key value...`` lines. ``multi`` looks each key up in a table (src/multi.cc L408-478) and **skips an
unknown key silently** (L496-499), so the presence of a key in the file is no evidence that it took effect
(``is_smp_out``, ``flux_out_mode``, ``ds_out_file`` and ``pot_file`` are not read by ``multi``). Each value
is the rest of its line; a trailing ``# comment`` ends it. The number-and-unit forms multiply by
``Phys_const::str2fac`` (src/units.cc L10-30); this reader keeps the unit string and does not convert.
``face`` and ``face_symm`` are integer lists (input.cc ``ReadIarr``): ``multi`` samples only the listed
faces and multiplies the flux of each by its ``face_symm`` weight (src/multi.cc L1249-1310); one face
with no ``face_symm`` weighs 1, and any other disagreement of the two lengths stops ``multi``
(L546-553).

``mc_flux.inp`` is read by ``mc_flux`` (src/mc_flux.cc L36-120): ``MultiInputFile``, ``OutputFile``, ``Face``,
``ElectronicSurface`` and ``EnergyGrid(1/cm)``, one keyword per line, no comments. ``Face`` lists, on its line, the
faces whose flux goes into the minimum-flux output (L100-104, L262-283); with no ``Face`` every face counts. The
numbers are positions among the face blocks of ``flux.dat`` (the loop ``for(face = 0; face < ds_size; ...)``),
which follow ``tst.inp``'s ``face`` list in order. So the faces a flux file covers are the ones ``tst.inp`` sampled
**and** ``mc_flux.inp`` selects: ``facets_covered`` combines the two.

``structure.inp`` lists the rigid fragments the sampler moves (file_formats: ``src/rotd.cc`` L544-547): per fragment a block
``Nonlinear`` (or ``Linear``), the atom count, one ``symbol mass_number x y z`` line per atom (Angstrom) and ``End``,
or ``Monoatomic`` with one ``symbol mass_number`` line and ``End``. ``read_structure_input`` reads exactly that;
nothing is converted.

``divsur.inp`` is parsed by ``surf_init`` (src/divsur.cc L5-465). Per surface group: ``PivotPoints n`` and
``Frame a b c d`` for each of the two fragments (fragment 1 first, in ``structure.inp`` order), 3n
``name = expression`` coordinates after each, ``Distances`` with n1*n2 ``name = expression`` entries
(by position, L408-427), ``Conditions n``, ``Cycles k`` with k ``name = (v1, v2, ...)`` entries and
``EndSurface`` (L62). A surface with n1 and n2 pivot points has n1*n2 faces (src/surface.cc L19-33).
**The file states no length unit**: pivot coordinates and distances are added to coordinates VaReCoF holds
in bohr with no conversion, so they are bohr by the program's convention
(:data:`DIVSUR_LENGTH_UNIT`), which no keyword confirms. ``#`` starts a comment (src/input.cc L8-32).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import prod
from pathlib import Path

from tckdb_core.adapter_warnings import AdapterWarning

from ._text import read_text, to_float, to_int, warn
from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

#: The length unit of ``divsur.inp`` by the program's convention; the file never states it (module docstring).
DIVSUR_LENGTH_UNIT = "bohr"

#: Unit strings ``Phys_const::str2fac`` accepts (src/units.cc L10-30). ``cm`` is not one of them.
VARECOF_UNITS = frozenset({"Kelvin", "kelvin", "kelv", "kcal", "kcal/mol", "Angstrom", "angstrom", "incm", "invcm",
                           "amu", "Bohr", "bohr", "hartree", "Hartree", "au", "nu"})

#: The keys ``multi`` reads (src/multi.cc L408-478), with the kind of their value.
_MULTI_KEYS = {
    "tmpr_grid": "grid", "ener_grid": "grid", "amom_grid": "grid",
    "pot_smp_min": "int", "pot_smp_max": "int", "tot_smp_min": "int", "tot_smp_max": "int", "pot_smp_len": "int",
    "flux_rel_err": "number", "min_atom_dist": "number",
    "pot_name": "string", "pot_type": "string", "pes_size": "int", "opt_method": "string", "opt_type": "string",
    "gauss_inp_file": "string", "molpro_inp_file": "string", "sjk_inp_file": "string",
    "multipole_inp_file": "string",
    "sampling": "string", "ds_inp_file": "string", "face": "ints", "face_symm": "ints",
    "mol_spec_file": "string", "save_file": "string", "flux_file": "string", "therm_flux_out": "int",
    "therm_flux_name": "string", "raw_smp_file": "string", "smp_out_flag": "int", "smp_save_file": "string",
    "log_file": "string", "log_level": "string", "work_dir": "string", "run_time": "int", "save_time": "int",
    "flux_debug": "int", "comm_debug": "int", "nice": "int",
}
#: Keys that ``multi`` skips but another program of the repository reads (the file named is the one that reads it):
#: src/sampling.cc and src/rfactor.cc (``pot_file``; ``is_smp_out`` in sampling.cc), src/tst_test.cc and
#: src/convert_struct.cc (``ds_out_file``).
_READ_ELSEWHERE = {
    "pot_file": ("src/sampling.cc", "src/rfactor.cc"),
    "is_smp_out": ("src/sampling.cc",),
    "ds_out_file": ("src/tst_test.cc", "src/convert_struct.cc"),
}


@dataclass(frozen=True)
class TstKeyword:
    """One ``key value...`` line of ``tst.inp``. ``tokens`` are the value tokens up to a trailing comment."""

    key: str
    tokens: tuple[str, ...]
    read_by_multi: bool
    line: int = field(default=0, compare=False)


@dataclass(frozen=True)
class TstGrid:
    """``tmpr_grid``, ``ener_grid`` or ``amom_grid`` in the old style: ``min first_step step_factor count [unit]``.

    Points follow x[i] = x[i-1] + step[i-1] with step[i] = step[i-1] * step_factor (input.cc, old-style branch),
    ``count`` points, and the unit string multiplies ``minimum`` and ``first_step``.
    """

    name: str
    minimum: float
    first_step: float
    step_factor: float
    count: int
    unit: str | None


@dataclass(frozen=True)
class Measured:
    """A number and the unit string written after it (``None`` when none)."""

    value: float
    unit: str | None


@dataclass(frozen=True)
class TstInput:
    """``tst.inp`` as read. ``keywords`` holds every line, in order, read or not.

    ``faces`` and ``face_symm`` are ``None`` when the key is absent. ``face_weights`` is ``face_symm``
    as ``multi`` applies it (one face without a weight weighs 1).
    """

    source: str
    keywords: tuple[TstKeyword, ...]
    tmpr_grid: TstGrid | None
    ener_grid: TstGrid | None
    amom_grid: TstGrid | None
    faces: tuple[int, ...] | None
    face_symm: tuple[int, ...] | None
    face_weights: tuple[int, ...] | None
    sampling: str | None
    ds_inp_file: str | None
    mol_spec_file: str | None
    flux_file: str | None
    flux_rel_err: Measured | None
    min_atom_dist: Measured | None
    integers: dict[str, int]
    warnings: tuple[AdapterWarning, ...] = ()

    @property
    def facets_sampled(self) -> int | None:
        """The sum of ``face_symm`` over the faces ``tst.inp`` samples, **from ``tst.inp`` alone**; ``None`` when
        ``face`` is absent (every face is sampled and no weight applies, so no sum is stated). This is not what a
        flux file covers when ``mc_flux`` selects fewer faces: use :func:`facets_covered` with the ``mc_flux.inp``."""
        return sum(self.face_weights) if self.face_weights is not None else None

    def keyword(self, key: str) -> TstKeyword | None:
        for keyword in self.keywords:
            if keyword.key == key:
                return keyword
        return None


@dataclass(frozen=True)
class PivotPoint:
    """Three ``name = expression`` entries (x, y, z), expressions as written (a number, a cycle variable, ...)."""

    names: tuple[str, str, str]
    expressions: tuple[str, str, str]


@dataclass(frozen=True)
class FragmentPivots:
    """``PivotPoints n`` and its ``Frame`` line: ``frame`` are the integers on the Frame line (origin atom and
    the three reference atoms, ``0`` meaning default)."""

    count: int
    frame: tuple[int, ...]
    points: tuple[PivotPoint, ...]


@dataclass(frozen=True)
class Cycle:
    """``name = (v1, v2, ...)``. The surfaces are the direct product of the cycles' lists, the first cycle varying
    fastest (src/divsur.cc, ``cyc_ind[0] = tot_ind % size0``)."""

    name: str
    values: tuple[float, ...]


@dataclass(frozen=True)
class SurfaceGroup:
    """One group of dividing surfaces, closed by ``EndSurface``."""

    fragment_1: FragmentPivots
    fragment_2: FragmentPivots
    distances: tuple[tuple[str, str], ...]
    cycles: tuple[Cycle, ...]
    line: int = field(default=0, compare=False)

    @property
    def facets_total(self) -> int:
        """The product of the two fragments' pivot-point counts (one face per pair of pivot points)."""
        return self.fragment_1.count * self.fragment_2.count

    @property
    def surface_count(self) -> int:
        """The number of surfaces: the product of the cycle lengths."""
        return prod(len(c.values) for c in self.cycles)


@dataclass(frozen=True)
class DivsurInput:
    """``divsur.inp`` as read. ``length_unit`` is :data:`DIVSUR_LENGTH_UNIT`, by convention, never stated by the file."""

    source: str
    groups: tuple[SurfaceGroup, ...]
    length_unit: str = DIVSUR_LENGTH_UNIT
    warnings: tuple[AdapterWarning, ...] = ()

    @property
    def facets_total(self) -> int | None:
        """The product of the fragments' pivot-point counts when every group agrees; ``None`` when they differ."""
        totals = {g.facets_total for g in self.groups}
        return totals.pop() if len(totals) == 1 else None


# ---------------------------------------------------------------------------
# tst.inp
# ---------------------------------------------------------------------------

def read_tst_input(path: str | Path) -> TstInput:
    text, name = read_text(path)
    return parse_tst_input(text, source=name)


def parse_tst_input(text: str, *, source: str = "<string>") -> TstInput:
    def refuse(detail: str, line: int) -> MessReadError:
        return MessReadError(E.TST_INPUT_MALFORMED, detail, path=source, line=line)

    keywords: list[TstKeyword] = []
    seen: dict[str, int] = {}
    warnings: list[AdapterWarning] = []
    for number, raw in enumerate(text.splitlines(), 1):
        tokens = raw.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        key, values = tokens[0], tokens[1:]
        for index, token in enumerate(values):
            if token.startswith("#"):
                values = values[:index]
                break
        if key in seen:
            raise refuse(f"{key} is given twice (first on line {seen[key]})", number)
        seen[key] = number
        keywords.append(TstKeyword(key=key, tokens=tuple(values), read_by_multi=key in _MULTI_KEYS, line=number))
        if key not in _MULTI_KEYS:
            elsewhere = _READ_ELSEWHERE.get(key, ())
            where = (f"read by {', '.join(elsewhere)} but not by multi" if elsewhere
                     else "read by no VaReCoF program of the repository")
            warn(warnings, W.TST_KEYWORD_NOT_READ_BY_MULTI,
                 f"{source}:{number}: {key} is not a key multi reads, so it has no effect on multi ({where})",
                 f"tst.{key}", path=source, line=number, read_elsewhere=list(elsewhere), action="kept_raw")

    grids: dict[str, TstGrid | None] = {"tmpr_grid": None, "ener_grid": None, "amom_grid": None}
    faces = face_symm = None
    strings: dict[str, str] = {}
    integers: dict[str, int] = {}
    measured: dict[str, Measured] = {}
    for keyword in keywords:
        kind = _MULTI_KEYS.get(keyword.key)
        tokens = keyword.tokens
        if kind is None:
            continue
        if kind == "grid":
            if not tokens:
                raise refuse(f"{keyword.key} has no value", keyword.line)
            if tokens[0][0] in "@*":
                warn(warnings, W.TST_GRID_STYLE_NOT_READ,
                     f"{source}:{keyword.line}: {keyword.key} is written in the new style (@ or *), which this "
                     "reader does not decode; the grid is left unset",
                     f"tst.{keyword.key}", path=source, line=keyword.line, action="kept_raw")
                continue
            grids[keyword.key] = _old_style_grid(keyword, source)
        elif kind == "ints":
            if not tokens:
                raise refuse(f"{keyword.key} has no value", keyword.line)
            values = tuple(to_int(t, path=source, line=keyword.line, what=keyword.key, code=E.TST_INPUT_MALFORMED)
                           for t in tokens)
            if keyword.key == "face":
                faces = values
            else:
                face_symm = values
        elif kind == "int":
            if len(tokens) != 1:
                raise refuse(f"{keyword.key} takes exactly one integer", keyword.line)
            integers[keyword.key] = to_int(tokens[0], path=source, line=keyword.line, what=keyword.key,
                                           code=E.TST_INPUT_MALFORMED)
        elif kind == "number":
            if not tokens or len(tokens) > 2:
                raise refuse(f"{keyword.key} takes a number and an optional unit", keyword.line)
            unit = tokens[1] if len(tokens) == 2 else None
            _check_unit(unit, keyword, source)
            measured[keyword.key] = Measured(
                to_float(tokens[0], path=source, line=keyword.line, what=keyword.key, code=E.TST_INPUT_MALFORMED),
                unit)
        else:
            if len(tokens) < 1:
                raise refuse(f"{keyword.key} has no value", keyword.line)
            strings[keyword.key] = tokens[0]

    weights = None
    if faces is not None:
        if len(faces) == 1 and face_symm is None:
            weights = (1,)
        elif face_symm is None or len(faces) != len(face_symm):
            raise refuse("the number of face_symm weights must equal the number of faces (multi stops otherwise, "
                       "src/multi.cc L546-553)", seen["face"])
        else:
            weights = face_symm
    elif face_symm:
        raise refuse("face_symm is given without face (multi stops: lengths differ, src/multi.cc L546-553)",
                   seen["face_symm"])
    if faces is None:
        warn(warnings, W.TST_FACE_NOT_STATED,
             f"{source}: no face keyword, so multi samples every face and no weights apply; facets_sampled is unset",
             "tst.face", path=source, action="left_unset")

    return TstInput(
        source=source, keywords=tuple(keywords),
        tmpr_grid=grids["tmpr_grid"], ener_grid=grids["ener_grid"], amom_grid=grids["amom_grid"],
        faces=faces, face_symm=face_symm, face_weights=weights,
        sampling=strings.get("sampling"), ds_inp_file=strings.get("ds_inp_file"),
        mol_spec_file=strings.get("mol_spec_file"), flux_file=strings.get("flux_file"),
        flux_rel_err=measured.get("flux_rel_err"), min_atom_dist=measured.get("min_atom_dist"),
        integers=integers, warnings=tuple(warnings))


def _check_unit(unit: str | None, keyword: TstKeyword, source: str) -> None:
    if unit is not None and unit not in VARECOF_UNITS:
        raise MessReadError(E.TST_INPUT_MALFORMED,
                            f"{keyword.key}: unknown unit {unit!r} (VaReCoF accepts {', '.join(sorted(VARECOF_UNITS))})",
                            path=source, line=keyword.line)


def _old_style_grid(keyword: TstKeyword, source: str) -> TstGrid:
    tokens = keyword.tokens
    if len(tokens) not in (4, 5):
        raise MessReadError(E.TST_INPUT_MALFORMED,
                            f"{keyword.key} takes 'min first_step step_factor count [unit]', got {len(tokens)} fields",
                            path=source, line=keyword.line)
    numbers = [to_float(t, path=source, line=keyword.line, what=keyword.key, code=E.TST_INPUT_MALFORMED)
               for t in tokens[:3]]
    count = to_int(tokens[3], path=source, line=keyword.line, what=f"{keyword.key} count", code=E.TST_INPUT_MALFORMED)
    unit = tokens[4] if len(tokens) == 5 else None
    _check_unit(unit, keyword, source)
    return TstGrid(keyword.key, numbers[0], numbers[1], numbers[2], count, unit)


# ---------------------------------------------------------------------------
# mc_flux.inp
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class McFluxInput:
    """``mc_flux.inp`` as read. ``faces`` are the numbers on the ``Face`` line (positions among the face blocks of
    the flux file), ``None`` when the keyword is absent (every face counts)."""

    source: str
    multi_input_file: str | None
    output_file: str | None
    faces: tuple[int, ...] | None
    electronic_surface: int | None


_MC_FLUX_KEYS = {"MultiInputFile": "string", "OutputFile": "string", "ElectronicSurface": "int",
                 "EnergyGrid(1/cm)": "grid", "Face": "ints"}


def read_mc_flux_input(path: str | Path) -> McFluxInput:
    text, name = read_text(path)
    return parse_mc_flux_input(text, source=name)


def parse_mc_flux_input(text: str, *, source: str = "<string>") -> McFluxInput:
    def refuse(detail: str, line: int) -> MessReadError:
        return MessReadError(E.MC_FLUX_INPUT_MALFORMED, detail, path=source, line=line)

    found: dict[str, tuple[int, list[str]]] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        tokens = raw.split()
        if not tokens:
            continue
        key, values = tokens[0], tokens[1:]
        kind = _MC_FLUX_KEYS.get(key)
        if kind is None:
            raise refuse(f"{key} is not a keyword mc_flux reads ({', '.join(sorted(_MC_FLUX_KEYS))}); mc_flux "
                         "itself stops on an unknown keyword", number)
        if key in found:
            raise refuse(f"{key} is given twice (first on line {found[key][0]})", number)
        found[key] = (number, values)
        if kind == "string" and len(values) != 1:
            raise refuse(f"{key} takes exactly one value", number)
        if kind == "int" and len(values) != 1:
            raise refuse(f"{key} takes exactly one integer", number)
        if kind == "grid" and len(values) != 3:
            raise refuse(f"{key} takes three numbers", number)
        if kind == "ints" and not values:
            raise refuse(f"{key} lists no face", number)
    faces = None
    if "Face" in found:
        number, values = found["Face"]
        faces = tuple(to_int(v, path=source, line=number, what="Face", code=E.MC_FLUX_INPUT_MALFORMED) for v in values)
        if any(f < 0 for f in faces):
            raise refuse("a face number cannot be negative", number)
    surface = None
    if "ElectronicSurface" in found:
        number, values = found["ElectronicSurface"]
        surface = to_int(values[0], path=source, line=number, what="ElectronicSurface", code=E.MC_FLUX_INPUT_MALFORMED)
    for key in ("EnergyGrid(1/cm)",):
        if key in found:
            number, values = found[key]
            for v in values:
                to_float(v, path=source, line=number, what=key, code=E.MC_FLUX_INPUT_MALFORMED)
    return McFluxInput(
        source=source,
        multi_input_file=found["MultiInputFile"][1][0] if "MultiInputFile" in found else None,
        output_file=found["OutputFile"][1][0] if "OutputFile" in found else None,
        faces=faces, electronic_surface=surface)


def facets_covered(tst: TstInput, mc_flux: McFluxInput) -> int | None:
    """The sum of ``face_symm`` over the faces ``tst.inp`` sampled that ``mc_flux.inp`` selects.

    ``mc_flux`` sums only the faces of its own ``Face`` keyword (all of them when it has none). Its numbers are
    positions among the flux file's face blocks, which follow the ``face`` list of ``tst.inp``; a position beyond
    that list refuses (``varecof_face_selection_inconsistent``). ``None`` when ``tst.inp`` has no ``face`` (no weights).
    """
    if tst.face_weights is None:
        return None
    if mc_flux.faces is None:
        return sum(tst.face_weights)
    chosen = sorted(set(mc_flux.faces))
    beyond = [f for f in chosen if f >= len(tst.face_weights)]
    if beyond:
        raise MessReadError(
            E.FACE_SELECTION_INCONSISTENT,
            f"mc_flux.inp selects face {beyond[0]}, but tst.inp samples only {len(tst.face_weights)} face(s) "
            f"(positions 0..{len(tst.face_weights) - 1}); the flux file has no such block",
            path=mc_flux.source)
    return sum(tst.face_weights[f] for f in chosen)


# ---------------------------------------------------------------------------
# divsur.inp
# ---------------------------------------------------------------------------

_KEYS = re.compile(r"\b(PivotPoints|Frame|Distances|Conditions|Cycles|EndSurface)\b")
_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*=")
_CYCLE = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\(([^()]*)\)")


def read_divsur_input(path: str | Path) -> DivsurInput:
    text, name = read_text(path)
    return parse_divsur_input(text, source=name)


def parse_divsur_input(text: str, *, source: str = "<string>") -> DivsurInput:
    def refuse(detail: str, line: int | None) -> MessReadError:
        return MessReadError(E.DIVSUR_INPUT_MALFORMED, detail, path=source, line=line)

    stripped = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    marks = list(_KEYS.finditer(stripped))
    if not marks:
        raise refuse("no divsur keyword (PivotPoints, Distances, Cycles, EndSurface) found", None)

    def line_of(offset: int) -> int:
        return stripped.count("\n", 0, offset) + 1

    head = stripped[: marks[0].start()]
    if head.strip():
        raise refuse(f"text before the first keyword: {head.strip()[:40]!r}", line_of(len(head) - len(head.lstrip())))

    segments = [(m.group(1), stripped[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(stripped)],
                 line_of(m.start())) for i, m in enumerate(marks)]

    groups: list[SurfaceGroup] = []
    pivots: list[FragmentPivots] = []
    distances: tuple[tuple[str, str], ...] | None = None
    cycles: tuple[Cycle, ...] | None = None
    conditions_seen = False
    group_line = segments[0][2]
    index = 0
    while index < len(segments):
        keyword, body, line = segments[index]
        if keyword == "PivotPoints":
            if len(pivots) == 2:
                raise refuse("there should be no more than 2 PivotPoints specifications in a group", line)
            if distances is not None or cycles is not None:
                raise refuse("PivotPoints after Distances or Cycles", line)
            count_text = body.split()
            if len(count_text) != 1:
                raise refuse("PivotPoints takes its count and nothing else before Frame", line)
            count = to_int(count_text[0], path=source, line=line, what="PivotPoints count", code=E.DIVSUR_INPUT_MALFORMED)
            if count < 1:
                raise refuse(f"PivotPoints count must be positive, got {count}", line)
            if index + 1 >= len(segments) or segments[index + 1][0] != "Frame":
                raise refuse("PivotPoints must be followed by Frame (surf_init, src/divsur.cc L278-300)", line)
            _, frame_body, frame_line = segments[index + 1]
            first, _, rest = frame_body.partition("\n")
            frame = tuple(to_int(t, path=source, line=frame_line, what="Frame", code=E.DIVSUR_INPUT_MALFORMED)
                          for t in first.split())
            if not 1 <= len(frame) <= 4:
                raise refuse("Frame takes up to four integers on its line", frame_line)
            entries = _assignments(rest, frame_line + 1, source, refuse)
            if len(entries) != 3 * count:
                raise refuse(f"PivotPoints {count} needs {3 * count} coordinates, found {len(entries)}", frame_line)
            points = tuple(PivotPoint(tuple(n for n, _ in entries[3 * k: 3 * k + 3]),
                                      tuple(e for _, e in entries[3 * k: 3 * k + 3])) for k in range(count))
            pivots.append(FragmentPivots(count=count, frame=frame, points=points))
            index += 2
            continue
        if keyword == "Frame":
            raise refuse("Frame without a PivotPoints before it", line)
        if keyword == "Distances":
            if len(pivots) != 2:
                raise refuse("Distances should come after the PivotPoints of BOTH fragments", line)
            entries = _assignments(body, line, source, refuse)
            expected = pivots[0].count * pivots[1].count
            if len(entries) != expected:
                raise refuse(f"Distances needs {expected} entries (pivot points {pivots[0].count} x "
                           f"{pivots[1].count}), found {len(entries)}", line)
            distances = tuple(entries)
        elif keyword == "Conditions":
            tokens = body.split()
            if len(tokens) != 1 or to_int(tokens[0], path=source, line=line, what="Conditions count",
                                          code=E.DIVSUR_INPUT_MALFORMED) != 0:
                raise refuse("only 'Conditions 0' is read: a condition's expression grammar is not read here", line)
            conditions_seen = True
        elif keyword == "Cycles":
            cycles = _cycles(body, line, source, refuse)
        elif keyword == "EndSurface":
            if body.strip():
                raise refuse(f"text after EndSurface: {body.strip()[:40]!r}", line)
            if len(pivots) != 2:
                raise refuse("there should be EXACTLY TWO PivotPoints specifications in a group", line)
            if distances is None:
                raise refuse("a group has no Distances", line)
            groups.append(SurfaceGroup(fragment_1=pivots[0], fragment_2=pivots[1], distances=distances,
                                       cycles=cycles or (), line=group_line))
            pivots, distances, cycles, conditions_seen = [], None, None, False
            if index + 1 < len(segments):
                group_line = segments[index + 1][2]
        index += 1
    if pivots or distances is not None or cycles is not None or conditions_seen:
        raise refuse("the last surface group has no EndSurface", segments[-1][2])
    if not groups:
        raise refuse("no surface group (EndSurface) found", None)

    warnings: list[AdapterWarning] = []
    if len({g.facets_total for g in groups}) > 1:
        warn(warnings, W.DIVSUR_FACETS_TOTAL_AMBIGUOUS,
             f"{source}: the surface groups give different face totals "
             f"{sorted({g.facets_total for g in groups})}; facets_total is unset for the file",
             "divsur.facets_total", path=source, action="left_unset")
    return DivsurInput(source=source, groups=tuple(groups), warnings=tuple(warnings))


def _assignments(body: str, line: int, source: str, refuse) -> list[tuple[str, str]]:
    marks = list(_ASSIGN.finditer(body))
    head = body[: marks[0].start()] if marks else body
    if head.strip():
        raise refuse(f"unexpected text before a 'name = expression' entry: {head.strip()[:40]!r}", line)
    found = []
    for i, mark in enumerate(marks):
        expression = body[mark.end(): marks[i + 1].start() if i + 1 < len(marks) else len(body)].strip()
        if not expression:
            raise refuse(f"{mark.group(1)} has no expression", line + body.count("\n", 0, mark.start()))
        found.append((mark.group(1), expression))
    return found


def _cycles(body: str, line: int, source: str, refuse) -> tuple[Cycle, ...]:
    count_match = re.match(r"\s*(\d+)", body)
    if count_match is None:
        raise refuse("Cycles takes the number of cycles first", line)
    expected = int(count_match.group(1))
    rest = body[count_match.end():]
    cycles = []
    position = 0
    while True:
        if not rest[position:].strip():
            break
        match = _CYCLE.match(rest, position)
        if match is None:
            raise refuse("a cycle must be 'name = (v1, v2, ...)' with a single name (other forms are not read here)",
                       line + body[: count_match.end() + position].count("\n"))
        values = [t for t in re.split(r"[,\s]+", match.group(2).strip()) if t]
        if not values:
            raise refuse(f"cycle {match.group(1)} lists no values", line)
        cycles.append(Cycle(match.group(1), tuple(
            to_float(t, path=source, line=line, what=f"cycle {match.group(1)}", code=E.DIVSUR_INPUT_MALFORMED)
            for t in values)))
        position = match.end()
    if len(cycles) != expected:
        raise refuse(f"Cycles {expected} announces {expected} cycles, found {len(cycles)}", line)
    return tuple(cycles)


# ---------------------------------------------------------------------------------------- structure.inp

#: The block heads of ``structure.inp`` this reader reads.
_STRUCTURE_HEADS = ("Nonlinear", "Linear", "Monoatomic")


@dataclass(frozen=True)
class StructureAtom:
    """One atom of a ``structure.inp`` block: element symbol, mass number and, except in a ``Monoatomic`` block,
    coordinates in Angstrom."""

    symbol: str
    mass_number: int
    x: float | None = None
    y: float | None = None
    z: float | None = None


@dataclass(frozen=True)
class StructureFragment:
    """A block of ``structure.inp``. ``kind`` is ``Nonlinear``, ``Linear`` or ``Monoatomic``."""

    kind: str
    atoms: tuple[StructureAtom, ...]
    line: int = field(default=0, compare=False)


@dataclass(frozen=True)
class StructureInput:
    """A ``structure.inp`` as read: its fragments in the order written (fragment 1 first)."""

    source: str
    fragments: tuple[StructureFragment, ...]


def read_structure_input(path: str | Path) -> StructureInput:
    """Read a VaReCoF ``structure.inp``; a malformed file raises :class:`~tckdb_mess.errors.MessReadError`."""
    text, name = read_text(path)
    return parse_structure_input(text, source=name)


def parse_structure_input(text: str, *, source: str = "<string>") -> StructureInput:
    """Read ``structure.inp`` text. ``source`` names the file in errors."""
    code = E.STRUCTURE_INPUT_MALFORMED
    rows = []
    for number, raw in enumerate(text.splitlines(), 1):
        body = raw.split("#", 1)[0].strip()
        if body:
            rows.append((number, body.split()))
    fragments: list[StructureFragment] = []
    i = 0
    while i < len(rows):
        number, tokens = rows[i]
        head = tokens[0]
        if head not in _STRUCTURE_HEADS or len(tokens) != 1:
            raise MessReadError(code, f"expected Nonlinear, Linear or Monoatomic, found {' '.join(tokens)[:40]!r}",
                                path=source, line=number)
        i += 1
        atoms: list[StructureAtom] = []
        if head == "Monoatomic":
            width, count = 2, 1
        else:
            if i >= len(rows) or len(rows[i][1]) != 1:
                raise MessReadError(code, f"{head} is not followed by an atom count", path=source, line=number)
            count = to_int(rows[i][1][0], path=source, line=rows[i][0], what="atom count", code=code)
            if count < 2:
                raise MessReadError(code, f"{head} block with {count} atoms", path=source, line=rows[i][0])
            width = 5
            i += 1
        for _ in range(count):
            if i >= len(rows):
                raise MessReadError(code, f"the {head} block at line {number} ends before its {count} atom lines",
                                    path=source, line=number)
            line_no, atom = rows[i]
            if len(atom) != width or not re.fullmatch(r"[A-Za-z]{1,2}", atom[0]):
                raise MessReadError(code, f"expected {'symbol mass_number' if width == 2 else 'symbol mass_number x y z'}, "
                                    f"found {' '.join(atom)[:40]!r}", path=source, line=line_no)
            mass = to_int(atom[1], path=source, line=line_no, what="mass number", code=code)
            xyz = [to_float(t, path=source, line=line_no, what="coordinate", code=code) for t in atom[2:]]
            atoms.append(StructureAtom(atom[0], mass, *xyz) if xyz else StructureAtom(atom[0], mass))
            i += 1
        if i >= len(rows) or rows[i][1] != ["End"]:
            raise MessReadError(code, f"the {head} block at line {number} has no End after its atoms", path=source,
                                line=number)
        i += 1
        fragments.append(StructureFragment(head, tuple(atoms), line=number))
    if not fragments:
        raise MessReadError(code, "the file holds no fragment block", path=source)
    return StructureInput(source=source, fragments=tuple(fragments))
