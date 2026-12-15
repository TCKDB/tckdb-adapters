"""Stage 3: species identity resolution (the crux, spec §5).

CHEMKIN carries no structure, so every species name must be mapped to a
``(canonical SMILES, charge, multiplicity)`` identity. **We never guess.** A
name that cannot be resolved through one of the accepted structure-map sources
is a hard error, and the run aborts before any upload (all-or-nothing identity).

Structure-map sources, in priority order (spec §5):
  1. User-supplied CSV map (``name,smiles,charge,multiplicity``; the charge
     may be left empty, the multiplicity may not).
  2. RMG ``species_dictionary.txt`` (adjacency lists -> RDKit -> SMILES).
  3. Inline ``! SMILES=...`` structure comments on SPECIES declarations.
  4. A small built-in table for unambiguous bath gases (AR, HE, NE, N2).

A multiplicity is never derived from a SMILES: the same structure can be a
singlet or a triplet (O=O, [C]=O), and a radical count cannot tell which. A CSV
row states it in its fourth column, an inline comment states it with
``MULT=<n>``, an RMG adjacency list states it with its ``multiplicity`` line (or,
when the line is absent, by the format's own rule of unpaired electrons + 1), and
the bath-gas table carries it. A CSV row or comment that states none is refused,
with every affected species listed in one error.

A CSV charge that differs from the formal charge of the row's SMILES is refused: the
two would describe different species. A SMILES that contains a character outside the
SMILES alphabet, or a wildcard atom (``*``), is refused before RDKit reads it, because
RDKit drops trailing junk. So is every SMILES TCKDB refuses with ``species_smiles_invalid``
(:mod:`tckdb_chemkin.species_smiles`): whitespace, an isotope of more than three digits, more than 99
hydrogens, a charge beyond 118, a wildcard written ``[#0]``; the SMILES RDKit writes for an adjacency list
is checked too. The SMILES sent must also be the molecule the text states: RDKit's default parse deletes
some bracket hydrogens with their charge (``C[H+]`` reads as ``C``), so the text and the canonical SMILES
are compared atom by atom (element, formal charge, isotope, every hydrogen an atom) and refused when
they differ; the bonds that touch a hydrogen are compared too, and other bond orders are not (an adjacency
list is compared with the SMILES written for it,
and an isotope written as zero is refused, because RDKit reads it as none). A ``MULT=`` in a species
comment with no ``SMILES=`` beside it
resolves nothing; it must equal the multiplicity of the source that does resolve the
species, and a different value is refused.

A species-map row with an empty SMILES cell (``name,,charge,multiplicity``) declares a pseudo
species: a name with no structure. It states its charge and its multiplicity, both required and
never filled in; no electron count is checked, because there is no structure to count. It is used
only with ``--allow-pseudo``. A name no source resolves stays unmapped, with or without the flag.

Every problem in the structure inputs is collected, not just the first. A row, block
or comment with a problem is recorded as a :class:`StructureProblem` (in the map under
its species name when it has one), so it is never used and never falls through to a
lower-priority source. :meth:`IdentityResolver.resolve_mechanism` raises one
:class:`IdentityResolutionError` that carries all of them.

Every row of the species map is checked. A species dictionary is checked block by block
for the labels a mechanism can use (:func:`dictionary_labels_in_use`) when the parser is
given them, and every block otherwise: a dictionary that also holds surface species
serves a gas-phase mechanism, and the blocks it does not use are counted, not read.

RDKit is confined to this module and :mod:`tckdb_chemkin.identity_key` (the parser stays dependency-light).
"""

from __future__ import annotations

import functools
import re
from collections import Counter
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field

from rdkit import Chem, rdBase
from rdkit.Chem import rdMolDescriptors
from tckdb_schemas.chemistry.smiles_reading import (
    acceptor_hydrogen_loss,
    hydrogen_donor_charges,
    refuse_dative_acceptor_hydrogen_change,
)
from tckdb_schemas.chemistry.species_identity import identity_constitution
from tckdb_schemas.coded_error import CodedValidationError

from .ast import Mechanism, SpeciesDecl, ThermoEntry
from .species_smiles import SpeciesSmilesError, check_no_wildcard_atom, check_species_smiles

_BOM = "\ufeff"  # a UTF-8 byte-order mark left at the top of a decoded file

# Ranges for the numbers an RMG atom line or a SMILES bracket atom states. RDKit stores
# these in fixed-width fields and wraps a value that does not fit ("[70000C]" reads as
# isotope 4464, "[C+300]" as charge 44), or raises OverflowError, so a value is checked
# against the range before RDKit sees it. The limits of RDKit's own storage were probed:
# the formal charge is a signed byte (-128..127), the isotope mass number an unsigned
# 16-bit value (0..65535), the radical-electron count an unsigned byte (0..255).
_CHARGE_RANGE = (-128, 127)
_ISOTOPE_RANGE = (0, 65535)
# An atom has at most 8 unpaired electrons (the most any ground-state atom has: Gd and Cm,
# seven f electrons and one d electron). Lone pairs are never passed to RDKit; the same
# bound is used because a shell does not hold more pairs than that.
_UNPAIRED_RANGE = (0, 8)
_LONE_PAIR_RANGE = (0, 8)
# Element symbols RDKit knows (1..118); checked before RDKit sees a symbol, because an
# unknown one makes RDKit print a C++ stack trace.
_ELEMENT_SYMBOLS = frozenset(Chem.GetPeriodicTable().GetElementSymbol(n) for n in range(1, 119))


def _number_in_range(text: str, bounds: tuple[int, int]) -> bool:
    """Whether the integer written in ``text`` lies within ``bounds`` (a very long run of digits is out)."""
    return len(text.lstrip("+-")) <= 6 and bounds[0] <= int(text) <= bounds[1]


def _out_of_range(text: str, bounds: tuple[int, int]) -> str:
    """Why ``text``, a number :func:`_number_in_range` refused, is refused.

    A run of more than six digits is refused because RDKit's fields are narrower than that,
    but a zero-padded number (``0000002``) is not outside the range: say it has too many digits.
    """
    significant = text.lstrip("+-").lstrip("0")
    if len(significant) <= 6 and bounds[0] <= int(text) <= bounds[1]:
        return "has too many digits (more than 6, leading zeros included)"
    return f"is outside the range {bounds[0]} to {bounds[1]}"


