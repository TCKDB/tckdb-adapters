"""A DUPLICATE group is sent as one record or not at all (never one member as the whole rate).

TCKDB never sums separate kinetics records: several records on one reaction are alternative determinations and
one is picked. A group that fits into one record (a (modified-)Arrhenius set that agrees on the third body, which
is one ``multi_arrhenius`` record) is sent as it. Every other group is skipped whole with one
``duplicate_group_not_sent`` warning, because one member sent alone would read as the whole rate. A DUPLICATE
marker with no partner is a whole rate and is sent.
"""

from __future__ import annotations

import json

import pytest

from tckdb_chemkin import cli, normalizer
from tckdb_chemkin.warning_codes import ChemkinWarning

from test_payloads import _kinetics

_CODE = f"[{ChemkinWarning.DUPLICATE_GROUP_NOT_SENT.value}] "
_ARR = "2OH=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH=>H2O2  2.0E+11 0.0 0.0\nDUP\n"
_PLOG1 = "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
_PLOG2 = "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 3.0E+11 0.0 0.0 /\n    PLOG / 10.0 4.0E+11 0.0 0.0 /\n"
_CHEB = (
    "2OH(+M)<=>H2O2(+M)  1.0 0.0 0.0\n"
    "    TCHEB / 300.0 2500.0 /\n    PCHEB / 0.1 100.0 /\n    CHEB / 1 1 1.0 /\n"
)
_FALL1 = "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 -3.0 0.0 /\n"
_FALL2 = "2CH3(+M)<=>C2H6(+M)  4.0E+12 0.0 0.0\n    LOW / 1.0E+29 -3.0 0.0 /\n"
_PLAIN = "H+O2=>OH+O  1.0E+10 0.0 0.0\n"


def _dup(*bodies):
    """Each body marked DUP (the marker goes after the whole reaction, aux lines included)."""
    return "".join(b + "DUP\n" for b in bodies)


def _skipped(built):
    (group,) = built.duplicate_groups_skipped
    assert [w for w in built.warnings if w.startswith(_CODE)] == [group.message]
    return group


def test_an_arrhenius_duplicate_pair_is_still_one_multi_arrhenius_record():
    built = _kinetics(_ARR)
    (p,) = built.kinetics
    assert p["model_kind"] == "multi_arrhenius"
    assert [e["a"] for e in p["arrhenius_entries"]] == [1.0e12, 2.0e11]
    assert built.duplicate_groups_skipped == []
    assert not any(w.startswith(_CODE) for w in built.warnings)


_SKIPPED = {
    "third-body disagreement": (
        "2O+M<=>O2+M  1.0E+17 -1.0 0.0\n    AR/0.83/\nDUP\n2O+M<=>O2+M  3.0E+16 -1.0 0.0\nDUP\n",
        "arrhenius", "disagree on the third-body context",
    ),
    "PLOG pair": (_dup(_PLOG1, _PLOG2), "plog", "multi_plog is planned"),
    "fall-off pair": (_dup(_FALL1, _FALL2), "falloff", "fall-off rates"),
    "Chebyshev pair": (_dup(_CHEB, _CHEB), "chebyshev", "Chebyshev rates"),
    "Arrhenius and PLOG": (_dup("2OH=>H2O2  1.0E+12 0.0 0.0\n", _PLOG1), "mixed", "Arrhenius (line 8), PLOG (line 10)"),
    "PLOG and Arrhenius": (_dup(_PLOG1, "2OH=>H2O2  1.0E+12 0.0 0.0\n"), "mixed", "PLOG (line 8), Arrhenius (line 12)"),
    "Arrhenius pair and a PLOG member": (
        _dup("2OH=>H2O2  1.0E+12 0.0 0.0\n", "2OH=>H2O2  2.0E+11 0.0 0.0\n", _PLOG1), "mixed", "PLOG (line 12)"),
    "Arrhenius and fall-off": (
        _dup("2CH3=>C2H6  1.0E+12 0.0 0.0\n", _FALL1), "mixed", "Arrhenius (line 8), fall-off (line 10)"),
}


@pytest.mark.parametrize("name", list(_SKIPPED))
def test_a_group_that_fits_no_one_record_is_skipped_whole_and_reported(name):
    body, kind, reason = _SKIPPED[name]
    built = _kinetics(body)
    assert built.kinetics == [], "a lone member must never be sent as the reaction's rate"
    assert built.counts()["kinetics"] == 0
    group = _skipped(built)
    assert group.kind == kind and reason in group.reason
    assert group.message.startswith(_CODE) and "not sent" in group.message
    assert "never sums separate" in group.message
    assert group.message.isascii()


def test_the_warning_names_the_equation_and_every_line():
    built = _kinetics(_dup(_FALL1, _FALL2))
    group = _skipped(built)
    # Line 8 starts the first member (its LOW line is 9 and DUP is 10); the second member starts on line 11.
    assert group.line_numbers == [8, 11]
    assert group.equation == "2CH3 (+M) <=> C2H6 (+M)" and f"'{group.equation}'" in group.message
    assert "(2 reactions, lines 8, 11)" in group.message


def test_a_group_of_three_is_one_group_and_one_warning():
    built = _kinetics(_dup(_PLOG1, _PLOG2, _PLOG1))
    assert built.kinetics == []
    assert len(built.duplicate_groups_skipped) == 1
    assert "(3 reactions," in built.duplicate_groups_skipped[0].message


