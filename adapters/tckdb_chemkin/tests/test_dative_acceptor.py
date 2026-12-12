"""A dative bond TCKDB's SMILES reading refuses is not sent: a changed acceptor, or a hydrogen donor.

RDKit counts a dative bond toward the valence of the atom it ends on, so an acceptor written without brackets
reads with fewer hydrogens than it has without the bond: ``N->B`` is H3N->BH2, not ammonia borane. TCKDB refuses
such a SMILES (``species_smiles_dative_acceptor_hydrogens``, 422) where a depositor's text becomes a molecule, and
runs the same rule on the SMILES it receives. The two texts differ for a bracketed acceptor: the source
``N->[BH2]`` is fine, and RDKit writes it as ``B<-N``, which the rule refuses. So the adapter

* refuses a source whose own text trips the rule (``N->B``, ``C->O``), naming the source;
* sends a source that passes in RDKit's canonical text, unless that text trips the rule, and then sends the
  same molecule in RDKit's all-hydrogens-explicit spelling (``[BH2]<-[NH3]``), which TCKDB accepts;
* refuses the species when that spelling cannot be sent either (it is not reached by any source known).

An N-oxide's oxygen (``N->O``) is exempt, as in TCKDB: it is stored as ``[N+][O-]``.

A dative bond donated by a hydrogen with charge 0 or above has no lone pair to donate, and TCKDB refuses it
(``species_smiles_hydrogen_dative_donor``) when RDKit keeps the hydrogen as an atom (an isotope, a second bond).
RDKit folds any other hydrogen into a count, which the adapter already refuses as a lost bond.

Parity with the backend has two parts:

* ``GOLDEN`` always runs. Every verdict was produced by running the backend's own function
  ``app.chemistry.smiles_reading.refuse_dative_acceptor_hydrogen_change`` at TCKDB commit
  ``43d582ffe60e021c2bbbd885546daf33d0bdaf67`` on the source, on the text RDKit writes and on the
  all-hydrogens-explicit text, and the identity key the backend computes for the last two was equal, not by the replica.
* ``test_the_check_matches_the_tckdb_backend`` and its neighbours compare the replica with that function directly. They
  run only when ``TCKDB_BACKEND_PATH`` names a TCKDB ``backend/`` directory that imports
  ``app.chemistry.smiles_reading``, and fail instead of skipping when ``TCKDB_REQUIRE_BACKEND=1``.
"""

from __future__ import annotations

import os
import sys

import pytest
from rdkit import Chem

from tckdb_chemkin import identity
from tckdb_chemkin.identity import StructureValueError, species_from_smiles
from tckdb_chemkin.identity_key import key_basis, species_identity_key
from tckdb_chemkin.smiles_reading import acceptor_hydrogen_loss, hydrogen_donor_charges

#: source SMILES -> (what the backend's check said about the source text, the text RDKit writes, what the backend
#: said about that text, the text the adapter sends or None when it refuses the source). A check says
#: ``(acceptor element, hydrogens it reads with, hydrogens without the bond)``, or None for accepted.
GOLDEN = {
    "N->B": (("B", 2, 3), "B<-N", ("B", 2, 3), None),
    "B<-N": (("B", 2, 3), "B<-N", ("B", 2, 3), None),
    "N<-B": (("N", 2, 3), "B->N", ("N", 2, 3), None),
    "C->O": (("O", 1, 2), "C->O", ("O", 1, 2), None),
    "N->[BH2]": (None, "B<-N", ("B", 2, 3), "[BH2]<-[NH3]"),
    "[NH3]->[BH2]": (None, "B<-N", ("B", 2, 3), "[BH2]<-[NH3]"),
    "CN->[BH2]": (None, "B<-NC", ("B", 2, 3), "[BH2]<-[NH2][CH3]"),
    "N->[CH3]": (None, "C<-N", ("C", 3, 4), "[CH3]<-[NH3]"),
    "c1ccccn1->[BH2]": (None, "B<-n1ccccc1", ("B", 2, 3), "[BH2]<-[n]1[cH][cH][cH][cH][cH]1"),
    "[NH3]->[Cu]": (None, "[NH3]->[Cu]", None, "[NH3]->[Cu]"),
    "N->[Cu]": (None, "[NH3]->[Cu]", None, "[NH3]->[Cu]"),
    "O->[Fe]": (None, "[OH2]->[Fe]", None, "[OH2]->[Fe]"),
    "[Fe]<-O": (None, "[OH2]->[Fe]", None, "[OH2]->[Fe]"),
    "CN->O": (None, "CN->O", None, "CN->O"),
    "CN(->O)=O": (None, "CN(=O)->O", None, "CN(=O)->O"),
    "C[N+](=O)[O-]": (None, "C[N+](=O)[O-]", None, "C[N+](=O)[O-]"),
    "[NH3+][BH3-]": (None, "[BH3-][NH3+]", None, "[BH3-][NH3+]"),
    "CCO": (None, "CCO", None, "CCO"),
}