def _quiet_rdkit(func):
    """Run ``func`` with RDKit's own logging blocked, then restore it.

    A bad structure makes RDKit print parse errors and, for some inputs, a C++ stack
    trace to stderr. The adapter reports every problem itself, so that output is dropped.
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        blocker = rdBase.BlockLogs()
        try:
            return func(*args, **kwargs)
        finally:
            del blocker

    return wrapper


@contextmanager
def _rdkit_call(name: str) -> Iterator[None]:
    """Report an exception RDKit raises inside the block as a problem with the species ``name``.

    RDKit raises ``OverflowError``, ``RuntimeError``, ``TypeError``, ``ValueError`` and Boost's
    ``ArgumentError`` (a ``TypeError`` subclass) for values it cannot store. Only calls into
    RDKit go inside it, so a bug in the adapter's own code still surfaces as itself.
    """
    try:
        yield
    except StructureValueError:
        raise
    except (OverflowError, RuntimeError, TypeError, ValueError) as exc:
        detail = " ".join(str(exc).split())[:120]
        raise StructureValueError(
            f"Species {ascii(name)} (species dictionary): RDKit could not build the structure "
            f"({type(exc).__name__}: {_plain(detail)})."
        ) from None


_BOND_TYPES = {
    "S": Chem.BondType.SINGLE,
    "D": Chem.BondType.DOUBLE,
    "T": Chem.BondType.TRIPLE,
    "Q": Chem.BondType.QUADRUPLE,
    "B": Chem.BondType.AROMATIC,
}


@dataclass(frozen=True)
class MissingMultiplicity:
    """A species a structure source names without a multiplicity.

    It carries no multiplicity and no identity payload, so it cannot be sent by
    mistake: using it as a resolved species fails.

    :param name: The CHEMKIN species name.
    :param source: ``"csv"`` (a species-map row) or ``"comment"`` (a ``SMILES=``
        comment on the SPECIES entry).
    :param row: The line number of the species-map row; ``None`` for a comment.
    """

    name: str
    source: str
    row: int | None = None


def _plain(text: str) -> str:
    """User text for an error message, with non-ASCII characters escaped (no added quotes)."""
    return text.encode("ascii", "backslashreplace").decode("ascii")


class StructureValueError(ValueError):
    """An invalid value in a structure source (a map row, a dictionary block, a comment)."""


# Where a problem was found, in the order a report lists the groups.
_SOURCE_ORDER = {"csv": 0, "rmg_dict": 1, "comment": 2}
_SOURCE_HEADING = {
    "csv": "Species-map CSV:",
    "rmg_dict": "RMG species dictionary:",
    "comment": "Structure comments:",
}


@dataclass(frozen=True)
class StructureProblem:
    """An invalid row, block or comment in a structure source.

    The parsers store it in their map under the species name (when the entry has one),
    so the species is neither resolved from that entry nor from a lower-priority source,
    and neither reported as unmapped. It carries no identity, so it cannot be sent.

    :param name: The CHEMKIN species name, or ``None`` when the entry has none (a map
        row without a name, a dictionary block without a label).
    :param source: ``"csv"``, ``"rmg_dict"`` or ``"comment"``.
    :param message: What is wrong, naming the species and where; ASCII.
    :param position: The CSV line number or the dictionary line the block starts on;
        ``None`` for a comment. It orders the report.
    """

    name: str | None
    source: str
    message: str
    position: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "message", _plain(self.message))

    def sort_key(self) -> tuple:
        return (_SOURCE_ORDER[self.source], self.position or 0, self.name or "", self.message)


def _missing_multiplicity_line(item: MissingMultiplicity) -> str:
    name = _plain(item.name)
    if item.source == "csv":
        return (
            f"  {name}: species-map row {item.row} has no multiplicity. "
            "Add it as the fourth column of that row "
            "(name,smiles,charge,multiplicity; charge may be left empty)."
        )
    return (
        f"  {name}: the structure comment on SPECIES entry {name} "
        "has SMILES= and no MULT=. Add MULT=<n> to that comment."
    )


def _mismatch_line(name: str, resolved: str, thermo: str, pseudo: bool) -> str:
    if pseudo:
        return (
            f"  {_plain(name)}: declared as a pseudo species (no structure) in the species map, "
            f"but the thermo card states the composition {_plain(thermo)}"
        )
    return f"  {_plain(name)}: resolved={_plain(resolved)} vs thermo={_plain(thermo)}"


class IdentityResolutionError(ValueError):
    """Raised (fail-loud) when identity cannot be resolved for all species.

    :param unmapped: Species names no source could resolve.
    :param mismatches: ``name -> (resolved_formula, thermo_formula)`` for
        species whose resolved structure disagrees with the NASA composition.
    :param charge_mismatches: ``name -> (structure_charge, card_electrons)`` for species whose
        thermo card writes a non-zero electron count (``E``) that does not equal minus the
        charge of the resolved structure.
    :param missing_multiplicity: Species a CSV row or comment names with a
        structure but no multiplicity. The message says where to state it and
        names no value.
    :param problems: Invalid rows, blocks and comments (see
        :class:`StructureProblem`).
    :param pseudo_species: Names among ``mismatches`` that the species map declares as pseudo
        species (no structure): their lines say so.
    :param pseudo_allowed: ``True`` when the run permits pseudo species: the unmapped
        section then says how a pseudo species is declared.

    The message is one report: a first line with the number of problems, then
    one group per kind under a short heading. The order is fixed: problems by
    source (species map, dictionary, comments) then position then name; missing
    multiplicities, unmapped species, formula mismatches and charge mismatches by name. The report suggests
    no multiplicity and no charge, and is ASCII.
    """

    def __init__(
        self,
        unmapped: list[str] | None = None,
        mismatches: dict[str, tuple[str, str]] | None = None,
        missing_multiplicity: list[MissingMultiplicity] | None = None,
        problems: list[StructureProblem] | None = None,
        pseudo_allowed: bool = False,
        pseudo_species: Collection[str] = (),
        charge_mismatches: dict[str, tuple[int, int]] | None = None,
    ) -> None:
        self.unmapped = sorted(unmapped or [])
        self.mismatches = mismatches or {}
        self.charge_mismatches = charge_mismatches or {}
        self.missing_multiplicity = sorted(missing_multiplicity or [], key=lambda m: m.name)
        self.problems = sorted(set(problems or []), key=StructureProblem.sort_key)
        sections: list[str] = []
        for source, heading in _SOURCE_HEADING.items():
            lines = [f"  {p.message}" for p in self.problems if p.source == source]
            if lines:
                sections.append("\n".join([heading, *lines]))
        if self.missing_multiplicity:
            lines = [
                f"Multiplicity not stated for {len(self.missing_multiplicity)} species. "
                "The adapter does not derive a multiplicity from a SMILES; "
                "state it and run again:"
            ]
            lines.extend(_missing_multiplicity_line(m) for m in self.missing_multiplicity)
            sections.append("\n".join(lines))
        if self.unmapped:
            lines = [f"Unmapped species (no structure map entry), {len(self.unmapped)}:"]
            lines.extend(f"  {_plain(n)}" for n in self.unmapped)
            if pseudo_allowed:
                lines.append("a pseudo species needs a species-map row name,,charge,multiplicity")
            sections.append("\n".join(lines))
        if self.mismatches:
            sections.append(
                "\n".join(
                    [f"Formula mismatches (structure vs thermo composition), {len(self.mismatches)}:"]
                    + [
                        _mismatch_line(name, res, thm, name in pseudo_species)
                        for name, (res, thm) in sorted(self.mismatches.items())
                    ]
                )
            )
        if self.charge_mismatches:
            sections.append(
                "\n".join(
                    [f"Charge mismatches (structure vs thermo card electron count), {len(self.charge_mismatches)}:"]
                    + [
                        f"  {_plain(name)}: charge {charge} from the structure vs {-electrons} "
                        f"from the thermo card (E {electrons})"
                        for name, (charge, electrons) in sorted(self.charge_mismatches.items())
                    ]
                )
            )
        self.count = (
            len(self.problems)
            + len(self.missing_multiplicity)
            + len(self.unmapped)
            + len(self.mismatches)
            + len(self.charge_mismatches)
        )
        if not sections:
            super().__init__("Identity resolution failed.")
            return
        noun = "problem" if self.count == 1 else "problems"
        super().__init__("\n".join([f"{self.count} {noun} in the structure inputs:", *sections]))


@dataclass
class ResolvedSpecies:
    """A CHEMKIN name resolved to a TCKDB identity."""

    name: str
    smiles: str
    charge: int
    multiplicity: int
    formula: dict[str, int]
    source: str  # "csv" | "rmg_dict" | "comment" | "bath_gas"
    molecule_kind: str = "molecule"
    row: int | None = None  # the species-map row a pseudo species was declared on

    def identity_payload(self) -> dict:
        """Return the SpeciesEntryIdentityPayload dict for upload."""
        return {
            "molecule_kind": self.molecule_kind,
            "smiles": self.smiles,
            "charge": self.charge,
            "multiplicity": self.multiplicity,
        }


# ---------------------------------------------------------------------------
# Built-in bath gases (unambiguous inerts, spec §5 source 4)
# ---------------------------------------------------------------------------

# name -> (SMILES, multiplicity). Closed-shell singlets, written here and not derived.
_BATH_GASES: dict[str, tuple[str, int]] = {
    "AR": ("[Ar]", 1),
    "HE": ("[He]", 1),
    "NE": ("[Ne]", 1),
    "N2": ("N#N", 1),
}


# ---------------------------------------------------------------------------
# RDKit helpers
# ---------------------------------------------------------------------------


def _atoms_with_hydrogens(mol: Chem.Mol) -> list[tuple[str, int]]:
    """(upper-case element symbol, atomic number) of every atom of ``mol`` with hydrogens added.

    Only RDKit calls; a caller that wants RDKit's exceptions reported for a block runs the
    helpers below with that block's name.
    """
    return [(a.GetSymbol().upper(), a.GetAtomicNum()) for a in Chem.AddHs(mol).GetAtoms()]


def _formula_from_mol(mol: Chem.Mol, rdkit_name: str | None = None) -> dict[str, int]:
    """Element symbol (upper-case) -> atom count, including hydrogens.

    With ``rdkit_name``, an exception RDKit raises is a problem with that species
    (:func:`_rdkit_call`); the counting is the adapter's own and is never guarded.
    """
    with _rdkit_call(rdkit_name) if rdkit_name is not None else nullcontext():
        atoms = _atoms_with_hydrogens(mol)
    counts: dict[str, int] = {}
    for symbol, _number in atoms:
        counts[symbol] = counts.get(symbol, 0) + 1
    return counts


def _composition(mol: Chem.Mol) -> tuple[dict[str, int], int, Counter]:
    """What ``mol`` is made of: element counts, total formal charge and nonzero isotopes.

    The element counts include hydrogen, as atoms plus ``GetTotalNumHs`` (the hydrogens
    written as atoms and the implicit and bracket-count ones), so one molecule written
    with its hydrogens as atoms or as counts has one composition. The isotopes are the
    multiset of ``(element, isotope)`` of the atoms that state one.

    Radical electrons are deliberately not compared. On a metal they depend on where a
    hydrogen is written (``[H][Fe+]`` and ``[FeH+]`` are one species), and the multiplicity
    is stated separately and checked against the electron count.
    """
    counts: dict[str, int] = {}
    isotopes: Counter = Counter()
    for atom in mol.GetAtoms():
        symbol = atom.GetSymbol()
        counts[symbol] = counts.get(symbol, 0) + 1
        counts["H"] = counts.get("H", 0) + atom.GetTotalNumHs()
        if atom.GetIsotope():
            isotopes[(symbol, atom.GetIsotope())] += 1
    return {k: v for k, v in counts.items() if v}, Chem.GetFormalCharge(mol), isotopes


def _describe_composition(composition: tuple[dict[str, int], int, Counter]) -> str:
    """``formula CH4, charge +1`` (with the isotopes when there are some); ASCII, never a SMILES."""
    counts, charge, isotopes = composition
    carbon = "C" in counts  # Hill order: C, H, then the rest alphabetically; with no C, all alphabetically
    order = sorted(counts, key=lambda s: ((0 if s == "C" else 1 if s == "H" else 2) if carbon else 0, s))
    formula = "".join(f"{s}{counts[s] if counts[s] > 1 else ''}" for s in order)
    text = f"formula {formula}, charge {charge:+d}" if charge else f"formula {formula}, charge 0"
    if isotopes:
        text += ", isotopes " + " ".join(f"{iso}{sym}" for (sym, iso), n in sorted(isotopes.items()) for _ in range(n))
    return text


def _read_with_hydrogens(text: str) -> Chem.Mol | None:
    """``text`` parsed and sanitised with every hydrogen atom kept as written; ``None`` if RDKit cannot."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    try:
        return Chem.MolFromSmiles(text, params)
    except (OverflowError, RuntimeError, TypeError, ValueError):
        return None


