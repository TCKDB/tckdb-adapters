"""The producer-agnostic kinetics block pieces, tested with plain values (no producer, no file)."""

import math

import numpy as np
import pytest
from pydantic import ValidationError
from tckdb_schemas.workflows.computed_reaction_upload import BundleKineticsIn, KineticsSourceCalculationIn

from tckdb_core.adapter_warnings import WarningSink
from tckdb_core.kinetics_block import (
    MAX_ARRHENIUS_T0_K,
    T0_NOT_STATED,
    GAS_CONSTANT_KJ_MOL_K,
    MAX_FIT_CONDITION_NUMBER,
    ArrheniusFindingKind,
    KineticsFitError,
    KineticsFitErrorCode,
    arrhenius_fields,
    calculation_multiplicities,
    fit_modified_arrhenius,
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


@pytest.mark.parametrize("name", ["n", "ea", "tmin_k", "tmax_k", "n_uncertainty", "d_ea", "a_uncertainty"])
@pytest.mark.parametrize("huge", [10 ** 400, -(10 ** 400)], ids=["positive", "negative"])
def test_an_integer_too_large_for_a_float_is_malformed_not_raised(name, huge):
    """A YAML integer such as 10**400 makes ``float()`` raise ``OverflowError``; it is reported like any other bad number."""
    values = {"d_ea": 0.3, "d_ea_units": "kj_mol", "tmin_k": 300, "tmax_k": 2000, "n_uncertainty": 0.1, "a_uncertainty": 2.0}
    clean = _fields(**values)
    result = _fields(**{**values, name: huge})
    assert [(f.kind, f.quantity) for f in result.findings if f.kind is KIND.MALFORMED] == [(KIND.MALFORMED, name)]
    assert "too large" in result.findings[0].detail
    assert result.findings[0].value == huge
    # The field is left out; the others are kept (a goes with its unit, reported_ea with its unit and d_ea).
    gone = {"a": {"a", "a_units"}, "ea": {"reported_ea", "reported_ea_units", "d_reported_ea"},
            "d_ea": {"d_reported_ea"}, "a_uncertainty": {"a_uncertainty", "a_uncertainty_kind"}}.get(name, {name})
    assert not gone & set(result.fields)
    assert {k: v for k, v in result.fields.items()} == {k: v for k, v in clean.fields.items() if k not in gone}


@pytest.mark.parametrize("huge", [10 ** 400, -(10 ** 400)], ids=["positive", "negative"])
@pytest.mark.parametrize("a_units", ["m3_mol_s", None])
def test_an_integer_too_large_for_a_float_as_a_refuses_the_record_as_an_infinite_a_does(huge, a_units):
    result = _fields(a=huge, a_units=a_units)
    reference = _fields(a=math.inf if huge > 0 else -math.inf, a_units=a_units)
    assert result.fields is None
    (finding,) = result.findings
    (expected,) = reference.findings
    assert finding.kind is KIND.A_NOT_POSITIVE and finding.quantity == "a"
    assert finding.detail == expected.detail == "kinetics_arrhenius_a_not_positive"
    assert finding.context == expected.context
    assert finding.value == expected.value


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


# --- the modified-Arrhenius fit ---------------------------------------------------------------------------------

TEMPERATURES = [300.0, 400.0, 500.0, 700.0, 1000.0, 1500.0, 2000.0]


def _modified_arrhenius(a, n, ea_kj_mol, temperatures, t0_k=1.0):
    t = np.asarray(temperatures, dtype=float)
    return a * (t / t0_k) ** n * np.exp(-ea_kj_mol / (GAS_CONSTANT_KJ_MOL_K * t))


def test_the_gas_constant_is_codata_2018_in_kj_per_mol_k():
    assert GAS_CONSTANT_KJ_MOL_K == 8.314462618e-3


@pytest.mark.parametrize("a,n,ea", [
    (3.2e-11, 0.0, 0.0),            # barrierless recombination
    (1.5e-10, -0.5, 0.0),
    (4.2e12, 1.5, 40.0),
    (6.0e-16, 2.3, -3.5),            # a negative activation energy
    (1.0e3, -2.0, 120.0),
])
def test_the_fit_recovers_known_a_n_and_ea_from_synthetic_data(a, n, ea):
    fit = fit_modified_arrhenius(TEMPERATURES, _modified_arrhenius(a, n, ea, TEMPERATURES))
    assert fit.a == pytest.approx(a, rel=1e-6)
    assert fit.n == pytest.approx(n, abs=1e-7)
    assert fit.ea_kj_mol == pytest.approx(ea, abs=1e-5)
    assert fit.max_relative_deviation < 1e-8
    assert (fit.t0_k, fit.tmin_k, fit.tmax_k) == (1.0, 300.0, 2000.0)


def test_a_reference_temperature_moves_a_and_leaves_the_rate_the_same():
    rates = _modified_arrhenius(4.2e12, 1.5, 40.0, TEMPERATURES)
    for t0 in (1.0, 298.15, 1000.0):
        fit = fit_modified_arrhenius(TEMPERATURES, rates, t0_k=t0)
        assert fit.t0_k == t0
        assert fit.n == pytest.approx(1.5, abs=1e-7) and fit.ea_kj_mol == pytest.approx(40.0, abs=1e-5)
        assert fit.a == pytest.approx(4.2e12 * t0 ** 1.5, rel=1e-6)   # a (T/t0)**n = (a / t0**n) T**n
        refit = _modified_arrhenius(fit.a, fit.n, fit.ea_kj_mol, TEMPERATURES, t0_k=t0)
        assert np.allclose(refit, rates, rtol=1e-7)


def test_three_points_are_enough_and_are_fitted_exactly():
    temps = [300.0, 800.0, 1500.0]
    fit = fit_modified_arrhenius(temps, _modified_arrhenius(2.0e-12, 0.7, 10.0, temps))
    assert (fit.a, fit.n, fit.ea_kj_mol) == pytest.approx((2.0e-12, 0.7, 10.0), rel=1e-6)
    assert fit.max_relative_deviation < 1e-9


def test_the_points_are_those_given_in_the_order_given_and_the_range_is_their_extremes():
    temps = [1000.0, 300.0, 2000.0, 500.0]
    rates = _modified_arrhenius(1e-10, 0.3, 5.0, temps)
    fit = fit_modified_arrhenius(temps, list(rates))
    assert fit.points == tuple(zip(temps, [float(r) for r in rates]))
    assert (fit.tmin_k, fit.tmax_k) == (300.0, 2000.0)


def test_the_deviation_is_the_largest_relative_difference_of_the_fit_from_a_point():
    rng = np.random.default_rng(7)
    rates = _modified_arrhenius(2.0e-10, 0.2, 4.0, TEMPERATURES) * (1.0 + rng.normal(0.0, 0.03, len(TEMPERATURES)))
    fit = fit_modified_arrhenius(TEMPERATURES, rates)
    fitted = _modified_arrhenius(fit.a, fit.n, fit.ea_kj_mol, TEMPERATURES)
    assert fit.max_relative_deviation == pytest.approx(float(np.max(np.abs(fitted / rates - 1.0))), rel=1e-9)
    assert 1e-4 < fit.max_relative_deviation < 0.2


def test_the_fit_is_the_least_squares_solution_on_ln_k():
    """Any other parameters fit the points worse in ln k; checked against a perturbation and an independent solve."""
    rng = np.random.default_rng(11)
    rates = _modified_arrhenius(5.0e-11, -0.3, 2.0, TEMPERATURES) * np.exp(rng.normal(0.0, 0.05, len(TEMPERATURES)))
    fit = fit_modified_arrhenius(TEMPERATURES, rates)

    def residual(a, n, ea):
        return float(np.sum((np.log(_modified_arrhenius(a, n, ea, TEMPERATURES)) - np.log(rates)) ** 2))

    best = residual(fit.a, fit.n, fit.ea_kj_mol)
    for da, dn, dea in [(1.01, 0, 0), (0.99, 0, 0), (1, 0.01, 0), (1, -0.01, 0), (1, 0, 0.05), (1, 0, -0.05)]:
        assert residual(fit.a * da, fit.n + dn, fit.ea_kj_mol + dea) > best
    t = np.asarray(TEMPERATURES)
    design = np.column_stack([np.ones_like(t), np.log(t), -1.0 / (8.314462618e-3 * t)])
    ln_a, n, ea = np.linalg.solve(design.T @ design, design.T @ np.log(rates))
    assert (fit.a, fit.n, fit.ea_kj_mol) == pytest.approx((math.exp(ln_a), n, ea), rel=1e-6)


def test_a_fit_feeds_the_rate_fields_of_a_kinetics_block():
    fit = fit_modified_arrhenius(TEMPERATURES, _modified_arrhenius(1.5e-10, 0.1, 2.0, TEMPERATURES))
    result = arrhenius_fields(
        a=fit.a, a_units="cm3_molecule_s", n=fit.n, t0_k=fit.t0_k, ea=fit.ea_kj_mol, ea_units="kj_mol",
        tmin_k=fit.tmin_k, tmax_k=fit.tmax_k)
    assert result.findings == () and result.fields["tmin_k"] == 300.0
    contract_validate(BundleKineticsIn, {
        "reactant_keys": ["r"], "product_keys": ["p"], "model_kind": "modified_arrhenius", **result.fields})


@pytest.mark.parametrize("temps,rates,code", [
    ([300.0, 600.0], [1.0, 2.0], KineticsFitErrorCode.TOO_FEW_POINTS),
    ([], [], KineticsFitErrorCode.TOO_FEW_POINTS),
    ([300.0, 600.0, 900.0], [1.0, 2.0], KineticsFitErrorCode.LENGTHS_DIFFER),
    ([300.0, 600.0, 900.0], [1.0, 0.0, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, -2.0, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, math.nan, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, math.inf, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, None, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, "***", 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 600.0, 900.0], [1.0, True, 3.0], KineticsFitErrorCode.RATE_NOT_POSITIVE),
    ([300.0, 0.0, 900.0], [1.0, 2.0, 3.0], KineticsFitErrorCode.TEMPERATURE_NOT_POSITIVE),
    ([300.0, -5.0, 900.0], [1.0, 2.0, 3.0], KineticsFitErrorCode.TEMPERATURE_NOT_POSITIVE),
    ([300.0, math.nan, 900.0], [1.0, 2.0, 3.0], KineticsFitErrorCode.TEMPERATURE_NOT_POSITIVE),
    ([300.0, 300.0, 300.0], [1.0, 2.0, 3.0], KineticsFitErrorCode.TEMPERATURES_DEGENERATE),
    ([300.0, 300.0, 600.0, 600.0], [1.0, 2.0, 3.0, 4.0], KineticsFitErrorCode.TEMPERATURES_DEGENERATE),
])
def test_a_fit_that_cannot_be_made_is_refused_with_a_code(temps, rates, code):
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius(temps, rates)
    assert exc.value.code is code
    assert str(exc.value).startswith(f"[{code.value}] ") and str(exc.value).isascii()


@pytest.mark.parametrize("t0", [0.0, -1.0, math.nan, math.inf, None, True])
def test_a_reference_temperature_that_is_not_a_positive_number_is_refused(t0):
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius([300.0, 600.0, 900.0], [1.0, 2.0, 3.0], t0_k=t0)
    assert exc.value.code is KineticsFitErrorCode.T0_NOT_POSITIVE


def test_the_fit_marks_nothing():
    """It is arithmetic: no note, no warning, no sink; the producer that sends it says so."""
    fit = fit_modified_arrhenius(TEMPERATURES, _modified_arrhenius(1e-10, 0.0, 0.0, TEMPERATURES))
    assert set(vars(fit)) == {"a", "n", "ea_kj_mol", "t0_k", "tmin_k", "tmax_k", "points", "max_relative_deviation"}


# --- the fit is refused where it would be set by rounding, or would overflow ------------------------------------

T0S = (1.0, 298.15, 300.0, 1000.0, 2000.0)


@pytest.mark.parametrize("t0", T0S)
@pytest.mark.parametrize("temps", [
    [298.0, 299.0, 300.0],
    [300.0, 301.0, 302.0],
    [300.0, 300.0001, 300.0002],
    [500.0, 501.0, 502.0, 503.0],
])
def test_temperatures_too_close_together_to_determine_three_parameters_are_refused_at_every_t0(temps, t0):
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius(temps, list(_modified_arrhenius(1e-10, 0.5, 3.0, temps, t0_k=t0)), t0_k=t0)
    assert exc.value.code is KineticsFitErrorCode.FIT_ILL_CONDITIONED and str(exc.value).isascii()


def test_the_conditioning_verdict_does_not_depend_on_t0_or_on_the_units_of_the_rate():
    lists = [[298.0, 299.0, 300.0], [300.0, 301.0, 302.0], [290.0, 300.0, 310.0], [1000.0, 1025.0, 1050.0],
             [200.0, 1000.0, 3000.0], list(np.linspace(300.0, 500.0, 5)), [300.0, 300.0001, 300.0002]]
    for temps in lists:
        verdicts = set()
        for t0 in T0S:
            for scale in (1.0, 1e-20):
                try:
                    fit_modified_arrhenius(temps, list(_modified_arrhenius(2e-11 * scale, 0.4, 6.0, temps, t0)), t0_k=t0)
                    verdicts.add("fits")
                except KineticsFitError as exc:
                    verdicts.add(exc.code)
        assert len(verdicts) == 1, (temps, verdicts)


@pytest.mark.parametrize("temps", [
    [200.0, 1000.0, 3000.0],
    [200.0, 500.0, 1000.0, 2000.0, 3000.0],
    [300.0, 400.0, 500.0, 700.0, 1000.0, 1500.0, 2000.0],
    list(np.linspace(200.0, 3000.0, 15)),
    list(np.linspace(300.0, 500.0, 5)),
    [290.0, 300.0, 310.0],
    [300.0, 305.0, 310.0],
    [1000.0, 1050.0, 1100.0],
    [1000.0, 1025.0, 1050.0],
    [1500.0, 1550.0, 1600.0],
    [2000.0, 2100.0, 2200.0],
    [298.15, 500.0, 1000.0, 1500.0],
    [300.0, 500.0, 1000.0, 1500.0, 2000.0],      # the temperature list of the master-equation fixtures
])
@pytest.mark.parametrize("t0", T0S)
def test_a_realistic_table_still_fits_at_every_t0(temps, t0):
    rates = _modified_arrhenius(2.0e-11, 0.4, 6.0, temps, t0_k=t0)
    fit = fit_modified_arrhenius(temps, rates, t0_k=t0)
    assert fit.max_relative_deviation < 1e-6
    assert np.allclose(_modified_arrhenius(fit.a, fit.n, fit.ea_kj_mol, temps, t0_k=t0), rates, rtol=1e-6)


def test_the_limit_sits_between_the_narrowest_span_kept_and_the_widest_refused():
    from tckdb_core.kinetics_block import _fit_condition_number

    kept = max(_fit_condition_number(np.array(t)) for t in (
        [290.0, 300.0, 310.0], [1000.0, 1025.0, 1050.0], [1500.0, 1550.0, 1600.0], [2000.0, 2100.0, 2200.0],
        list(np.linspace(300.0, 500.0, 5)), [200.0, 1000.0, 3000.0], [300.0, 500.0, 1000.0, 1500.0, 2000.0]))
    refused = min(_fit_condition_number(np.array(t)) for t in (
        [298.0, 299.0, 300.0], [300.0, 301.0, 302.0], [300.0, 300.0001, 300.0002]))
    assert kept < MAX_FIT_CONDITION_NUMBER < refused
    assert (round(kept, -1), round(refused, -2)) == (280.0, 2100.0)
    assert MAX_FIT_CONDITION_NUMBER == 1e3


def test_a_fit_that_would_overflow_is_a_coded_error_not_an_overflow_error():
    temps = np.array([300.0, 600.0, 900.0])
    # every rate is an ordinary float, but ln a (the rate at T = t0 with no activation energy) is 800: a is beyond a float
    rates = np.exp(800.0 + 30.0 * np.log(temps / 1e10))
    assert np.all(np.isfinite(rates)) and rates.max() < 1e300
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius(list(temps), list(rates), t0_k=1e10)
    assert exc.value.code is KineticsFitErrorCode.FIT_NOT_FINITE
    # rates a float holds, at temperatures too close for the fit to be set: a code, never an OverflowError
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius([300.0, 300.0001, 300.0002], [1e300, 1e-300, 1e300])
    assert exc.value.code is KineticsFitErrorCode.FIT_ILL_CONDITIONED


def test_the_fit_error_text_is_ascii():
    with pytest.raises(KineticsFitError) as exc:
        fit_modified_arrhenius([300.0, 600.0, 900.0], [1.0, "\u00e9", 3.0])
    assert exc.value.code is KineticsFitErrorCode.RATE_NOT_POSITIVE
    assert str(exc.value).isascii() and exc.value.detail.isascii()
