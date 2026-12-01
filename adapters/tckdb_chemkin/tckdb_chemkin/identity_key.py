"""The species identity key TCKDB computes, replicated to say which CHEMKIN names TCKDB stores as one species.

TCKDB does not key a species on the drawing it receives. It keys it on the FixedH InChI of a bond-free skeleton of the
drawing, plus the charge and the multiplicity, so two drawings of one delocalised molecule (a radical written with the
unpaired electron on either end, an ion written with the charge on either atom) are one species. The rule exists only
in TCKDB's backend (``app/chemistry/identity_key.py`` and ``app/chemistry/species.py``; ``tckdb-schemas`` ships none
of it), so this module replicates it. The SMILES text the backend refuses before RDKit reads it
(``tckdb_schemas.species_smiles``, which the pinned ``tckdb-schemas`` does not ship yet) is copied here too, so a
drawing TCKDB refuses has no key. Each step names the backend function it mirrors, and
``tests/test_identity_key.py`` checks the replica against a table of keys the backend produced and, when
``TCKDB_BACKEND_PATH`` is set, against the backend function itself.

The replica is used for two things only: the report of CHEMKIN names that land on one TCKDB species
(:func:`one_species_warnings`), and the idempotency keys (:mod:`tckdb_chemkin.uploader`). It never changes a payload:
each species is still sent with the SMILES the structure source gave. A disagreement between this replica and the
server cannot corrupt a deposit; the worst it can do is make the advisory line wrong.

Isotopes and stereo do not enter the key. Tautomers and proton sites stay apart. A drawing TCKDB refuses (text outside
its SMILES rules, a wildcard atom, an isotope that does not exist) has no key, and neither has a structure InChI
cannot encode (the backend falls back to a display-form SMILES it computes with its resonance enumerator, which this
module does not replicate) or a pseudo species.

RDKit is confined to this module and :mod:`tckdb_chemkin.identity`.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator, Mapping

from rdkit import Chem, rdBase

from .identity import ResolvedSpecies

#: The TCKDB commit whose ``identity_key.py`` this module mirrors.
TCKDB_COMMIT = "bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be"

# The SMILES text rules below mirror ``tckdb_schemas.species_smiles`` at the commit above, with its default flags
# (no wildcard, no label). The backend's ``drawn_identity_mol_from_smiles`` runs ``check_species_smiles`` before
# RDKit reads the text and ``check_no_wildcard_atom`` on the parsed molecule.

#: The SMILES symbols RDKit gives a species meaning (mirrors ``_ALPHABET``).
_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789[]()=#$:/\\.+-@%*<>")
#: No nuclide has a mass number above 300, and three digits cannot reach RDKit's 16-bit wrap.
_MAX_ISOTOPE_DIGITS = 3
#: No atom loses more electrons than its atomic number (118 at most).
_MAX_CHARGE = 118
#: A bracket atom holds at most a few hydrogens; three digits reach RDKit's 8-bit wrap.
_MAX_HYDROGEN_COUNT = 99
_HYDROGENS = re.compile(r"H(\d+)")
_ATOMIC_NUMBER_ZERO = re.compile(r"#0+(?!\d)")


def _bracket_bodies(value: str) -> Iterator[tuple[int, str]]:
    """Yield ``(offset, body)`` for each ``[...]`` atom in one left-to-right pass (mirrors ``_bracket_bodies``)."""
    position = 0
    while (opening := value.find("[", position)) >= 0:
        closing = value.find("]", opening + 1)
        if closing < 0:
            return
        yield opening + 1, value[opening + 1 : closing]
        position = closing + 1


def _written_charge(body: str) -> tuple[int, int] | None:
    """``(magnitude, offset)`` of the charge closing a bracket body (mirrors ``_written_charge``)."""
    head, colon, atom_class = body.rpartition(":")
    if colon and atom_class.isdigit():
        body = head
    end = len(body)
    digits = end
    while digits and body[digits - 1].isdigit():
        digits -= 1
    if digits < end:
        if digits and body[digits - 1] in "+-":
            return int(body[digits:]), digits - 1
        return None
    signs = end
    while signs and body[signs - 1] in "+-":
        signs -= 1
    return (end - signs, signs) if signs < end else None


def _refuse(problem: str, position: int) -> ValueError:
    return ValueError(f"The SMILES cannot name a species ({problem.replace('_', ' ')} at position {position}).")


def _check_species_smiles(text: str) -> str:
    """Return ``text``, or raise ``ValueError`` when TCKDB refuses it before RDKit reads it.

    Mirrors ``check_species_smiles`` of ``tckdb_schemas.species_smiles`` with its default flags: whitespace, a
    character outside the SMILES alphabet, a wildcard (``*`` or atomic number 0), an isotope of more than three digits,
    more than 99 hydrogens and a charge above 118 in magnitude.
    """
    for index, char in enumerate(text):
        if char.isspace():
            raise _refuse("whitespace", index)
        if char == "*":
            raise _refuse("wildcard_atom", index)
        if char not in _ALPHABET:
            raise _refuse("outside_alphabet", index)
    for start, body in _bracket_bodies(text):
        digits = len(body) - len(body.lstrip("0123456789"))
        if digits > _MAX_ISOTOPE_DIGITS:
            raise _refuse("isotope_out_of_range", start)
        zero = _ATOMIC_NUMBER_ZERO.search(body)
        if zero:
            raise _refuse("wildcard_atom", start + zero.start())
        for hydrogens in _HYDROGENS.finditer(body):
            if int(hydrogens.group(1)) > _MAX_HYDROGEN_COUNT:
                raise _refuse("hydrogen_count_out_of_range", start + hydrogens.start(1))
        charge = _written_charge(body)
        if charge and charge[0] > _MAX_CHARGE:
            raise _refuse("charge_out_of_range", start + charge[1])
    return text


def _check_no_wildcard_atom(mol: Chem.Mol) -> None:
    """Refuse a parsed molecule holding an atom of atomic number 0, whatever spelling made it.

    Mirrors ``check_no_wildcard_atom`` of ``tckdb_schemas.species_smiles``.
    """
    if any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms()):
        raise _refuse("wildcard_atom", 0)


# Mirrors ``_OPTIONS`` of the backend's identity_key: /RecMet keeps a metal bonded, so linkage isomers differ.
_INCHI_OPTIONS = "/FixedH /SNon /RecMet"

# Mirrors ``_REMOVE_HS`` of the backend's stereo module.
_REMOVE_HS = Chem.RemoveHsParameters()
_REMOVE_HS.removeDefiningBondStereo = True


def _dative_n_oxides_as_charges(mol: Chem.Mol) -> Chem.Mol:
    """Rewrite each dative N->O bond as a single bond with N+ and O-.

    Mirrors ``_dative_n_oxides_as_charges`` of the backend's species module.
    """
    dative = [
        b.GetIdx()
        for b in mol.GetBonds()
        if b.GetBondType() == Chem.BondType.DATIVE
        and b.GetBeginAtom().GetAtomicNum() == 7
        and b.GetEndAtom().GetAtomicNum() == 8
    ]
    if not dative:
        return mol
    rw = Chem.RWMol(mol)
    for idx in dative:
        bond = rw.GetBondWithIdx(idx)
        bond.SetBondType(Chem.BondType.SINGLE)
        donor, acceptor = bond.GetBeginAtom(), bond.GetEndAtom()
        donor.SetFormalCharge(donor.GetFormalCharge() + 1)
        acceptor.SetFormalCharge(acceptor.GetFormalCharge() - 1)
        acceptor.SetNumRadicalElectrons(0)
        acceptor.SetNoImplicit(True)
    out = rw.GetMol()
    Chem.SanitizeMol(out)
    return out


def _validate_isotope(atom: Chem.Atom) -> None:
    """Refuse an isotope mass number that does not exist for the atom's element.

    Mirrors ``validate_isotope`` of the backend's isotopes module, which ``drawn_identity_mol_from_smiles`` calls
    for every labelled atom: the element must be known to RDKit and RDKit must have a mass for that isotope.
    """
    table = Chem.GetPeriodicTable()
    symbol, mass_number = atom.GetSymbol(), atom.GetIsotope()
    try:
        table.GetMostCommonIsotope(symbol)
        mass = table.GetMassForIsotope(symbol, mass_number)
    except (RuntimeError, ValueError):
        raise ValueError(f"unknown element or isotope {symbol}{mass_number}") from None
    if mass_number < 1 or mass == 0.0:
        raise ValueError(f"{mass_number} is not a known isotope of {symbol}")


def _constitution(smiles: str) -> Chem.Mol:
    """The isotope-free, stereo-free molecule of a drawing, built in the order the backend builds it.

    Mirrors ``identity_key_of_smiles``: ``drawn_identity_mol_from_smiles`` (the text check, the parse, the wildcard
    check, the dative step, atom maps cleared, hydrogens removed, sanitised), ``strip_isotopes`` (every isotope cleared, hydrogens removed, sanitised) and
    ``stereo.constitution_mol`` (stereo removed, hydrogens removed again with ``removeDefiningBondStereo``,
    sanitised). Like the backend, it refuses an isotope that does not exist for its element
    (:func:`_validate_isotope`).
    """
    _check_species_smiles(smiles)
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError("RDKit failed to parse the SMILES")
    _check_no_wildcard_atom(mol)
    drawn = _dative_n_oxides_as_charges(Chem.Mol(mol))
    for atom in drawn.GetAtoms():
        atom.SetAtomMapNum(0)
        if atom.GetIsotope():
            _validate_isotope(atom)
    drawn = Chem.RemoveHs(drawn)
    Chem.SanitizeMol(drawn)

    bare = Chem.Mol(drawn)
    for atom in bare.GetAtoms():
        atom.SetIsotope(0)
    bare = Chem.RemoveHs(bare)
    Chem.SanitizeMol(bare)

    constitution = Chem.Mol(bare)
    Chem.RemoveStereochemistry(constitution)
    constitution = Chem.RemoveHs(constitution, _REMOVE_HS)
    Chem.SanitizeMol(constitution)
    return constitution


def _is_onium(atom: Chem.Atom, table: Chem.PeriodicTable) -> bool:
    """An atom holding more bonds and hydrogens than its neutral valence: its charge is a proton site.

    Mirrors ``_is_onium`` of the backend's identity_key.
    """
    allowed = [v for v in table.GetValenceList(atom.GetAtomicNum()) if v >= 0]
    return bool(allowed) and atom.GetFormalCharge() != 0 and atom.GetDegree() + atom.GetTotalNumHs() > max(allowed)


def _skeleton_inchi(constitution: Chem.Mol) -> str:
    """The FixedH InChI of the bond-free skeleton; ``""`` when InChI cannot encode it.

    Mirrors ``species_identity_key`` of the backend's identity_key: explicit hydrogen counts, no aromatic flags,
    every formal charge cleared except on an onium atom, every bond single, and radicals that fill the valence the
    single bonds leave open.
    """
    skeleton = Chem.RWMol(constitution)
    table = Chem.GetPeriodicTable()
    for atom in skeleton.GetAtoms():
        atom.SetNumExplicitHs(atom.GetTotalNumHs())
        atom.SetNoImplicit(True)
        atom.SetIsAromatic(False)
        if not _is_onium(atom, table):
            atom.SetFormalCharge(0)
    for bond in skeleton.GetBonds():
        bond.SetBondType(Chem.BondType.SINGLE)
        bond.SetIsAromatic(False)
    for atom in skeleton.GetAtoms():
        used = atom.GetDegree() + atom.GetNumExplicitHs()
        allowed = [v for v in table.GetValenceList(atom.GetAtomicNum()) if v >= 0]
        atom.SetNumRadicalElectrons(next((v for v in allowed if v >= used), used) - used)
    with rdBase.BlockLogs():
        return Chem.MolToInchi(skeleton.GetMol(), options=_INCHI_OPTIONS)


@functools.lru_cache(maxsize=None)
def species_identity_key(smiles: str) -> str | None:
    """TCKDB's identity key of a SMILES, or ``None`` when RDKit cannot read it or InChI cannot encode it."""
    try:
        with rdBase.BlockLogs():
            key = _skeleton_inchi(_constitution(smiles))
    except Exception:  # noqa: BLE001 - any failure means this replica has no key for the drawing
        return None
    return key or None


