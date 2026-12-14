"""The species identity key TCKDB computes, and the adapter's replica of it.

TCKDB keys a species on the FixedH InChI of a bond-free skeleton of its drawing, plus charge and
multiplicity, so two drawings of one delocalised molecule are one species. ``tckdb_chemkin.identity_key``
computes that key for the report and for idempotency keys; the payload still carries each drawing as written.

Parity with the backend has two parts:

* ``GOLDEN_KEYS`` below always runs. Every value was produced by running the backend function
  ``app.chemistry.identity_key.identity_key_of_smiles`` at TCKDB commit
  ``bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be``, not by the replica.
* ``test_identity_key_matches_the_tckdb_backend`` compares the replica with that function directly over every
  SMILES in this module. It runs only when ``TCKDB_BACKEND_PATH`` names a TCKDB ``backend/`` directory that
  imports ``app.chemistry.identity_key``, and fails instead of skipping when ``TCKDB_REQUIRE_BACKEND=1``.
"""

from __future__ import annotations

import os
import sys

import pytest
from rdkit import Chem

from tckdb_chemkin.identity import IdentityResolver, parse_species_map_csv
from tckdb_chemkin.parser import parse_mechanism

#: SMILES -> the key TCKDB's ``identity_key_of_smiles`` returned at the commit named in the module docstring.
#: A value that is empty (the backend refuses the SMILES, e.g. an impossible isotope) or starts with ``smiles:`` (a structure
#: InChI cannot encode) is recorded as "no key": the replica has none there.
GOLDEN_KEYS = {
    '[CH2]C=C': 'InChI=1/C3H5/c1-3-2/h3H,1-2H2',
    'C=C[CH2]': 'InChI=1/C3H5/c1-3-2/h3H,1-2H2',
    '[CH2]C#C': 'InChI=1/C3H3/c1-3-2/h1H,2H2',
    '[CH]=C=C': 'InChI=1/C3H3/c1-3-2/h1H,2H2',
    '[CH2]C(C)=O': 'InChI=1/C3H5O/c1-3(2)4/h1H2,2H3',
    'C=C(C)[O]': 'InChI=1/C3H5O/c1-3(2)4/h1H2,2H3',
    '[CH2]C=O': 'InChI=1/C2H3O/c1-2-3/h2H,1H2',
    'C=C[O]': 'InChI=1/C2H3O/c1-2-3/h2H,1H2',
    '[CH]=C=O': 'InChI=1/C2HO/c1-2-3/h1H',
    'C#C[O]': 'InChI=1/C2HO/c1-2-3/h1H',
    '[O]c1ccccc1': 'InChI=1/C6H5O/c7-6-4-2-1-3-5-6/h1-5H',
    'O=C1C=CC=C[CH]1': 'InChI=1/C6H5O/c7-6-4-2-1-3-5-6/h1-5H',
    '[CH2]c1ccccc1': 'InChI=1/C7H7/c1-7-5-3-2-4-6-7/h2-6H,1H2',
    'C=C1C=CC=C[CH]1': 'InChI=1/C7H7/c1-7-5-3-2-4-6-7/h2-6H,1H2',
    '[O]N=O': 'InChI=1/NO2/c2-1-3',
    'O=[N+][O-]': 'InChI=1/NO2/c2-1-3',
    'C[N+](=O)[O-]': 'InChI=1/CH3NO2/c1-2(3)4/h1H3',
    'CN(->O)=O': 'InChI=1/CH3NO2/c1-2(3)4/h1H3',
    '[CH2-]C=O': 'InChI=1/C2H3O/c1-2-3/h2H,1H2',
    'C=C[O-]': 'InChI=1/C2H3O/c1-2-3/h2H,1H2',
    '[CH2+]C=C': 'InChI=1/C3H5/c1-3-2/h3H,1-2H2',
    'C=C[CH2+]': 'InChI=1/C3H5/c1-3-2/h3H,1-2H2',
    '[CH2+]O': 'InChI=1/CH3O/c1-2/h2H,1H2',
    'C=[OH+]': 'InChI=1/CH3O/c1-2/h2H,1H2',
    'C[C+](C)O': 'InChI=1/C3H7O/c1-3(2)4/h4H,1-2H3',
    'CC(C)=[OH+]': 'InChI=1/C3H7O/c1-3(2)4/h4H,1-2H3',
    '[C-]#[O+]': 'InChI=1/CO/c1-2',
    '[C]=O': 'InChI=1/CO/c1-2',
    'C=C[C]=C': 'InChI=1/C4H5/c1-3-4-2/h3H,1-2H2',
    '[CH2]C=C=C': 'InChI=1/C4H5/c1-3-4-2/h3H,1-2H2',
    'CC=O': 'InChI=1/C2H4O/c1-2-3/h2H,1H3',
    'C=CO': 'InChI=1/C2H4O/c1-2-3/h2-3H,1H2',
    'O=c1cccc[nH]1': 'InChI=1/C5H5NO/c7-5-3-1-2-4-6-5/h1-4,6H',
    'Oc1ccccn1': 'InChI=1/C5H5NO/c7-5-3-1-2-4-6-5/h1-4,7H',
    'CON=O': 'InChI=1/CH3NO2/c1-4-2-3/h1H3',
    'C1CC1': 'InChI=1/C3H6/c1-2-3-1/h1-3H2',
    'C=CC': 'InChI=1/C3H6/c1-3-2/h3H,1H2,2H3',
    'C=C': 'InChI=1/C2H4/c1-2/h1-2H2',
    '[CH2][CH2]': 'InChI=1/C2H4/c1-2/h1-2H2',
    '[O][O]': 'InChI=1/O2/c1-2',
    'O=O': 'InChI=1/O2/c1-2',
    '[CH2]': 'InChI=1/CH2/h1H2',
    'O': 'InChI=1/H2O/h1H2',
    '[2H]O[2H]': 'InChI=1/H2O/h1H2',
    'C': 'InChI=1/CH4/h1H4',
    '[13CH4]': 'InChI=1/CH4/h1H4',
    'C/C=C/C': 'InChI=1/C4H8/c1-3-4-2/h3-4H,1-2H3',
    'C/C=C\\C': 'InChI=1/C4H8/c1-3-4-2/h3-4H,1-2H3',
    'CC=CC': 'InChI=1/C4H8/c1-3-4-2/h3-4H,1-2H3',
    'F[C@H](Cl)Br': 'InChI=1/CHBrClF/c2-1(3)4/h1H',
    'F[C@@H](Cl)Br': 'InChI=1/CHBrClF/c2-1(3)4/h1H',
    'FC(Cl)Br': 'InChI=1/CHBrClF/c2-1(3)4/h1H',
    '[Li]C#N': 'InChI=1/CN.Li/c1-2;/rCLiN/c2-1-3',
    '[Li][N+]#[C-]': 'InChI=1/CN.Li/c1-2;/rCLiN/c1-3-2',
    '[Li]N#C': 'InChI=1/CHN.Li/c1-2;/h1H;/rCHLiN/c1-3-2/h1H',
    'C[NH3+]': 'InChI=1/CH5N/c1-2/h2H2,1H3/p+1/fCH6N/h2H/q+1',
    'C[N+](C)(C)C': 'InChI=1/C4H12N/c1-5(2,3)4/h1-4H3/q+1',
    '[Ar]': 'InChI=1/Ar',
    'N#N': 'InChI=1/N2/c1-2',
    '[H]': 'InChI=1/H',
    '[O]O': 'InChI=1/HO2/c1-2/h1H',
    '[H][H]': 'InChI=1/H2/h1H',
    '[OH]': 'InChI=1/HO/h1H',
    '[OH-]': 'InChI=1/HO/h1H',
    '[CH3]': 'InChI=1/CH3/h1H3',
    '[CH3+]': 'InChI=1/CH3/h1H3',
    '[NH]': 'InChI=1/HN/h1H',
    '[NH4+]': 'InChI=1/H3N/h1H3/p+1/fH4N/h1H/q+1',
    '[H][N+]([H])([H])[H]': 'InChI=1/H3N/h1H3/p+1/fH4N/h1H/q+1',
    'C[N+](C)(C)[O-]': 'InChI=1/C3H9NO/c1-4(2,3)5/h1-3H3/q+1',
    'CN(C)(C)->O': 'InChI=1/C3H9NO/c1-4(2,3)5/h1-3H3/q+1',
    'CCO': 'InChI=1/C2H6O/c1-2-3/h3H,2H2,1H3',
    'OCC': 'InChI=1/C2H6O/c1-2-3/h3H,2H2,1H3',
    'C(O)C': 'InChI=1/C2H6O/c1-2-3/h3H,2H2,1H3',
    'CC(C)=O': 'InChI=1/C3H6O/c1-3(2)4/h1-2H3',
    'C=C(C)O': 'InChI=1/C3H6O/c1-3(2)4/h4H,1H2,2H3',
    'NC=O': 'InChI=1/CH3NO/c2-1-3/h1H,2H2',
    'N=CO': 'InChI=1/CH3NO/c2-1-3/h1-3H',
    'CN=O': 'InChI=1/CH3NO/c1-2-3/h1H3',
    'C=NO': 'InChI=1/CH3NO/c1-2-3/h3H,1H2',
    '[N-]=[N+]=O': 'InChI=1/N2O/c1-2-3',
    'N#[N+][O-]': 'InChI=1/N2O/c1-2-3',
    'C=[N+]=[N-]': 'InChI=1/CH2N2/c1-3-2/h1H2',
    '[CH2-][N+]#N': 'InChI=1/CH2N2/c1-3-2/h1H2',
    'C[C](C)C=O': 'InChI=1/C4H7O/c1-4(2)3-5/h3H,1-2H3',
    'CC(C)=C[O]': 'InChI=1/C4H7O/c1-4(2)3-5/h3H,1-2H3',
    'C=[C]C=C': 'InChI=1/C4H5/c1-3-4-2/h3H,1-2H2',
    '[CH]=CC=C': 'InChI=1/C4H5/c1-3-4-2/h1,3-4H,2H2',
    'CC=[OH+]': 'InChI=1/C2H5O/c1-2-3/h2-3H,1H3',
    '[CH2+]CO': 'InChI=1/C2H5O/c1-2-3/h3H,1-2H2',
    '[CH2-]C=C': 'InChI=1/C3H5/c1-3-2/h3H,1-2H2',
    'c1ccccc1': 'InChI=1/C6H6/c1-2-4-6-5-3-1/h1-6H',
    '[Na+]': 'InChI=1/Na',
    '[Cl-]': 'InChI=1/Cl',
    '*C': '',
    'CC O': '',
    'C C': '',
    'CC\tO': '',
    'CC\u00e9': '',
    'C~C': '',
    '[C+200]': '',
    '[CH100]': '',
    '[1000C]': '',
    '[#0]': '',
    '[#6]': 'InChI=1/C',
    'C.C': 'InChI=1/2CH4/h2*1H4',
    '[5C]': '',
    '[100C]': '',
    '[1C]': '',
    '[5C]C': '',
    '[13C]': 'InChI=1/C',
    '[13C]C': 'InChI=1/C2H3/c1-2/h1H3',
    '[3H]C': 'InChI=1/CH4/h1H4',
    '[2H][2H]': 'InChI=1/H2/h1H',
    '[35Cl]': 'InChI=1/Cl',
    '[37ClH]': 'InChI=1/ClH/h1H',
    '[200Hg]': 'InChI=1/Hg',
    '[2H]C([2H])([2H])[2H]': 'InChI=1/CH4/h1H4',
    'O=C=O': 'InChI=1/CO2/c2-1-3',
    '[H]C([H])([H])[H]': 'InChI=1/CH4/h1H4',
    '[2H]C': 'InChI=1/CH4/h1H4',
    'C[18OH]': 'InChI=1/CH4O/c1-2/h2H,1H3',
    '[1H]C': 'InChI=1/CH4/h1H4',
}

