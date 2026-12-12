"""A dative bond TCKDB's SMILES reading refuses is not sent: a changed acceptor, or a hydrogen donor.

RDKit counts a dative bond toward the valence of the atom it ends on, so an acceptor written without brackets
reads with fewer hydrogens than it has without the bond: ``N->B`` is H3N->BH2, not ammonia borane. TCKDB refuses
such a SMILES (``species_smiles_dative_acceptor_hydrogens``, 422) wherever a depositor's text becomes a molecule.
The text the adapter sends is the one RDKit writes, not the one a source states, and RDKit writes a bracketed
acceptor (``N->[BH2]``) without brackets (``B<-N``), so a source's own bracketed spelling does not keep the
species from being refused. The adapter refuses it first and names the species. An N-oxide's oxygen
(``N->O``) is exempt, as in TCKDB: it is stored as ``[N+][O-]``.

A dative bond donated by a hydrogen with charge 0 or above has no lone pair to donate, and TCKDB refuses it
(``species_smiles_hydrogen_dative_donor``) when RDKit keeps the hydrogen as an atom (an isotope, a second bond).
RDKit folds any other hydrogen into a count, which the adapter already refuses as a lost bond.

Parity with the backend has two parts:

* ``GOLDEN`` always runs. Every value was produced by running the backend's own function
  ``app.chemistry.smiles_reading.refuse_dative_acceptor_hydrogen_change`` and ``mol_from_smiles`` at TCKDB commit
  ``43d582ffe60e021c2bbbd885546daf33d0bdaf67`` on the text RDKit writes for the source SMILES, not by the replica.
* ``test_the_check_matches_the_tckdb_backend`` compares the replica with that function directly. It runs only
  when ``TCKDB_BACKEND_PATH`` names a TCKDB ``backend/`` directory that imports ``app.chemistry.smiles_reading``,
  and fails instead of skipping when ``TCKDB_REQUIRE_BACKEND=1``.
"""

from __future__ import annotations

import os
import sys

import pytest
from rdkit import Chem

from tckdb_chemkin.identity import StructureValueError, species_from_smiles
from tckdb_chemkin.smiles_reading import acceptor_hydrogen_loss, hydrogen_donor_charges

#: source SMILES -> (the text RDKit writes, what the backend's check said about that text:
#: ``(acceptor element, hydrogens it reads with, hydrogens without the bond)``, or None for accepted).
GOLDEN = {
    "N->B": ("B<-N", ("B", 2, 3)),
    "N->[BH2]": ("B<-N", ("B", 2, 3)),
    "B<-N": ("B<-N", ("B", 2, 3)),
    "N<-B": ("B->N", ("N", 2, 3)),
    "C->O": ("C->O", ("O", 1, 2)),
    "[NH3]->[Cu]": ("[NH3]->[Cu]", None),
    "N->[Cu]": ("[NH3]->[Cu]", None),
    "O->[Fe]": ("[OH2]->[Fe]", None),
    "[Fe]<-O": ("[OH2]->[Fe]", None),
    "CN->O": ("CN->O", None),
    "CN(->O)=O": ("CN(=O)->O", None),
    "C[N+](=O)[O-]": ("C[N+](=O)[O-]", None),
    "[NH3+][BH3-]": ("[BH3-][NH3+]", None),
    "CCO": ("CCO", None),
}

#: Spin of each source above, so the multiplicity check passes and the dative check is what decides.
MULTIPLICITY = {
    "N->B": 1, "N->[BH2]": 1, "B<-N": 1, "N<-B": 1, "C->O": 1, "[NH3]->[Cu]": 2, "N->[Cu]": 2,
    "O->[Fe]": 1, "[Fe]<-O": 1, "CN->O": 2, "CN(->O)=O": 2, "C[N+](=O)[O-]": 1, "[NH3+][BH3-]": 1,
    "CCO": 1,
}


def _sent(smiles: str) -> str:
    return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("smiles", sorted(GOLDEN))
def test_the_replica_agrees_with_the_backends_answer_on_the_text_rdkit_writes(smiles):
    written, backend_says = GOLDEN[smiles]
    assert _sent(smiles) == written
    assert acceptor_hydrogen_loss(Chem.MolFromSmiles(written)) == backend_says


@pytest.mark.parametrize("smiles", [s for s, (_, loss) in sorted(GOLDEN.items()) if loss is not None])
def test_a_species_whose_sent_text_ends_a_dative_bond_on_a_changed_acceptor_is_refused(smiles):
    written, (element, have, without) = GOLDEN[smiles]
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    msg = str(exc.value)
    assert msg == (
        f"Species 'X': SMILES {ascii(smiles)}, written by RDKit as {ascii(written)}, ends a dative bond on an "
        f"unbracketed {element} atom that reads with {have} {'hydrogen' if have == 1 else 'hydrogens'} where it "
        f"has {without} without the bond, and TCKDB refuses such a SMILES "
        "(species_smiles_dative_acceptor_hydrogens). The species is not sent."
    )
    assert msg.isascii()


