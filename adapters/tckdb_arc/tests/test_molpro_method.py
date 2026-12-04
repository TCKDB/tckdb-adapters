"""The method a Molpro single point is declared at: the one whose energy ARC's parser took.

ARC's Molpro parser (``parse_e_elect``) prefers the Davidson-corrected MRCI energy and reads the
``CCSD(T)-F12a`` or ``-F12b`` line by the basis. TCKDB checks a declared ``MRCI+Q`` against the
Davidson line and ``CCSD(T)-F12a`` against the F12a line. The method is renamed only where
output.yml states what that rule reads (the job's recorded deck, the level's basis).
"""

import copy

import pytest

from _contract import contract_validate
from _backend_level_rules import calculations_by_key, energy_level_verdict
from _input_options import GAUSSIAN_FREQ, GAUSSIAN_OPT, overlay_decks
from test_arc_schema_1_3_levels import LVL, _adapter, _calcs, _codes, _doc13, _species_payload
from tckdb_arc.molpro_method import molpro_method_taken
from tckdb_core.level_rules import levels_agree

MRCI_DECK = """***,X
{casscf;
 maxit,999;
 wf,spin=0,charge=0;
}

{mrci;
 maxit,999;
 wf,spin=0,charge=0;
}

E_mrci=energy;
E_mrci_Davidson=energd;

table,E_mrci,E_mrci_Davidson;
"""
MRCI_F12_DECK = MRCI_DECK.replace("{mrci;", "{mrci-f12;")
MRCI_WITHOUT_REQUEST = MRCI_DECK.replace("E_mrci_Davidson=energd;", "")
CCSD_DECK = "***,X\nbasis=cc-pVTZ-F12\n{ccsd(t)-f12;}\n"


def _taken(method, basis=None, *, program="molpro", calc_type="sp", decks=()):
    return molpro_method_taken(method=method, basis=basis, program=program, calc_type=calc_type, decks=decks)


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,deck,declared", [
    ("mrci", MRCI_DECK, "mrci+q"),
    ("MRCI", MRCI_DECK, "mrci+q"),
    ("mrci-f12", MRCI_F12_DECK, "mrci-f12+q"),
])
def test_a_davidson_request_in_the_deck_declares_the_davidson_method(method, deck, declared):
    assert _taken(method, "cc-pvtz-f12", decks=[deck]) == (declared, "davidson_energy_requested_by_the_deck")


@pytest.mark.parametrize("decks", [
    [], [None], [""], [MRCI_WITHOUT_REQUEST], [MRCI_F12_DECK], [MRCI_DECK, MRCI_WITHOUT_REQUEST],
], ids=["no_deck", "null_deck", "empty_deck", "no_davidson_request", "f12_deck_for_plain_mrci", "one_of_two"])
def test_without_the_decks_statement_mrci_is_left_as_recorded(decks):
    assert _taken("mrci", "cc-pvtz", decks=decks) is None


@pytest.mark.parametrize("basis,declared", [
    ("cc-pVTZ-F12", "ccsd(t)-f12a"), ("cc-pvdz-f12", "ccsd(t)-f12a"),
    ("cc-pVQZ-F12", "ccsd(t)-f12b"), ("cc-pv5z-f12", "ccsd(t)-f12b"), ("cc-pv6z-f12", "ccsd(t)-f12b"),
])
def test_the_f12_convention_follows_the_stated_basis(basis, declared):
    assert _taken("ccsd(t)-f12", basis) == (declared, "f12_convention_from_the_stated_basis")


@pytest.mark.parametrize("basis", [None, "", "def2-tzvp", "def2-qzvp"])
def test_an_f12_method_whose_basis_names_no_convention_is_left_as_recorded(basis):
    assert _taken("ccsd(t)-f12", basis) is None


@pytest.mark.parametrize("kwargs", [
    dict(program="orca"), dict(program=None), dict(calc_type="opt"), dict(calc_type="freq"),
    dict(method="ccsd(t)-f12a"), dict(method="ccsd(t)-f12b"), dict(method="mrci+q"), dict(method="ccsd(t)"),
    dict(method="casscf_mrci"), dict(method="mrci-f12+q"), dict(method="dlpno-ccsd(t)-f12"),
])
def test_nothing_else_is_renamed(kwargs):
    call = dict(method="ccsd(t)-f12", basis="cc-pvtz-f12", program="molpro", calc_type="sp", decks=[MRCI_DECK])
    call.update(kwargs)
    assert molpro_method_taken(**call) is None


# ---------------------------------------------------------------------------
# through the routes
# ---------------------------------------------------------------------------

def _molpro_doc(method, basis, deck=None):
    doc = _doc13()
    for record in doc["species"]:
        record["levels"]["sp"] = {"method": method, "basis": basis}
        record["ess_software"]["sp"] = "molpro"
        record["ess_versions"]["sp"] = "Molpro 2022.3"
        overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
        record["sp_route"] = None
    doc["sp_level"] = {"method": method, "basis": basis, "software": "molpro"}
    return doc


