"""TCKDB's rules on an Arrhenius A and on a sum of Arrhenius terms, applied to a record before it is sent.

TCKDB 0.211 judges every sum (a multi-Arrhenius set, the entries of one PLOG pressure) over the record's stated
temperature range, or over 300 to 3000 K when it states none, and refuses a lone expression whose A is not above
zero. The adapter asks tckdb-schemas' own functions about the payload it built: a record TCKDB would refuse is
not sent (one coded warning, the rest of the mechanism goes ahead), and a warning TCKDB would store is reported.
A CHEMKIN rate states no temperature range, so none is sent and none is invented.
"""

from __future__ import annotations

import json

import pytest
from tckdb_schemas.fragments.kinetics_arrhenius import (
    W_KINETICS_ARRHENIUS_A_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER,
    ea_to_kj_mol,
    kinetics_sum_groups,
)

from tckdb_chemkin import cli
from tckdb_chemkin.forms import EA_TOKEN_TO_KJ_MOL, EA_TOKEN_TO_TCKDB_UNIT
from tckdb_chemkin.sum_check import judge_kinetics_payload, withheld_message

from test_payloads import _kinetics

_OK = "H+HO2=>H2+O2  1.0E+10 0.0 0.0\n"


def _codes(built, prefix):
    return [w for w in built.warnings if w.startswith(f"[{prefix}")]


def _context(warning):
    return json.loads(warning.split("Context: ", 1)[1].rsplit(". ", 1)[0].rstrip("."))


def test_a_positive_sum_is_sent_without_a_warning():
    built = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  2.0E+11 0.0 0.0\nDUP\n")
    (p,) = built.kinetics
    assert p["model_kind"] == "multi_arrhenius"
    assert built.kinetics_withheld == []
    assert not _codes(built, "kinetics_")


def test_the_payload_states_no_range_so_the_judgement_uses_the_window():
    (p,) = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  2.0E+11 0.0 0.0\nDUP\n").kinetics
    assert "tmin_k" not in p and "tmax_k" not in p


def test_a_sum_that_is_not_above_zero_anywhere_in_the_window_is_withheld_and_coded():
    body = _OK + "OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  -2.0E+12 0.0 0.0\nDUP\n"
    built = _kinetics(body)
    assert [p["a"] for p in built.kinetics] == [1.0e10], "the rest of the mechanism is sent"
    (code,) = _codes(built, "kinetics_not_sent_sum_not_positive")
    assert "422 kinetics_arrhenius_sum_not_positive" in code and "line 9: OH + OH <=> H2O2" in code
    context = _context(code)
    assert context["field"] == "arrhenius_entries" and context["range"] == "window"
    assert context["tmin_k"] == 300.0 and context["tmax_k"] == 3000.0 and context["reason"] == "not_positive"
    assert code.isascii()
    assert built.kinetics_withheld == [("line 9: OH + OH <=> H2O2", W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE)]


def test_a_sum_that_is_not_above_zero_over_a_stated_range_is_refused():
    """The adapter states no range itself; a payload that does is judged over it, as TCKDB does."""
    (p,) = _kinetics("OH+OH<=>H2O2  1.0E+10 0.0 0.0\nDUP\n2OH<=>H2O2  -1.0E+13 0.0 20000.0\nDUP\n").kinetics
    # Above zero at 300 K, negative at 3000 K: fine on the window's low end, refused when the range reaches the high end.
    assert judge_kinetics_payload({**p, "tmin_k": 300.0, "tmax_k": 400.0}).refusal is None
    code, context = judge_kinetics_payload({**p, "tmin_k": 300.0, "tmax_k": 3000.0}).refusal
    assert code == W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE
    assert context["range"] == "stated" and context["tmax_k"] == 3000.0 and context["temperature_k"] > 400.0
    assert withheld_message("line 9: x", code, context).startswith("[kinetics_not_sent_sum_not_positive] ")