def _atom_labels(mol: Chem.Mol) -> Counter:
    """The multiset of ``(element, formal charge, isotope)`` over every atom of ``mol`` with each hydrogen an atom.

    Per atom, not in total: charges that cancel across two atoms are not one atom's charge.
    Bonds, bond orders and radical electrons are not part of it.
    """
    return Counter((a.GetSymbol(), a.GetFormalCharge(), a.GetIsotope()) for a in Chem.AddHs(mol).GetAtoms())


def _describe_atoms(labels: Counter) -> str:
    """``H (charge +2), 2 x H (charge 0)``: the atoms of a multiset, ASCII."""
    parts = []
    for (symbol, charge, isotope), count in sorted(labels.items()):
        text = f"{isotope or ''}{symbol} (charge {charge:+d})" if charge else f"{isotope or ''}{symbol} (charge 0)"
        parts.append(text if count == 1 else f"{count} x {text}")
    return ", ".join(parts)


def _hydrogen_bonds(mol: Chem.Mol) -> Counter:
    """The multiset of ``(bond type, sorted element symbols)`` over every bond of ``mol`` that touches a hydrogen atom.

    Hydrogens are added first, so a hydrogen count and a hydrogen atom joined by a single bond are one thing.
    """
    found: Counter = Counter()
    for bond in Chem.AddHs(mol).GetBonds():
        begin, end = bond.GetBeginAtom(), bond.GetEndAtom()
        if 1 in (begin.GetAtomicNum(), end.GetAtomicNum()):
            found[(str(bond.GetBondType()), tuple(sorted((begin.GetSymbol(), end.GetSymbol()))))] += 1
    return found


def _check_hydrogen_bonds(stated: Chem.Mol, read_back: Chem.Mol, where: str, subject: str) -> None:
    """Refuse when a bond to a hydrogen of the molecule ``stated`` is not the bond of ``read_back``.

    The atoms agree when this runs. A bond that touches a hydrogen RDKit folds into a hydrogen count
    comes back as a single bond, so ``[H]->[Fe]`` would be sent as ``[FeH]``.
    """
    lost = _hydrogen_bonds(stated) - _hydrogen_bonds(read_back)
    if not lost:
        return
    kind, (first, second) = sorted(lost)[0]
    other = second if first == "H" else first
    word = kind.lower()
    article = "an" if word[0] in "aeiou" else "a"
    raise StructureValueError(
        f"{where}: {subject} states {article} {word} bond between H and {other}, and RDKit reads it as a "
        f"single bond between H and {other} (it writes the hydrogen as a hydrogen count), so the SMILES sent "
        "would not state the bond the text states. The species is not sent."
    )


def _check_same_molecule(stated: Chem.Mol, sent: str, where: str, subject: str) -> None:
    """Refuse when the SMILES ``sent`` is not the molecule ``stated``, atom by atom.

    RDKit's default parse deletes some bracket hydrogens, charge and all, before it
    sanitises, so the canonical SMILES it writes can describe another molecule than the text
    does. ``stated`` is the molecule the text states with its hydrogens kept as written;
    ``sent`` is read the way TCKDB reads it (RDKit's default parse). Both are compared as the
    multiset of ``(element, formal charge, isotope)`` over all their atoms with every hydrogen
    explicit (:func:`_atom_labels`), because the totals can agree while atoms differ (a charged
    hydrogen of +2 and one of -2 removed together leave the total charge at 0).

    Bonds are compared only where they touch a hydrogen (:func:`_check_hydrogen_bonds`): RDKit writes
    a neutral, unlabelled hydrogen of one bond as a hydrogen count, and the count stands for a single
    bond whatever bond the text states. Other bond orders are not part of the check.
    """
    read_back = Chem.MolFromSmiles(sent)
    if read_back is None:
        raise StructureValueError(
            f"{where}: RDKit cannot read back the SMILES it writes for {subject}, so that the molecule "
            "it sends cannot be checked against the one stated. The species is not sent."
        )
    stated_labels = _atom_labels(stated)
    sent_labels = _atom_labels(read_back)
    if stated_labels == sent_labels:
        _check_hydrogen_bonds(stated, read_back, where, subject)
        return
    stated_composition = _composition(Chem.AddHs(stated))
    sent_composition = _composition(Chem.AddHs(read_back))
    if stated_composition != sent_composition:
        raise StructureValueError(
            f"{where}: {subject} states {_describe_composition(stated_composition)}, and RDKit reads it as "
            f"{_describe_composition(sent_composition)}, a different molecule. The species is not sent."
        )
    raise StructureValueError(
        f"{where}: {subject} states {_describe_composition(stated_composition)}, and RDKit reads it as "
        f"{_describe_composition(sent_composition)}, but the charges or isotopes on individual atoms differ: "
        f"the text has {_describe_atoms(stated_labels - sent_labels)} that RDKit's reading does not, and "
        f"RDKit's reading has {_describe_atoms(sent_labels - stated_labels)} that the text does not. "
        "The species is not sent."
    )


# The characters a SMILES string may contain. RDKit reads a prefix of its input and
# drops the rest ("CC<junk>" is ethane), so the string is checked by character
# before RDKit sees it; RDKit still does all the parsing. Each group says what it is for.
_SMILES_ALPHABET_GROUPS = (
    # Element symbols, aromatic atoms (c, n, o, s), the H of a hydrogen count and the
    # chirality classes (@TH, @SP, @OH are letters after '@').
    frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"),
    # Ring-closure numbers, isotope mass numbers, hydrogen counts, charge magnitudes and
    # atom-map numbers.
    frozenset("0123456789"),
    # '[' ']' bracket an atom; '(' ')' bracket a branch.
    frozenset("[]()"),
    # '=' '#' '$' ':' are the double, triple, quadruple and aromatic bonds (':' also
    # prefixes an atom-map number); '-' is the single bond and the negative charge;
    # '/' '\' are the directional bonds of double-bond stereo; '.' separates components.
    frozenset("=#$:-/\\."),
    # '@' is tetrahedral chirality; '+' is the positive charge; '%' opens a two-digit
    # ring closure. '*' (the unspecified atom) is not here: a wildcard atom is not a species.
    frozenset("@+%"),
    # '<' and '>' appear only in the dative bond, '->' or '<-', which RDKit reads and
    # also writes in its canonical SMILES for a donor-acceptor complex.
    frozenset("<>"),
)
_SMILES_ALPHABET = frozenset().union(*_SMILES_ALPHABET_GROUPS)


def _check_smiles_text(smiles: str, where: str) -> None:
    """Refuse an empty SMILES, a wildcard atom or a character outside the SMILES alphabet."""
    if not smiles:
        raise StructureValueError(f"{where}: SMILES {ascii(smiles)} is empty.")
    if "*" in smiles:
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)} contains '*', a wildcard atom; a wildcard atom is not a species."
        )
    if not set(smiles) <= _SMILES_ALPHABET:
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)} contains a character that is not part of SMILES."
        )
    # The isotope and the charge a bracket atom states are read from the text, because
    # RDKit wraps a value that does not fit its storage and the wrapped value cannot be
    # told from a stated one afterwards. The charge is the first sign in the brackets:
    # digits after it (``+2``) or a run of signs (``++``).
    for content in re.findall(r"\[([^\]]*)\]", smiles):
        isotope = re.match(r"[0-9]+", content)
        if isotope and not _number_in_range(isotope.group(), _ISOTOPE_RANGE):
            raise StructureValueError(
                f"{where}: SMILES {ascii(smiles)} states isotope {isotope.group()[:12]}, which "
                f"{_out_of_range(isotope.group(), _ISOTOPE_RANGE)}."
            )
        if isotope and int(isotope.group()) == 0:
            raise StructureValueError(
                f"{where}: SMILES {ascii(smiles)} states isotope 0, which RDKit reads as no isotope, so the "
                "atom would be sent unlabelled. The species is not sent."
            )
        charge = re.search(r"([+-])([0-9]+)|([+-])\3*", content)
        if charge:
            if charge.group(2) is not None:
                text = charge.group(1) + charge.group(2)
            else:
                text = charge.group(3) + str(len(charge.group(0)))
            if not _number_in_range(text, _CHARGE_RANGE):
                raise StructureValueError(
                    f"{where}: SMILES {ascii(smiles)} states a charge that "
                    f"{_out_of_range(text, _CHARGE_RANGE)}."
                )
    # What TCKDB refuses beyond the checks above: whitespace, an isotope of more than three digits, more than
    # 99 hydrogens, a charge beyond 118 in magnitude and a wildcard written as [#0]. This adapter refuses a
    # superset of that text (the empty string and the wider alphabet checks above are its own).
    _check_tckdb_text(smiles, where)


def _check_tckdb_text(smiles: str, where: str) -> None:
    """Refuse SMILES text TCKDB refuses (``species_smiles_invalid``), naming the problem and its position."""
    try:
        check_species_smiles(smiles)
    except SpeciesSmilesError as exc:
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)} has {exc}; TCKDB refuses such a SMILES."
        ) from None