#: The pairs of TCKDB's own identity fixtures (``backend/tests/fixtures/identity/{resonance,tautomers,spin,charge}.json``
#: at that commit): (id, expected, [(smiles, charge, multiplicity), ...]). "same" means one species entry, "distinct"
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

#: Drawings of one molecule that the key must put together.
RESONANCE_PAIRS = [
    ("[CH2]C=C", "C=C[CH2]"),
    ("[CH2]C#C", "[CH]=C=C"),
    ("[CH2]C(C)=O", "C=C(C)[O]"),
    ("[CH2]C=O", "C=C[O]"),
    ("[CH]=C=O", "C#C[O]"),
    ("[O]c1ccccc1", "O=C1C=CC=C[CH]1"),
    ("[CH2]c1ccccc1", "C=C1C=CC=C[CH]1"),
    ("[O]N=O", "O=[N+][O-]"),
    ("C[N+](=O)[O-]", "CN(->O)=O"),
    ("[CH2-]C=O", "C=C[O-]"),
    ("[CH2+]C=C", "C=C[CH2+]"),
    ("[CH2+]O", "C=[OH+]"),
    ("C[C+](C)O", "CC(C)=[OH+]"),
    ("[C-]#[O+]", "[C]=O"),
    ("C=C[C]=C", "[CH2]C=C=C"),
    ("C=C", "[CH2][CH2]"),
    ("[O][O]", "O=O"),
]

