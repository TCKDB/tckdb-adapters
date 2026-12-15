"""Reader for a MESS input file.

MESS reads its input as a stream of keywords (``IO::KeyBufferStream``). A line is
``Keyword[unit] values`` and a comment starts at a token that begins with ``#`` or ``!``
(src/libmess/io.cc L28, L127-141). The unit is part of the keyword: MESS defines one key per
unit (``Key("Frequencies[1/cm]")``, model.cc L12476), so ``Frequencies[GHz]`` is a different,
unknown keyword. Source citations in this module are to Auto-Mech/MESS at tag v2026.11.0, commit
``006157e51940c8084e704f07aaa8b677d302ecb9``, paths relative to its root.

Structure, as the source reads it:

* Blocks end with ``End``: ``Model``, ``Well``, ``Bimolecular``, ``RRHO`` (and ``OuterRRHO``),
  ``Atom``, ``Core``, ``Variational``, ``Exponential`` and ``LennardJones``.
* ``Species``, ``Fragment <name>``, ``Barrier <name> <well> <bimolecular>``, ``EnergyRelaxation`` and
  ``CollisionFrequency`` open no block of their own: the next keyword is the block they hold
  (model.cc L28980-29040 for Well, L28451-28560 for Bimolecular, L2905-3010 for Barrier). The
  ``RRHO`` of a barrier ends with its own ``End`` and the barrier has none.
* After ``Model::init`` returns, the driver stops reading (src/mess_driver.cc L185-230, ``break``).
  The generators of the inputs in this repository's fixtures write one more ``End`` after
  the Model's; it is harmless to MESS and is counted in ``trailing_end_count``. Any other text after the
  Model's ``End`` is ignored by MESS but refused here (``mess_input_text_after_model_end``): no partial reads.
* ``Core`` takes ``RigidRotor``, ``Rotd`` or ``PhaseSpaceTheory`` here; ``MultiRotor`` (whose ``InternalRotation``
  sub-blocks this reader does not read) and any other or misspelled kind refuse the file.
* ``Geometry[unit] n`` is followed by n atom lines (``Model::read_geometry``, model.cc L4320-4380),
  ``Frequencies[1/cm] n`` by n numbers (L12661-12700), ``ElectronicLevels[unit] n`` by n lines of
  ``energy degeneracy`` (L22084-22160). Anything after the count on its line is discarded by MESS as a
  comment; this reader refuses it rather than drop it.

What is read into typed fields: the global ``TemperatureList`` and ``PressureList``; wells,
bimolecular products and barriers; their ``RRHO`` / ``Atom`` species with geometry, frequencies,
``ZeroEnergy``, ``ElectronicLevels`` and ``SymmetryFactor``; the cores ``RigidRotor`` (symmetry
factor), ``Rotd`` (``File``, ``Units``, ``ZeroEnergy[kcal/mol]``) and ``PhaseSpaceTheory`` (fragment
geometries or masses, rotational constants, ``PotentialPrefactor[au]``, ``PotentialPowerExponent``,
``TSTLevel``); and ``Variational`` paths as an ordered list of ``RRHO`` points. Every other keyword is
kept raw in ``extra_keywords`` and reported with ``mess_keyword_not_read``; nothing is guessed from it.

The reader never reads a number out of a comment. The text of the comment on the line that opens a
``Well``, ``Bimolecular``, ``Barrier``, ``Fragment`` or ``RRHO`` is kept as ``comment`` because it is
often the only place a chemistry name appears (``Well W1   # C2H6``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from tckdb_core.adapter_warnings import AdapterWarning

from ._text import looks_numeric, read_text, split_comment, to_float, to_int, warn
from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

# ---------------------------------------------------------------------------
# Keyword tables (from the MESS source cited in the module docstring)
# ---------------------------------------------------------------------------

#: Blocks closed by ``End``.
_BLOCKS = frozenset({"Model", "Well", "Bimolecular", "RRHO", "OuterRRHO", "Atom", "Core", "Variational",
                     "Exponential", "LennardJones"})
#: Keywords that hold the next keyword's block and have no ``End`` of their own.
_SCOPES = frozenset({"Species", "Fragment", "Barrier", "EnergyRelaxation", "CollisionFrequency"})
#: Keywords that open a block (or change the model) this reader does not read: refused, not read in part.
_UNSUPPORTED = frozenset({"Rotor", "HinderedRotorBundle", "NewUmbrella", "Tunneling", "GraphPerturbationTheory",
                          "Union", "Read", "MonteCarlo", "MonteCarloWithDummyAtoms", "Escape", "Dummy",
                          "TimeEvolution"})
#: Every spelling ``Phys_const::str2fac`` (MESS src/units.cc L50-82) accepts, which is what ``Rotd`` ``Units`` is read with.
_MESS_UNITS = frozenset({
    "Kelvin", "kelvin", "kelv", "kcal", "kcal/mol", "incm", "invcm", "1/cm", "kJ/mol", "kj/mol", "kjoul/mol",
    "kJoul/mol", "eV", "ev", "Angstrom", "angstrom", "cm", "Bohr", "bohr", "hartree", "Hartree", "au", "nu", "amu",
    "bar", "tor", "torr", "atm", "herz", "Herz", "%", "percent", "Percent"})
#: The ``Core`` kinds this reader reads. MESS has others (``MultiRotor`` with its ``InternalRotation`` blocks, ...);
#: they are refused, as ``Rotor`` is.
_CORE_KINDS = ("RigidRotor", "Rotd", "PhaseSpaceTheory")
#: ``keyword n`` followed by n lines.
_COUNT_LINES = frozenset({"Geometry", "FragmentGeometry", "ElectronicLevels"})
#: ``keyword n`` followed by n numbers (any number of lines).
_COUNT_VALUES = frozenset({"Frequencies", "FrequencyDegeneracies"})

#: Global keywords of the driver (src/mess_driver.cc L70-130). Kept raw without a finding.
_GLOBAL_KEYWORDS = frozenset({
    "Model", "OutPrecision", "PedPrecision", "LogPrecision", "NumericPrecision", "PressureList", "TemperatureList",
    "EnergyStepOverTemperature", "ExcessEnergyOverTemperature", "EnergyCutoffOverTemperature", "GlobalCutoff",
    "ModelEnergyLimit", "AtomDistanceMin", "TunnelActionMax", "WellCutoff", "WellExtension", "ExtensionCorrection",
    "ChemicalEigenvalueMax", "ChemicalThreshold", "ChemicalEigenvalueMin", "ChemicalTolerance",
    "WellReductionThreshold", "FloatType", "UseMultiPrecision", "CalculationMethod", "ReductionMethod",
    "WellPartitionMethod", "WellProjectionThreshold", "RateOutput", "LogOutput", "EigenvalueOutput",
    "EigenvectorNumber", "EigenvectorOutput", "ReductionNumber", "PEDSpecies", "PEDOutput", "Reactant",
    "DefaultReductionScheme", "DefaultChemicalSize", "HotEnergies", "MicroRateMax", "MicroRateOutput",
    "MicroEnerMax", "MicroEnerMin", "MicroEnerStep", "TimeEvolution", "StateLandscape", "SaveKineticMatrix",
    "GpuSize", "GpuId", "ExpArgMax", "WithCRM",
})
#: Keywords of ``Model::init`` (model.cc L2541-2563). Kept raw without a finding.
_MODEL_KEYWORDS = frozenset({
    "EnergyRelaxationFlags", "CollisionFrequency", "EnergyRelaxation", "BufferFraction", "Well", "Barrier",
    "Bimolecular", "OutputTemperatureStep", "OutputTemperatureMin", "OutputTemperatureSize",
    "OutputReferenceEnergy", "ThermodynamicDataOutput", "RelativeTemperatureIncrement", "LumpingScheme",
    "WellSeparator", "WellExcludeGroup", "GroundEnergyShiftMax", "UseShortNames",
})
#: Keywords whose values are on their own line: a numeric line after one is a stray line, not a continuation.
_ONE_LINE = _GLOBAL_KEYWORDS | _MODEL_KEYWORDS | frozenset({
    "SymmetryFactor", "ZeroEnergy", "ElectronicEnergy", "Mass", "Stoichiometry", "File", "Units", "Name",
    "PotentialPrefactor", "PotentialPowerExponent", "TSTLevel", "GroundEnergy", "FragmentMasses",
    "RotationalConstants", "2TSMethod", "Print", "InterpolationEnergyMax", "InterpolationEnergyStep",
    "ExtrapolationStep", "FrequencyScalingFactor", "AreFrequenciesHarmonic", "OutputTemperatureMax",
})

_ENERGY_UNITS = ("1/cm", "kcal/mol", "kJ/mol", "eV", "au")       # model.cc L25602-25606
_GEOMETRY_UNITS = ("angstrom", "au")                             # model.cc L20450-20451
_GROUND_UNITS = ("1/cm", "kcal/mol", "au", "kJ/mol")             # model.cc L28459-28462
_PRESSURE_UNITS = ("bar", "torr", "atm")                         # src/mess_driver.cc L75-77
_TST_LEVELS = ("EJ", "E", "T", "J=0")                            # model.cc, PhaseSpaceTheory `TSTLevel`

_KEYWORD = re.compile(r"^([A-Za-z0-9_]+)(?:\[([^\]\s]*)\])?$")
_ELEMENT = re.compile(r"^[A-Za-z]{1,2}$")
#: The atom-line forms ``Atom::_read`` (MESS src/libmess/atom.cc L375-480) takes in a geometry, by item count.
ATOM_LINE_FORMS = "'symbol x y z', 'symbol isotope x y z' or the Gaussian 'index Z type x y z'"
_SYMBOLS = ("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y "
            "Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re "
            "Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds "
            "Rg Cn Nh Fl Mc Lv Ts Og").split()


def _is_int(text: str) -> bool:
    return re.fullmatch(r"[+-]?\d+", text) is not None


def _atom_line_form(tokens: list[str]) -> str | None:
    """``"plain"``, ``"isotope"`` or ``"gaussian"`` when the tokens are one of the atom-line forms, else ``None``."""
    if len(tokens) == 4 and _ELEMENT.match(tokens[0]) and all(looks_numeric(t) for t in tokens[1:]):
        return "plain"
    if (len(tokens) == 5 and _ELEMENT.match(tokens[0]) and _is_int(tokens[1]) and int(tokens[1]) > 0
            and all(looks_numeric(t) for t in tokens[2:])):
        return "isotope"
    if len(tokens) == 6 and all(_is_int(t) for t in tokens[:3]) and all(looks_numeric(t) for t in tokens[3:]):
        return "gaussian"
    return None


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Keyword:
    """One keyword as written: a raw tree node. ``children`` is filled for a block or a scope."""

    name: str
    unit: str | None = None
    args: tuple[str, ...] = ()
    data: tuple[str, ...] = ()
    children: tuple["Keyword", ...] = ()
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)

    @property
    def written(self) -> str:
        """The keyword as MESS spells it, unit bracket included."""
        return f"{self.name}[{self.unit}]" if self.unit is not None else self.name


@dataclass(frozen=True)
class Quantity:
    """A number with the unit its keyword bracket states."""

    value: float
    unit: str


@dataclass(frozen=True)
class Atom:
    """One atom of a geometry. ``isotope`` is the mass number of a ``symbol isotope x y z`` line (``H 2 ...`` is
    deuterium), ``None`` when the line states none; a Gaussian ``index Z type x y z`` line gives the element's
    symbol for ``Z``."""

    symbol: str
    x: float
    y: float
    z: float
    isotope: int | None = None


@dataclass(frozen=True)
class Geometry:
    """Atoms as written, in ``unit`` (``angstrom`` or ``au``, the bracket of the keyword)."""

    unit: str
    atoms: tuple[Atom, ...]


@dataclass(frozen=True)
class ElectronicLevel:
    energy: float
    degeneracy: int


@dataclass(frozen=True)
class ElectronicLevels:
    unit: str
    levels: tuple[ElectronicLevel, ...]


@dataclass(frozen=True)
class Frequencies:
    unit: str
    values: tuple[float, ...]


@dataclass(frozen=True)
class RotdCore:
    """``Core Rotd`` (model.cc L13678-13985).

    ``file`` is as written (MESS resolves it from its working directory); ``units`` is the energy unit
    string of the file's first column, ``None`` meaning MESS's default of 1/cm; ``zero_energy`` is
    ``ZeroEnergy[kcal/mol]``, ``None`` when absent (MESS then estimates it from the data).
    """

    file: str
    units: str | None = None
    zero_energy: Quantity | None = None


@dataclass(frozen=True)
class PhaseSpaceCore:
    """``Core PhaseSpaceTheory`` (model.cc L11959-12330).

    ``potential_prefactor`` is ``PotentialPrefactor[au]`` (Cn of V(R) = -Cn/R^n, atomic units, R in bohr);
    ``fragment_masses`` are the numbers of ``FragmentMasses[amu]`` and ``rotational_constants`` those of
    ``RotationalConstants[unit]`` (all fragments on one line, in ``rotational_constants_unit``);
    ``tst_level`` is the written ``TSTLevel`` or ``None`` (MESS's default is EJ, which appears only in its log).
    """

    potential_prefactor: float
    potential_power_exponent: float
    fragment_geometries: tuple[Geometry, ...] = ()
    fragment_masses: tuple[float, ...] = ()
    rotational_constants: tuple[float, ...] = ()
    rotational_constants_unit: str | None = None
    tst_level: str | None = None


@dataclass(frozen=True)
class Core:
    """``Core <kind>`` of an RRHO. ``kind`` is as written (``RigidRotor``, ``Rotd``, ``PhaseSpaceTheory``, ...).

    ``symmetry_factor`` is the core's ``SymmetryFactor``; ``None`` when it states none. ``rotd`` and
    ``phase_space`` are set for those kinds only.
    """

    kind: str
    symmetry_factor: float | None = None
    rotd: RotdCore | None = None
    phase_space: PhaseSpaceCore | None = None
    extra_keywords: tuple[Keyword, ...] = ()
    line: int = field(default=0, compare=False)


@dataclass(frozen=True)
class Species:
    """An ``RRHO`` (or ``OuterRRHO``) or an ``Atom`` block.

    ``comment`` is the comment on the line that opens the block. ``symmetry_factor`` is a
    ``SymmetryFactor`` written directly in the RRHO (MESS reads one there as well as in the core).
    Two species are equal when their content is, whatever their lines and comments.
    """

    kind: str
    stoichiometry: str | None = None
    geometry: Geometry | None = None
    mass: Quantity | None = None
    electronic_energy: Quantity | None = None
    zero_energy: Quantity | None = None
    electronic_levels: ElectronicLevels | None = None
    frequencies: Frequencies | None = None
    symmetry_factor: float | None = None
    core: Core | None = None
    atom_name: str | None = None
    extra_keywords: tuple[Keyword, ...] = ()
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Well:
    name: str
    species: Species
    extra_keywords: tuple[Keyword, ...] = ()
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Fragment:
    """A ``Fragment <name>`` of a bimolecular. ``density`` is the written word ``density`` after the name."""

    name: str
    species: Species
    density: bool = False
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Bimolecular:
    name: str
    fragments: tuple[Fragment, ...]
    ground_energy: Quantity
    extra_keywords: tuple[Keyword, ...] = ()
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Variational:
    """A ``Variational`` barrier: ``points`` are its ``RRHO`` blocks in the order written (MESS identifies a
    point only by that order; the coordinate value of a point is in its comment and its geometry, and is
    read from neither here). ``outer_points`` are the ``OuterRRHO`` blocks; ``two_ts_method`` is the
    written ``2TSMethod``."""

    points: tuple[Species, ...]
    outer_points: tuple[Species, ...] = ()
    two_ts_method: str | None = None
    extra_keywords: tuple[Keyword, ...] = ()
    line: int = field(default=0, compare=False)


@dataclass(frozen=True)
class BarrierPartner:
    """One of the two species a barrier connects, resolved against the wells and bimolecular products.

    ``kind`` is ``"well"`` or ``"bimolecular"``.
    """

    name: str
    kind: str


@dataclass(frozen=True)
class Barrier:
    """``Barrier <name> <species> <species>``: the two partners in the order written, each a well or a bimolecular
    product (model.cc L2906-3010 accepts a well first or a bimolecular first, and a well with a well). Exactly one of
    ``species`` (an RRHO) and ``variational`` is set.

    ``well_partners`` and ``bimolecular_partners`` are the partner names of each kind. ``well`` and
    ``bimolecular`` are the name when there is exactly one partner of that kind and ``None`` otherwise (a
    well-to-well barrier has no ``bimolecular`` and two ``well_partners``).
    """

    name: str
    partners: tuple[BarrierPartner, ...]
    species: Species | None = None
    variational: Variational | None = None
    line: int = field(default=0, compare=False)
    comment: str | None = field(default=None, compare=False)

    @property
    def well_partners(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.partners if p.kind == "well")

    @property
    def bimolecular_partners(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.partners if p.kind == "bimolecular")

    @property
    def well(self) -> str | None:
        found = self.well_partners
        return found[0] if len(found) == 1 else None

    @property
    def bimolecular(self) -> str | None:
        found = self.bimolecular_partners
        return found[0] if len(found) == 1 else None


@dataclass(frozen=True)
class MessInput:
    """A MESS input file as read.

    ``global_keywords`` and ``model_keywords`` are every keyword of the global part and of ``Model``
    that is not a Well, Bimolecular or Barrier, as raw :class:`Keyword` values in file order (the
    typed ``temperatures`` and ``pressures`` are also in the first). ``trailing_end_count`` counts bare
    ``End`` lines after the Model's closing one.
    """

    source: str
    temperatures: tuple[float, ...]
    temperature_unit: str | None
    pressures: tuple[float, ...]
    pressure_unit: str | None
    global_keywords: tuple[Keyword, ...]
    model_keywords: tuple[Keyword, ...]
    wells: tuple[Well, ...]
    bimolecular: tuple[Bimolecular, ...]
    barriers: tuple[Barrier, ...]
    trailing_end_count: int
    warnings: tuple[AdapterWarning, ...] = ()

    @property
    def temperatures_as_run(self) -> tuple[float, ...]:
        """The temperatures as MESS runs them: it keeps ``TemperatureList`` in a ``std::set<double>``
        (src/mess_driver.cc L620-644, L658-703), so they are ascending with duplicates removed, whatever order
        the file wrote them in. ``temperatures`` stays as written."""
        return tuple(sorted(set(self.temperatures)))

    @property
    def pressures_as_run(self) -> tuple[float, ...]:
        """The pressures as MESS runs them (ascending, duplicates removed, like ``temperatures_as_run``)."""
        return tuple(sorted(set(self.pressures)))

    def well(self, name: str) -> Well:
        return _by_name(self.wells, name, "well")

    def bimolecular_named(self, name: str) -> Bimolecular:
        return _by_name(self.bimolecular, name, "bimolecular")

    def barrier(self, name: str) -> Barrier:
        for barrier in self.barriers:
            if barrier.name == name:
                return barrier
        raise MessReadError(E.BARRIER_NOT_FOUND, f"no barrier named {name!r}; defined: "
                            f"{[b.name for b in self.barriers]}", path=self.source)


def _by_name(items, name, what):
    for item in items:
        if item.name == name:
            return item
    raise KeyError(f"no {what} named {name!r}")


def atom_distance(geometry: Geometry, first: int, second: int) -> float:
    """Distance between two atoms of a geometry, 1-based indices, in the geometry's own unit.

    Useful for a ``Variational`` point, whose coordinate value is not a keyword but the distance
    between two atoms of its geometry.
    """
    atoms = geometry.atoms
    if not (1 <= first <= len(atoms) and 1 <= second <= len(atoms)):
        raise IndexError(f"atom indices {first}, {second} outside 1..{len(atoms)}")
    a, b = atoms[first - 1], atoms[second - 1]
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2) ** 0.5


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def read_mess_input(path: str | Path) -> MessInput:
    """Read a MESS input file; a malformed file raises :class:`~tckdb_mess.errors.MessReadError`."""
    text, name = read_text(path)
    return parse_mess_input(text, source=name)


def parse_mess_input(text: str, *, source: str = "<string>") -> MessInput:
    """Read MESS input text. ``source`` names the file in errors and warnings."""
    rows = _rows(text)
    parser = _Parser(rows, source)
    global_nodes, model, trailing_ends, trailing = parser.top_level()
    if trailing:
        # MESS stops reading after the Model's End and would ignore this text; a reader that did the same would
        # read a file in part without saying so, so the file is refused.
        raise MessReadError(
            E.INPUT_TEXT_AFTER_MODEL_END,
            f"text after the End that closes Model (MESS ignores it; delete it or write it as a comment): "
            f"{' '.join(trailing[0].tokens)[:40]!r}", path=source, line=trailing[0].line)
    return _interpret(source, global_nodes, model, trailing_ends, [])


# ---------------------------------------------------------------------------
# Tokenising and the raw tree
# ---------------------------------------------------------------------------

@dataclass
class _Row:
    line: int
    tokens: list[str]
    comment: str | None


def _rows(text: str) -> list[_Row]:
    rows = []
    for number, raw in enumerate(text.splitlines(), 1):
        code, comment = split_comment(raw)
        tokens = code.split()
        if tokens:
            rows.append(_Row(number, tokens, comment))
    return rows


class _Parser:
    def __init__(self, rows: list[_Row], path: str):
        self.rows = rows
        self.i = 0
        self.path = path

    def _fail(self, code: E, detail: str, line: int) -> MessReadError:
        return MessReadError(code, detail, path=self.path, line=line)

    def _peek(self) -> _Row | None:
        return self.rows[self.i] if self.i < len(self.rows) else None

    def _next(self) -> _Row:
        row = self.rows[self.i]
        self.i += 1
        return row

    def top_level(self):
        global_nodes: list[Keyword] = []
        model: Keyword | None = None
        trailing_ends = 0
        trailing: list[_Row] = []
        while (row := self._peek()) is not None:
            if row.tokens[0] == "End":
                raise self._fail(E.INPUT_SYNTAX, "End with no block open", row.line)
            node = self.node()
            if node.name == "Model":
                model = node
                break
            global_nodes.append(node)
        if model is None:
            raise MessReadError(E.INPUT_STRUCTURE_INVALID, "the input has no Model block", path=self.path)
        # MESS stops after the Model's End; whatever follows is not part of the model.
        while (row := self._peek()) is not None:
            self._next()
            if row.tokens == ["End"]:
                trailing_ends += 1
            else:
                trailing.append(row)
        return global_nodes, model, trailing_ends, trailing

    def _split_keyword(self, row: _Row) -> tuple[str, str | None]:
        first = row.tokens[0]
        match = _KEYWORD.match(first)
        if match is None or looks_numeric(first):
            raise self._fail(E.INPUT_SYNTAX, f"{first!r} is not a keyword (a stray data line?)", row.line)
        return match.group(1), match.group(2)

    def node(self) -> Keyword:
        row = self._next()
        name, unit = self._split_keyword(row)
        args = tuple(row.tokens[1:])
        written = row.tokens[0]
        if name in _UNSUPPORTED:
            raise self._fail(E.INPUT_CONSTRUCT_NOT_SUPPORTED,
                             f"{written} is not read by this reader; the file is refused rather than read in part",
                             row.line)
        if name == "End":
            raise self._fail(E.INPUT_SYNTAX, "End with no block open", row.line)
        if name in _BLOCKS:
            if name == "Core" and not args:
                following = self._peek()
                if following is None or len(following.tokens) != 1:
                    raise self._fail(E.INPUT_SYNTAX, "Core needs a kind (RigidRotor, Rotd, ...)", row.line)
                args = (self._next().tokens[0],)
            if name == "Core" and args[0] not in _CORE_KINDS:
                raise self._fail(
                    E.INPUT_CONSTRUCT_NOT_SUPPORTED,
                    f"Core {args[0]} is not a core this reader reads (only {', '.join(_CORE_KINDS)}); the file is "
                    "refused rather than read in part (a misspelled kind is refused too)", row.line)
            return Keyword(name, unit, args, children=self._children(row, name), line=row.line, comment=row.comment)
        if name in _SCOPES:
            following = self._peek()
            if following is None or following.tokens[0] == "End":
                raise self._fail(E.INPUT_SYNTAX, f"{written} must be followed by the block it holds", row.line)
            child = self.node()
            if child.name not in _BLOCKS:
                raise self._fail(E.INPUT_SYNTAX, f"{written} must be followed by a block, found {child.written}",
                                 child.line)
            return Keyword(name, unit, args, children=(child,), line=row.line, comment=row.comment)
        if name in _COUNT_LINES:
            return self._counted(row, name, unit, args, lines=True)
        if name in _COUNT_VALUES:
            return self._counted(row, name, unit, args, lines=False)
        data: list[str] = []
        if name not in _ONE_LINE:
            while (following := self._peek()) is not None and _is_data_row(following):
                data.append(" ".join(self._next().tokens))
        return Keyword(name, unit, args, data=tuple(data), line=row.line, comment=row.comment)

    def _counted(self, row: _Row, name: str, unit: str | None, args: tuple[str, ...], *, lines: bool) -> Keyword:
        written = row.tokens[0]
        if len(args) != 1:
            raise self._fail(E.INPUT_SYNTAX,
                             f"{written} takes a count and nothing else on its line (MESS discards the rest)",
                             row.line)
        count = to_int(args[0], path=self.path, line=row.line, what=f"{written} count", code=E.INPUT_SYNTAX)
        if count < 1:
            raise self._fail(E.INPUT_VALUE_INVALID, f"{written} count must be positive, got {count}", row.line)
        data: list[str] = []
        if lines:
            for _ in range(count):
                following = self._peek()
                if following is None or following.tokens[0] == "End" or not _fits_counted_line(name, following):
                    raise self._fail(E.INPUT_SYNTAX,
                                     f"{written} announces {count} lines and only {len(data)} of the expected form "
                                     "follow" + _COUNTED_FORM[name],
                                     following.line if following is not None else row.line)
                data.append(" ".join(self._next().tokens))
        else:
            seen = 0
            while seen < count:
                following = self._peek()
                if following is None or not all(looks_numeric(t) for t in following.tokens):
                    raise self._fail(E.INPUT_SYNTAX,
                                     f"{written} announces {count} numbers and only {seen} follow", row.line)
                self._next()
                seen += len(following.tokens)
                if seen > count:
                    raise self._fail(E.INPUT_SYNTAX,
                                     f"{written} announces {count} numbers and more follow", following.line)
                data.append(" ".join(following.tokens))
        return Keyword(name, unit, args, data=tuple(data), line=row.line, comment=row.comment)

    def _children(self, opener: _Row, name: str) -> tuple[Keyword, ...]:
        children: list[Keyword] = []
        while True:
            row = self._peek()
            if row is None:
                raise self._fail(E.INPUT_BLOCK_NOT_CLOSED, f"{name} opened here has no End", opener.line)
            if row.tokens[0] == "End":
                self._next()
                if len(row.tokens) > 1:
                    raise self._fail(E.INPUT_SYNTAX, "text after End (write it as a comment)", row.line)
                return tuple(children)
            children.append(self.node())


_COUNTED_FORM = {"Geometry": f" ({ATOM_LINE_FORMS})", "FragmentGeometry": f" ({ATOM_LINE_FORMS})",
                 "ElectronicLevels": " ('energy degeneracy')"}


def _fits_counted_line(name: str, row: _Row) -> bool:
    """The line shape ``Geometry`` and ``ElectronicLevels`` read: ``symbol x y z`` or ``energy degeneracy``."""
    if name == "ElectronicLevels":
        return len(row.tokens) == 2 and all(looks_numeric(t) for t in row.tokens)
    return _atom_line_form(row.tokens) is not None


def _is_data_row(row: _Row) -> bool:
    """A row that continues the keyword above it: numbers, or ``element x y z``."""
    first = row.tokens[0]
    if looks_numeric(first):
        return True
    return _atom_line_form(row.tokens) is not None


# ---------------------------------------------------------------------------
# Typed interpretation
# ---------------------------------------------------------------------------

class _Reader:
    """Takes the typed keywords out of a block's children; what is left is reported."""

    def __init__(self, node: Keyword, path: str):
        self.node = node
        self.path = path
        self.children = list(node.children)
        self.used = [False] * len(self.children)

    def fail(self, code: E, detail: str, line: int) -> MessReadError:
        return MessReadError(code, detail, path=self.path, line=line)

    def all(self, name: str, units: tuple[str | None, ...]) -> list[Keyword]:
        found = []
        for index, child in enumerate(self.children):
            if child.name == name and child.unit in units:
                self.used[index] = True
                found.append(child)
        return found

    def one(self, name: str, units: tuple[str | None, ...] = (None,)) -> Keyword | None:
        found = self.all(name, units)
        if len(found) > 1:
            raise self.fail(E.INPUT_SYNTAX, f"{found[1].written} is given more than once in the block", found[1].line)
        return found[0] if found else None

    def number(self, keyword: Keyword, *, positive: bool = False) -> float:
        if len(keyword.args) != 1 or keyword.data:
            raise self.fail(E.INPUT_SYNTAX, f"{keyword.written} takes exactly one value", keyword.line)
        value = to_float(keyword.args[0], path=self.path, line=keyword.line, what=keyword.written,
                         code=E.INPUT_VALUE_INVALID)
        if positive and value <= 0.0:
            raise self.fail(E.INPUT_VALUE_INVALID, f"{keyword.written} must be positive, got {keyword.args[0]}",
                            keyword.line)
        return value

    def token(self, keyword: Keyword) -> str:
        if len(keyword.args) != 1 or keyword.data:
            raise self.fail(E.INPUT_SYNTAX, f"{keyword.written} takes exactly one value", keyword.line)
        return keyword.args[0]

    def quantity(self, name: str, units: tuple[str, ...]) -> Quantity | None:
        keyword = self.one(name, units)
        if keyword is None:
            return None
        return Quantity(self.number(keyword), keyword.unit or "")

    def geometry(self, name: str = "Geometry") -> Geometry | None:
        found = self.all(name, _GEOMETRY_UNITS)
        if len(found) > 1:
            raise self.fail(E.INPUT_SYNTAX, f"{name} is given more than once in the block", found[1].line)
        return self.make_geometry(found[0]) if found else None

    def make_geometry(self, keyword: Keyword) -> Geometry:
        atoms = []
        for offset, text in enumerate(keyword.data, 1):
            tokens = text.split()
            line = keyword.line + offset
            form = _atom_line_form(tokens)
            if form is None:
                raise self.fail(E.INPUT_SYNTAX,
                                f"{keyword.written} atom line must be {ATOM_LINE_FORMS}, got {text!r}", line)
            isotope = None
            if form == "gaussian":
                number = int(tokens[1])
                if not 1 <= number <= len(_SYMBOLS):
                    raise self.fail(E.INPUT_VALUE_INVALID,
                                    f"{keyword.written} atom line {text!r}: atomic number {number} is not an element "
                                    f"(1 to {len(_SYMBOLS)})", line)
                symbol, rest = _SYMBOLS[number - 1], tokens[3:]
            elif form == "isotope":
                symbol, isotope, rest = tokens[0], int(tokens[1]), tokens[2:]
            else:
                symbol, rest = tokens[0], tokens[1:]
            x, y, z = (to_float(t, path=self.path, line=line, what=f"{keyword.written} coordinate",
                                code=E.INPUT_VALUE_INVALID) for t in rest)
            atoms.append(Atom(symbol, x, y, z, isotope))
        return Geometry(keyword.unit or "", tuple(atoms))

    def frequencies(self) -> Frequencies | None:
        keyword = self.one("Frequencies", ("1/cm",))
        if keyword is None:
            return None
        values = tuple(to_float(t, path=self.path, line=keyword.line, what="Frequencies value",
                                code=E.INPUT_VALUE_INVALID) for text in keyword.data for t in text.split())
        return Frequencies("1/cm", values)

    def levels(self) -> ElectronicLevels | None:
        keyword = self.one("ElectronicLevels", _ENERGY_UNITS)
        if keyword is None:
            return None
        levels = []
        for offset, text in enumerate(keyword.data, 1):
            tokens = text.split()
            line = keyword.line + offset
            if len(tokens) != 2:
                raise self.fail(E.INPUT_SYNTAX, f"{keyword.written} line must be 'energy degeneracy', got {text!r}",
                                line)
            energy = to_float(tokens[0], path=self.path, line=line, what="electronic level energy",
                              code=E.INPUT_VALUE_INVALID)
            degeneracy = to_int(tokens[1], path=self.path, line=line, what="electronic level degeneracy",
                                code=E.INPUT_VALUE_INVALID)
            if degeneracy < 1:
                raise self.fail(E.INPUT_VALUE_INVALID, f"degeneracy must be at least 1, got {degeneracy}", line)
            levels.append(ElectronicLevel(energy, degeneracy))
        return ElectronicLevels(keyword.unit or "", tuple(levels))

    def rest(self) -> tuple[Keyword, ...]:
        return tuple(child for child, used in zip(self.children, self.used) if not used)


def _report_unread(extras: tuple[Keyword, ...], where: str, path: str, warnings: list[AdapterWarning]) -> None:
    for keyword in extras:
        warn(warnings, W.KEYWORD_NOT_READ,
             f"{path}:{keyword.line}: {keyword.written} is not interpreted by this reader; kept raw",
             f"{where}.{keyword.written}", path=path, line=keyword.line, action="kept_raw")


def _core(node: Keyword, where: str, path: str, warnings: list[AdapterWarning]) -> Core:
    reader = _Reader(node, path)
    if len(node.args) != 1:
        raise reader.fail(E.INPUT_SYNTAX, "Core takes exactly one kind (RigidRotor, Rotd, ...)", node.line)
    kind = node.args[0]
    keyword = reader.one("SymmetryFactor")
    symmetry = reader.number(keyword, positive=True) if keyword else None
    rotd = phase_space = None
    if kind == "Rotd":
        file_keyword = reader.one("File")
        if file_keyword is None:
            raise reader.fail(E.INPUT_STRUCTURE_INVALID, "Core Rotd needs a File (compulsory in MESS)", node.line)
        units_keyword = reader.one("Units")
        if units_keyword is not None:
            unit = reader.token(units_keyword)
            if unit not in _MESS_UNITS:
                raise reader.fail(
                    E.INPUT_VALUE_INVALID,
                    f"Core Rotd Units {unit!r} is not a unit MESS knows (its str2fac, units.cc L50-82, takes "
                    f"{', '.join(sorted(_MESS_UNITS))}); MESS stops with 'unknown unit'", units_keyword.line)
        rotd = RotdCore(
            file=reader.token(file_keyword),
            units=reader.token(units_keyword) if units_keyword else None,
            zero_energy=reader.quantity("ZeroEnergy", ("kcal/mol",)),
        )
    elif kind == "PhaseSpaceTheory":
        geometries = [reader.make_geometry(k) for k in reader.all("FragmentGeometry", _GEOMETRY_UNITS)]
        masses_keyword = reader.one("FragmentMasses", ("amu",))
        masses = ()
        if masses_keyword is not None:
            if masses_keyword.data or not masses_keyword.args:
                raise reader.fail(E.INPUT_SYNTAX, "FragmentMasses[amu] takes its masses on its own line",
                                  masses_keyword.line)
            masses = tuple(to_float(t, path=path, line=masses_keyword.line, what="FragmentMasses value",
                                    code=E.INPUT_VALUE_INVALID) for t in masses_keyword.args)
        constants_keyword = reader.one("RotationalConstants", ("1/cm", "GHz"))
        constants = ()
        if constants_keyword is not None:
            constants = tuple(to_float(t, path=path, line=constants_keyword.line, what="RotationalConstants value",
                                       code=E.INPUT_VALUE_INVALID) for t in constants_keyword.args)
        prefactor = reader.one("PotentialPrefactor", ("au",))
        exponent = reader.one("PotentialPowerExponent")
        if prefactor is None or exponent is None:
            raise reader.fail(E.INPUT_STRUCTURE_INVALID,
                              "Core PhaseSpaceTheory needs PotentialPrefactor[au] and PotentialPowerExponent "
                              "(compulsory in MESS)", node.line)
        tst = reader.one("TSTLevel")
        tst_level = reader.token(tst) if tst else None
        if tst_level is not None and tst_level not in _TST_LEVELS:
            raise reader.fail(E.INPUT_VALUE_INVALID,
                              f"TSTLevel must be one of {', '.join(_TST_LEVELS)}, got {tst_level!r}", tst.line)
        phase_space = PhaseSpaceCore(
            potential_prefactor=reader.number(prefactor, positive=True),
            potential_power_exponent=reader.number(exponent, positive=True),
            fragment_geometries=tuple(geometries),
            fragment_masses=masses,
            rotational_constants=constants,
            rotational_constants_unit=constants_keyword.unit if constants_keyword else None,
            tst_level=tst_level,
        )
    extras = reader.rest()
    _report_unread(extras, where, path, warnings)
    return Core(kind=kind, symmetry_factor=symmetry, rotd=rotd, phase_space=phase_space, extra_keywords=extras,
                line=node.line)


def _species(node: Keyword, where: str, path: str, warnings: list[AdapterWarning]) -> Species:
    reader = _Reader(node, path)
    if node.args:
        raise reader.fail(E.INPUT_SYNTAX, f"text after {node.name} (MESS discards it; write it as a comment)",
                          node.line)
    if node.name == "Atom":
        mass = reader.quantity("Mass", ("amu",))
        name_keyword = reader.one("Name")
        levels = reader.levels()
        extras = reader.rest()
        _report_unread(extras, where, path, warnings)
        return Species(kind="Atom", mass=mass, atom_name=reader.token(name_keyword) if name_keyword else None,
                       electronic_levels=levels, extra_keywords=extras, line=node.line, comment=node.comment)
    geometry = reader.geometry()
    mass = reader.quantity("Mass", ("amu",))
    stoichiometry = reader.one("Stoichiometry")
    keyword = reader.one("SymmetryFactor")
    symmetry = reader.number(keyword, positive=True) if keyword else None
    core_nodes = reader.all("Core", (None,))
    if len(core_nodes) > 1:
        raise reader.fail(E.INPUT_SYNTAX, "Core is given more than once in the block", core_nodes[1].line)
    core = _core(core_nodes[0], f"{where}.Core", path, warnings) if core_nodes else None
    electronic_energy = reader.quantity("ElectronicEnergy", _ENERGY_UNITS)
    zero_energy = reader.quantity("ZeroEnergy", _ENERGY_UNITS)
    levels = reader.levels()
    frequencies = reader.frequencies()
    extras = reader.rest()
    _report_unread(extras, where, path, warnings)
    return Species(
        kind=node.name,
        stoichiometry=reader.token(stoichiometry) if stoichiometry else None,
        geometry=geometry,
        mass=mass,
        electronic_energy=electronic_energy,
        zero_energy=zero_energy,
        electronic_levels=levels,
        frequencies=frequencies,
        symmetry_factor=symmetry,
        core=core,
        extra_keywords=extras,
        line=node.line,
        comment=node.comment,
    )


def _name_of(node: Keyword, path: str) -> str:
    if len(node.args) != 1:
        raise MessReadError(
            E.INPUT_STRUCTURE_INVALID,
            f"{node.name} takes exactly one name and nothing else on its line (MESS discards the rest as a "
            f"comment); got {list(node.args)}", path=path, line=node.line)
    return node.args[0]


def _interpret(source: str, global_nodes: list[Keyword], model: Keyword, trailing_ends: int,
               warnings: list[AdapterWarning]) -> MessInput:
    path = source
    temperatures: tuple[float, ...] = ()
    temperature_unit = None
    pressures: tuple[float, ...] = ()
    pressure_unit = None
    for node in global_nodes:
        if node.name not in _GLOBAL_KEYWORDS:
            warn(warnings, W.KEYWORD_NOT_READ,
                 f"{path}:{node.line}: {node.written} is not a global keyword MESS defines; kept raw",
                 f"global.{node.written}", path=path, line=node.line, action="kept_raw")
        if node.name == "TemperatureList" and node.unit == "K":
            temperatures = _number_list(node, path)
            temperature_unit = node.unit
        elif node.name == "PressureList" and node.unit in _PRESSURE_UNITS:
            pressures = _number_list(node, path)
            pressure_unit = node.unit

    wells: list[Well] = []
    bimolecular: list[Bimolecular] = []
    barriers: list[Barrier] = []
    model_keywords: list[Keyword] = []
    species_names: set[str] = set()

    def claim(name: str, line: int) -> None:
        if name in species_names:
            raise MessReadError(E.INPUT_STRUCTURE_INVALID, f"the name {name!r} is used twice", path=path, line=line)
        species_names.add(name)

    for node in model.children:
        if node.name == "Well":
            name = _name_of(node, path)
            claim(name, node.line)
            wells.append(_well(node, name, path, warnings))
        elif node.name == "Bimolecular":
            name = _name_of(node, path)
            claim(name, node.line)
            bimolecular.append(_bimolecular(node, name, path, warnings))
        elif node.name == "Barrier":
            kinds = {**{w.name: "well" for w in wells}, **{b.name: "bimolecular" for b in bimolecular}}
            barrier = _barrier(node, path, warnings, kinds)
            claim(barrier.name, node.line)
            pair = {p.name for p in barrier.partners}
            for earlier in barriers:
                if {p.name for p in earlier.partners} == pair:
                    raise MessReadError(
                        E.INPUT_STRUCTURE_INVALID,
                        f"barriers {earlier.name} and {barrier.name} connect the same pair of species, which MESS "
                        "refuses", path=path, line=node.line)
            barriers.append(barrier)
        else:
            if node.name not in _MODEL_KEYWORDS:
                warn(warnings, W.KEYWORD_NOT_READ,
                     f"{path}:{node.line}: {node.written} is not a Model keyword MESS defines; kept raw",
                     f"model.{node.written}", path=path, line=node.line, action="kept_raw")
            model_keywords.append(node)
    return MessInput(
        source=source,
        temperatures=temperatures,
        temperature_unit=temperature_unit,
        pressures=pressures,
        pressure_unit=pressure_unit,
        global_keywords=tuple(global_nodes),
        model_keywords=tuple(model_keywords),
        wells=tuple(wells),
        bimolecular=tuple(bimolecular),
        barriers=tuple(barriers),
        trailing_end_count=trailing_ends,
        warnings=tuple(warnings),
    )


def _number_list(node: Keyword, path: str) -> tuple[float, ...]:
    tokens = list(node.args) + [t for text in node.data for t in text.split()]
    if not tokens:
        raise MessReadError(E.INPUT_SYNTAX, f"{node.written} lists no values", path=path, line=node.line)
    return tuple(to_float(t, path=path, line=node.line, what=node.written, code=E.INPUT_VALUE_INVALID)
                 for t in tokens)


def _well(node: Keyword, name: str, path: str, warnings: list[AdapterWarning]) -> Well:
    species_scopes = [c for c in node.children if c.name == "Species"]
    if len(species_scopes) != 1:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID,
                            f"well {name} must hold exactly one Species (MESS refuses it otherwise)",
                            path=path, line=node.line)
    block = species_scopes[0].children[0]
    if block.name not in ("RRHO", "Atom"):
        raise MessReadError(E.INPUT_CONSTRUCT_NOT_SUPPORTED,
                            f"well {name}: Species {block.written} is not read by this reader",
                            path=path, line=block.line)
    species = _species(block, f"well.{name}", path, warnings)
    extras = tuple(c for c in node.children if c.name != "Species")
    _report_unread(extras, f"well.{name}", path, warnings)
    return Well(name=name, species=species, extra_keywords=extras, line=node.line, comment=node.comment)


