"""A DUPLICATE group whose members are all PLOG is one ``multi_plog`` kinetics record (TCKDB 0.212).

The record has one term in ``plog_terms`` per member line, in file order, each term the member's whole PLOG table in the
shape of ``plog_entries`` (its own pressure grid, ``entry_index`` from 1 inside the term). The tables are summed by the
server as PLOG values, so entries are never merged across terms. TCKDB refuses a scalar ``a``, ``plog_entries`` and a
third-body flag on the kind, and the ``t0_k`` stays 1 (this adapter never sends one). A PLOG member beside an
Arrhenius one, a fall-off or Chebyshev member, an auxiliary line, a third-body disagreement and a reaction that is also
written without DUPLICATE still skip the whole group.

The pre-check (``sum_check``) judges the record as TCKDB's ``KineticsUploadRequest`` does: a lone entry at one pressure
of one term needs an A above zero, the entries at one pressure of one term are a sum, and every entry of every term is
in one unit of A. The total of the terms is finite at each fitted pressure (``multi_plog_total_refusal``, shipped by
tckdb-schemas 0.213 and run by ``kinetics_sum_refusal``): a record whose total is not is withheld before the request.
"""

from __future__ import annotations

import json

import pytest

from tckdb_schemas.fragments.kinetics_arrhenius import kinetics_sum_groups

from tckdb_chemkin import cli
from tckdb_chemkin.sum_check import judge_kinetics_payload, member_line_for_field, withheld_message

from test_payloads import _kinetics

_T1 = "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
_T2 = "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 0.1 3.0E+11 0.5 1000.0 /\n    PLOG / 1.0 4.0E+11 0.0 0.0 /\n"
_ATM = 1.01325


def _dup(*bodies):
    return "".join(b + "DUP\n" for b in bodies)


def _validated(payload):
    jsonschema = pytest.importorskip("jsonschema")
    from tckdb_schemas.contract import json_schema

    jsonschema.Draft202012Validator(json_schema("KineticsUploadRequest")).validate(payload)


def _record(body):
    built = _kinetics(body)
    (p,) = built.kinetics
    return p, built


def test_a_plog_duplicate_group_is_one_multi_plog_record_that_the_shipped_schema_accepts():
    p, built = _record(_dup(_T1, _T2))
    assert p["model_kind"] == "multi_plog"
    assert len(p["plog_terms"]) == 2
    _validated(p)
    assert built.duplicate_groups_skipped == [] and built.kinetics_withheld == []
    assert not [w for w in built.warnings if "duplicate_group_not_sent" in w]
    assert p["note"] == (
        "CHEMKIN DUPLICATE group collapsed to a multi_plog sum of 2 PLOG tables. The members' reaction-line "
        "Arrhenius expressions are not sent, because multi_plog has no field for them."
    )
    assert p["note"].isascii()


def test_the_record_carries_no_plog_entries_no_scalar_rate_no_third_body_flag_and_no_t0():
    p, _ = _record(_dup(_T1, _T2))
    for key in ("plog_entries", "a", "a_units", "n", "reported_ea", "reported_ea_units", "is_third_body", "t0_k",
                "third_body_efficiencies", "arrhenius_entries", "falloff", "chebyshev"):
        assert key not in p, key


def test_each_term_is_one_members_whole_table_in_file_order_with_its_own_grid():
    p, _ = _record(_dup(_T1, _T2))
    first, second = p["plog_terms"]
    assert [e["pressure_bar"] for e in first] == [pytest.approx(_ATM), pytest.approx(10 * _ATM)]
    assert [e["pressure_bar"] for e in second] == [pytest.approx(0.1 * _ATM), pytest.approx(_ATM)]
    assert [e["a"] for e in first] == [1.0e12, 2.0e12] and [e["a"] for e in second] == [3.0e11, 4.0e11]
    # the entry shape is the single-PLOG builder's, and entry_index counts from 1 inside each term
    assert [e["entry_index"] for e in first] == [1, 2] and [e["entry_index"] for e in second] == [1, 2]
    assert set(first[0]) == {"entry_index", "pressure_bar", "a", "a_units", "n", "ea_kj_mol"}
    assert second[0]["n"] == 0.5 and second[0]["ea_kj_mol"] == pytest.approx(1000.0 * 4.184e-3)
    (single,) = _kinetics(_T1).kinetics
    assert first == single["plog_entries"]


