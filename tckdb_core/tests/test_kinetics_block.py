"""The producer-agnostic kinetics block pieces, tested with plain values (no producer, no file)."""

import math

import pytest
from pydantic import ValidationError
from tckdb_schemas.workflows.computed_reaction_upload import BundleKineticsIn, KineticsSourceCalculationIn

from tckdb_core.adapter_warnings import WarningSink
from tckdb_core.kinetics_block import (
    MAX_ARRHENIUS_T0_K,
    T0_NOT_STATED,
    ArrheniusFindingKind,
    arrhenius_fields,
    calculation_multiplicities,
    mark_interpretation,
    reused_result_origin,
    source_calculation_links,
)
from tckdb_core.testing.contract import contract_validate

KIND = ArrheniusFindingKind


def _fields(**overrides):
    values = {"a": 4.2e12, "a_units": "per_s", "n": 1.5, "ea": 40.0, "ea_units": "kj_mol", "t0_k": T0_NOT_STATED}
    values.update(overrides)
    return arrhenius_fields(**values)


def _kinds(result):
    return [(f.kind, f.quantity) for f in result.findings]


# --- the rate fields -----------------------------------------------------------------------------------------

def test_a_complete_rate_gives_its_fields_in_payload_order_and_no_findings():
    result = _fields(tmin_k=300, tmax_k=2000, n_uncertainty=0.1, d_ea=0.5, d_ea_units="kj_mol", a_uncertainty=1.2)
    assert result.findings == ()
    assert list(result.fields) == [
        "a", "a_units", "n", "reported_ea", "reported_ea_units", "tmin_k", "tmax_k", "n_uncertainty",
        "d_reported_ea", "a_uncertainty", "a_uncertainty_kind"]
    assert result.fields["a_uncertainty_kind"] == "multiplicative"
    contract_validate(BundleKineticsIn, {
        "reactant_keys": ["r"], "product_keys": ["p"], "model_kind": "modified_arrhenius", **result.fields})


@pytest.mark.parametrize("a", [0, 0.0, -1.0, math.nan, math.inf, -math.inf])
def test_an_a_that_is_not_a_finite_number_above_zero_refuses_the_record(a):
    result = _fields(a=a, tmin_k=300)
    assert result.fields is None
    (finding,) = result.findings
    assert finding.kind is KIND.A_NOT_POSITIVE and finding.quantity == "a"
    assert finding.detail == "kinetics_arrhenius_a_not_positive" and "field" in finding.context


def test_the_sign_rule_judges_a_even_when_its_unit_is_missing():
    assert _fields(a=-3.0, a_units=None).fields is None


def test_a_with_no_unit_is_left_out_with_its_unit_and_the_rest_is_kept():
    result = _fields(a_units=None)
    assert "a" not in result.fields and "a_units" not in result.fields
    assert result.fields["n"] == 1.5 and result.fields["reported_ea"] == 40.0
    assert _kinds(result) == [(KIND.UNIT_NOT_RECOGNIZED, "a")]
    assert result.findings[0].value == 4.2e12


def test_a_malformed_number_is_left_out_not_raised():
    result = _fields(a="x", n="y", tmin_k="z", n_uncertainty="w", a_uncertainty="v")
    assert set(result.fields) == {"reported_ea", "reported_ea_units"}
    assert [(f.kind, f.quantity, f.value) for f in result.findings] == [
        (KIND.MALFORMED, "a", "x"), (KIND.MALFORMED, "n", "y"), (KIND.MALFORMED, "tmin_k", "z"),
        (KIND.MALFORMED, "n_uncertainty", "w"), (KIND.MALFORMED, "a_uncertainty", "v")]
    assert all(f.detail for f in result.findings)


@pytest.mark.parametrize("t0,sent", [
    (T0_NOT_STATED, None), (1, None), (1.0, None), (298.15, 298.15), (300, 300.0), (MAX_ARRHENIUS_T0_K, MAX_ARRHENIUS_T0_K),
    ("300", 300.0)])
