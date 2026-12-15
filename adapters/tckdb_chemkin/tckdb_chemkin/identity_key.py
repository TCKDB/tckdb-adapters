"""Which CHEMKIN names TCKDB stores as one species, and what names a species in an idempotency key.

TCKDB does not key a species on the drawing it receives. It keys it on the FixedH InChI of a bond-free skeleton of the
drawing, plus the charge and the multiplicity, so two drawings of one delocalised molecule (a radical written with the
unpaired electron on either end, an ion written with the charge on either atom) are one species. ``tckdb-schemas``
ships that rule (:func:`tckdb_schemas.chemistry.species_identity.identity_key_of_smiles`, the function the server calls
too), so this module computes no key of its own. It uses the key for two things only: the report of CHEMKIN names that
land on one TCKDB species (:func:`one_species_warnings`), and the idempotency keys (:mod:`tckdb_chemkin.uploader`). It
never changes a payload: each species is still sent with the SMILES the structure source gave. A disagreement with the
server about what names a species cannot corrupt a deposit; the worst it can do is make the advisory line wrong.

``identity_key_of_smiles`` returns ``None`` where the text is refused or InChI cannot encode the structure (the server
then keys such a structure on a display-form SMILES it computes with its resonance enumerator, which this package does
not replicate). A SMILES the server refuses never gets here: :class:`tckdb_chemkin.identity.IdentityResolver` stops such a
species before it is sent. What can still have no key is a structure InChI cannot encode (none was found among ordinary
chemistry; a very long chain is one), a pseudo species and a SMILES this module is handed that did not pass
resolution. A species with no key is never grouped, and an idempotency key names it by the SMILES sent
(:func:`key_basis`).

What is chemkin's own here is the grouping, the warning text and the key basis. Isotopes and stereo do not enter the
key; :class:`_Drawing` reads only what a sent drawing states about them, to say where the records of one species are
filed.

RDKit is confined to this module and :mod:`tckdb_chemkin.identity`.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping

from rdkit import Chem, rdBase
from tckdb_schemas.chemistry.isotopes import normalize_isotope
from tckdb_schemas.chemistry.species_identity import identity_key_of_smiles

from .identity import ResolvedSpecies, _plain
from .warning_codes import ChemkinWarning, coded


@functools.lru_cache(maxsize=None)
def _identity_key(smiles: str) -> str | None:
    """TCKDB's identity key of a SMILES, or ``None`` where TCKDB's function has none (cached: a key is asked for
    once for each participant of each reaction)."""
    with rdBase.BlockLogs():
        return identity_key_of_smiles(smiles)


def tckdb_identity(entry: Mapping) -> tuple[str, int, int] | None:
    """The (identity key, charge, multiplicity) TCKDB files a species entry under, or ``None`` when it has none here.

    ``entry`` is a species-entry identity payload. A pseudo species has none (TCKDB reads no structure from it).
    """
    if entry.get("molecule_kind") != "molecule":
        return None
    key = _identity_key(entry["smiles"])
    if key is None:
        return None
    return key, entry["charge"], entry["multiplicity"]


def key_basis(entry: Mapping) -> str:
    """What names a species in an idempotency key: its identity key, or a prefixed label when it has none.

    A pseudo species is ``pseudo:<label>`` and a molecule without a key is ``smiles:<the SMILES sent>``.
    """
    if entry.get("molecule_kind") == "molecule":
        key = _identity_key(entry["smiles"])
        if key is not None:
            return key
        return f"smiles:{entry['smiles']}"
    return f"{entry.get('molecule_kind')}:{entry['smiles']}"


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
            self.isotopes = tuple(
                sorted(
                    (a.GetSymbol(), a.GetIsotope())
                    for a in mol.GetAtoms()
                    if a.GetIsotope() and normalize_isotope(a.GetSymbol(), a.GetIsotope()) is not None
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
        warnings.append(coded(
            ChemkinWarning.SPECIES_STORED_AS_ONE,
            f"TCKDB stores these CHEMKIN species as one species (charge {charge}, multiplicity {multiplicity}, "
            f"identity key {_plain(key)}): {drawn}. {_filing(members)}",
        ))
    return warnings