def test_the_order_of_the_terms_is_the_order_of_the_member_lines():
    p, _ = _record(_dup(_T2, _T1))
    assert [t[0]["a"] for t in p["plog_terms"]] == [3.0e11, 1.0e12]


def test_entries_at_one_pressure_inside_a_member_stay_in_its_term_and_one_pressure_is_never_merged_across_terms():
    many = (
        "2OH=>H2O2  1.0E+12 0.0 0.0\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -3.0E+11 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
    )
    p, built = _record(_dup(many, _T1))
    first, second = p["plog_terms"]
    assert [e["a"] for e in first] == [1.0e12, -3.0e11, 2.0e12]
    assert [e["entry_index"] for e in first] == [1, 2, 3]
    assert [e["a"] for e in second] == [1.0e12, 2.0e12]
    assert built.kinetics_withheld == []
    _validated(p)


def test_a_group_of_three_has_three_terms():
    p, _ = _record(_dup(_T1, _T2, _T1))
    assert len(p["plog_terms"]) == 3 and "sum of 3 PLOG tables" in p["note"]


def test_the_rest_of_the_mechanism_and_a_plain_plog_are_unchanged():
    built = _kinetics("H+O2=>OH+O  1.0E+10 0.0 0.0\n" + _dup(_T1, _T2) + "H+HO2=>H2+O2  5.0E+10 0.0 0.0\n" + _T1.replace("2OH=>H2O2", "O+O=>O2"))
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius", "multi_plog", "arrhenius", "plog"]


def test_a_reversible_group_keeps_its_arrow():
    p, _ = _record(_dup(_T1.replace("=>", "<=>"), _T2.replace("=>", "<=>")))
    assert p["reversible"] is True and p["model_kind"] == "multi_plog"


# --- what still skips a group -----------------------------------------------------------------

_CODE = "[duplicate_group_not_sent] "


def _skipped(built):
    (group,) = built.duplicate_groups_skipped
    assert built.kinetics == [] and group.message in built.warnings and group.message.startswith(_CODE)
    return group


def test_a_plog_member_beside_an_arrhenius_member_still_skips_the_group():
    group = _skipped(_kinetics(_dup(_T1, "2OH=>H2O2  1.0E+12 0.0 0.0\n")))
    assert group.kind == "mixed" and "PLOG (line 8), Arrhenius (line 12)" in group.reason


@pytest.mark.parametrize(
    ("aux", "keyword"),
    [("    REV / 1.0E+10 0.0 0.0 /\n", "REV"), ("    FORD / OH 1.5 /\n", "FORD"), ("    RORD / H2O2 0.5 /\n", "RORD")],
)
def test_an_auxiliary_line_on_any_member_still_skips_the_group_and_the_warning_names_the_member_lines(aux, keyword):
    group = _skipped(_kinetics(_dup(_T1 + aux, _T2)))
    assert group.kind == "plog" and "the merge would not be exact" in group.reason
    assert f"{keyword} (reaction on line 8)" in group.reason
    assert group.line_numbers == [8, 13] and "(2 reactions, lines 8, 13)" in group.message


def test_a_group_whose_reaction_is_also_written_without_the_marker_still_skips_with_the_repeat():
    group = _skipped(_kinetics(_dup(_T1, _T2) + _T1))
    assert group.kind == "plog" and group.unmarked_line_numbers and "also written without DUPLICATE" in group.reason


def test_members_that_write_the_reaction_differently_are_not_one_record():
    group = _skipped(_kinetics(_dup(_T1, _T2.replace("=>", "<=>"))))
    assert group.kind == "plog" and "write the reaction differently" in group.reason


# --- the pre-check -----------------------------------------------------------------------------


def _payload(body):
    return _kinetics(body).kinetics[0]


def _terms(*tables):
    return [
        [{"entry_index": i, "pressure_bar": pr, "a": a, "a_units": "cm3_mol_s", "n": 0.0, "ea_kj_mol": 0.0}
         for i, (pr, a) in enumerate(table, start=1)]
        for table in tables
    ]


def _multi(*tables):
    return {"model_kind": "multi_plog", "plog_terms": _terms(*tables)}


def test_the_sum_groups_are_per_term_and_per_pressure_with_the_term_in_the_field():
    payload = _multi([(1.0, 3.0), (1.0, -1.0), (2.0, 5.0)], [(1.0, 7.0)])
    groups = kinetics_sum_groups(payload)
    assert [(g.field, g.pressure_bar) for g in groups] == [
        ("plog_terms[0]", 1.0), ("plog_terms[0]", 2.0), ("plog_terms[1]", 1.0)]
    assert [len(g.terms) for g in groups] == [2, 1, 1]