def test_a_usable_t0_is_sent_unless_it_is_1_k_and_a_is_unnormalised(t0, sent):
    result = _fields(t0_k=t0)
    assert result.fields["a"] == 4.2e12
    assert result.fields.get("t0_k") == sent
    assert result.findings == ()


@pytest.mark.parametrize("t0", [None, 0, -5, MAX_ARRHENIUS_T0_K + 0.5, "x", True, False, math.nan, math.inf])
def test_a_stated_but_unusable_t0_drops_a_and_its_unit_not_the_record(t0):
    result = _fields(t0_k=t0)
    assert "a" not in result.fields and "a_units" not in result.fields and "t0_k" not in result.fields
    assert result.fields["n"] == 1.5 and "reported_ea" in result.fields
    assert _kinds(result) == [(KIND.T0_UNUSABLE, "t0_k")]


def test_t0_k_has_no_default_so_no_producer_gets_the_1_k_reading_unasked():
    with pytest.raises(TypeError, match="t0_k"):
        arrhenius_fields(a=4.2e12, a_units="per_s")


def test_t0_is_not_judged_when_a_is_not_sent():
    assert _fields(a=None, t0_k="x").findings == ()
    assert "t0_k" not in _fields(a=None, t0_k=300).fields


def test_an_ea_with_no_unit_leaves_out_the_pair():
    result = _fields(ea_units=None)
    assert "reported_ea" not in result.fields and "reported_ea_units" not in result.fields
    assert _kinds(result) == [(KIND.UNIT_NOT_RECOGNIZED, "ea")]


def test_a_temperature_bound_that_is_not_above_zero_is_left_out():
    result = _fields(tmin_k=0, tmax_k=-1)
    assert "tmin_k" not in result.fields and "tmax_k" not in result.fields
    assert _kinds(result) == [(KIND.NON_POSITIVE, "tmin_k"), (KIND.NON_POSITIVE, "tmax_k")]


def test_d_ea_is_sent_only_in_the_unit_of_the_ea_that_is_sent():
    assert _fields(d_ea=0.5, d_ea_units="kj_mol").fields["d_reported_ea"] == 0.5
    mismatch = _fields(d_ea=0.5, d_ea_units="kcal_mol")
    assert "d_reported_ea" not in mismatch.fields
    assert _kinds(mismatch) == [(KIND.D_EA_UNIT_AMBIGUOUS, "d_ea")]
    assert mismatch.findings[0].context == {"reported_ea_units_sent": True}
    no_unit = _fields(d_ea=0.5, d_ea_units=None)
    assert _kinds(no_unit) == [(KIND.D_EA_UNIT_AMBIGUOUS, "d_ea")]


def test_d_ea_is_not_sent_when_the_ea_pair_is_not():
    result = _fields(ea=None, ea_units="kj_mol", d_ea=0.5, d_ea_units="kj_mol")
    assert "d_reported_ea" not in result.fields
    assert result.findings[0].context == {"reported_ea_units_sent": False}


def test_a_multiplicative_factor_below_one_is_left_out_and_one_is_kept():
    assert _kinds(_fields(a_uncertainty=0.5)) == [(KIND.A_UNCERTAINTY_BELOW_ONE, "a_uncertainty")]
    assert "a_uncertainty" not in _fields(a_uncertainty=0.5).fields
    assert _fields(a_uncertainty=1.0).fields["a_uncertainty"] == 1.0


def test_nothing_stated_gives_no_fields_and_no_findings():
    result = arrhenius_fields(t0_k=T0_NOT_STATED)
    assert result.fields == {} and result.findings == ()


# --- the source links ----------------------------------------------------------------------------------------

