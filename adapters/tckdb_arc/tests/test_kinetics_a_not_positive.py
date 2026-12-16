"""A kinetics fit whose A is not a finite number above zero is not sent (TCKDB 0.210).

TCKDB refuses a lone Arrhenius expression with 422 ``kinetics_arrhenius_a_not_positive`` (context
``field``, ``a``, ``expression``, ``reason``). The adapter asks tckdb-schemas' own
``arrhenius_a_refusal`` about the ``a`` it is about to send, withholds the whole kinetics record on a
refusal and reports ``kinetics_not_sent_a_not_positive`` with the server's code and context. The
reaction's other records go ahead.
"""

import math

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

from _contract import contract_validate
from test_arc_schema_1_3_levels import _adapter, _reaction_payload
from test_kinetics_declarations import _doc
from tckdb_arc.adapter import _build_kinetics_block
from tckdb_arc.warning_codes import ArcWarning

CODE = "kinetics_not_sent_a_not_positive"


def _build(tmp_path, **kinetics):
    warnings = []
    payload = _reaction_payload(_adapter(tmp_path), _doc(**kinetics), warnings)
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload, [w for w in warnings if w["code"] == CODE]


@pytest.mark.parametrize(
    ("a", "reason", "sent"),
    [
        (0.0, "not_positive", 0.0),
        (-1.5e10, "not_positive", -1.5e10),
        (float("nan"), "not_finite", "nan"),
        (float("inf"), "not_finite", "inf"),
        (float("-inf"), "not_finite", "-inf"),
        # An integer too large for a float (a YAML 10**400) is not finite either: it is refused as inf is.
        (10 ** 400, "not_finite", "inf"),
        (-(10 ** 400), "not_finite", "-inf"),
    ],
)
def test_a_not_above_zero_or_not_finite_withholds_the_kinetics_and_keeps_the_reaction(
        tmp_path, a, reason, sent):
    baseline, none = _build(tmp_path)
    assert none == [] and len(baseline["kinetics"]) == 1

    payload, found = _build(tmp_path, A=a)
    assert "kinetics" not in payload
    # Everything else the reaction carries is the same as for a fit that was sent.
    assert {k: v for k, v in payload.items()} == {k: v for k, v in baseline.items() if k != "kinetics"}
    (warning,) = found
    assert warning["field"] == "kinetics[0].a"
    context = warning["context"]
    assert context["source"] == "tckdb_arc_self_check"
    assert context["action"] == "kinetics_not_sent"
    assert context["server_code"] == "kinetics_arrhenius_a_not_positive"
    assert context["field"] == "kinetics[0].a"
    assert context["expression"] == "single"
    assert context["reason"] == reason
    assert context["a"] == sent


def test_a_positive_a_is_sent_as_before(tmp_path):
    payload, found = _build(tmp_path, A=1.0e-300)
    assert found == []
    (block,) = payload["kinetics"]
    assert block["a"] == 1.0e-300


def test_the_message_is_ascii_and_names_the_server_code(tmp_path):
    _, (warning,) = _build(tmp_path, A=float("nan"))
    assert warning["message"].isascii()
    assert "kinetics_arrhenius_a_not_positive" in warning["message"]
    assert ArcWarning.KINETICS_NOT_SENT_A_NOT_POSITIVE.value == CODE


def _record(**changes):
    record = {"A": 4.2e12, "A_units": "s^-1", "n": 1.5, "Ea": 40.0, "Ea_units": "kJ/mol", "T0_k": 1.0}
    record.update(changes)
    return record


def _block(record, warnings=None):
    return _build_kinetics_block(
        kinetics_record=record, reactant_keys=["r"], product_keys=["p"],
        actor_calc_keys={}, ts_calc_keys={}, warnings=warnings)


@pytest.mark.parametrize("a", [0, 0.0, -1.0, float("nan"), float("inf")])
def test_the_whole_record_is_withheld_not_only_a(a):
    warnings = []
    assert _block(_record(A=a), warnings) is None
    assert [w["code"] for w in warnings] == [CODE]


def test_no_warning_sink_is_needed():
    assert _block(_record(A=-1.0)) is None


@pytest.mark.parametrize("changes", [
    {"A": -1.0e10, "A_units": None},
    {"A": -1.0e10, "A_units": "no such unit"},
    {"A": 0.0, "A_units": None},
    {"A": float("nan"), "T0_k": None},
    {"A": float("inf"), "T0_k": 0.0},
    {"A": -3.0, "T0_k": 20000.0},
])
def test_the_stated_a_is_judged_even_when_a_is_dropped_for_another_reason(changes):
    """A missing unit or an unusable T0 omits ``a``; a stated A that is not a finite positive number still
    withholds the whole record, as a sent one does."""
    warnings = []
    assert _block(_record(**changes), warnings) is None
    (warning,) = warnings
    assert warning["code"] == CODE
    assert warning["context"]["server_code"] == "kinetics_arrhenius_a_not_positive"


def test_a_not_sent_with_a_positive_stated_a_still_keeps_the_rest_of_the_record():
    for changes in ({"A_units": None}, {"A_units": "no such unit"}, {"T0_k": None}, {"T0_k": 0.0}):
        warnings = []
        block = _block(_record(**changes), warnings)
        assert block is not None and "a" not in block
        assert block["reported_ea"] == 40.0
        assert warnings == []


def test_the_dropped_a_case_withholds_the_record_through_the_whole_reaction(tmp_path):
    payload, found = _build(tmp_path, A=-1.0e10, A_units=None)
    assert "kinetics" not in payload
    (warning,) = found
    assert warning["context"]["a"] == -1.0e10


def test_a_kinetics_record_with_no_a_is_not_judged():
    block = _block(_record(A=None, A_units=None))
    assert block is not None and "a" not in block