def test_with_no_range_a_sum_not_above_zero_in_part_of_the_window_is_sent_with_the_warning():
    built = _kinetics("OH+OH<=>H2O2  1.0E+10 0.0 0.0\nDUP\n2OH<=>H2O2  -1.0E+13 0.0 20000.0\nDUP\n")
    (p,) = built.kinetics
    assert p["model_kind"] == "multi_arrhenius"
    (warning,) = _codes(built, "kinetics_sum_not_positive_in_window")
    context = _context(warning)
    assert context["window_tmin_k"] == 300.0 and context["window_tmax_k"] == 3000.0
    (low, high), = context["intervals"]
    assert 300.0 <= low < high <= 3000.0
    assert "kinetics_arrhenius_sum_not_positive_in_window" in warning and warning.isascii()
    assert built.kinetics_withheld == []


def test_a_sum_that_nearly_cancels_is_sent_with_its_warning():
    built = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  -9.995E+11 0.0 0.0\nDUP\n")
    assert len(built.kinetics) == 1
    (warning,) = _codes(built, "kinetics_sum_near_cancellation")
    context = _context(warning)
    assert context["ratio"] < context["threshold"] == 1e-3
    assert not _codes(built, "kinetics_not_sent")


def test_terms_in_different_units_are_refused():
    (p,) = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  2.0E+11 0.0 0.0\nDUP\n").kinetics
    p["arrhenius_entries"][1]["a_units"] = "per_s"
    code, context = judge_kinetics_payload(p).refusal
    assert code == W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER
    assert context["field"] == "arrhenius_entries" and context["units"] == ["cm3_mol_s", "per_s"]
    message = withheld_message("line 8: x", code, context)
    assert message.startswith("[kinetics_not_sent_sum_units_differ] ") and message.isascii()


def test_a_term_with_no_unit_takes_the_records_unit():
    (p,) = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  2.0E+11 0.0 0.0\nDUP\n").kinetics
    p["a_units"] = "cm3_mol_s"
    del p["arrhenius_entries"][0]["a_units"]
    assert judge_kinetics_payload(p).refusal is None
    p["arrhenius_entries"][1]["a_units"] = "per_s"
    assert judge_kinetics_payload(p).refusal[0] == W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER


def test_the_energy_of_a_term_reaches_the_judgement_in_kj_per_mol():
    (p,) = _kinetics("OH+OH<=>H2O2  1.0E+10 0.0 0.0\nDUP\n2OH<=>H2O2  -1.0E+13 0.0 20000.0\nDUP\n").kinetics
    (group,) = kinetics_sum_groups(p)
    assert [t.ea_kj_mol for t in group.terms] == [0.0, pytest.approx(83.68)]
    assert group.units == ("cm3_mol_s", "cm3_mol_s") and group.pressure_bar is None


def test_the_chemkin_energy_tokens_that_pass_through_convert_as_tckdbs_own_function_does():
    """A token with a TCKDB unit of its own is sent in that unit (``reported_ea``) and judged by the server through
    ``ea_to_kj_mol``; the adapter's table, which also builds ``ea_kj_mol`` of a PLOG entry, must give its factor."""
    assert EA_TOKEN_TO_TCKDB_UNIT
    for token, unit in EA_TOKEN_TO_TCKDB_UNIT.items():
        assert EA_TOKEN_TO_KJ_MOL[token] == ea_to_kj_mol(1.0, unit), token


def test_a_plog_pressure_with_a_negative_sum_is_withheld():
    body = _OK + (
        "2OH=>H2O2  1.0E+12 0.0 0.0\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -2.0E+12 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
    )
    built = _kinetics(body)
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius"]
    (code,) = _codes(built, "kinetics_not_sent_sum_not_positive")
    context = _context(code)
    assert context["field"] == "plog_entries" and context["pressure_bar"] == pytest.approx(1.01325)


def test_a_plog_pressure_with_a_positive_sum_of_a_negative_term_is_sent():
    body = (
        "2OH=>H2O2  1.0E+12 0.0 0.0\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -3.0E+11 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
    )
    built = _kinetics(body)
    assert len(built.kinetics) == 1 and not _codes(built, "kinetics_not_sent")


