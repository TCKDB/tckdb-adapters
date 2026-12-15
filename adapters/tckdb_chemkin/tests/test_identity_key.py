"""What chemkin does with TCKDB's species identity key.

The key is TCKDB's: ``tckdb_schemas.chemistry.species_identity.identity_key_of_smiles`` is the function the server
calls, and TCKDB tests it against a corpus of its own (``tests/data/species_identity_golden.json`` in the TCKDB
repository), so this module does not test the key. It tests what ``tckdb_chemkin.identity_key`` does with it: the
(key, charge, multiplicity) a species is filed under, the basis of an idempotency key, which species have no key and
why, and that a SMILES TCKDB refuses is not sent.
"""

from __future__ import annotations

import pytest
from rdkit import Chem
from tckdb_schemas.chemistry.species_identity import identity_key_of_smiles

from tckdb_chemkin.identity import IdentityResolver, StructureValueError, parse_species_map_csv, species_from_smiles
from tckdb_chemkin.parser import parse_mechanism

#: The pairs of TCKDB's own identity fixtures (``backend/tests/fixtures/identity/{resonance,tautomers,spin,charge}.json``
#: at TCKDB commit bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be): (id, expected, [(smiles, charge, multiplicity), ...]). "same" means one species entry, "distinct"
#: more than one; the rejected charge cases are not identity questions and are left out.
TCKDB_FIXTURE_CASES = [
    ("resonance/acetonyl_vs_enoxy", "same", [("C=C(C)[O]", 0, 2), ("[CH2]C(C)=O", 0, 2)]),
    ("resonance/isobutanal_radical_vs_enoxy", "same", [("C[C](C)C=O", 0, 2), ("CC(C)=C[O]", 0, 2)]),
    ("resonance/allyl", "same", [("C=C[CH2]", 0, 2), ("[CH2]C=C", 0, 2)]),
    ("resonance/nitrous_oxide", "same", [("[N-]=[N+]=O", 0, 1), ("N#[N+][O-]", 0, 1)]),
    ("resonance/diazomethane", "same", [("C=[N+]=[N-]", 0, 1), ("[CH2-][N+]#N", 0, 1)]),
    ("resonance/i_c4h5", "same", [("C=[C]C=C", 0, 2), ("[CH2]C=C=C", 0, 2)]),
    ("resonance/n_c4h5_vs_i_c4h5", "distinct", [("[CH]=CC=C", 0, 2), ("C=[C]C=C", 0, 2)]),
    ("resonance/protonated_acetone", "same", [("CC(C)=[OH+]", 1, 1), ("C[C+](C)O", 1, 1)]),
    ("resonance/protonation_site_moved", "distinct", [("CC=[OH+]", 1, 1), ("[CH2+]CO", 1, 1)]),
    ("resonance/carbon_monoxide", "same", [("[C]=O", 0, 1), ("[C-]#[O+]", 0, 1)]),
    ("resonance/dioxygen_triplet", "same", [("O=O", 0, 3), ("[O][O]", 0, 3)]),
    ("resonance/ethene_diradical", "same", [("C=C", 0, 1), ("[CH2][CH2]", 0, 1)]),
    ("tautomers/2_pyridone_vs_2_hydroxypyridine", "distinct", [("O=c1cccc[nH]1", 0, 1), ("Oc1ccccn1", 0, 1)]),
    ("tautomers/acetaldehyde_vs_vinyl_alcohol", "distinct", [("CC=O", 0, 1), ("C=CO", 0, 1)]),
    ("tautomers/acetone_vs_propen_2_ol", "distinct", [("CC(C)=O", 0, 1), ("C=C(C)O", 0, 1)]),
    ("tautomers/notation_variants_are_one_species", "same", [("CCO", 0, 1), ("OCC", 0, 1), ("C(O)C", 0, 1)]),
    ("tautomers/formamide_vs_formimidic_acid", "distinct", [("NC=O", 0, 1), ("N=CO", 0, 1)]),
    ("tautomers/nitrosomethane_vs_formaldoxime", "distinct", [("CN=O", 0, 1), ("C=NO", 0, 1)]),
    ("spin/methylene_singlet_vs_triplet", "distinct", [("[CH2]", 0, 1), ("[CH2]", 0, 3)]),
    ("spin/dioxygen_triplet_vs_singlet", "distinct", [("[O][O]", 0, 3), ("[O][O]", 0, 1)]),
    ("spin/imidogen_singlet_vs_triplet", "distinct", [("[NH]", 0, 1), ("[NH]", 0, 3)]),
    ("spin/same_multiplicity_dedupes", "same", [("[CH2]", 0, 3), ("[CH2]", 0, 3)]),
    ("spin/dioxygen_two_drawings_same_multiplicity", "same", [("[O][O]", 0, 3), ("O=O", 0, 3)]),
    ("charge/methyl_radical_vs_methyl_cation", "distinct", [("[CH3]", 0, 2), ("[CH3+]", 1, 1)]),
    ("charge/hydroxide_vs_hydroxyl", "distinct", [("[OH-]", -1, 1), ("[OH]", 0, 2)]),
    ("charge/same_ion_two_notations", "same", [("[NH4+]", 1, 1), ("[H][N+]([H])([H])[H]", 1, 1)]),
    ("charge/n_oxide_two_encodings", "same", [("C[N+](C)(C)[O-]", 0, 1), ("CN(C)(C)->O", 0, 1)]),
]