def _bimolecular(node: Keyword, name: str, path: str, warnings: list[AdapterWarning]) -> Bimolecular:
    fragments: list[Fragment] = []
    ground: Quantity | None = None
    extras: list[Keyword] = []
    for child in node.children:
        if child.name == "Fragment":
            if not child.args or len(child.args) > 2 or (len(child.args) == 2 and child.args[1] != "density"):
                raise MessReadError(E.INPUT_SYNTAX,
                                    "Fragment takes a name and optionally the word density", path=path,
                                    line=child.line)
            block = child.children[0]
            if block.name not in ("RRHO", "Atom"):
                raise MessReadError(E.INPUT_CONSTRUCT_NOT_SUPPORTED,
                                    f"fragment {child.args[0]}: {block.written} is not read by this reader",
                                    path=path, line=block.line)
            fragments.append(Fragment(
                name=child.args[0],
                species=_species(block, f"bimolecular.{name}.{child.args[0]}", path, warnings),
                density=len(child.args) == 2, line=child.line, comment=child.comment))
        elif child.name == "GroundEnergy" and child.unit in _GROUND_UNITS:
            if ground is not None:
                raise MessReadError(E.INPUT_SYNTAX, "GroundEnergy is given more than once", path=path,
                                    line=child.line)
            if len(child.args) != 1 or child.data:
                raise MessReadError(E.INPUT_SYNTAX, f"{child.written} takes exactly one value", path=path,
                                    line=child.line)
            ground = Quantity(to_float(child.args[0], path=path, line=child.line, what=child.written,
                                       code=E.INPUT_VALUE_INVALID), child.unit)
        else:
            extras.append(child)
    if len(fragments) != 2:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID,
                            f"bimolecular {name} must hold exactly two Fragment blocks, found {len(fragments)}",
                            path=path, line=node.line)
    if ground is None:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID,
                            f"bimolecular {name} states no GroundEnergy (MESS refuses it)", path=path,
                            line=node.line)
    _report_unread(tuple(extras), f"bimolecular.{name}", path, warnings)
    return Bimolecular(name=name, fragments=tuple(fragments), ground_energy=ground, extra_keywords=tuple(extras),
                       line=node.line, comment=node.comment)