@pytest.mark.parametrize(
    "body",
    [
        "2OH=>H2O2  -1.0E+12 0.0 0.0\n",
        "2OH=>H2O2  0.0 0.0 0.0\n",
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 -1.0E+11 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n",
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n    LOW / -1.0E+30 -3.0 0.0 /\n",
        "2O+M<=>O2+M  -1.0E+17 -1.0 0.0\n",
    ],
    ids=["plain", "zero", "plog single entry", "falloff low", "third body"],
)
def test_a_lone_expression_with_an_a_not_above_zero_is_withheld(body):
    built = _kinetics(_OK + body)
    assert [p["a"] for p in built.kinetics] == [1.0e10]
    (code,) = _codes(built, "kinetics_not_sent_a_not_positive")
    assert "422 kinetics_arrhenius_a_not_positive" in code and code.isascii()
    assert _context(code)["expression"] == "single"
    assert built.kinetics_withheld[0][1] == W_KINETICS_ARRHENIUS_A_NOT_POSITIVE


def test_a_negative_term_of_a_sum_alone_is_not_a_lone_expression():
    built = _kinetics("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  -4.0E+11 0.0 0.0\nDUP\n")
    assert len(built.kinetics) == 1 and not _codes(built, "kinetics_not_sent")


def test_the_run_report_counts_and_lists_the_withheld_records(tmp_path, capsys):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nOH H2O2\nEND\nREACTIONS  CAL/MOLE  MOLES\n2OH=>H2O2  -1.0E+12 0.0 0.0\nEND\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("OH,[OH],0,2\nH2O2,OO,0,1\n")
    assert cli.main([str(mech), "--species-map", str(csv_path), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Kinetics records not sent (1; TCKDB would refuse them):" in out
    assert "(kinetics_arrhenius_a_not_positive)" in out
    assert cli.main([str(mech), "--species-map", str(csv_path), "--dry-run", "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["counts"]["kinetics"] == 0
    assert summary["kinetics_withheld"][0]["code"] == "kinetics_arrhenius_a_not_positive"
    assert summary["upload"]["kinetics_withheld"] == 1


# --- literal verdicts: the codes, the fields in order and the contexts of records with several stored warnings ---------
#
# The expected values below are written out, not computed by the shipped functions. They were taken from a run of the
# TCKDB backend at commit 3ed6f82de9925f3fb04dda776489061a1efa827b (tckdb-schemas 0.214.0): the payloads below, built by
# this adapter, were parsed by ``KineticsUploadRequest.model_validate`` and read with ``arrhenius_sum_warnings()``; the
# ``(field, code, context)`` it gave are these. A rule change in TCKDB that moves them is a change to read, not to copy.

_IN_WINDOW = "kinetics_arrhenius_sum_not_positive_in_window"
_NEAR_CANCEL = "kinetics_arrhenius_sum_near_cancellation"
#: a pair of PLOG lines at one pressure whose sum is below zero between 1442.3 K and 3000 K (the second has 20000 cal/mol)
_PART = "    PLOG / {p} 1.0E+10 0.0 0.0 /\n    PLOG / {p} -1.0E+13 0.0 20000.0 /\n"
#: a pair of PLOG lines at one pressure whose sum is 0.05 percent of its positive term at 300 K
_NEAR = "    PLOG / {p} 1.0E+12 0.0 0.0 /\n    PLOG / {p} -9.995E+11 0.0 0.0 /\n"
_WINDOW_CONTEXT = {"window_tmin_k": 300.0, "window_tmax_k": 3000.0, "intervals": [[1442.3, 3000.0]]}


def _dup(first, second):
    return f"2OH=>H2O2  1.0E+12 0.0 0.0\n{first}DUP\n2OH=>H2O2  1.0E+12 0.0 0.0\n{second}DUP\n"


def _verdict(body):
    (payload,) = _kinetics(body).kinetics
    verdict = judge_kinetics_payload(payload)
    assert verdict.refusal is None
    return payload, verdict


def test_the_terms_of_a_multi_plog_record_warn_in_term_order_each_under_its_own_field():
    payload, verdict = _verdict(_dup(_PART.format(p="1.0"), _NEAR.format(p="1.0")))
    assert payload["model_kind"] == "multi_plog"
    assert verdict.warning_fields == ["plog_terms[0]", "plog_terms[1]"]
    assert [code for code, _ in verdict.warnings] == [_IN_WINDOW, _NEAR_CANCEL]
    in_window, near = (context for _, context in verdict.warnings)
    assert in_window == {**_WINDOW_CONTEXT, "pressure_bar": 1.01325}
    assert near["pressure_bar"] == 1.01325 and near["temperature_k"] == 300.0 and near["threshold"] == 1e-3
    assert near["tmin_k"] == 300.0 and near["tmax_k"] == 3000.0 and near["ratio"] == pytest.approx(5.0e-4)


def test_the_terms_of_a_multi_plog_record_swapped_swap_the_warnings_and_their_fields():
    _, verdict = _verdict(_dup(_NEAR.format(p="1.0"), _PART.format(p="1.0")))
    assert verdict.warning_fields == ["plog_terms[0]", "plog_terms[1]"]
    assert [code for code, _ in verdict.warnings] == [_NEAR_CANCEL, _IN_WINDOW]


def test_the_pressures_of_a_plog_record_warn_in_pressure_order_under_plog_entries():
    body = "2OH=>H2O2  1.0E+12 0.0 0.0\n" + _PART.format(p="1.0") + _PART.format(p="10.0")
    payload, verdict = _verdict(body)
    assert payload["model_kind"] == "plog"
    assert verdict.warning_fields == ["plog_entries", "plog_entries"]
    assert [code for code, _ in verdict.warnings] == [_IN_WINDOW, _IN_WINDOW]
    assert [context for _, context in verdict.warnings] == [
        {**_WINDOW_CONTEXT, "pressure_bar": 1.01325},
        {**_WINDOW_CONTEXT, "pressure_bar": 10.1325},
    ]


def test_a_plog_record_with_a_warning_at_each_of_two_pressures_keeps_them_in_order():
    body = "2OH=>H2O2  1.0E+12 0.0 0.0\n" + _PART.format(p="1.0") + _NEAR.format(p="10.0")
    _, verdict = _verdict(body)
    assert [code for code, _ in verdict.warnings] == [_IN_WINDOW, _NEAR_CANCEL]
    assert [context["pressure_bar"] for _, context in verdict.warnings] == [1.01325, 10.1325]


def test_the_reported_warnings_of_a_multi_plog_record_name_the_line_of_their_own_term():
    """Term 0 is written on line 8 and term 1 on line 12: each message names the line of its own member, in order."""
    built = _kinetics(_dup(_PART.format(p="1.0"), _NEAR.format(p="1.0")))
    first, second = [w for w in built.warnings if w.startswith("[kinetics_sum_")]
    assert first.startswith("[kinetics_sum_not_positive_in_window] ")
    assert "The term in plog_terms[0] is written on line 8." in first
    assert second.startswith("[kinetics_sum_near_cancellation] ")
    assert "The term in plog_terms[1] is written on line 12." in second


# --- a withheld line is not reported as imported ------------------------------------------------


def test_an_undeclared_repeat_does_not_say_a_withheld_line_is_imported():
    built = _kinetics("2OH=>H2O2  -1.0E+12 0.0 0.0\n2OH=>H2O2  2.0E+12 0.0 0.0\n")
    assert [p["a"] for p in built.kinetics] == [2.0e12]
    (repeat,) = [w for w in built.warnings if w.startswith("[undeclared_repeat]")]
    assert "(lines 8, 9)" in repeat
    assert repeat.endswith(
        "Line(s) 9 imported as written; line(s) 8 are withheld because TCKDB would refuse them "
        "(kinetics_arrhenius_a_not_positive)."
    )


def test_a_lone_duplicate_marker_with_a_negative_a_is_not_reported_as_imported():
    built = _kinetics("2OH=>H2O2  -1.0E+12 0.0 0.0\nDUP\n")
    assert built.kinetics == []
    (orphan,) = [w for w in built.warnings if w.startswith("[duplicate_marker_without_partner]")]
    assert "Imported as written" not in orphan
    assert orphan.endswith("Not imported: line(s) 8 are withheld because TCKDB would refuse them (kinetics_arrhenius_a_not_positive).")
    assert _codes(built, "kinetics_not_sent_a_not_positive")


def test_both_lines_of_a_repeat_withheld_say_none_is_sent():
    built = _kinetics("2OH=>H2O2  -1.0E+12 0.0 0.0\n2OH=>H2O2  -2.0E+12 0.0 0.0\n")
    assert built.kinetics == []
    (repeat,) = [w for w in built.warnings if w.startswith("[undeclared_repeat]")]
    assert "None is sent: line(s) 8, 9 are withheld because TCKDB would refuse them" in repeat


def test_a_withheld_record_shifts_the_ordinal_of_the_later_records_with_the_same_identity():
    """The ordinal of a kinetics key counts the records sent: with line 8 withheld, line 9 is ``:0``."""
    from tckdb_chemkin.uploader import upload_payloads

    def keys(body):
        report = upload_payloads(_kinetics(body), client=None, mechanism_id="m", dry_run=True)
        return [r.key for r in report.results]

    withheld_first = keys("2OH=>H2O2  -1.0E+12 0.0 0.0\n2OH=>H2O2  2.0E+12 0.0 0.0\n")
    alone = keys("2OH=>H2O2  2.0E+12 0.0 0.0\n")
    both_sent = keys("2OH=>H2O2  1.0E+12 0.0 0.0\n2OH=>H2O2  2.0E+12 0.0 0.0\n")
    assert withheld_first == alone
    assert both_sent[1] != alone[0]


# --- a code this adapter does not know -----------------------------------------------------------


def test_an_unknown_server_refusal_is_reported_under_the_generic_code_and_the_record_is_withheld(monkeypatch):
    from tckdb_chemkin import payloads
    from tckdb_chemkin.sum_check import KineticsVerdict

    monkeypatch.setattr(
        payloads, "judge_kinetics_payload",
        lambda payload: KineticsVerdict(refusal=("kinetics_fake_future_rule", {"field": "a", "x": 1})),
    )
    built = _kinetics(_OK)
    assert built.kinetics == [] and built.kinetics_withheld == [("line 8: H + HO2 => H2 + O2", "kinetics_fake_future_rule")]
    (warning,) = _codes(built, "kinetics_not_sent_server_rule")
    assert "422 kinetics_fake_future_rule" in warning and '"x": 1' in warning and warning.isascii()


def test_an_unknown_server_warning_is_reported_under_the_generic_code_and_the_record_is_sent(monkeypatch):
    from tckdb_chemkin import payloads
    from tckdb_chemkin.sum_check import KineticsVerdict

    monkeypatch.setattr(
        payloads, "judge_kinetics_payload",
        lambda payload: KineticsVerdict(warnings=[("kinetics_fake_future_warning", {"ratio": 0.5})]),
    )
    built = _kinetics(_OK)
    assert len(built.kinetics) == 1
    (warning,) = _codes(built, "kinetics_server_warning")
    assert "kinetics_fake_future_warning" in warning and '"ratio": 0.5' in warning


def test_a_withheld_merged_record_withholds_every_line_it_is_made_of():
    """The merged record of lines 8 and 10 has a sum below zero; the repeat message names both lines as withheld."""
    body = (
        "H2O2=>2OH  1.0E+12 0.0 0.0\nDUP\n"
        "H2O2=>OH+OH  -2.0E+12 0.0 0.0\nDUP\n"
        "2H2O2=>4OH  3.0 0.0 0.0\n"
    )
    built = _kinetics(body)
    assert [w for _where, w in built.kinetics_withheld] == ["kinetics_arrhenius_sum_not_positive"]
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius"]
    (repeat,) = _codes(built, "undeclared_repeat")
    assert "(lines 8, 10, 12)" in repeat
    assert "Line(s) 12 imported as written; line(s) 8, 10 are withheld because TCKDB would refuse them" in repeat