#: Spin of each source above, so the multiplicity check passes and the dative check is what decides.
MULTIPLICITY = {
    "N->B": 1, "B<-N": 1, "N<-B": 1, "C->O": 1, "N->[BH2]": 2, "[NH3]->[BH2]": 2, "CN->[BH2]": 2, "N->[CH3]": 2,
    "c1ccccn1->[BH2]": 2, "[NH3]->[Cu]": 2, "N->[Cu]": 2, "O->[Fe]": 1, "[Fe]<-O": 1, "CN->O": 2, "CN(->O)=O": 2,
    "C[N+](=O)[O-]": 1, "[NH3+][BH3-]": 1, "CCO": 1,
}

REFUSED = sorted(s for s, row in GOLDEN.items() if row[3] is None)
SENT_AS_WRITTEN = sorted(s for s, row in GOLDEN.items() if row[3] is not None and row[3] == row[1])
SENT_EXPLICIT = sorted(s for s, row in GOLDEN.items() if row[3] is not None and row[3] != row[1])


def _written(smiles: str) -> str:
    return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("smiles", sorted(GOLDEN))
def test_the_replica_agrees_with_the_backends_answer_on_the_source_and_on_the_text_rdkit_writes(smiles):
    source_says, written, written_says, _sent = GOLDEN[smiles]
    assert _written(smiles) == written
    assert acceptor_hydrogen_loss(Chem.MolFromSmiles(smiles)) == source_says
    assert acceptor_hydrogen_loss(Chem.MolFromSmiles(written)) == written_says


@pytest.mark.parametrize("smiles", REFUSED)
def test_a_source_whose_own_text_changes_an_acceptors_hydrogens_is_refused_and_named(smiles):
    (element, have, without), *_ = GOLDEN[smiles]
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    msg = str(exc.value)
    assert msg == (
        f"Species 'X': SMILES {ascii(smiles)} ends a dative bond on an unbracketed {element} atom that reads with "
        f"{have} {'hydrogen' if have == 1 else 'hydrogens'} where it has {without} without the bond, and TCKDB "
        "refuses such a SMILES (species_smiles_dative_acceptor_hydrogens). Write the acceptor in brackets with "
        "the hydrogen count it has. The species is not sent."
    )
    assert msg.isascii()


@pytest.mark.parametrize("smiles", SENT_EXPLICIT)
def test_a_bracketed_acceptor_that_rdkit_writes_bare_is_sent_with_every_hydrogen_explicit(smiles):
    _source, written, _written_says, sent = GOLDEN[smiles]
    resolved = species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    assert resolved.smiles == sent != written
    # the text sent is what TCKDB's rule accepts, and is the same molecule as the canonical text
    assert acceptor_hydrogen_loss(Chem.MolFromSmiles(resolved.smiles)) is None
    assert _written(resolved.smiles) == written
    assert resolved.smiles.isascii()


@pytest.mark.parametrize("smiles", SENT_AS_WRITTEN)
def test_every_other_species_keeps_the_text_rdkit_writes(smiles):
    resolved = species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    assert resolved.smiles == GOLDEN[smiles][1] == GOLDEN[smiles][3]


@pytest.mark.parametrize("smiles", SENT_EXPLICIT)
def test_the_spelling_does_not_change_the_identity_key_or_the_idempotency_key_basis(smiles):
    _source, written, _written_says, sent = GOLDEN[smiles]
    assert species_identity_key(sent) == species_identity_key(written) is not None
    entry = lambda text: {"molecule_kind": "molecule", "smiles": text}  # noqa: E731
    assert key_basis(entry(sent)) == key_basis(entry(written))


def test_a_species_map_row_sends_the_explicit_spelling():
    resolved = identity.parse_species_map_csv("ammonia_borane_radical,N->[BH2],,2\n")["ammonia_borane_radical"]
    assert resolved.smiles == "[BH2]<-[NH3]"