def test_the_rest_of_the_mechanism_still_builds_in_order():
    body = _PLAIN + _dup(_FALL1, _FALL2) + "H+HO2=>H2+O2  5.0E+09 0.0 0.0\n" + _ARR
    built = _kinetics(body)
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius", "arrhenius", "multi_arrhenius"]
    assert len(built.kinetics_where) == 3
    assert len(built.duplicate_groups_skipped) == 1


def test_two_skipped_groups_are_two_warnings():
    built = _kinetics(_dup(_FALL1, _FALL2) + _dup(_PLOG1, _PLOG2))
    assert built.kinetics == []
    assert [g.kind for g in built.duplicate_groups_skipped] == ["falloff", "plog"]
    assert len([w for w in built.warnings if w.startswith(_CODE)]) == 2


def test_a_marker_with_no_partner_is_a_whole_rate_and_is_still_sent():
    built = _kinetics("2OH=>H2O2  1.0E+12 0.0 0.0\nDUP\n")
    (p,) = built.kinetics
    assert p["model_kind"] == "arrhenius" and p["a"] == 1.0e12
    assert built.duplicate_groups_skipped == []
    assert [w for w in built.warnings if "[duplicate_marker_without_partner]" in w]


def test_a_plog_orphan_marker_is_still_sent():
    built = _kinetics(_dup(_PLOG1))
    (p,) = built.kinetics
    assert p["model_kind"] == "plog" and len(p["plog_entries"]) == 2
    assert built.duplicate_groups_skipped == []


def test_several_plog_lines_at_one_pressure_in_one_reaction_are_unchanged():
    body = (
        "2OH=>H2O2  1.0E+12 0.0 0.0\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -3.0E+11 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
    )
    built = _kinetics(body)
    (p,) = built.kinetics
    assert p["model_kind"] == "plog"
    assert sorted(e["a"] for e in p["plog_entries"]) == [-3.0e11, 1.0e12, 2.0e12]
    assert built.duplicate_groups_skipped == []
    assert not any(w.startswith(_CODE) for w in built.warnings)


def test_a_repeat_without_the_marker_is_still_sent_as_written_with_its_own_warning():
    """Not changed here: an undeclared repeat (Cantera refuses such a model) is two records and a warning."""
    built = _kinetics("2OH=>H2O2  1.0E+12 0.0 0.0\n2OH=>H2O2  2.0E+11 0.0 0.0\n")
    assert [p["a"] for p in built.kinetics] == [1.0e12, 2.0e11]
    assert built.duplicate_groups_skipped == []
    assert [w for w in built.warnings if "[undeclared_repeat]" in w]


def test_a_marked_member_beside_an_unmarked_repeat_is_not_a_group():
    built = _kinetics("2OH=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH=>H2O2  2.0E+11 0.0 0.0\n")
    assert len(built.kinetics) == 2
    assert built.duplicate_groups_skipped == []


def test_a_group_kind_is_switched_back_on_in_one_place(monkeypatch):
    """``_GROUP_MERGERS`` is the one table that says which kinds fit into one record (TCKDB's planned multi_plog)."""
    assert list(normalizer._GROUP_MERGERS) == ["arrhenius"]
    monkeypatch.setitem(normalizer._GROUP_MERGERS, "plog", lambda members: members[0])
    built = _kinetics(_dup(_PLOG1, _PLOG2))
    assert len(built.kinetics) == 1 and built.duplicate_groups_skipped == []


# --- the run report and the dry run -----------------------------------------------------------

_MECH = "SPECIES\nOH H2O2 H O2 O HO2\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
_MAP = "OH,[OH],0,2\nH2O2,OO,0,1\nH,[H],0,2\nO2,[O][O],0,3\nO,[O],0,3\nHO2,O[O],0,2\n"


def _cli(tmp_path, capsys, body, *flags):
    mech = tmp_path / "chem.inp"
    mech.write_text(_MECH.format(body=body))
    csv_path = tmp_path / "map.csv"
    csv_path.write_text(_MAP)
    rc = cli.main([str(mech), "--species-map", str(csv_path), "--dry-run", *flags])
    return rc, capsys.readouterr().out


def test_the_dry_run_text_lists_the_skipped_groups(tmp_path, capsys):
    body = _PLAIN + _dup(_PLOG1, _PLOG2)
    rc, out = _cli(tmp_path, capsys, body)
    assert rc == 0
    assert "'kinetics': 1" in out
    assert "Kinetics DUPLICATE groups not sent (1):" in out
    assert "  2OH => H2O2 (lines 6, 10)" in out
    assert "WARN: [duplicate_group_not_sent]" in out


def test_the_dry_run_json_counts_the_skipped_groups(tmp_path, capsys):
    body = _PLAIN + _dup(_PLOG1, _PLOG2)
    rc, out = _cli(tmp_path, capsys, body, "--json")
    assert rc == 0
    summary = json.loads(out)
    assert summary["counts"]["kinetics"] == 1
    (group,) = summary["duplicate_groups_skipped"]
    assert group["kind"] == "plog" and group["lines"] == [6, 10] and group["equation"] == "2OH => H2O2"
    assert summary["upload"]["duplicate_groups_skipped"] == 1


def test_a_run_with_no_skipped_group_says_nothing_about_them(tmp_path, capsys):
    rc, out = _cli(tmp_path, capsys, _ARR)
    assert rc == 0 and "not sent" not in out