def _check_tckdb_reads(sent: str, where: str) -> None:
    """Refuse a SMILES that TCKDB's own reading of the text sent refuses, naming its code.

    The server runs ``tckdb-schemas``' reading on the SMILES it receives: the drawn identity molecule
    (:func:`~tckdb_schemas.chemistry.species_identity.identity_constitution`: a hydrogen whose charge, bond or
    isotope-free form RDKit's default reading would lose, a dative bond donated by a hydrogen, an isotope that does
    not exist for its element) and then the dative-acceptor rule. The checks above are this package's own, with
    messages that say what to write; this one asks TCKDB's functions about the text sent, so a drawing they refuse
    is not sent whatever the checks above let through (``C[2H+]``, sent as ``[2H+]C``, is one). A structure InChI
    cannot encode passes: TCKDB accepts it and keys it on a display form.
    """
    try:
        identity_constitution(sent)
        refuse_dative_acceptor_hydrogen_change(sent)
    except CodedValidationError as exc:
        raise StructureValueError(
            f"{where}: the SMILES to send, {ascii(sent)}, is refused by TCKDB ({exc.code}): {_plain(exc.detail)} "
            "The species is not sent."
        ) from None
    except ValueError as exc:
        raise StructureValueError(
            f"{where}: the SMILES to send, {ascii(sent)}, is refused by TCKDB: {_plain(str(exc))} "
            "The species is not sent."
        ) from None


def _smiles_to_send(mol: Chem.Mol, stated: Chem.Mol, canonical: str, smiles: str, where: str) -> str:
    """The SMILES to send for a source text: RDKit's canonical text, or its all-hydrogens-explicit spelling.

    TCKDB's dative-bond rules (:func:`tckdb_schemas.chemistry.smiles_reading.acceptor_hydrogen_loss` and
    :func:`~tckdb_schemas.chemistry.smiles_reading.hydrogen_donor_charges`, the functions TCKDB's own refusals are
    built on) are checked in three places.

    * **The source text.** ``species_smiles_dative_acceptor_hydrogens`` is TCKDB's rule for a depositor's text:
      an unbracketed acceptor that reads with another number of hydrogens than it has without the bond (``N->B``,
      ``C->O``) is refused here, naming the source. A bracketed acceptor (``N->[BH2]``) passes.
    * **The text sent.** TCKDB runs the same rule on the SMILES it receives, and RDKit writes a bracketed acceptor
      without brackets (``N->[BH2]`` as ``B<-N``), which TCKDB would refuse though the source was fine. When the
      canonical text would trip the rule, the same molecule is sent in RDKit's all-hydrogens-explicit spelling
      (``[BH2]<-[NH3]``). Every other species keeps the canonical text. The spelling is accepted only when it reads
      back as the molecule stated and as the same canonical text, and passes TCKDB's text rules and both dative
      rules; otherwise the species is refused.
    * **The donor.** ``species_smiles_hydrogen_dative_donor`` (a hydrogen with charge 0 or above that donates a
      dative bond) is checked on the text sent, where RDKit has kept the hydrogen as an atom.

    The identity key and the idempotency keys read the molecule, not the spelling (see ``tests/test_dative_acceptor.py``).
    """
    sent = Chem.MolFromSmiles(canonical)
    if sent is None:
        return canonical
    donors = hydrogen_donor_charges(sent)
    if donors:
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)}, written by RDKit as {ascii(canonical)}, has a dative bond donated by "
            f"a hydrogen atom with charge {donors[0]}, which has no lone pair to donate, and TCKDB refuses such a "
            "SMILES (species_smiles_hydrogen_dative_donor). The species is not sent."
        )
    loss = acceptor_hydrogen_loss(mol)
    if loss is not None:
        element, have, without = loss
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)} ends a dative bond on an unbracketed {element} atom that reads with "
            f"{have} {'hydrogen' if have == 1 else 'hydrogens'} where it has {without} without the bond, and "
            "TCKDB refuses such a SMILES (species_smiles_dative_acceptor_hydrogens). Write the acceptor in "
            "brackets with the hydrogen count it has. The species is not sent."
        )
    if acceptor_hydrogen_loss(sent) is None:
        return canonical
    explicit = Chem.MolToSmiles(mol, allHsExplicit=True)
    reason = _why_not_sendable(explicit, stated, canonical, where)
    if reason is not None:
        raise StructureValueError(
            f"{where}: SMILES {ascii(smiles)} is written by RDKit as {ascii(canonical)}, which TCKDB refuses "
            "(species_smiles_dative_acceptor_hydrogens: RDKit writes the acceptor without brackets), and the "
            f"spelling with every hydrogen explicit, {ascii(explicit)}, {reason}. The species is not sent."
        )
    return explicit


def _why_not_sendable(explicit: str, stated: Chem.Mol, canonical: str, where: str) -> str | None:
    """Why the all-hydrogens-explicit spelling cannot be sent in place of ``canonical``, or ``None`` when it can."""
    try:
        _check_tckdb_text(explicit, where)
        _check_same_molecule(stated, explicit, where, "the explicit spelling")
    except StructureValueError as exc:
        return f"is refused here: {exc}"
    again = Chem.MolFromSmiles(explicit)
    if again is None or Chem.MolToSmiles(again) != canonical:
        return "is not the molecule RDKit writes as that text"
    if acceptor_hydrogen_loss(again) is not None or hydrogen_donor_charges(again):
        return "still trips a dative-bond rule of TCKDB"
    return None


@_quiet_rdkit
def _read_smiles(smiles: str, where: str) -> tuple[Chem.Mol, str, int, dict[str, int]]:
    """Parse a SMILES; return the molecule, its canonical SMILES, formal charge and formula.

    Refuses text whose atoms (element, formal charge, isotope, every hydrogen an atom) differ from
    those of the canonical SMILES that would be sent (:func:`_check_same_molecule`). Every SMILES
    the adapter sends passes here.
    """
    _check_smiles_text(smiles, where)
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise StructureValueError(f"{where}: RDKit could not parse SMILES {ascii(smiles)}.")
    try:
        check_no_wildcard_atom(mol)
    except SpeciesSmilesError as exc:
        raise StructureValueError(f"{where}: SMILES {ascii(smiles)} has {exc}; TCKDB refuses such a SMILES.") from None
    canonical = Chem.MolToSmiles(mol)
    _check_tckdb_text(canonical, f"{where} (the SMILES RDKit writes)")
    # RDKit's default parse deletes some bracket hydrogens, and their charge, before it sanitises (``C[H+]`` is
    # read as ``C``). The SMILES sent must be the molecule the text states, hydrogens as written.
    stated = _read_with_hydrogens(smiles)
    if stated is None:
        raise StructureValueError(
            f"{where}: RDKit cannot read SMILES {ascii(smiles)} with its hydrogen atoms kept as written, "
            "so the molecule it states cannot be checked against the one RDKit sends. The species is not sent."
        )
    _check_same_molecule(stated, canonical, where, f"SMILES {ascii(smiles)}")
    sent = _smiles_to_send(mol, stated, canonical, smiles, where)
    _check_tckdb_reads(sent, where)
    return mol, sent, Chem.GetFormalCharge(mol), _formula_from_mol(mol)


def _electron_count(mol: Chem.Mol, charge: int, rdkit_name: str | None = None) -> int:
    """Electrons of ``mol`` (hydrogens included) at the given net charge.

    ``rdkit_name`` guards the RDKit call as in :func:`_formula_from_mol`.
    """
    with _rdkit_call(rdkit_name) if rdkit_name is not None else nullcontext():
        atoms = _atoms_with_hydrogens(mol)
    return sum(number for _symbol, number in atoms) - charge


def _multiplicity_from_token(token: str, where: str) -> int:
    """Read a stated multiplicity: a whole number >= 1 written with ASCII digits."""
    if not re.fullmatch(r"[0-9]+", token) or int(token) < 1:
        raise StructureValueError(f"{where}: multiplicity {ascii(token)} is not a whole number >= 1.")
    return int(token)


def _check_multiplicity(mult: int, *, electrons: int, structure: str, charge: int, where: str) -> None:
    """Refuse a multiplicity that cannot fit the electron count (parity, upper bound)."""
    even = electrons % 2 == 0
    if mult > electrons + 1:
        raise StructureValueError(
            f"{where}: multiplicity {mult} is higher than the electron count of the structure "
            f"{ascii(structure)} at charge {charge} allows."
        )
    if mult < 1 or even != (mult % 2 == 1):
        raise StructureValueError(
            f"{where}: multiplicity {mult} disagrees with the structure {ascii(structure)} "
            f"at charge {charge} ({electrons} electrons need an {'odd' if even else 'even'} multiplicity)."
        )


def _check_charge(charge: int | None, formal_charge: int, smiles: str, where: str) -> None:
    """Refuse a given charge that differs from the formal charge of its SMILES."""
    if charge is not None and charge != formal_charge:
        raise StructureValueError(
            f"{where}: charge {charge} disagrees with the formal charge {formal_charge} of the SMILES "
            f"{ascii(smiles)}; correct whichever is wrong: the charge written in the SMILES or the charge cell."
        )


def species_from_smiles(
    name: str,
    smiles: str,
    charge: int | None = None,
    *,
    multiplicity: int,
    source: str = "csv",
    where: str | None = None,
) -> ResolvedSpecies:
    """Build a :class:`ResolvedSpecies` from a SMILES string and a stated multiplicity.

    The multiplicity is required and is never derived from the structure. The
    charge defaults to the SMILES formal charge; a charge that is given must equal
    it, because a different charge would describe a different species than the
    SMILES writes. The multiplicity is checked against the electron count at the
    charge that is sent. The SMILES may contain only characters of the SMILES
    alphabet. ``multiplicity`` and ``charge`` must be Python ``int`` (a ``bool``, a float, a string
    or a numpy integer is refused). ``where`` names the place the values came from in an error message.

    :raises StructureValueError: (a :class:`ValueError`) for any of the above.
    """
    where = where or f"Species {ascii(name)}"
    for what, value in (("multiplicity", multiplicity), ("charge", charge)):
        if what == "charge" and value is None:
            continue
        if not isinstance(value, int) or isinstance(value, bool):
            raise StructureValueError(f"{where}: {what} {ascii(value)} is not an int.")
    mol, canonical, formal_charge, formula = _read_smiles(smiles, where)
    _check_charge(charge, formal_charge, smiles, where)
    sent_charge = formal_charge
    _check_multiplicity(
        multiplicity,
        electrons=_electron_count(mol, sent_charge),
        structure=smiles,
        charge=sent_charge,
        where=where,
    )
    return ResolvedSpecies(
        name=name,
        smiles=canonical,
        charge=sent_charge,
        multiplicity=multiplicity,
        formula=formula,
        source=source,
    )


