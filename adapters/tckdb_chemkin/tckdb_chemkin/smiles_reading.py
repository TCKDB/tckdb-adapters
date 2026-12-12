"""The dative-bond rules of TCKDB's SMILES reading, copied from TCKDB.

RDKit counts a dative bond toward the valence of the atom it ends on, so an acceptor written without brackets
reads with a different number of hydrogens than it has without the bond: ``N->B`` is H3N->BH2, not ammonia borane.
TCKDB refuses such a SMILES (``species_smiles_dative_acceptor_hydrogens``, 422) where a depositor's text becomes
a molecule. The rule lives only in TCKDB's backend (``app.chemistry.smiles_reading``), not in ``tckdb-schemas``, so
it is copied here, and ``tests/test_dative_acceptor.py`` compares it with the backend's own function.

A dative bond donated by a hydrogen atom with charge 0 or above is refused too (``species_smiles_hydrogen_dative_donor``):
the hydrogen has no lone pair to donate.

TCKDB applies the acceptor rule to a depositor's text, and to the SMILES it receives. RDKit writes a bracketed
acceptor such as ``N->[BH2]`` as ``B<-N``, which the rule refuses, so :mod:`tckdb_chemkin.identity` runs the rule on the
source text (a refusal), and again on the text it will send: when RDKit's canonical text would trip it, the same molecule
is sent in RDKit's all-hydrogens-explicit spelling (``[BH2]<-[NH3]``), which does not. The donor rule is run on the text
sent.
"""

from __future__ import annotations

from rdkit import Chem


def _is_n_oxide_dative(bond: Chem.Bond) -> bool:
    """A dative bond from a nitrogen to an oxygen: the N-oxide spelling TCKDB stores as ``[N+][O-]``."""
    return (
        bond.GetBondType() == Chem.BondType.DATIVE
        and bond.GetBeginAtom().GetAtomicNum() == 7
        and bond.GetEndAtom().GetAtomicNum() == 8
    )


def acceptor_hydrogen_loss(mol: Chem.Mol) -> tuple[str, int, int] | None:
    """The first unbracketed dative acceptor whose hydrogens depend on the bond, as ``(element, with, without)``.

    Only the acceptor's own hydrogens count: a hydride donor is not one of them. An N-oxide's oxygen is exempt.
    ``None`` when no acceptor changes its hydrogen count.
    """
    dative = [bond for bond in mol.GetBonds() if bond.GetBondType() == Chem.BondType.DATIVE]
    acceptors = sorted(
        {
            bond.GetEndAtomIdx()
            for bond in dative
            if not _is_n_oxide_dative(bond) and not bond.GetEndAtom().GetNoImplicit()
        }
    )
    if not acceptors:
        return None
    bare = Chem.RWMol(mol)
    for bond in sorted(dative, key=lambda b: b.GetIdx(), reverse=True):
        bare.RemoveBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
    for atom in bare.GetAtoms():
        atom.UpdatePropertyCache(strict=False)
    for idx in acceptors:
        acceptor = mol.GetAtomWithIdx(idx)
        have = acceptor.GetTotalNumHs()
        without = bare.GetAtomWithIdx(idx).GetTotalNumHs()
        if have != without:
            return acceptor.GetSymbol(), have, without
    return None


def hydrogen_donor_charges(mol: Chem.Mol) -> list[int]:
    """The formal charges of the hydrogens that donate a dative bond with charge 0 or above, sorted (``[]`` for none)."""
    return sorted(
        bond.GetBeginAtom().GetFormalCharge()
        for bond in mol.GetBonds()
        if bond.GetBondType() == Chem.BondType.DATIVE
        and bond.GetBeginAtom().GetAtomicNum() == 1
        and bond.GetBeginAtom().GetFormalCharge() >= 0
    )