def test_two_terms_at_one_pressure_are_two_groups_not_one_sum():
    groups = kinetics_sum_groups(_multi([(1.0, 3.0)], [(1.0, 4.0)]))
    assert len(groups) == 2 and all(len(g.terms) == 1 for g in groups)


def test_a_negative_entry_alone_at_its_pressure_in_its_term_is_refused_with_a_zero_based_path():
    verdict = judge_kinetics_payload(_multi([(1.0, 3.0), (2.0, 5.0)], [(1.0, 7.0), (2.0, -1.0)]))
    code, context = verdict.refusal
    assert code == "kinetics_arrhenius_a_not_positive" and context["field"] == "plog_terms[1][1].a"


def test_a_negative_entry_is_not_a_lone_expression_when_it_shares_its_pressure_with_one_of_its_own_term():
    verdict = judge_kinetics_payload(_multi([(1.0, 3.0), (1.0, -1.0)], [(1.0, 7.0)]))
    assert verdict.refusal is None


def test_a_negative_entry_is_still_lone_when_another_term_has_an_entry_at_the_same_pressure():
    """Entries of two terms at one pressure are not a sum: each term is its own table."""
    verdict = judge_kinetics_payload(_multi([(1.0, 3.0)], [(1.0, -1.0)]))
    code, context = verdict.refusal
    assert code == "kinetics_arrhenius_a_not_positive" and context["field"] == "plog_terms[1][0].a"


def test_a_sum_inside_a_term_that_is_not_above_zero_is_refused_with_the_term_in_the_field():
    verdict = judge_kinetics_payload(_multi([(1.0, 1.0e12), (1.0, -2.0e12)], [(1.0, 7.0)]))
    code, context = verdict.refusal
    assert code == "kinetics_arrhenius_sum_not_positive" and context["field"] == "plog_terms[0]"
    assert context["pressure_bar"] == 1.0


def test_one_unit_of_a_across_every_entry_of_every_term():
    payload = _multi([(1.0, 3.0)], [(1.0, 4.0)])
    payload["plog_terms"][1][0]["a_units"] = "m3_mol_s"
    code, context = judge_kinetics_payload(payload).refusal
    assert code == "kinetics_arrhenius_sum_units_differ" and context["field"] == "plog_terms"
    assert context["units"] == ["cm3_mol_s", "m3_mol_s"] and "pressure_bar" not in context


def test_units_that_differ_inside_one_sum_are_reported_with_that_sum_first():
    payload = _multi([(1.0, 3.0), (1.0, 4.0)])
    payload["plog_terms"][0][1]["a_units"] = "m3_mol_s"
    code, context = judge_kinetics_payload(payload).refusal
    assert code == "kinetics_arrhenius_sum_units_differ" and context["field"] == "plog_terms[0]"


def test_a_sum_that_fails_part_of_the_window_is_a_stored_warning_naming_its_term():
    big = 1.0e13
    payload = _multi([(1.0, 1.0e10), (1.0, -big)], [(1.0, 5.0)])
    payload["plog_terms"][0][1]["ea_kj_mol"] = 83.68
    verdict = judge_kinetics_payload(payload)
    assert verdict.refusal is None
    assert verdict.warnings and verdict.warnings[0][0] == "kinetics_arrhenius_sum_not_positive_in_window"
    assert verdict.warning_fields == ["plog_terms[0]"] * len(verdict.warnings)


def test_a_stored_warning_of_a_built_multi_plog_record_names_the_term_and_its_member_line():
    first = "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"
    second = (  # the second member's sum at 1 atm is below zero over part of 300 to 3000 K
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+10 0.0 0.0 /\n    PLOG / 1.0 -1.0E+13 0.0 20000.0 /\n"
    )
    built = _kinetics(_dup(first, second))
    (p,) = built.kinetics
    assert p["model_kind"] == "multi_plog"
    (warning,) = [w for w in built.warnings if w.startswith("[kinetics_sum_not_positive_in_window]")]
    assert "TCKDB will store it with the warning kinetics_arrhenius_sum_not_positive_in_window" in warning
    assert "The term in plog_terms[1] is written on line 11." in warning and warning.isascii()