# ---------------------------------------------------------------------------
# RMG adjacency-list parsing
# ---------------------------------------------------------------------------

_ATOM_RE = re.compile(
    r"^\s*([0-9]+)\s+"  # index
    r"(?:\*[0-9]+\s+)?"  # optional RMG atom label (*1, *2, ...): a reaction-site mark, no chemistry
    r"([A-Z][a-z]?)\s+"  # element
    r"u(-?[0-9]+)\s+"  # unpaired electrons
    r"p(-?[0-9]+)\s+"  # lone pairs
    r"c([+-]?[0-9]+)"  # formal charge, signed as RMG writes it (c0, c+1, c-1)
    r"(?:\s+i([0-9]+))?"  # optional isotope mass number (i13): carried into the SMILES
    r"((?:\s*\{[0-9]+,\s*[SDTQB]\})*)\s*$"  # bond list, nothing else
)
# Any line that opens like an atom (an index, then something). Such a line is
# an error if the parser above does not accept it, never something to skip. It, the
# surface-site test and the bond-order token read no number, so they keep ``\d``: a line
# with a digit of another script is then a malformed atom line, not an unrecognised one.
_ATOM_LIKE_RE = re.compile(r"^\s*\d+\s+\S")
# The keyword lines RMG's molecule adjacency-list reader accepts besides the
# multiplicity line: ``metal <name>`` and ``facet <name>``.
_KEYWORD_LINE_RE = re.compile(r"^\s*(?:metal|facet)\s+[A-Za-z0-9_]+\s*$")
_BOND_RE = re.compile(r"\{([0-9]+),\s*([SDTQB])\}")
# An atom line whose element field is RMG's surface site, whatever follows.
_SURFACE_ATOM_RE = re.compile(r"^\s*\d+\s+(?:\*\d*\s+)?X(?:\s|$)")
# The order token of each ``{n,order}`` in a bond list, read loosely to name an unread order.
_BOND_ORDER_TOKEN_RE = re.compile(r"\{\s*\d+\s*,\s*([^{}\s]*)\s*\}")


@_quiet_rdkit
def _adjlist_to_species(
    name: str, atom_lines: list[str], stated_multiplicity: int | None = None
) -> ResolvedSpecies:
    """Convert one RMG adjacency-list block into a :class:`ResolvedSpecies`.

    The block's ``multiplicity`` line is used when present. Without it the
    multiplicity is unpaired electrons + 1, the rule the RMG format defines for an
    absent line. Either way it is checked against the electron count.

    RDKit's logging is blocked, and an exception RDKit raises while it builds the structure
    (:func:`_rdkit_call`) is a :class:`StructureValueError` for the block.
    """
    label = f"Species {ascii(name)} (species dictionary)"
    rw = Chem.RWMol()
    idx_map: dict[int, int] = {}
    parsed: list[tuple[int, list[tuple[int, str]]]] = []
    total_u = 0

    for line in atom_lines:
        m = _ATOM_RE.match(line)
        if not m:
            raise StructureValueError(f"{label}: malformed adjacency-list atom line {ascii(line)}.")
        element = m.group(2)
        if element not in _ELEMENT_SYMBOLS:
            raise StructureValueError(
                f"{label}: atom line {ascii(line.strip())} names an element that is not in the periodic table."
            )
        for what, text, bounds in (
            ("number of unpaired electrons", m.group(3), _UNPAIRED_RANGE),
            ("number of lone pairs", m.group(4), _LONE_PAIR_RANGE),
            ("formal charge", m.group(5), _CHARGE_RANGE),
            ("isotope mass number", m.group(6), _ISOTOPE_RANGE),
        ):
            if text is not None and not _number_in_range(text, bounds):
                raise StructureValueError(
                    f"{label}: atom line {ascii(line.strip())}: {what} {ascii(text[:12])} "
                    f"{_out_of_range(text, bounds)}."
                )
        if m.group(6) is not None and int(m.group(6)) == 0:
            raise StructureValueError(
                f"{label}: atom line {ascii(line.strip())} states isotope 0, which RDKit reads as no isotope, "
                "so the atom would be sent unlabelled. The species is not sent."
            )
        idx = int(m.group(1))
        u = int(m.group(3))
        c = int(m.group(5))
        bonds = [(int(a), b) for a, b in _BOND_RE.findall(m.group(7))]
        total_u += u
        if idx in idx_map:
            raise StructureValueError(f"{label}: atom index {idx} is used by more than one atom line.")
        with _rdkit_call(name):
            atom = Chem.Atom(element)
            if m.group(6) is not None:
                # An isotope tag is chemistry (13CH4 is not CH4): keep it in the SMILES.
                atom.SetIsotope(int(m.group(6)))
            atom.SetFormalCharge(c)
            atom.SetNumRadicalElectrons(u)
            atom.SetNoImplicit(True)
            idx_map[idx] = rw.AddAtom(atom)
        parsed.append((idx, bonds))

    # The bond lists must agree, as RMG's own reader requires: every bond is stated by both
    # atoms, with one order, and once per atom. Nothing is resolved by position.
    listed: dict[int, dict[int, str]] = {}
    for idx, bonds in parsed:
        mine: dict[int, str] = {}
        for other, btype in bonds:
            if other not in idx_map or other == idx:
                raise StructureValueError(
                    f"{label}: atom {idx} has a bond to atom {other}, "
                    + ("which is itself." if other == idx else "which no atom line defines.")
                )
            if other in mine:
                raise StructureValueError(f"{label}: atom {idx} lists the bond to atom {other} more than once.")
            mine[other] = btype
        listed[idx] = mine
    for idx, mine in listed.items():
        for other, btype in mine.items():
            back = listed[other].get(idx)
            if back is None:
                raise StructureValueError(
                    f"{label}: atom {idx} lists a bond to atom {other}, "
                    f"but atom {other} does not list a bond to atom {idx}."
                )
            if back != btype:
                raise StructureValueError(
                    f"{label}: atoms {idx} and {other} state the bond differently: "
                    f"atom {idx} lists {{{other},{btype}}}, atom {other} lists {{{idx},{back}}}."
                )
            if idx < other:
                bond_type = _BOND_TYPES[btype]
                with _rdkit_call(name):
                    rw.AddBond(idx_map[idx], idx_map[other], bond_type)

    # Only the calls into RDKit are guarded; the adapter's own counting between them is not.
    with _rdkit_call(name):
        mol = rw.GetMol()
        try:
            Chem.SanitizeMol(mol)
        except ValueError as exc:  # RDKit's sanitisation errors (valence, kekulisation)
            raise StructureValueError(
                f"{label}: RDKit could not sanitise the structure ({_plain(str(exc))})."
            ) from None
        atomic_numbers = [a.GetAtomicNum() for a in mol.GetAtoms()]
        charge = Chem.GetFormalCharge(mol)
    formula = _formula_from_mol(mol, name)  # explicit H already present
    # Drop explicit H to the implicit-count canonical form (matches TCKDB
    # identity), but skip RemoveHs when there is no heavy atom (e.g. the H
    # atom) -- RDKit would only warn and leave it unchanged anyway.
    has_heavy = any(number > 1 for number in atomic_numbers)
    with _rdkit_call(name):
        canonical = Chem.MolToSmiles(Chem.RemoveHs(mol) if has_heavy else mol)
    # The block states numbers (a charge, an isotope) that RDKit writes into the SMILES this adapter sends; TCKDB
    # refuses the text of a few of them (a charge beyond 118, an isotope of more than three digits).
    _check_tckdb_text(canonical, f"{label} (the SMILES RDKit writes)")
    # The charge and the multiplicity sent describe the SMILES sent only when RemoveHs and the writer kept the
    # composition of the built molecule (a charged hydrogen is removed with its charge).
    _check_same_molecule(mol, canonical, label, "the adjacency list")
    _check_tckdb_reads(canonical, label)
    electrons = _electron_count(mol, charge, name)
    if stated_multiplicity is None:
        multiplicity = total_u + 1
        where = f"Species {ascii(name)} (species dictionary)"
    else:
        multiplicity = stated_multiplicity
        where = f"Species {ascii(name)} (multiplicity line in the species dictionary)"
        if multiplicity > total_u + 1:
            raise StructureValueError(
                f"{where}: multiplicity {multiplicity} disagrees with the {total_u} "
                "unpaired electrons the atom lines state."
            )
    _check_multiplicity(
        multiplicity,
        electrons=electrons,
        structure=canonical,
        charge=charge,
        where=where,
    )
    return ResolvedSpecies(
        name=name,
        smiles=canonical,
        charge=charge,
        multiplicity=multiplicity,
        formula=formula,
        source="rmg_dict",
    )