def test_the_links_are_in_the_order_reactants_products_ts_energy_freq_irc():
    links = source_calculation_links(
        reactant_energy_keys=["r0_sp", "r1_sp"], product_energy_keys=["p0_sp"], ts_energy_key="ts_sp",
        ts_freq_key="ts_freq", ts_irc_key="ts_irc")
    assert links == [
        {"calculation_key": "r0_sp", "role": "reactant_energy"},
        {"calculation_key": "r1_sp", "role": "reactant_energy"},
        {"calculation_key": "p0_sp", "role": "product_energy"},
        {"calculation_key": "ts_sp", "role": "ts_energy"},
        {"calculation_key": "ts_freq", "role": "freq"},
        {"calculation_key": "ts_irc", "role": "irc"}]


def test_a_missing_key_is_omitted_and_a_repeated_pair_is_linked_once_but_both_sides_are_kept():
    links = source_calculation_links(
        reactant_energy_keys=["h_sp", None, "", "h_sp"], product_energy_keys=["h_sp"], ts_energy_key="")
    assert links == [{"calculation_key": "h_sp", "role": "reactant_energy"},
                     {"calculation_key": "h_sp", "role": "product_energy"}]
    assert source_calculation_links() == []


def test_path_points_are_reaction_path_point_links_after_the_other_links():
    links = source_calculation_links(
        reactant_energy_keys=["f1_sp"], product_energy_keys=["w_sp"],
        path_points=[("w_point_1_freq", 1, 1.6), ("w_point_2_freq", 2, 2.0)])
    assert links[:2] == [{"calculation_key": "f1_sp", "role": "reactant_energy"},
                         {"calculation_key": "w_sp", "role": "product_energy"}]
    assert links[2:] == [
        {"calculation_key": "w_point_1_freq", "role": "reaction_path_point", "path_ordinal": 1,
         "path_coordinate_angstrom": 1.6},
        {"calculation_key": "w_point_2_freq", "role": "reaction_path_point", "path_ordinal": 2,
         "path_coordinate_angstrom": 2.0}]


def test_the_role_names_are_tckdb_schemas_enum_values():
    from tckdb_schemas.enums import KineticsCalculationRole

    links = source_calculation_links(
        reactant_energy_keys=["a"], product_energy_keys=["b"], ts_energy_key="c", ts_freq_key="d", ts_irc_key="e",
        path_points=[("f", 1, 1.0)])
    assert [link["role"] for link in links] == [role.value for role in (
        KineticsCalculationRole.reactant_energy, KineticsCalculationRole.product_energy,
        KineticsCalculationRole.ts_energy, KineticsCalculationRole.freq, KineticsCalculationRole.irc,
        KineticsCalculationRole.reaction_path_point)]


def test_one_calculation_cannot_be_two_path_points():
    with pytest.raises(ValueError, match="reaction_path_point twice"):
        source_calculation_links(path_points=[("pt", 1, 1.6), ("pt", 2, 2.0)])


def test_a_link_list_with_path_points_validates_against_the_contract():
    links = source_calculation_links(
        reactant_energy_keys=["f1_sp", "f2_sp"], product_energy_keys=["w_sp"],
        path_points=[("w_point_1_freq", 1, 1.6), ("w_point_7_freq", 7, 4.0)])
    for link in links:
        contract_validate(KineticsSourceCalculationIn, link)
    contract_validate(BundleKineticsIn, {
        "reactant_keys": ["f1", "f2"], "product_keys": ["w"], "model_kind": "modified_arrhenius",
        "a": 1.0e-10, "a_units": "cm3_molecule_s", "n": 0.0, "source_calculations": links,
        # path-point links back the rate of a path with no saddle point, so the record states that method
        "barrierless": {"method": "variational_tst_scan", "path_coordinate": {"atom_indices": [1, 5]}}})


@pytest.mark.parametrize("bad", [
    {"path_ordinal": None}, {"path_coordinate_angstrom": None}, {"path_ordinal": 0}, {"path_coordinate_angstrom": 0.0}])