def tckdb_identity(entry: Mapping) -> tuple[str, int, int] | None:
    """The (identity key, charge, multiplicity) TCKDB files a species entry under, or ``None`` when it has none here.

    ``entry`` is a species-entry identity payload. A pseudo species has none (TCKDB reads no structure from it).
    """
    if entry.get("molecule_kind") != "molecule":
        return None
    key = species_identity_key(entry["smiles"])
    if key is None:
        return None
    return key, entry["charge"], entry["multiplicity"]


def key_basis(entry: Mapping) -> str:
    """What names a species in an idempotency key: its identity key, or a prefixed label when it has none.

    A pseudo species is ``pseudo:<label>`` and a molecule without a key is ``smiles:<the SMILES sent>``.
    """
    if entry.get("molecule_kind") == "molecule":
        key = species_identity_key(entry["smiles"])
        if key is not None:
            return key
        return f"smiles:{entry['smiles']}"
    return f"{entry.get('molecule_kind')}:{entry['smiles']}"


def _plain(text: str) -> str:
    """``text`` with any non-ASCII character escaped and a backslash left alone, in no quotes."""
    return text.encode("ascii", "backslashreplace").decode("ascii")


class _Drawing:
    """What a sent SMILES shows about the species entry it falls on.

    TCKDB keeps one entry per species for each stereo descriptor and each isotope pattern (and each electronic
    state, which this adapter never sends). The adapter does not replicate that rule; it reads only what the drawing
    states: which atoms carry a non-standard isotope, whether any stereo mark is written, and the drawing without
    either.
    """

    __slots__ = ("smiles", "isotopes", "marked", "bare")

    def __init__(self, smiles: str):
        self.smiles = smiles
        self.isotopes: tuple = ()
        self.marked = False
        self.bare = smiles
        try:
            mol = Chem.MolFromSmiles(smiles)
            table = Chem.GetPeriodicTable()
            self.isotopes = tuple(
                sorted(
                    (a.GetSymbol(), a.GetIsotope())
                    for a in mol.GetAtoms()
                    if a.GetIsotope() and a.GetIsotope() != int(table.GetMostCommonIsotope(a.GetSymbol()))
                )
            )
            self.marked = any(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for a in mol.GetAtoms()) or any(
                b.GetStereo() != Chem.BondStereo.STEREONONE for b in mol.GetBonds()
            )
            bare = Chem.Mol(mol)
            Chem.RemoveStereochemistry(bare)
            for atom in bare.GetAtoms():
                atom.SetIsotope(0)
            self.bare = Chem.MolToSmiles(Chem.RemoveHs(bare))
        except Exception:  # noqa: BLE001 - a drawing RDKit cannot read here is treated as its own entry
            self.isotopes, self.marked, self.bare = (), True, smiles

    @property
    def plain(self) -> bool:
        """True when the drawing states neither an isotope nor a stereo mark."""
        return not self.isotopes and not self.marked