def _block_species(label: str, lines: list[str]) -> ResolvedSpecies:
    """One dictionary block (the lines after its label).

    Raises :class:`StructureValueError` for the first invalid line or value, and for a
    block with no atom line.
    """
    # A surface site is decided on its element field alone, whatever the bond list looks like
    # (RMG writes bond orders this adapter does not read, vdW, H, numbers, on a surface site)
    # and wherever it sits in the block (RMG writes the adsorbate first and X last), so every
    # line is checked before any line is read for anything else.
    for ln in lines:
        if _SURFACE_ATOM_RE.match(ln):
            raise StructureValueError(
                f"Species {ascii(label)} (species dictionary): atom line {ascii(ln.strip())} is a surface "
                "site (element X); surface species are not supported."
            )
    atom_lines = []
    stated: int | None = None
    for ln in lines:
        if _ATOM_RE.match(ln):
            atom_lines.append(ln)
        elif ln.split(None, 1)[0].lower() == "multiplicity":
            where = f"Species {ascii(label)} (multiplicity line in the species dictionary)"
            if stated is not None:
                raise StructureValueError(f"{where}: more than one multiplicity line.")
            tokens = ln.split()[1:]
            if len(tokens) != 1:
                raise StructureValueError(
                    f"{where}: expected 'multiplicity <n>' with one whole number, "
                    f"got {ascii(ln.strip())}."
                )
            stated = _multiplicity_from_token(tokens[0], where)
        elif _KEYWORD_LINE_RE.match(ln):
            # RMG's molecule reader accepts ``metal <name>`` and ``facet <name>``
            # lines beside the atoms. They state no spin and nothing here uses them.
            continue
        elif _ATOM_LIKE_RE.match(ln):
            unread = [t for t in _BOND_ORDER_TOKEN_RE.findall(ln) if t not in _BOND_TYPES]
            if unread:
                order = "is empty" if unread[0] == "" else f"{ascii(unread[0])} is not supported"
                raise StructureValueError(
                    f"Malformed adjacency-list atom line in species {ascii(label)}: {ascii(ln.strip())} "
                    f"(the bond order {order}; the adapter reads S, D, T, Q and B; "
                    "the line is not skipped, because dropping an atom would change the species)."
                )
            raise StructureValueError(
                f"Malformed adjacency-list atom line in species {ascii(label)}: "
                f"{ascii(ln.strip())} (expected 'index element uN pN cN {{bonds}}'; "
                "the line is not skipped, because dropping an atom would change "
                "the species)."
            )
        else:
            raise StructureValueError(
                f"Unrecognised line in species {ascii(label)}: {ascii(ln.strip())} "
                "(expected an atom line, 'multiplicity <n>', 'metal <name>' or "
                "'facet <name>'; the line is not skipped, because it may be a "
                "mistyped multiplicity)."
            )
    if not atom_lines:
        raise StructureValueError(
            f"Species {ascii(label)} (species dictionary): the block has no atom lines "
            "(the lines after the label are the atoms, with an optional 'multiplicity <n>')."
        )
    return _adjlist_to_species(label, atom_lines, stated)


class SpeciesDictionary(dict):
    """The map :func:`parse_species_dictionary` returns: label -> species or problem.

    :ivar unchecked_blocks: How many blocks were skipped, unvalidated, because their
        label was not in the ``names`` the parser was given. Always 0 for a parse
        without ``names``. A skipped block is neither a species nor a problem, and
        its label is not in the map.
    :ivar unchecked_labels: The labels of those blocks (a label repeated among them is
        listed once). :class:`IdentityResolver` reports a name in this set as a problem
        instead of resolving it from a lower-priority source, because the dictionary
        has a block for it that nobody checked.
    """

    unchecked_blocks: int = 0
    unchecked_labels: frozenset[str] = frozenset()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._unchecked_lines: dict[str, int] = {}  # label -> the line its first skipped block starts on

    def _skip(self, label: str, line: int) -> None:
        self.unchecked_blocks += 1
        self.unchecked_labels = self.unchecked_labels | {label}
        self._unchecked_lines.setdefault(label, line)


@dataclass(frozen=True)
class _DictBlock:
    """One blank-line-separated block of a species dictionary."""

    label: str | None  # the label line; None when the block has no label line
    lines: tuple[str, ...]  # the lines after the label (every line when there is no label)
    position: int  # the line the block starts on


def _split_dictionary(text: str) -> list[_DictBlock]:
    """Split a species dictionary into blocks, without reading the atoms.

    Blocks are separated by blank lines; pure comment lines are dropped. A block whose
    first line is an atom line or a ``multiplicity`` line has no label line.
    """
    blocks: list[_DictBlock] = []

    def flush(block_lines: list[str], position: int) -> None:
        lines = [ln for ln in block_lines if ln.strip()]
        if not lines:
            return
        first = lines[0].strip()
        if _ATOM_LIKE_RE.match(first) or first.split(None, 1)[0].lower() == "multiplicity":
            blocks.append(_DictBlock(None, tuple(lines), position))
        else:
            blocks.append(_DictBlock(first, tuple(lines[1:]), position))

    block: list[str] = []
    start = 0
    for line_no, raw in enumerate(text.removeprefix(_BOM).splitlines(), start=1):
        if raw.strip() == "":
            flush(block, start)
            block = []
        else:
            if raw.lstrip().startswith(("//", "#")):  # a pure comment line
                continue
            if not block:
                start = line_no
            block.append(raw)
    flush(block, start)
    return blocks


def parse_species_dictionary(
    text: str, problems: list[StructureProblem] | None = None, *, names: Collection[str] | None = None
) -> SpeciesDictionary:
    """Parse an RMG ``species_dictionary.txt`` into name -> ResolvedSpecies.

    Blocks are separated by blank lines. The first non-atom line of a block is
    the species label. An optional ``multiplicity N`` line is used when present:
    it must be one whole number >= 1, fit the electron count and not exceed the
    summed unpaired electrons + 1. When it is absent the format's rule applies
    (unpaired electrons + 1). Every other line after the label must be an atom
    line or a ``metal``/``facet`` keyword line; anything else is refused, so a
    mistyped multiplicity line cannot be dropped. A block with no label line is
    refused, and so is a block with a label and no atom line (a name the mechanism
    uses never falls through to a lower source). A surface site (RMG's element
    ``X``) is refused wherever it sits in the block: surface species are not supported.
    The bond lists of a block must agree: each bond is listed by both atoms, with one
    order, once per atom, and each atom index is used once.

    One invalid block does not stop the others from being checked (the first invalid
    line or value in a block is the one reported for it).

    :param problems: ``None`` (the default): when any block is invalid, raise one
        :class:`IdentityResolutionError` listing every invalid block, and return
        nothing. A list: append each invalid block to it as a
        :class:`StructureProblem` and return the map, in which a label with an
        invalid block maps to that problem, never to a usable species. The caller
        must report the list (the CLI hands it to the resolver).
    :param names: ``None`` (the default): every block is checked, whether or not any
        mechanism uses it. A collection of labels: only the blocks with those labels
        are checked and can produce problems (a label repeated among them is a
        problem); every other block is skipped unread, is counted in
        :attr:`SpeciesDictionary.unchecked_blocks` (once per block) and does not
        appear in the map (its label is in :attr:`SpeciesDictionary.unchecked_labels`, and a
        resolver reports that name as a problem rather than resolve it elsewhere). A block with no
        label line cannot be tied to a name, so it is a problem whatever ``names`` is.
        :func:`dictionary_labels_in_use` gives the labels a mechanism can use.
    """
    resolved = SpeciesDictionary()
    found: list[StructureProblem] = []
    starts: dict[str, list[int]] = {}  # label -> the lines its checked blocks start on

    for block in _split_dictionary(text):
        label = block.label
        if label is None:
            found.append(
                StructureProblem(
                    None,
                    "rmg_dict",
                    f"Species dictionary line {block.position}: the block has no label line "
                    f"(its first line is {ascii(block.lines[0].strip())}); "
                    "the first line of a block is the species label.",
                    block.position,
                )
            )
            continue
        if names is not None and label not in names:
            resolved._skip(label, block.position)
            continue
        try:
            species = _block_species(label, list(block.lines))
        except StructureValueError as exc:
            problem = StructureProblem(
                label, "rmg_dict", f"Species dictionary line {block.position}: {exc}", block.position
            )
            found.append(problem)
            resolved[label] = problem
            starts.setdefault(label, []).append(block.position)
            continue
        resolved[label] = species
        starts.setdefault(label, []).append(block.position)
    # A label that names more than one block is ambiguous, whichever block would win and
    # whether or not the blocks are identical: none of them is usable, and it is one problem.
    for label, lines_of in starts.items():
        if len(lines_of) > 1:
            listing = ", ".join(str(n) for n in lines_of[:-1]) + f" and {lines_of[-1]}"
            problem = StructureProblem(
                label,
                "rmg_dict",
                f"Species dictionary line {lines_of[0]}: Species {ascii(label)} is the label of "
                f"{len(lines_of)} blocks in the species dictionary (blocks at lines {listing}); keep one block.",
                lines_of[0],
            )
            found.append(problem)
            resolved[label] = problem
    _hand_over(found, problems)
    return resolved


def _reaction_species_names(mech: Mechanism) -> set[str]:
    """The names the reactions use: reactants, products, efficiency lists and fall-off colliders."""
    names: set[str] = set()
    for rxn in mech.reactions:
        names.update(rxn.reactant_names)
        names.update(rxn.product_names)
        names.update(rxn.efficiencies.keys())
        if rxn.falloff_collider and rxn.falloff_collider.upper() != "M":
            names.add(rxn.falloff_collider)
    return names