#: Constitutions that are different molecules and keep different keys.
DISTINCT_PAIRS = [
    ("CC=O", "C=CO"),
    ("O=c1cccc[nH]1", "Oc1ccccn1"),
    ("CON=O", "C[N+](=O)[O-]"),
    ("[Li]C#N", "[Li][N+]#[C-]"),
    ("C1CC1", "C=CC"),
]

ALL_SMILES = sorted(
    set(GOLDEN_KEYS)
    | {s for pair in RESONANCE_PAIRS + DISTINCT_PAIRS for s in pair}
    | {s for _, _, members in TCKDB_FIXTURE_CASES for s, _, _ in members}
)


@pytest.fixture(scope="module")
def ik():
    """The module under test. Importing it inside a fixture makes each test fail on its own while it is missing."""
    from tckdb_chemkin import identity_key

    return identity_key


def _entry(smiles, charge=0, multiplicity=1, kind="molecule"):
    return {"molecule_kind": kind, "smiles": smiles, "charge": charge, "multiplicity": multiplicity}


# --- the key ----------------------------------------------------------------------------


@pytest.mark.parametrize(("a", "b"), RESONANCE_PAIRS)
def test_resonance_drawings_share_one_key(ik, a, b):
    key = ik.species_identity_key(a)
    assert key is not None and key.startswith("InChI=1/")
    assert ik.species_identity_key(b) == key