def _differ_for_sure(one: _Drawing, other: _Drawing) -> bool:
    """True when two drawings certainly fall on different entries of one species.

    That is so when they carry different isotopes, or when both state stereo for the same drawing and the marks differ.
    Anything else is left open: a drawing that states stereo beside one that does not, or two different drawings
    (resonance forms) that carry marks, may or may not be one entry.
    """
    if one.isotopes != other.isotopes:
        return True
    return one.bare == other.bare and one.marked and other.marked and one.smiles != other.smiles


def _names(labels: list[str]) -> str:
    quoted = [ascii(label) for label in labels]
    if len(quoted) == 1:
        return f"{quoted[0]} alone"
    return ", ".join(quoted[:-1]) + f" and {quoted[-1]} together"


def _filing(members: list[ResolvedSpecies]) -> str:
    """The sentence that says where the records of a set of names are filed, by entry."""
    drawings = [_Drawing(m.smiles) for m in members]
    clusters: dict[object, list[int]] = {}
    for index, drawing in enumerate(drawings):
        clusters.setdefault("plain" if drawing.plain else drawing.smiles, []).append(index)
    if len(clusters) == 1:
        return (
            "Each record is sent with its own drawing; TCKDB files the thermo and transport records of these names "
            "on that species and reads a reaction that names any of them as a reaction of it."
        )
    firsts = [drawings[indexes[0]] for indexes in clusters.values()]
    certain = all(_differ_for_sure(a, b) for i, a in enumerate(firsts) for b in firsts[i + 1:])
    listing = "; ".join(_names([members[i].name for i in indexes]) for indexes in clusters.values())
    if certain:
        return (
            f"These names differ in stereo or isotopes, and TCKDB keeps those as separate entries of one species: "
            f"{len(clusters)} entries ({listing}). Each record is sent with its own drawing and is filed on its own "
            "entry."
        )
    return (
        "TCKDB keeps stereoisomers and isotopologues as separate entries of one species, and these drawings do not "
        "show whether they are one entry, so TCKDB may keep them as separate entries, grouped as the drawings show "
        f"({listing}). Each record is sent with its own drawing."
    )


def one_species_warnings(resolved: Mapping[str, ResolvedSpecies]) -> list[str]:
    """One warning for each set of CHEMKIN names that TCKDB stores as one species, in resolution order.

    A set holds two or more names with the same (identity key, charge, multiplicity). It includes names with an
    identical SMILES. Pseudo species and drawings with no key are never grouped. The closing sentence says where the
    records are filed: together when the drawings state the same stereo and isotopes, on separate entries of the one
    species when they differ in those, and that TCKDB may keep them apart when the drawings do not settle it.
    """
    groups: dict[tuple[str, int, int], list[ResolvedSpecies]] = {}
    for species in resolved.values():
        identity = tckdb_identity(species.identity_payload())
        if identity is not None:
            groups.setdefault(identity, []).append(species)
    warnings = []
    for (key, charge, multiplicity), members in groups.items():
        if len(members) < 2:
            continue
        drawn = ", ".join(f"{ascii(m.name)} drawn as {_plain(m.smiles)}" for m in members)
        warnings.append(
            f"TCKDB stores these CHEMKIN species as one species (charge {charge}, multiplicity {multiplicity}, "
            f"identity key {_plain(key)}): {drawn}. {_filing(members)}"
        )
    return warnings