def dictionary_labels_in_use(mech: Mechanism, csv_map: Mapping[str, object] | None = None) -> set[str]:
    """The dictionary labels a mechanism can use: the species it names (declared in SPECIES or
    used in a reaction, an efficiency list or as a fall-off collider) that the species map has
    no row for.

    A species-map row, valid or not, wins its name by priority and does not fall through to the
    dictionary, so a dictionary block under a mapped name is not used. Pass the result as
    ``names`` to :func:`parse_species_dictionary`.
    """
    names = {s.name for s in mech.species} | _reaction_species_names(mech)
    return names - set(csv_map or ())


# ---------------------------------------------------------------------------
# CSV / inline-comment maps
# ---------------------------------------------------------------------------


def _hand_over(found: list[StructureProblem], problems: list[StructureProblem] | None) -> None:
    """With no list, raise one error holding every problem found; with a list, append to it."""
    if problems is not None:
        problems.extend(found)
    elif found:
        raise IdentityResolutionError(problems=found)


def _pseudo_row(name: str, cells: list[str], charge: int | None, line_no: int, where: str) -> ResolvedSpecies:
    """A species-map row with no SMILES: a pseudo species whose charge and multiplicity the row states."""
    stated = len(cells) > 3 and cells[3]
    multiplicity = _multiplicity_from_token(cells[3], where) if stated else None
    if charge is None or multiplicity is None:
        raise StructureValueError(
            f"{where}: a row with no SMILES is a pseudo species and must state its charge and multiplicity "
            "(name,,charge,multiplicity)."
        )
    return ResolvedSpecies(
        name=name,
        smiles=name,
        charge=charge,
        multiplicity=multiplicity,
        formula={},
        source="csv",
        molecule_kind="pseudo",
        row=line_no,
    )


def _csv_row(
    name: str, cells: list[str], line_no: int, raw: str, allow_pseudo: bool
) -> ResolvedSpecies | MissingMultiplicity:
    """One species-map row; raises :class:`StructureValueError` for the first invalid value."""
    where = f"Species {ascii(name)} (species-map row {line_no})"
    no_smiles = len(cells) < 2 or not cells[1]
    if no_smiles and not allow_pseudo and not (len(cells) > 3 and cells[2] and cells[3]):
        # Without --allow-pseudo a row that states no SMILES and not both values is a row with a
        # SMILES missing, not a pseudo species: it keeps its message.
        raise StructureValueError(f"Species-map row {line_no} needs at least name,smiles: {ascii(raw)}")
    for position, cell in enumerate(cells[4:], start=5):
        if cell:
            raise StructureValueError(
                f"{where}: cell {position} is not empty ({ascii(cell)}); "
                "a row has four cells, name,smiles,charge,multiplicity, and only trailing empty cells may follow."
            )
    charge = None
    if len(cells) > 2 and cells[2]:
        if not re.fullmatch(r"[+-]?[0-9]+", cells[2]):
            raise StructureValueError(f"{where}: charge {ascii(cells[2])} is not a whole number.")
        charge = int(cells[2])
    if no_smiles:
        return _pseudo_row(name, cells, charge, line_no, where)
    smiles = cells[1]
    if len(cells) > 3 and cells[3]:
        return species_from_smiles(
            name,
            smiles,
            charge,
            multiplicity=_multiplicity_from_token(cells[3], where),
            source="csv",
            where=where,
        )
    # An unparsable SMILES or a charge that disagrees with it is a broken file, not a missing value.
    _mol, _canonical, formal_charge, _formula = _read_smiles(smiles, where)
    _check_charge(charge, formal_charge, smiles, where)
    return MissingMultiplicity(name, "csv", line_no)


def parse_species_map_csv(
    text: str, problems: list[StructureProblem] | None = None, *, allow_pseudo: bool = False
) -> dict[str, ResolvedSpecies | MissingMultiplicity | StructureProblem]:
    """Parse a ``name,smiles,charge,multiplicity`` CSV map (charge may be empty).

    Blank lines and ``#``-comment lines are skipped; an optional header row
    whose first two cells are ``name`` and ``smiles`` (case-insensitive) is
    ignored, whatever cells follow. A non-empty cell after the fourth is refused
    (trailing empty cells are accepted). A row whose
    fourth cell is empty or absent maps to a :class:`MissingMultiplicity`; it is
    refused only if the mechanism resolves that name through the map. A stated
    multiplicity is checked here, on any row: a whole number >= 1 whose parity
    fits the electron count at the charge that is sent and does not exceed the
    electron count + 1. A charge that is given must equal the formal charge of
    the SMILES. A second row for a name is refused.

    A row whose SMILES cell is empty declares a pseudo species (``name,,charge,multiplicity``):
    it must state a whole-number charge and a whole-number multiplicity >= 1, which are checked
    for those two properties only (there is no structure to compare them with). A row with no
    SMILES and no charge or no multiplicity is refused. Whether the run may use a pseudo species
    is the resolver's decision (``allow_pseudo``).

    :param allow_pseudo: ``True`` when the run permits pseudo species: a row with no SMILES and
        a charge or multiplicity missing is then refused with the pseudo-species message. ``False``
        (the default): such a row is a row with its SMILES missing and gets the message "needs at
        least name,smiles". A row that states both values is a pseudo row either way.

    Every row is checked, whether or not the mechanism uses it, and one invalid
    row does not stop the others from being checked (the first invalid value in
    a row is the one reported for it).

    :param problems: ``None`` (the default): when any row is invalid, raise one
        :class:`IdentityResolutionError` listing every invalid row, and return
        nothing. A list: append each invalid row to it as a
        :class:`StructureProblem` and return the map, in which a name with an
        invalid row maps to that problem, never to a usable species. The caller
        must report the list (the CLI hands it to the resolver).
    """
    text = text.removeprefix(_BOM)
    resolved: dict[str, ResolvedSpecies | MissingMultiplicity | StructureProblem] = {}
    rows: dict[str, int] = {}
    found: list[StructureProblem] = []

    def record(name: str | None, line_no: int, message: str) -> None:
        problem = StructureProblem(name, "csv", message, line_no)
        found.append(problem)
        if name is not None:
            resolved[name] = problem

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split(",")]
        # Skip an optional header row (``name,smiles,...``) wherever it appears
        # (a leading ``#`` comment can push it past line 1).
        if cells[0].lower() == "name" and len(cells) > 1 and cells[1].lower() == "smiles":
            continue
        name = cells[0]
        if not name:
            record(None, line_no, f"Species-map row {line_no} needs at least name,smiles: {ascii(raw)}")
            continue
        if name in rows:
            record(
                name,
                line_no,
                f"Species {ascii(name)} is mapped twice in the species map (rows {rows[name]} and {line_no}); "
                "keep one row.",
            )
            continue
        rows[name] = line_no
        try:
            resolved[name] = _csv_row(name, cells, line_no, raw, allow_pseudo)
        except StructureValueError as exc:
            record(name, line_no, str(exc))
    _hand_over(found, problems)
    return resolved


# The key is a whole token (``CANONICAL_SMILES=`` is not it), like ``MULT=``.
_COMMENT_SMILES_RE = re.compile(r"(?<![\w])SMILES\s*[:=]\s*(\S+)", re.IGNORECASE)
# ``MULT=<m>``: the spin multiplicity a TCKDB CHEMKIN export writes on every
# species comment, so a structure shared by two spin states stays two species.
# The key is a whole token (``STEREO_MULT=`` is not it) and case-insensitive,
# like ``SMILES=``. The value is read as a token and validated below.
_COMMENT_MULT_RE = re.compile(r"(?<![\w])MULT\s*=\s*(\S+)", re.IGNORECASE)


def _comment_identity(decl: SpeciesDecl) -> ResolvedSpecies | MissingMultiplicity | None:
    if not decl.comment:
        return None
    smiles_tokens = _COMMENT_SMILES_RE.findall(decl.comment)
    if not smiles_tokens:
        return None
    where = f"Species {ascii(decl.name)} (structure comment)"
    mult_where = f"Species {ascii(decl.name)} (MULT= in the structure comment)"
    # Two statements of one key cannot both be sent, and picking by position
    # would be a guess.
    if len(smiles_tokens) > 1:
        raise StructureValueError(f"{where}: more than one SMILES= token; keep one.")
    mult_tokens = _COMMENT_MULT_RE.findall(decl.comment)
    if len(mult_tokens) > 1:
        raise StructureValueError(f"{mult_where}: more than one MULT= token; keep one.")
    smiles = smiles_tokens[0]
    if not mult_tokens:
        _read_smiles(smiles, where)  # an unparsable SMILES is still an error
        return MissingMultiplicity(decl.name, "comment")
    return species_from_smiles(
        decl.name,
        smiles,
        multiplicity=_multiplicity_from_token(mult_tokens[0], mult_where),
        source="comment",
        where=where,
    )


def _from_inline_comment(decl: SpeciesDecl) -> ResolvedSpecies | MissingMultiplicity | StructureProblem | None:
    """The identity a SPECIES comment states, a :class:`StructureProblem` when it states
    something invalid, or ``None`` when it states no structure."""
    try:
        return _comment_identity(decl)
    except StructureValueError as exc:
        return StructureProblem(decl.name, "comment", str(exc))


# What a ResolvedSpecies.source is called in a message about a contradicting MULT=.
_SOURCE_PHRASE = {
    "csv": "the species map",
    "rmg_dict": "the species dictionary",
    "bath_gas": "the built-in bath-gas table",
}