@pytest.mark.parametrize(("a", "b"), DISTINCT_PAIRS)
def test_tautomers_isomers_and_linkage_isomers_keep_two_keys(ik, a, b):
    ka, kb = ik.species_identity_key(a), ik.species_identity_key(b)
    assert ka is not None and kb is not None
    assert ka != kb


def test_isotopes_and_stereo_do_not_enter_the_key(ik):
    assert ik.species_identity_key("O") == ik.species_identity_key("[2H]O[2H]")
    assert ik.species_identity_key("C") == ik.species_identity_key("[13CH4]")
    assert ik.species_identity_key("C/C=C/C") == ik.species_identity_key("C/C=C\\C") == ik.species_identity_key("CC=CC")
    assert ik.species_identity_key("F[C@H](Cl)Br") == ik.species_identity_key("F[C@@H](Cl)Br")


def test_keys_match_tckdb_at_the_recorded_commit(ik):
    """The checked-in table: what the backend's own function returned for each SMILES."""
    assert len(GOLDEN_KEYS) >= 90
    wrong = {}
    for smiles, golden in GOLDEN_KEYS.items():
        expected = None if golden == "" or golden.startswith("smiles:") else golden
        got = ik.species_identity_key(smiles)
        if got != expected:
            wrong[smiles] = (got, expected)
    assert wrong == {}
    # Spot checks that a reader can check by eye.
    assert ik.species_identity_key("[CH2]C=C") == "InChI=1/C3H5/c1-3-2/h3H,1-2H2"
    assert ik.species_identity_key("C[NH3+]") == "InChI=1/CH5N/c1-2/h2H2,1H3/p+1/fCH6N/h2H/q+1"
    assert ik.species_identity_key("[Ar]") == "InChI=1/Ar"


