"""A negative A on a term of a sum uploads; on a lone expression TCKDB refuses it (TCKDB 0.210).

TCKDB refuses a lone Arrhenius expression whose A is not a finite number above zero
(422 ``kinetics_arrhenius_a_not_positive``), but a term of a sum may have either finite sign: only the
sum is a rate. This adapter sends a sum in one record in three cases: a DUPLICATE group of plain or modified
Arrhenius rates that agree on the third body (one ``multi_arrhenius`` record), several PLOG lines at one
pressure, and a DUPLICATE group of PLOG rates (one ``multi_plog`` record; a negative entry is a term of a sum only
when it shares its pressure with another entry of its own table, ``tests/test_multi_plog.py``). A negative term
there is accepted. Every other DUPLICATE group (fall-off and Chebyshev
duplicates, members that disagree on the third-body efficiencies) is not sent at all: TCKDB never sums separate
kinetics records, so a negative member sent alone would be a lone expression that TCKDB refuses, and a positive
one would read as the whole rate. A lone expression with an A not above zero is withheld by the pre-check
(``tests/test_sum_check.py``).
"""

import pytest
from tckdb_schemas.fragments.kinetics_arrhenius import arrhenius_a_refusal, summed_arrhenius_a_refusal

from test_payloads import _kinetics


def _validated(payload):
    jsonschema = pytest.importorskip("jsonschema")
    from tckdb_schemas.contract import json_schema

    jsonschema.Draft202012Validator(json_schema("KineticsUploadRequest")).validate(payload)


def test_a_duplicate_sum_with_a_negative_term_is_built_and_accepted_by_the_rule():
    body = "OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  -4.0E+11 0.0 0.0\nDUP\n"
    (p,) = _kinetics(body).kinetics
    assert p["model_kind"] == "multi_arrhenius"
    assert [e["a"] for e in p["arrhenius_entries"]] == [1.0e12, -4.0e11]
    _validated(p)
    terms = [("sum", f"arrhenius_entries[{i}].a", e["a"]) for i, e in enumerate(p["arrhenius_entries"])]
    assert summed_arrhenius_a_refusal(terms) is None


def test_a_negative_term_on_the_first_of_a_duplicate_pair_is_built_too():
    body = "OH+OH<=>H2O2  -4.0E+11 0.0 0.0\nDUP\n2OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n"
    (p,) = _kinetics(body).kinetics
    assert [e["a"] for e in p["arrhenius_entries"]] == [-4.0e11, 1.0e12]
    _validated(p)


def test_a_plog_pressure_with_two_entries_and_one_negative_is_built_and_accepted_by_the_rule():
    body = (
        "2OH=>H2O2  1.0E+12 0.0 0.0\n"
        "    PLOG / 0.1 1.0E+11 0.0 0.0 /\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n"
        "    PLOG / 1.0 -3.0E+11 0.0 0.0 /\n"
    )
    (p,) = _kinetics(body).kinetics
    assert p["model_kind"] == "plog"
    entries = p["plog_entries"]
    assert sorted(e["a"] for e in entries) == [-3.0e11, 1.0e11, 1.0e12]
    _validated(p)
    terms = [(e["pressure_bar"], f"plog_entries[{i}].a", e["a"]) for i, e in enumerate(entries)]
    # Pressure 1.0 has two terms (a sum), so its negative one is allowed; 0.1 is one expression, positive.
    assert summed_arrhenius_a_refusal(terms) is None


def test_the_rule_still_refuses_the_same_negative_value_as_a_lone_expression():
    """The negative term is allowed because of the sum it belongs to, not because of its value."""
    assert arrhenius_a_refusal(-3.0e11, field="plog_entries[0].a", alone=False) is None
    refusal = arrhenius_a_refusal(-3.0e11, field="plog_entries[0].a", alone=True)
    assert refusal is not None and refusal.code == "kinetics_arrhenius_a_not_positive"


_SPLIT_DUPLICATES = {
    "members that disagree on the third body": (
        "2O+M<=>O2+M  1.0E+17 -1.0 0.0\n    AR/0.83/\nDUP\n2O+M<=>O2+M  -3.0E+16 -1.0 0.0\nDUP\n"),
    "fall-off duplicates": (
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 -3.0 0.0 /\nDUP\n"
        "2CH3(+M)<=>C2H6(+M)  -4.0E+12 0.0 0.0\n    LOW / 1.0E+29 -3.0 0.0 /\nDUP\n"),
    "Chebyshev duplicates": (
        "2OH(+M)<=>H2O2(+M)  1.0 0.0 0.0\n    TCHEB / 300.0 2500.0 /\n    PCHEB / 0.1 100.0 /\n    CHEB / 1 1 -1.0 /\nDUP\n"
        "2OH(+M)<=>H2O2(+M)  1.0 0.0 0.0\n    TCHEB / 300.0 2500.0 /\n    PCHEB / 0.1 100.0 /\n    CHEB / 1 1 1.0 /\nDUP\n"),
}


@pytest.mark.parametrize("name", list(_SPLIT_DUPLICATES))
def test_a_split_duplicate_with_a_negative_member_sends_no_member(name):
    """The group is skipped whole: neither the positive member (it would read as the whole rate) nor the negative
    one (TCKDB would refuse it as a lone expression) is a record."""
    built = _kinetics(_SPLIT_DUPLICATES[name])
    assert built.kinetics == []
    (group,) = built.duplicate_groups_skipped
    assert group.message in built.warnings and group.message.startswith("[duplicate_group_not_sent] ")