# --- the spelling is sent only when it is verified ----------------------------------------


def _why(explicit, source, canonical):
    stated = identity._read_with_hydrogens(source)
    return identity._why_not_sendable(explicit, stated, canonical, "Species 'X'")


def test_the_explicit_spelling_is_accepted_when_it_reads_back_as_the_same_molecule_and_passes_the_rules():
    assert _why("[BH2]<-[NH3]", "N->[BH2]", "B<-N") is None


def test_a_spelling_that_still_trips_the_rule_is_not_sendable():
    assert "still trips" in _why("B<-N", "N->[BH2]", "B<-N")


def test_a_spelling_that_is_another_molecule_is_not_sendable():
    assert "is refused here" in _why("[BH3]<-[NH3]", "N->[BH2]", "B<-N")


def test_a_spelling_that_does_not_read_back_as_the_canonical_text_is_not_sendable():
    assert "is not the molecule RDKit writes" in _why("[BH2]<-[NH3]", "N->[BH2]", "B<-NC")


def test_a_species_whose_explicit_spelling_cannot_be_sent_is_refused(monkeypatch):
    monkeypatch.setattr(identity, "_why_not_sendable", lambda *a, **k: "is broken")
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", "N->[BH2]", multiplicity=2)
    assert str(exc.value) == (
        "Species 'X': SMILES 'N->[BH2]' is written by RDKit as 'B<-N', which TCKDB refuses "
        "(species_smiles_dative_acceptor_hydrogens: RDKit writes the acceptor without brackets), and the spelling "
        "with every hydrogen explicit, '[BH2]<-[NH3]', is broken. The species is not sent."
    )


# --- the comparison with the real backend function ---------------------------------------

#: Every text above: sources, the text RDKit writes and the text sent.
CORPUS = sorted({text for source, row in GOLDEN.items() for text in (source, row[1], row[3]) if text})


def _unavailable(reason):
    if os.environ.get("TCKDB_REQUIRE_BACKEND") == "1":
        pytest.fail(f"TCKDB_REQUIRE_BACKEND=1 but {reason}")
    pytest.skip(reason)


def _backend_module(name):
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to a TCKDB backend/ directory to compare with the real function")
    sys.path.insert(0, backend)
    try:
        import importlib

        return importlib.import_module(name)
    except ImportError as exc:
        _unavailable(f"the backend's {name} is not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)


def _backend_says(refuse, text):
    try:
        refuse(text)
    except Exception as exc:  # noqa: BLE001 - a CodedValueError; the context is what is compared
        context = getattr(exc, "context", None) or {}
        assert context, f"{text!r}: {exc!r} carries no context"
        return context["acceptor_element"], context["acceptor_hydrogens"], context["acceptor_hydrogens_without_dative"]
    return None


def test_the_check_matches_the_tckdb_backend():
    refuse = _backend_module("app.chemistry.smiles_reading").refuse_dative_acceptor_hydrogen_change
    wrong = {}
    for text in CORPUS:
        mol = Chem.MolFromSmiles(text)
        assert mol is not None, text
        theirs = _backend_says(refuse, text)
        if acceptor_hydrogen_loss(mol) != theirs:
            wrong[text] = (acceptor_hydrogen_loss(mol), theirs)
    assert wrong == {}


@pytest.mark.parametrize("smiles", sorted(GOLDEN))
def test_the_backend_accepts_exactly_what_the_adapter_sends(smiles):
    """Whatever a source states, TCKDB takes the text sent: what a species upload runs the rule on."""
    refuse = _backend_module("app.chemistry.smiles_reading").refuse_dative_acceptor_hydrogen_change
    source_says, _written, _written_says, sent = GOLDEN[smiles]
    assert _backend_says(refuse, smiles) == source_says
    if sent is None:
        with pytest.raises(StructureValueError):
            species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
    else:
        resolved = species_from_smiles("X", smiles, multiplicity=MULTIPLICITY[smiles])
        assert _backend_says(refuse, resolved.smiles) is None


@pytest.mark.parametrize("smiles", SENT_EXPLICIT)
def test_the_backend_gives_the_two_spellings_one_identity_key(smiles):
    key = _backend_module("app.chemistry.identity_key").identity_key_of_smiles
    _source, written, _written_says, sent = GOLDEN[smiles]
    assert key(sent) == key(written)
    assert key(sent) == species_identity_key(sent)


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
    assert _written(smiles) == written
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