@pytest.mark.parametrize(("case", "expected", "members"), TCKDB_FIXTURE_CASES, ids=[c[0] for c in TCKDB_FIXTURE_CASES])
def test_tckdb_identity_fixtures_are_read_the_same_way(ik, case, expected, members):
    """TCKDB's own fixtures: one species when (key, charge, multiplicity) agree, two when they do not."""
    triples = {ik.tckdb_identity(_entry(s, q, m)) for s, q, m in members}
    assert None not in triples
    assert (len(triples) == 1) == (expected == "same")


def test_spin_and_charge_stay_in_the_identity(ik):
    singlet, triplet = _entry("[CH2]", 0, 1), _entry("[CH2]", 0, 3)
    assert ik.species_identity_key("[CH2]") == "InChI=1/CH2/h1H2"
    assert ik.tckdb_identity(singlet) != ik.tckdb_identity(triplet)
    assert ik.tckdb_identity(singlet)[0] == ik.tckdb_identity(triplet)[0]
    anion, cation = _entry("[CH2-]C=C", -1, 1), _entry("C=C[CH2+]", 1, 1)
    assert ik.tckdb_identity(anion)[0] == ik.tckdb_identity(cation)[0]
    assert ik.tckdb_identity(anion) != ik.tckdb_identity(cation)
    assert ik.tckdb_identity(_entry("C=C[CH2]", 0, 2)) == ik.tckdb_identity(_entry("[CH2]C=C", 0, 2))


def test_no_identity_for_pseudo_or_unencodable(ik):
    pseudo = _entry("A", 0, 1, kind="pseudo")
    assert ik.tckdb_identity(pseudo) is None
    assert ik.key_basis(pseudo) == "pseudo:A"
    assert ik.species_identity_key("*C") is None
    assert ik.tckdb_identity(_entry("*C")) is None
    assert ik.key_basis(_entry("*C")) == "smiles:*C"
    assert ik.species_identity_key("C(") is None
    assert ik.key_basis(_entry("[CH2]C=C", 0, 2)) == "InChI=1/C3H5/c1-3-2/h3H,1-2H2"


def test_a_structure_inchi_cannot_encode_has_no_key(ik, monkeypatch):
    """No valid text was found that InChI cannot encode: the skeleton is atoms and single bonds, and a search over
    every element alone, every pair of elements, charges, hydrogen counts and 20000 random drawings found none. The
    backend keys such a drawing on a display-form SMILES the replica does not compute, so the replica says no key;
    this test reaches that branch by making InChI return nothing."""
    monkeypatch.setattr(ik.Chem, "MolToInchi", lambda *args, **kwargs: "")
    assert ik.species_identity_key.__wrapped__("CCO") is None  # the cached function is bypassed on purpose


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


