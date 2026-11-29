"""The species identity key TCKDB computes, replicated to say which CHEMKIN names TCKDB stores as one species.

TCKDB does not key a species on the drawing it receives. It keys it on the FixedH InChI of a bond-free skeleton of the
drawing, plus the charge and the multiplicity, so two drawings of one delocalised molecule (a radical written with the
unpaired electron on either end, an ion written with the charge on either atom) are one species. The rule exists only
in TCKDB's backend (``app/chemistry/identity_key.py`` and ``app/chemistry/species.py``; ``tckdb-schemas`` ships none
of it), so this module replicates it. Each step names the backend function it mirrors, and
``tests/test_identity_key.py`` checks the replica against a table of keys the backend produced and, when
``TCKDB_BACKEND_PATH`` is set, against the backend function itself.

The replica is used for two things only: the report of CHEMKIN names that land on one TCKDB species
(:func:`one_species_warnings`), and the idempotency keys (:mod:`tckdb_chemkin.uploader`). It never changes a payload:
each species is still sent with the SMILES the structure source gave. A disagreement between this replica and the
server cannot corrupt a deposit; the worst it can do is make the advisory line wrong.

Isotopes and stereo do not enter the key. Tautomers and proton sites stay apart. A structure InChI cannot encode has
no key here (the backend falls back to a display-form SMILES it computes with its resonance enumerator, which this
module does not replicate), and neither does a pseudo species.

RDKit is confined to this module and :mod:`tckdb_chemkin.identity`.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping

from rdkit import Chem, rdBase

from .identity import ResolvedSpecies

#: The TCKDB commit whose ``identity_key.py`` this module mirrors.
TCKDB_COMMIT = "b4224054a96869f5e3a48dde736924aadd45307f"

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


def _constitution(smiles: str) -> Chem.Mol:
    """The isotope-free, stereo-free molecule of a drawing, built in the order the backend builds it.

    Mirrors ``identity_key_of_smiles``: ``drawn_identity_mol_from_smiles`` (the dative step, atom maps cleared,
    hydrogens removed, sanitised), ``strip_isotopes`` (every isotope cleared, hydrogens removed, sanitised) and
    ``stereo.constitution_mol`` (stereo removed, hydrogens removed again with ``removeDefiningBondStereo``,
    sanitised). The backend also refuses an impossible isotope here; this replica does not, and clears it.
    """
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError("RDKit failed to parse the SMILES")
    drawn = _dative_n_oxides_as_charges(Chem.Mol(mol))
    for atom in drawn.GetAtoms():
        atom.SetAtomMapNum(0)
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
    """``text`` with any non-ASCII character escaped, and no quotes."""
    return ascii(text)[1:-1]


def one_species_warnings(resolved: Mapping[str, ResolvedSpecies]) -> list[str]:
    """One warning for each set of CHEMKIN names that TCKDB stores as one species, in resolution order.

    A set holds two or more names with the same (identity key, charge, multiplicity). It includes names with an
    identical SMILES. Pseudo species and drawings with no key are never grouped.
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
            f"identity key {_plain(key)}): {drawn}. Each record is sent with its own drawing; TCKDB files the "
            "thermo and transport records of these names on that species and reads a reaction that names any of "
            "them as a reaction of it."
        )
    return warnings