@pytest.mark.parametrize("smiles", [s for s, (_, loss) in sorted(GOLDEN.items()) if loss is None])
def test_every_other_dative_spelling_is_still_sent_as_rdkit_writes_it(smiles):
    resolved = species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    assert resolved.smiles == GOLDEN[smiles][0]


# --- the comparison with the real backend function ---------------------------------------

#: Every source above and the text RDKit writes for it.
CORPUS = sorted({text for source, (written, _) in GOLDEN.items() for text in (source, written)})


def _unavailable(reason):
    if os.environ.get("TCKDB_REQUIRE_BACKEND") == "1":
        pytest.fail(f"TCKDB_REQUIRE_BACKEND=1 but {reason}")
    pytest.skip(reason)


def _backend_refusal():
    """The backend's ``refuse_dative_acceptor_hydrogen_change``, from ``TCKDB_BACKEND_PATH`` (skip, or fail when required)."""
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to a TCKDB backend/ directory to compare with the real function")
    sys.path.insert(0, backend)
    try:
        from app.chemistry.smiles_reading import refuse_dative_acceptor_hydrogen_change
    except ImportError as exc:
        _unavailable(f"the backend's SMILES reading is not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)
    return refuse_dative_acceptor_hydrogen_change


def test_the_check_matches_the_tckdb_backend():
    refuse = _backend_refusal()
    wrong = {}
    for text in CORPUS:
        mol = Chem.MolFromSmiles(text)
        assert mol is not None, text
        try:
            refuse(text)
            theirs = None
        except Exception as exc:  # noqa: BLE001 - a CodedValueError; the context is what is compared
            context = getattr(exc, "context", None) or {}
            assert context, f"{text!r}: {exc!r} carries no context"
            theirs = (context["acceptor_element"], context["acceptor_hydrogens"], context["acceptor_hydrogens_without_dative"])
        if acceptor_hydrogen_loss(mol) != theirs:
            wrong[text] = (acceptor_hydrogen_loss(mol), theirs)
    assert wrong == {}


# --- a hydrogen that donates a dative bond ---------------------------------------------------

#: source SMILES -> (the text RDKit writes, the formal charges of the hydrogen donors the backend named, or None).
DONORS = {
    "[2H]->[Fe]": ("[2H]->[Fe]", [0]),
    "C[H]->[Fe]": ("C[H]->[Fe]", [0]),
    "[H][H]->[Fe]": ("[H][H]->[Fe]", [0]),
    "[H-]->[Fe+]": ("[H-]->[Fe+]", None),
    "[NH3]->[Cu]": ("[NH3]->[Cu]", None),
}
DONOR_MULTIPLICITY = {"[2H]->[Fe]": 2, "C[H]->[Fe]": 1, "[H][H]->[Fe]": 2, "[H-]->[Fe+]": 2, "[NH3]->[Cu]": 2}


@pytest.mark.parametrize("smiles", sorted(DONORS))
def test_the_replica_names_the_hydrogen_donors_the_backend_names(smiles):
    written, backend_says = DONORS[smiles]
    assert _sent(smiles) == written
    assert (hydrogen_donor_charges(Chem.MolFromSmiles(written)) or None) == backend_says


@pytest.mark.parametrize("smiles", [s for s, (_, donors) in sorted(DONORS.items()) if donors])
def test_a_species_whose_sent_text_has_a_hydrogen_donating_a_dative_bond_is_refused(smiles):
    written, donors = DONORS[smiles]
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=DONOR_MULTIPLICITY[smiles])
    msg = str(exc.value)
    assert msg == (
        f"Species 'X': SMILES {ascii(smiles)}, written by RDKit as {ascii(written)}, has a dative bond donated by "
        f"a hydrogen atom with charge {donors[0]}, which has no lone pair to donate, and TCKDB refuses such a "
        "SMILES (species_smiles_hydrogen_dative_donor). The species is not sent."
    )
    assert msg.isascii()


@pytest.mark.parametrize("smiles", [s for s, (_, donors) in sorted(DONORS.items()) if not donors])
def test_a_hydride_donor_and_an_ordinary_donor_are_sent(smiles):
    assert species_from_smiles("X", smiles, multiplicity=DONOR_MULTIPLICITY[smiles]).smiles == DONORS[smiles][0]


def test_the_donor_check_matches_the_tckdb_backend():
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to a TCKDB backend/ directory to compare with the real function")
    sys.path.insert(0, backend)
    try:
        from app.chemistry.smiles_reading import mol_from_smiles
    except ImportError as exc:
        _unavailable(f"the backend's SMILES reading is not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)
    wrong = {}
    for text in sorted({t for source, (written, _) in DONORS.items() for t in (source, written)} | set(CORPUS)):
        try:
            mol_from_smiles(text)
            theirs = None
        except Exception as exc:  # noqa: BLE001 - a CodedValueError
            context = getattr(exc, "context", None) or {}
            theirs = context.get("hydrogen_donor_charges")
        ours = hydrogen_donor_charges(Chem.MolFromSmiles(text)) or None
        if ours != theirs:
            wrong[text] = (ours, theirs)
    assert wrong == {}