#: Texts for the comparison of the wrapper with the shipped text check.
TEXTS = sorted(
    {"CCO", "C=C[CH2]", "[O]O", "C.C", "[#6]", "[13C]", "[2H]O[2H]", "C[N+](=O)[O-]", "CN(->O)=O", "*C", "CC O", "C\tC",
     "CC\u00e9", "C~C", "[C+200]", "[CH100]", "[1000C]", "[#0]", "C[CH100]", "[C+119]"}
    | {s for _, _, members in TCKDB_FIXTURE_CASES for s, _, _ in members}
)


@pytest.fixture(scope="module")
def ik():
    """The module under test. Importing it inside a fixture makes each test fail on its own while it is missing."""
    from tckdb_chemkin import identity_key

    return identity_key


def _entry(smiles, charge=0, multiplicity=1, kind="molecule"):
    return {"molecule_kind": kind, "smiles": smiles, "charge": charge, "multiplicity": multiplicity}


# --- what a species is filed under ------------------------------------------------------


@pytest.mark.parametrize(("case", "expected", "members"), TCKDB_FIXTURE_CASES, ids=[c[0] for c in TCKDB_FIXTURE_CASES])
def test_tckdb_identity_fixtures_are_read_the_same_way(ik, case, expected, members):
    """TCKDB's own fixtures: one species when (key, charge, multiplicity) agree, two when they do not."""
    triples = {ik.tckdb_identity(_entry(s, q, m)) for s, q, m in members}
    assert None not in triples
    assert (len(triples) == 1) == (expected == "same")


def test_the_key_is_the_one_tckdb_computes(ik):
    for smiles in ("[CH2]C=C", "C[NH3+]", "[Ar]", "[O]c1ccccc1", "CN(->O)=O", "[2H]O[2H]"):
        key = identity_key_of_smiles(smiles)
        assert key is not None and key.startswith("InChI=1/")
        assert ik.key_basis(_entry(smiles)) == key
        assert ik.tckdb_identity(_entry(smiles, 0, 2))[0] == key
    assert ik.key_basis(_entry("[CH2]C=C", 0, 2)) == "InChI=1/C3H5/c1-3-2/h3H,1-2H2"


def test_spin_and_charge_stay_in_the_identity(ik):
    singlet, triplet = _entry("[CH2]", 0, 1), _entry("[CH2]", 0, 3)
    assert ik.tckdb_identity(singlet) != ik.tckdb_identity(triplet)
    assert ik.tckdb_identity(singlet)[0] == ik.tckdb_identity(triplet)[0]
    anion, cation = _entry("[CH2-]C=C", -1, 1), _entry("C=C[CH2+]", 1, 1)
    assert ik.tckdb_identity(anion)[0] == ik.tckdb_identity(cation)[0]
    assert ik.tckdb_identity(anion) != ik.tckdb_identity(cation)
    assert ik.tckdb_identity(_entry("C=C[CH2]", 0, 2)) == ik.tckdb_identity(_entry("[CH2]C=C", 0, 2))


# --- a species with no key ---------------------------------------------------------------

#: A chain of 1024 carbons: InChI encodes at most 1023 atoms, so TCKDB's function has no key for it and the server
#: keys it on a display form. It is the one structure found that TCKDB accepts and InChI cannot encode.
UNENCODABLE = "C" * 1024


def test_no_identity_for_a_pseudo_species_or_a_text_without_a_key(ik):
    pseudo = _entry("A", 0, 1, kind="pseudo")
    assert ik.tckdb_identity(pseudo) is None
    assert ik.key_basis(pseudo) == "pseudo:A"
    for text in ("*C", "C(", "CC O"):
        assert identity_key_of_smiles(text) is None
        assert ik.tckdb_identity(_entry(text)) is None
        assert ik.key_basis(_entry(text)) == f"smiles:{text}"