def _barrier(node: Keyword, path: str, warnings: list[AdapterWarning], kinds: dict[str, str]) -> Barrier:
    """``kinds`` maps each well and bimolecular name defined so far to its kind."""
    if len(node.args) != 3:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID,
                            "Barrier takes exactly three names: the barrier and the two species it connects; "
                            f"got {list(node.args)}", path=path, line=node.line)
    name, first, second = node.args
    if first == second:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID, f"barrier {name} connects {first!r} with itself", path=path,
                            line=node.line)
    partners = []
    for partner in (first, second):
        if partner not in kinds:
            raise MessReadError(
                E.INPUT_STRUCTURE_INVALID,
                f"barrier {name} names {partner!r}, which is not a well or bimolecular defined before it "
                f"(MESS requires wells and bimolecular products first)", path=path, line=node.line)
        partners.append(BarrierPartner(partner, kinds[partner]))
    if partners[0].kind == "bimolecular" and partners[1].kind == "bimolecular":
        raise MessReadError(E.INPUT_STRUCTURE_INVALID,
                            f"barrier {name} connects two bimolecular products, which MESS refuses (a barrier "
                            "needs a well)", path=path, line=node.line)
    block = node.children[0]
    where = f"barrier.{name}"
    if block.name == "RRHO":
        return Barrier(name=name, partners=tuple(partners), species=_species(block, where, path, warnings),
                       line=node.line, comment=node.comment)
    if block.name == "Variational":
        return Barrier(name=name, partners=tuple(partners),
                       variational=_variational(block, where, path, warnings), line=node.line, comment=node.comment)
    raise MessReadError(E.INPUT_CONSTRUCT_NOT_SUPPORTED,
                        f"barrier {name}: {block.written} is not read by this reader (RRHO and Variational are)",
                        path=path, line=block.line)