def _build(tmp_path, doc, label=None):
    label = label or doc["species"][0]["label"]
    adapter = _adapter(tmp_path)
    marked = adapter._with_adaptive_levels(doc, [])
    record = next(r for r in marked["species"] if r["label"] == label)
    warnings = []
    payload = adapter._build_computed_species_payload(
        output_doc=marked, species_record=record, conformer_key="c0", warnings=warnings)
    adapter._report_adaptive_omissions(marked, warnings)
    return payload, warnings


def test_the_davidson_value_is_declared_mrci_plus_q_and_the_sidecar_says_so(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK))
    sp = _calcs(payload)["sp"]
    assert sp["level_of_theory"] == {"method": "mrci+q", "basis": "cc-pvtz"}
    (note,) = [w for w in warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert note["field"] == "sp.level_of_theory"
    assert note["context"]["action"] == "method_declared_as_taken"
    assert note["context"]["detail"] == "mrci -> mrci+q; davidson_energy_requested_by_the_deck"
    assert note["message"].isascii()


def test_an_mrci_deck_without_the_davidson_request_keeps_the_recorded_method(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_WITHOUT_REQUEST))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": "mrci", "basis": "cc-pvtz"}
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


def test_mrci_without_a_recorded_deck_keeps_the_recorded_method(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz"))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": "mrci", "basis": "cc-pvtz"}
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


@pytest.mark.parametrize("basis,declared", [("cc-pvtz-f12", "ccsd(t)-f12a"), ("cc-pvqz-f12", "ccsd(t)-f12b")])
def test_the_f12_convention_is_declared_on_the_sp_calculation(tmp_path, basis, declared):
    payload, warnings = _build(tmp_path, _molpro_doc("ccsd(t)-f12", basis, CCSD_DECK))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": declared, "basis": basis}
    (note,) = [w for w in warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert note["context"]["detail"] == f"ccsd(t)-f12 -> {declared}; f12_convention_from_the_stated_basis"


def test_only_the_sp_calculation_is_renamed(tmp_path):
    payload, _ = _build(tmp_path, _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK))
    calcs = _calcs(payload)
    assert calcs["opt"]["level_of_theory"] == LVL and calcs["freq"]["level_of_theory"] == LVL


def test_a_non_molpro_sp_is_not_renamed(tmp_path):
    doc = _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK)
    for record in doc["species"]:
        record["ess_software"]["sp"] = "orca"
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12"
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


def _thermo_doc(method, basis, deck):
    doc = _molpro_doc(method, basis, deck)
    record = doc["species"][0]
    record["is_cyclic"] = False
    record["internal_rotors"] = {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}
    record["thermo"] = {"h298_kj_mol": -100.0, "s298_j_mol_k": 200.0, "standard_state_pressure_pa": 101325.0,
                        "atom_corrections_applied": True, "bond_corrections_applied": True,
                        "atom_corrections_level": {"method": method, "basis": basis}}
    return doc


@pytest.mark.parametrize("method,basis,deck,declared", [
    ("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a"),
    ("ccsd(t)-f12", "cc-pvqz-f12", CCSD_DECK, "ccsd(t)-f12b"),
    ("mrci", "cc-pvtz", MRCI_DECK, "mrci+q"),
    ("mrci-f12", "cc-pvtz-f12", MRCI_F12_DECK, "mrci-f12+q"),
])
def test_the_thermo_energy_level_is_the_renamed_sp_level_and_the_enthalpy_is_kept(tmp_path, method, basis, deck, declared):
    """ARC states the plain method; the sp calculation and the thermo's energy level carry the refined one."""
    payload, _ = _build(tmp_path, _thermo_doc(method, basis, deck))
    sp = _calcs(payload)["sp"]
    assert sp["level_of_theory"]["method"] == declared
    thermo = payload["thermo"]
    assert thermo["energy_level_of_theory"] == sp["level_of_theory"]
    assert thermo["h298_kj_mol"] == -100.0
    assert energy_level_verdict(thermo, calculations_by_key(*_calcs(payload).values())) is None


# ---------------------------------------------------------------------------
# the core's comparison of a calculation's level with a stated one
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("refined,plain", [
    ("mrci+q", "mrci"), ("MRCI-F12+Q", "mrci-f12"), ("ccsd(t)-f12a", "ccsd(t)-f12"), ("ccsd(t)-f12b", "CCSD(T)-F12"),
])
def test_a_refined_method_agrees_with_the_method_it_refines_and_not_the_other_way_round(refined, plain):
    a, b = {"method": refined, "basis": "cc-pvtz-f12"}, {"method": plain, "basis": "cc-pvtz-f12"}
    assert levels_agree(a, b)
    assert not levels_agree(b, a)


@pytest.mark.parametrize("a,b", [
    ({"method": "mrci+q", "basis": "x"}, {"method": "mrci-f12", "basis": "x"}),
    ({"method": "ccsd(t)-f12a", "basis": "x"}, {"method": "ccsd(t)-f12b", "basis": "x"}),
    ({"method": "ccsd(t)-f12a", "basis": "x"}, {"method": "ccsd(t)", "basis": "x"}),
    ({"method": "mrci+q", "basis": "x"}, {"method": "mrci", "basis": "y"}),
    ({"method": "mrci+q", "basis": "x", "dispersion": "d3"}, {"method": "mrci", "basis": "x"}),
])
def test_a_refinement_does_not_hide_another_difference(a, b):
    assert not levels_agree(a, b)