def _lone_mult_problem(
    decl: SpeciesDecl, found: ResolvedSpecies | MissingMultiplicity | StructureProblem | None
) -> StructureProblem | None:
    """A problem for a ``MULT=`` the species' comment states without ``SMILES=``, or ``None``.

    Such a value resolves nothing by itself, so it matters only beside a source that does
    resolve the species (the species map, the dictionary or the bath-gas table): there it must
    be a valid whole number and equal that source's multiplicity. When no source resolved the
    species, the value is ignored in any form and the species is unmapped. A pseudo species the
    species map declares is a source like another: the value is compared with its stated
    multiplicity. An entry that carries no multiplicity to
    compare (a species-map row with none, an invalid entry) is not compared; the species is
    reported for that already.
    """
    comment = decl.comment
    if not comment or _COMMENT_SMILES_RE.search(comment):
        return None
    tokens = _COMMENT_MULT_RE.findall(comment)
    if not tokens or not isinstance(found, ResolvedSpecies) or found.source not in _SOURCE_PHRASE:
        return None
    where = f"Species {ascii(decl.name)} (MULT= in the structure comment)"
    try:
        if len(tokens) > 1:
            raise StructureValueError(f"{where}: more than one MULT= token; keep one.")
        stated = _multiplicity_from_token(tokens[0], where)
    except StructureValueError as exc:
        return StructureProblem(decl.name, "comment", str(exc))
    if stated == found.multiplicity:
        return None
    return StructureProblem(
        decl.name,
        "comment",
        f"{where}: MULT={stated} contradicts multiplicity {found.multiplicity}, "
        f"which {_SOURCE_PHRASE[found.source]} states for the species.",
    )


def _bath_gas(name: str) -> ResolvedSpecies | None:
    entry = _BATH_GASES.get(name.upper())
    if entry is None:
        return None
    smiles, multiplicity = entry
    return species_from_smiles(name, smiles, multiplicity=multiplicity, source="bath_gas")


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------


@dataclass
class IdentityResolver:
    """Resolves CHEMKIN names to identities across the accepted sources.

    Later-added sources have *lower* priority: CSV map first, then the RMG
    dictionary, then inline comments, then the built-in bath-gas table.

    ``problems`` is the list the two parsers collected (see
    :func:`parse_species_map_csv`); :meth:`resolve_mechanism` reports all of it,
    for every row and every block the parsers checked, used or not. Without it, a
    map entry that is a :class:`StructureProblem` still stops the resolution of the
    species that uses it, but an invalid entry the mechanism never uses is not reported.

    A name the dictionary has a skipped block for (``rmg_dict.unchecked_labels``, see
    :class:`SpeciesDictionary`) and the species map has no row for is a problem, not a name
    to resolve from a comment or the bath-gas table.

    ``allow_pseudo`` permits the species-map rows that declare a pseudo species (a row with no
    SMILES and a stated charge and multiplicity). It resolves no name by itself: a name with no
    row stays unmapped.
    """

    csv_map: dict[str, ResolvedSpecies | MissingMultiplicity | StructureProblem] = field(
        default_factory=dict
    )
    rmg_dict: dict[str, ResolvedSpecies | StructureProblem] = field(default_factory=dict)
    allow_pseudo: bool = False
    problems: list[StructureProblem] = field(default_factory=list)

    def _lookup(
        self, decl: SpeciesDecl
    ) -> ResolvedSpecies | MissingMultiplicity | StructureProblem | None:
        """The first source that knows the name; a source that names it without a
        multiplicity, or with an invalid entry, is returned as a marker, never
        passed over for a later source. A ``MULT=`` in the species' comment that
        has no ``SMILES=`` beside it is checked against what the source states
        (:func:`_lone_mult_problem`); it never resolves a species on its own."""
        found = self._lookup_source(decl)
        return _lone_mult_problem(decl, found) or found

    def _lookup_source(
        self, decl: SpeciesDecl
    ) -> ResolvedSpecies | MissingMultiplicity | StructureProblem | None:
        name = decl.name
        if name in self.csv_map:
            row = self.csv_map[name]
            if isinstance(row, ResolvedSpecies) and row.molecule_kind == "pseudo" and not self.allow_pseudo:
                return StructureProblem(
                    name,
                    "csv",
                    f"Species {ascii(name)} (species-map row {row.row}): a row with no SMILES declares a "
                    "pseudo species, which is used only with --allow-pseudo.",
                    row.row,
                )
            return row
        if name in self.rmg_dict:
            return self.rmg_dict[name]
        if name in getattr(self.rmg_dict, "unchecked_labels", ()):
            # The dictionary has a block for this name that parse_species_dictionary skipped
            # (the name was not in its ``names``): that block is unchecked, so the name must not
            # fall through to a comment or the bath-gas table.
            line = self.rmg_dict._unchecked_lines.get(name)
            return StructureProblem(
                name,
                "rmg_dict",
                f"Species dictionary line {line}: Species {ascii(name)} has a block in the species "
                "dictionary that was not checked; parse the dictionary with this name in names.",
                line,
            )
        from_comment = _from_inline_comment(decl)
        if from_comment is not None:
            return from_comment
        bath = _bath_gas(name)
        if bath is not None:
            return bath
        return None

    def resolve_one(self, decl: SpeciesDecl) -> ResolvedSpecies | None:
        found = self._lookup(decl)
        if isinstance(found, MissingMultiplicity):
            raise IdentityResolutionError(missing_multiplicity=[found])
        if isinstance(found, StructureProblem):
            raise IdentityResolutionError(problems=[found])
        return found

    def resolve_mechanism(self, mech: Mechanism) -> dict[str, ResolvedSpecies]:
        """Resolve every SPECIES name, or raise one :class:`IdentityResolutionError`.

        The error carries every problem in the structure inputs at once: the
        collected problems of the species map and the dictionary (``problems``),
        the invalid structure comments of the species this mechanism resolves
        through a comment, the species whose multiplicity is not stated, the
        unmapped species, and the formula mismatches of the species that did
        resolve (spec section 5: each resolved structure's formula is cross-checked
        against the NASA thermo composition).
        """
        resolved: dict[str, ResolvedSpecies] = {}
        unmapped: list[str] = []
        missing: list[MissingMultiplicity] = []
        problems: list[StructureProblem] = list(self.problems)

        # The parser refuses a reaction that names an undeclared species, so a mechanism it returns adds
        # nothing here. A Mechanism built another way may, and its extra names are resolved too: they
        # are seeded as declarations.
        decls: dict[str, SpeciesDecl] = {s.name: s for s in mech.species}
        for name in _reaction_species_names(mech):
            decls.setdefault(name, SpeciesDecl(name=name))

        for name, decl in decls.items():
            res = self._lookup(decl)
            if res is None:
                unmapped.append(name)
            elif isinstance(res, MissingMultiplicity):
                missing.append(res)
            elif isinstance(res, StructureProblem):
                problems.append(res)  # the error drops a problem it already has
            else:
                resolved[name] = res

        mismatches = _formula_cross_check(resolved, mech.thermo)
        charge_mismatches = _charge_cross_check(resolved, mech.thermo)
        if unmapped or missing or problems or mismatches or charge_mismatches:
            raise IdentityResolutionError(
                unmapped=unmapped,
                mismatches=mismatches,
                charge_mismatches=charge_mismatches,
                missing_multiplicity=missing,
                problems=problems,
                pseudo_allowed=self.allow_pseudo,
                pseudo_species={n for n, sp in resolved.items() if sp.molecule_kind == "pseudo"},
            )

        return resolved


def _fmt_formula(counts: dict[str, int]) -> str:
    return "".join(f"{sym}{counts[sym]}" for sym in sorted(counts))


def _formula_cross_check(
    resolved: dict[str, ResolvedSpecies],
    thermo: dict[str, ThermoEntry],
) -> dict[str, tuple[str, str]]:
    """Return name -> (resolved_formula, thermo_formula) for any mismatch.

    The electron count of an ion's card (``E``, negative for a cation) is not an atom: it is set
    aside here and compared with the charge by :func:`_charge_cross_check`. A pseudo species has no
    structure, so its card is compared whole (its formula is empty and any composition is a mismatch).
    """
    mismatches: dict[str, tuple[str, str]] = {}
    for name, species in resolved.items():
        entry = thermo.get(name)
        if entry is None or not entry.composition:
            continue
        res_norm = {k: v for k, v in species.formula.items() if v}
        thm_norm = {k.upper(): v for k, v in entry.composition.items() if v}
        if species.molecule_kind != "pseudo":
            thm_norm.pop("E", None)
        # Ignore elements the thermo card zero-pads (e.g. trailing E/0).
        if res_norm != thm_norm:
            mismatches[name] = (_fmt_formula(res_norm), _fmt_formula(thm_norm))
    return mismatches


def _charge_cross_check(
    resolved: dict[str, ResolvedSpecies],
    thermo: dict[str, ThermoEntry],
) -> dict[str, tuple[int, int]]:
    """Return name -> (structure_charge, card_electrons) where a card's electron count disagrees.

    A card states a charge only when it writes a non-zero ``E``: the charge is minus that count
    (``E  -1`` is +1, ``E   1`` is -1). A charged species whose card writes no ``E`` is not
    compared, and neither is a pseudo species (it has no structure).
    """
    mismatches: dict[str, tuple[int, int]] = {}
    for name, species in resolved.items():
        entry = thermo.get(name)
        if entry is None or species.molecule_kind == "pseudo":
            continue
        electrons = sum(v for k, v in entry.composition.items() if k.upper() == "E")
        if electrons and species.charge != -electrons:
            mismatches[name] = (species.charge, electrons)
    return mismatches
