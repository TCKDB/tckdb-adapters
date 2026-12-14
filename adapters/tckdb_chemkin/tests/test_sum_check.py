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
)

from tckdb_chemkin import cli
from tckdb_chemkin.sum_check import judge_kinetics_payload, sum_groups, withheld_message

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
    (group,) = sum_groups(p)
    assert [t.ea_kj_mol for t in group.terms] == [0.0, pytest.approx(83.68)]
    assert group.units == ("cm3_mol_s", "cm3_mol_s") and group.pressure_bar is None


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