@pytest.mark.parametrize("smiles", ["[5C]", "[100C]", "[1C]", "[5C]C"])
def test_an_impossible_isotope_has_no_key(ik, smiles):
    """The backend validates isotopes and returns an empty key; the replica has none either."""
    assert GOLDEN_KEYS[smiles] == ""
    assert ik.species_identity_key(smiles) is None
    assert ik.tckdb_identity(_entry(smiles)) is None
    assert ik.key_basis(_entry(smiles)) == f"smiles:{smiles}"


def test_a_real_isotope_still_has_a_key(ik):
    assert ik.species_identity_key("[13C]") == "InChI=1/C"
    assert ik.species_identity_key("[37ClH]") == "InChI=1/ClH/h1H"


#: SMILES text TCKDB refuses before it computes a key: whitespace, a character outside the SMILES alphabet, a query
#: feature (``~``), a wildcard atom however it is spelled (``*``, ``[#0]``) and a number RDKit would wrap around.
REFUSED_TEXT = ["CC O", "C C", "CC\tO", "CC\u00e9", "C~C", "[C+200]", "[CH100]", "[1000C]", "[#0]", "*C"]


@pytest.mark.parametrize("smiles", REFUSED_TEXT)
def test_text_tckdb_refuses_has_no_key(ik, smiles):
    """The backend refuses this text before RDKit sees it; RDKit alone would read most of it as another molecule."""
    assert GOLDEN_KEYS[smiles] == ""
    assert ik.species_identity_key(smiles) is None
    assert ik.tckdb_identity(_entry(smiles)) is None
    assert ik.key_basis(_entry(smiles)) == f"smiles:{smiles}"


@pytest.mark.parametrize(("smiles", "key"), [("[#6]", "InChI=1/C"), ("C.C", "InChI=1/2CH4/h2*1H4")])
def test_text_next_to_the_refused_text_still_has_a_key(ik, smiles, key):
    assert GOLDEN_KEYS[smiles] == key
    assert ik.species_identity_key(smiles) == key


def test_the_replica_names_the_commit_it_mirrors(ik):
    assert ik.TCKDB_COMMIT == "bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be"


# --- the comparison with the real backend function ---------------------------------------


def _unavailable(reason):
    if os.environ.get("TCKDB_REQUIRE_BACKEND") == "1":
        pytest.fail(f"TCKDB_REQUIRE_BACKEND=1 but {reason}")
    pytest.skip(reason)


def _backend_identity_key_of_smiles():
    """The backend's ``identity_key_of_smiles``, imported from ``TCKDB_BACKEND_PATH`` (skip, or fail when required)."""
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to a TCKDB backend/ directory to compare with the real function")
    sys.path.insert(0, backend)
    try:
        # The function imports app.chemistry.species (and, for a key InChI cannot encode, app.chemistry.resonance)
        # when it is called; import both here so a module the fetch lacks reads as "unavailable", not as an error
        # in the middle of the comparison.
        import app.chemistry.resonance  # noqa: F401
        import app.chemistry.species  # noqa: F401
        from app.chemistry.identity_key import identity_key_of_smiles
    except ImportError as exc:
        _unavailable(f"the backend's identity key is not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)
    return identity_key_of_smiles


def test_identity_key_matches_the_tckdb_backend(ik):
    backend_key = _backend_identity_key_of_smiles()
    wrong = {}
    for smiles in ALL_SMILES:
        theirs = backend_key(smiles)
        expected = None if theirs == "" or theirs.startswith("smiles:") else theirs
        got = ik.species_identity_key(smiles)
        if got != expected:
            wrong[smiles] = (got, theirs)
    assert wrong == {}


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

    texts = ALL_SMILES + ["CC O", "C\tC", "[C+119]", "[C+118]", "[CH100]", "[CH99]", "[0013C]", "[C:12]", "[#00]", "[#10]"]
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