def test_a_structure_inchi_cannot_encode_is_sent_and_has_no_key(ik):
    """TCKDB accepts it (the server keys it on a display form this package does not compute), so it is sent: no key,
    never grouped, and its idempotency key names the SMILES sent."""
    assert identity_key_of_smiles(UNENCODABLE) is None
    resolved = species_from_smiles("LONG", UNENCODABLE, multiplicity=1)
    assert resolved.smiles == UNENCODABLE
    assert ik.tckdb_identity(resolved.identity_payload()) is None
    assert ik.key_basis(resolved.identity_payload()) == f"smiles:{UNENCODABLE}"
    twin = species_from_smiles("LONG2", UNENCODABLE, multiplicity=1)
    assert ik.one_species_warnings({"LONG": resolved, "LONG2": twin}) == []


@pytest.mark.parametrize("smiles", ["[5C]", "[100C]", "[1C]", "[5C]C", "[12H]CO", "[999C]"])
def test_an_isotope_that_does_not_exist_is_refused_before_it_is_sent(smiles):
    """TCKDB refuses such a drawing (``identity_key_of_smiles`` has no key for it), so the species is not sent."""
    assert identity_key_of_smiles(smiles) is None
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    assert "refused by TCKDB" in str(exc.value) and "is not a known isotope" in str(exc.value)
    assert "The species is not sent." in str(exc.value) and str(exc.value).isascii()