def test_a_refusal_names_the_member_line_of_its_term():
    body = _dup(_T1, "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 4.0E+11 0.0 0.0 /\n    PLOG / 10.0 -4.0E+11 0.0 0.0 /\n")
    built = _kinetics(body)
    assert built.kinetics == []
    (warning,) = [w for w in built.warnings if w.startswith("[kinetics_not_sent_a_not_positive]")]
    assert "plog_terms[1][1].a" in warning
    assert "The term in plog_terms[1] is written on line 12." in warning


def test_a_units_refusal_across_terms_names_no_one_member_line():
    payload = _multi([(1.0, 3.0)], [(1.0, 4.0)])
    payload["plog_terms"][1][0]["a_units"] = "m3_mol_s"
    code, context = judge_kinetics_payload(payload).refusal
    assert "written on line" not in withheld_message("line 8: x", code, context, [8, 12])


def test_member_line_for_field_follows_the_term_index_of_either_merged_kind():
    """A multi-Arrhenius refusal names ``arrhenius_entries`` (its entries are one sum) so none arises with one line."""
    assert member_line_for_field("arrhenius_entries[1].a", [8, 10]) == 10
    assert member_line_for_field("arrhenius_entries", [8, 10]) is None
    assert member_line_for_field("plog_entries[1].a", [8, 10]) is None
    assert member_line_for_field("plog_terms[2]", [8, 10]) is None


def test_a_withheld_multi_plog_record_is_not_sent_and_the_rest_of_the_mechanism_is():
    body = "H+O2=>OH+O  1.0E+10 0.0 0.0\n" + _dup(
        _T1, "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 4.0E+11 0.0 0.0 /\n    PLOG / 10.0 -4.0E+11 0.0 0.0 /\n"
    )
    built = _kinetics(body)
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius"]
    ((where, code),) = built.kinetics_withheld
    assert code == "kinetics_arrhenius_a_not_positive" and where == "line 9: OH + OH => H2O2"
    (warning,) = [w for w in built.warnings if w.startswith("[kinetics_not_sent_a_not_positive]")]
    assert "plog_terms[1][1].a" in warning and warning.isascii()


def test_a_total_that_is_not_finite_is_refused_before_the_request_with_the_server_code_and_context():
    """Two terms that are each finite and sum to infinity: the server refuses the total with the sum code, field
    ``plog_terms``, reason ``not_finite``, and so does the pre-check (``kinetics_sum_refusal``)."""
    code, context = judge_kinetics_payload(_multi([(1.0, 1.0e308)], [(1.0, 1.0e308)])).refusal
    assert code == "kinetics_arrhenius_sum_not_positive"
    assert context["field"] == "plog_terms" and context["reason"] == "not_finite"
    assert context["pressure_bar"] == 1.0 and context["range"] == "window"
    assert (context["tmin_k"], context["tmax_k"]) == (300.0, 3000.0)
    # a total that is large but finite is accepted
    assert judge_kinetics_payload(_multi([(1.0, 1.0e300)], [(1.0, 1.0e300)])).refusal is None


def test_a_total_that_is_not_finite_is_a_withheld_record_not_an_errored_upload():
    body = "H+O2=>OH+O  1.0E+10 0.0 0.0\n" + _dup(
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+308 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n",
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+308 0.0 0.0 /\n    PLOG / 10.0 3.0E+12 0.0 0.0 /\n",
    )
    built = _kinetics(body)
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius"]
    ((where, code),) = built.kinetics_withheld
    assert code == "kinetics_arrhenius_sum_not_positive" and where == "line 9: OH + OH => H2O2"
    (warning,) = [w for w in built.warnings if w.startswith("[kinetics_not_sent_sum_not_positive]")]
    assert "not_finite" in warning and "plog_terms" in warning and warning.isascii()
    assert "written on line" not in warning  # the total belongs to no one term


def test_the_run_report_lists_a_withheld_multi_plog_record(tmp_path, capsys):
    mech = tmp_path / "chem.inp"
    body = _dup(_T1, "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 -4.0E+11 0.0 0.0 /\n    PLOG / 10.0 4.0E+11 0.0 0.0 /\n")
    mech.write_text(f"SPECIES\nOH H2O2\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("OH,[OH],0,2\nH2O2,OO,0,1\n")
    assert cli.main([str(mech), "--species-map", str(csv_path), "--dry-run", "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["counts"]["kinetics"] == 0
    assert summary["kinetics_withheld"][0]["code"] == "kinetics_arrhenius_a_not_positive"