def test_the_contract_refuses_a_path_point_link_missing_or_misstating_its_fields(bad):
    link = source_calculation_links(path_points=[("pt", 1, 1.6)])[0] | bad
    with pytest.raises(ValidationError):
        KineticsSourceCalculationIn.model_validate(link)


def test_the_contract_refuses_path_fields_on_another_role():
    link = {"calculation_key": "a", "role": "reactant_energy", "path_ordinal": 1, "path_coordinate_angstrom": 1.0}
    with pytest.raises(ValidationError):
        KineticsSourceCalculationIn.model_validate(link)


# --- the interpretation mark ---------------------------------------------------------------------------------

def test_mark_interpretation_appends_the_sentence_to_the_note_and_reports_it():
    sink = WarningSink("tckdb_example")
    block = {"note": "Existing note."}
    mark_interpretation(block, "The direction is the adapter's interpretation.", "example_code", sink,
                        {"action": "sent_as_interpretation", "direction": "forward"}, field="kinetics[0]")
    assert block["note"] == "Existing note.\nThe direction is the adapter's interpretation."
    assert sink == [{
        "code": "example_code", "message": "The direction is the adapter's interpretation.", "field": "kinetics[0]",
        "context": {"source": "tckdb_example_self_check", "action": "sent_as_interpretation",
                    "direction": "forward"}}]


@pytest.mark.parametrize("sink", [[], {}, "sink"])
def test_mark_interpretation_takes_a_warning_sink_or_none_and_leaves_the_note_alone_otherwise(sink):
    block = {"note": "Existing."}
    with pytest.raises(TypeError, match="WarningSink"):
        mark_interpretation(block, "Sentence.", "example_code", sink, {})
    assert block == {"note": "Existing."}


def test_mark_interpretation_starts_the_note_when_there_is_none_and_needs_no_sink():
    block = {}
    mark_interpretation(block, "Sentence.", "example_code", None, {})
    assert block == {"note": "Sentence."}
    block = {"note": ""}
    mark_interpretation(block, "Sentence.", "example_code", None, {})
    assert block == {"note": "Sentence."}


# --- multiplicities and the reused-result origin -------------------------------------------------------------

def test_calculation_multiplicities_names_the_participant_that_owns_each_calculation():
    species = [
        {"species_entry": {"multiplicity": 2}, "conformers": [{"calculation": {"key": "a_opt"}}],
         "calculations": [{"key": "a_sp"}, {"key": None}]},
        {"species_entry": {"multiplicity": None}, "conformers": [{"calculation": {"key": "b_opt"}}]},
        {"species_entry": {"multiplicity": 1}, "conformers": [{"calculation": {"key": ""}}]},
    ]
    ts = {"multiplicity": 2, "calculations": [{"key": "ts_freq"}, {}]}
    assert calculation_multiplicities(species, ts) == {"a_opt": 2, "a_sp": 2, "ts_freq": 2}
    assert calculation_multiplicities(species, None) == {"a_opt": 2, "a_sp": 2}
    assert calculation_multiplicities(species, {"multiplicity": None, "calculations": [{"key": "x"}]}) == {
        "a_opt": 2, "a_sp": 2}
    assert calculation_multiplicities([], None) == {}


def test_reused_result_origin_names_what_it_is_reused_from_and_who_says_so():
    assert reused_result_origin("opt", "the opt energy is the sp energy", "Example") == {
        "origin_kind": "reused_result",
        "reused_from": {"calculation_type": "opt"},
        "reason": "the opt energy is the sp energy",
        "independent_ess_job": False,
        "producer": "Example",
    }
    composite = reused_result_origin("composite", "a composite job", "Example")
    assert composite["reused_from"] == {"calculation_type": "opt", "source_job": "composite"}
    assert list(composite) == ["origin_kind", "reused_from", "reason", "independent_ess_job", "producer"]