@pytest.mark.parametrize("smiles", ["C[2H+]", "[2H+]O", "[3H+]C"])
def test_a_labelled_hydrogen_whose_charge_tckdb_would_lose_is_refused_before_it_is_sent(smiles):
    """RDKit reads ``[2H+]C`` as it is written, so the checks of this package pass it; TCKDB's reading removes the
    isotope label it stores the species without, and then folds the hydrogen and its charge away
    (``species_smiles_hydrogen_folded``), so the server refuses it."""
    assert identity_key_of_smiles(smiles) is None
    with pytest.raises(StructureValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    assert "species_smiles_hydrogen_folded" in str(exc.value) and "The species is not sent." in str(exc.value)


@pytest.mark.parametrize("smiles", ["[H+]", "[2H+]", "[H-]", "[2H]O[2H]", "[13CH4]", "[3H][3H]"])
def test_a_hydrogen_or_an_isotope_that_tckdb_reads_without_loss_is_sent(smiles):
    species_from_smiles("X", smiles, multiplicity=1)


# --- the text check the identity reads through ------------------------------------------

def test_the_wildcard_backstop_refuses_an_atom_of_atomic_number_zero():
    """``[#0]`` and ``*`` are refused as text before RDKit reads them, so the check on the parsed molecule is a
    backstop for a spelling the text check does not know; it is tested on the molecule directly."""
    from tckdb_chemkin.species_smiles import SpeciesSmilesError, check_no_wildcard_atom

    for text in ("*C", "[#0]", "C[*]C", "[*:1]"):
        mol = Chem.MolFromSmiles(text)
        with pytest.raises(SpeciesSmilesError) as exc:
            check_no_wildcard_atom(mol)
        assert exc.value.problem == "wildcard_atom" and exc.value.position == 0
    check_no_wildcard_atom(Chem.MolFromSmiles("C[Xe]"))  # a heavy atom is not a wildcard
    check_no_wildcard_atom(Chem.MolFromSmiles("[#6]"))


@pytest.mark.parametrize(
    ("smiles", "problem", "position"),
    [("CC O", "whitespace", 2), ("CC\u00e9", "outside_alphabet", 2), ("*C", "wildcard_atom", 0),
     ("C[#0]", "wildcard_atom", 2), ("[1000C]", "isotope_out_of_range", 1),
     ("C[CH100]", "hydrogen_count_out_of_range", 4), ("[C+119]", "charge_out_of_range", 2)],
)
def test_the_text_check_says_what_is_wrong_and_where(smiles, problem, position):
    from tckdb_chemkin.species_smiles import SpeciesSmilesError, check_species_smiles

    with pytest.raises(SpeciesSmilesError) as exc:
        check_species_smiles(smiles)
    assert (exc.value.problem, exc.value.position) == (problem, position)
    assert str(exc.value).isascii() and f"position {position}" in str(exc.value)


def test_the_wrapper_keeps_its_exception_and_messages():
    from tckdb_chemkin.species_smiles import SpeciesSmilesError, check_species_smiles

    assert check_species_smiles("CCO") == "CCO"
    with pytest.raises(SpeciesSmilesError) as exc:
        check_species_smiles("CC O")
    assert isinstance(exc.value, ValueError)
    assert str(exc.value) == "whitespace inside the SMILES at position 2"
    assert exc.value.__cause__ is None


def test_a_problem_name_the_wrapper_does_not_list_is_still_a_species_smiles_error(monkeypatch):
    """A later tckdb-schemas patch may add a problem name; it is refused like the others, not a KeyError."""
    from tckdb_schemas.coded_error import CodedValidationError
    from tckdb_chemkin import species_smiles

    def refuse(text, **_):
        raise CodedValidationError(
            "species_smiles_invalid", "refused", context={"problem": "future_problem", "position": 4},
            message_prefix=False)

    monkeypatch.setattr(species_smiles, "_check_species_smiles", refuse)
    with pytest.raises(species_smiles.SpeciesSmilesError) as exc:
        species_smiles.check_species_smiles("CCO")
    assert (exc.value.problem, exc.value.position) == ("future_problem", 4)
    assert str(exc.value) == "future problem at position 4"


def test_the_text_check_reports_what_the_tckdb_schemas_module_refuses():
    """``tckdb_chemkin.species_smiles`` refuses exactly what ``tckdb_schemas.species_smiles`` refuses, with its
    problem and position."""
    from tckdb_schemas.coded_error import CodedValidationError
    from tckdb_schemas.species_smiles import check_species_smiles as theirs
    from tckdb_chemkin.species_smiles import SpeciesSmilesError, check_species_smiles as ours

    def verdict(check, text, error):
        try:
            check(text)
        except error as exc:
            return (exc.problem, exc.position) if error is SpeciesSmilesError else (
                exc.context["problem"], exc.context["position"])
        return None

    texts = TEXTS + ["CC O", "C\tC", "[C+119]", "[C+118]", "[CH100]", "[CH99]", "[0013C]", "[C:12]", "[#00]", "[#10]"]
    assert [t for t in texts
            if verdict(ours, t, SpeciesSmilesError) != verdict(theirs, t, CodedValidationError)] == []
    assert sum(verdict(ours, t, SpeciesSmilesError) is not None for t in texts) >= 8


# --- a simulated round trip through TCKDB's export ---------------------------------------

#: (deposited CSV row, the SPECIES line TCKDB's export writes for the entry the deposit lands on).
ROUND_TRIP = [
    ("A,C=C(C)[O],0,2", "C3H5O   ! SMILES=[CH2]C(C)=O  MULT=2 ref=sp_1"),
    ("B,C=C[C]=C,0,2", "C4H5   ! SMILES=[CH2]C=C=C  MULT=2 ref=sp_2"),
    ("C,C[C+](C)O,1,1", "C3H7O   ! SMILES=CC(C)=[OH+]  MULT=1 ref=sp_3"),
    ("D,O=C1C=CC=C[CH]1,0,2", "C6H5O   ! SMILES=[O]c1ccccc1  MULT=2 ref=sp_4"),
]


@pytest.mark.parametrize(("row", "line"), ROUND_TRIP, ids=[r.split(",")[0] for r, _ in ROUND_TRIP])
def test_simulated_tckdb_round_trip_compares_identity_not_text(ik, row, line):
    """The exported drawing is TCKDB's display form, so text comparison would call these different species."""
    import re

    name = row.split(",")[0]
    text = f"SPECIES\n{name}\nEND\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv("name,smiles,charge,multiplicity\n" + row + "\n"))
    (sent,) = resolver.resolve_mechanism(parse_mechanism(text)).values()

    exported = re.match(r"(\S+)\s+! SMILES=(\S+)\s+MULT=(\d+)", line)
    out_name, out_smiles, out_mult = exported.group(1), exported.group(2), int(exported.group(3))
    out_charge = Chem.GetFormalCharge(Chem.MolFromSmiles(out_smiles))

    assert out_name != sent.name
    assert out_smiles != sent.smiles
    assert Chem.MolToSmiles(Chem.MolFromSmiles(out_smiles)) != Chem.MolToSmiles(Chem.MolFromSmiles(sent.smiles))
    received = ik.tckdb_identity(_entry(out_smiles, out_charge, out_mult))
    assert received is not None
    assert received == ik.tckdb_identity(sent.identity_payload())