def _variational(node: Keyword, where: str, path: str, warnings: list[AdapterWarning]) -> Variational:
    if node.args:
        raise MessReadError(E.INPUT_SYNTAX, "text after Variational (MESS discards it; write it as a comment)",
                            path=path, line=node.line)
    points: list[Species] = []
    outer: list[Species] = []
    method: str | None = None
    extras: list[Keyword] = []
    for child in node.children:
        if child.name == "RRHO":
            points.append(_species(child, f"{where}.point[{len(points) + 1}]", path, warnings))
        elif child.name == "OuterRRHO":
            outer.append(_species(child, f"{where}.outer[{len(outer) + 1}]", path, warnings))
        elif child.name == "2TSMethod" and child.unit is None:
            if method is not None:
                raise MessReadError(E.INPUT_SYNTAX, "2TSMethod is given more than once", path=path, line=child.line)
            if len(child.args) != 1:
                raise MessReadError(E.INPUT_SYNTAX, "2TSMethod takes exactly one value", path=path, line=child.line)
            method = child.args[0]
        else:
            extras.append(child)
    if not points:
        raise MessReadError(E.INPUT_STRUCTURE_INVALID, "a Variational barrier holds no RRHO point", path=path,
                            line=node.line)
    _report_unread(tuple(extras), where, path, warnings)
    return Variational(points=tuple(points), outer_points=tuple(outer), two_ts_method=method,
                       extra_keywords=tuple(extras), line=node.line)
