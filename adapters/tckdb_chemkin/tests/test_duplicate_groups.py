"""A DUPLICATE group is sent as one record or not at all (never one member as the whole rate).

TCKDB never sums separate kinetics records: several records on one reaction are alternative determinations and
one is picked. A group that fits into one record (a (modified-)Arrhenius set that agrees on the third body, which
is one ``multi_arrhenius`` record, or a set of PLOG rates, which is one ``multi_plog`` record) is sent as it. Every other group is skipped whole with one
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
    "PLOG pair with an auxiliary line": (
        _dup(_PLOG1 + "    FORD / OH 1.5 /\n", _PLOG2), "plog", "FORD (reaction on line 8)"),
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
    built = _kinetics(_dup(_FALL1, _FALL2, _FALL1))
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
    built = _kinetics(_dup(_FALL1, _FALL2) + _dup(_CHEB, _CHEB))
    assert built.kinetics == []
    assert [g.kind for g in built.duplicate_groups_skipped] == ["falloff", "chebyshev"]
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


def test_a_group_kind_is_switched_on_and_off_in_one_place(monkeypatch):
    """``_GROUP_MERGERS`` is the one table that says which kinds fit into one record."""
    assert list(normalizer._GROUP_MERGERS) == ["arrhenius", "plog"]
    assert [p["model_kind"] for p in _kinetics(_dup(_PLOG1, _PLOG2)).kinetics] == ["multi_plog"]
    monkeypatch.delitem(normalizer._GROUP_MERGERS, "plog")
    built = _kinetics(_dup(_PLOG1, _PLOG2))
    assert built.kinetics == []
    assert _skipped(built).kind == "plog"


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
    body = _PLAIN + _dup(_CHEB, _CHEB)
    rc, out = _cli(tmp_path, capsys, body)
    assert rc == 0
    assert "'kinetics': 1" in out
    assert "Kinetics DUPLICATE groups not sent (1):" in out
    assert "  2OH (+M) <=> H2O2 (+M) (lines 6, 11)" in out
    assert "WARN: [duplicate_group_not_sent]" in out


def test_the_dry_run_json_counts_the_skipped_groups(tmp_path, capsys):
    body = _PLAIN + _dup(_CHEB, _CHEB)
    rc, out = _cli(tmp_path, capsys, body, "--json")
    assert rc == 0
    summary = json.loads(out)
    assert summary["counts"]["kinetics"] == 1
    (group,) = summary["duplicate_groups_skipped"]
    assert group["kind"] == "chebyshev" and group["lines"] == [6, 11] and group["equation"] == "2OH (+M) <=> H2O2 (+M)"
    assert summary["upload"]["duplicate_groups_skipped"] == 1


def test_a_run_with_no_skipped_group_says_nothing_about_them(tmp_path, capsys):
    rc, out = _cli(tmp_path, capsys, _ARR)
    assert rc == 0 and "not sent" not in out


# --- unmarked repeats of a skipped group ---------------------------------------------------------

_PLOG_A = "H+O2=>OH+O  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
_PLOG_B = "H+O2=>OH+O  1.0E+12 0.0 0.0\n    PLOG / 1.0 3.0E+11 0.0 0.0 /\n    PLOG / 10.0 4.0E+11 0.0 0.0 /\n"
_FORD = "    FORD / H 1.0 /\n"  # an auxiliary line the record cannot hold: a group with it is skipped


def test_an_unmarked_repeat_is_left_out_with_a_skipped_group():
    body = _dup(_PLOG_A, _PLOG_B) + _PLOG_A  # lines 8, 12 and 16
    built = _kinetics(body)
    assert built.kinetics == [], "the unmarked line sent alone would read as the whole rate"
    group = _skipped(built)
    assert group.line_numbers == [8, 12] and group.unmarked_line_numbers == [16]
    assert "(2 reactions, lines 8, 12; the same reaction without DUPLICATE on line 16 is left out with it)" in group.message
    # The undeclared-repeat message does not claim the lines are imported.
    (repeat,) = [w for w in built.warnings if "[undeclared_repeat]" in w]
    assert "None is sent" in repeat and "Imported as written" not in repeat
    assert "duplicate_group_not_sent" in repeat


def test_an_unmarked_repeat_of_another_rate_form_is_left_out_too():
    built = _kinetics(_dup(_PLOG_A, _PLOG_B) + "H+O2=>OH+O  5.0E+10 0.0 0.0\n")
    assert built.kinetics == []
    assert _skipped(built).unmarked_line_numbers == [16]
    assert not [w for w in built.warnings if "[undeclared_repeat]" in w]  # another rate type: no repeat to report


def test_an_unmarked_repeat_of_another_reaction_is_still_sent():
    built = _kinetics(_dup(_PLOG_A + _FORD, _PLOG_B) + "H+HO2=>H2+O2  5.0E+10 0.0 0.0\n")
    assert [p["model_kind"] for p in built.kinetics] == ["arrhenius"]
    assert _skipped(built).unmarked_line_numbers == []


def test_a_group_that_would_merge_is_skipped_when_its_reaction_is_also_written_without_the_marker():
    """One multi_arrhenius record beside a separate arrhenius record of one reaction is a partial rate."""
    built = _kinetics(_ARR + "2OH=>H2O2  3.0E+10 0.0 0.0\n")
    assert built.kinetics == []
    group = _skipped(built)
    assert group.kind == "arrhenius" and group.line_numbers == [8, 10] and group.unmarked_line_numbers == [12]
    assert "also written without DUPLICATE (line(s) 12)" in group.reason
    assert "without DUPLICATE on line 12 is left out with it" in group.message
    (repeat,) = [w for w in built.warnings if "[undeclared_repeat]" in w]
    assert "None is sent" in repeat


def test_a_repeat_of_a_repeat_is_left_out_too():
    """Sides are swapped only where a line is reversible, so the relation is not transitive: line 16 repeats the
    group, and line 19 repeats line 16 only."""
    body = _dup(_PLOG_A, _PLOG_B) + "OH+O<=>H+O2  1.0E+10 0.0 0.0\n" + "OH+O=>H+O2  2.0E+10 0.0 0.0\n"
    built = _kinetics(body)
    assert built.kinetics == []
    group = _skipped(built)
    assert group.line_numbers == [8, 12] and group.unmarked_line_numbers == [16, 17]
    assert not any(w.startswith("[undeclared_repeat] ") and "Imported as written." in w for w in built.warnings)


def test_a_marker_sent_alone_carries_exactly_one_of_the_two_warnings():
    import re

    body = (
        "2OH=>H2O2  1.0E+12 0.0 0.0\nDUP\n"                                   # alone: orphan
        "H+HO2=>H2+O2  1.0E+12 0.0 0.0\nDUP\nH+HO2=>H2+O2  2.0E+12 0.0 0.0\n"  # marked + unmarked same form
        "2H2O2=>4OH  1.0E+12 0.0 0.0\nDUP\nH2O2=>2OH  3.0E+12 0.0 0.0\n"  # marked, an unmarked multiple of it
        "CH3+CH3=>C2H6  1.0E+12 0.0 0.0\nDUP\nCH3+CH3=>C2H6  1.0E+12 0.0 0.0\n"
        "    PLOG / 1.0 1.0E+12 0.0 0.0 /\n"                                   # marked + unmarked, other form
        "O+O2=>O+O2  1.0E+12 0.0 0.0\nDUP\nO+O2=>O+O2  1.0E+12 0.0 0.0\nDUP\n"  # a merged group: not alone
        + _dup(_PLOG_A, _PLOG_B)                                                # a skipped group: not sent
        + "2OH=>2H2O  1.0E+10 0.0 0.0\nDUP\nOH=>H2O  5.0 0.0 0.0\nDUP\n"        # two multiples: each alone
    )
    built = _kinetics(body)
    sent_alone = [
        int(where.split(":")[0].split()[1])
        for payload, where in zip(built.kinetics, built.kinetics_where)
        if payload.get("note", "").startswith("CHEMKIN DUPLICATE rate")
    ]
    assert len(sent_alone) >= 5
    orphans = [int(m) for w in built.warnings if "[duplicate_marker_without_partner]" in w
               for m in re.findall(r"\(line (\d+)", w)]
    repeats = [int(n) for w in built.warnings if "[undeclared_repeat]" in w
               for n in re.findall(r"\(lines ([\d, ]+)\)", w)[0].split(", ")]
    for line in sent_alone:
        assert (orphans.count(line), repeats.count(line)) in {(1, 0), (0, 1)}, line


def test_the_repeat_message_says_which_lines_are_sent():
    from tckdb_chemkin.duplicates import duplicate_flag_warnings
    from tckdb_chemkin.parser import parse_mechanism

    text = "SPECIES\nA B\nEND\nREACTIONS\nA<=>B  1.0 0 0\nA<=>B  2.0 0 0\nEND\n"
    reactions = parse_mechanism(text).reactions
    (all_sent,) = duplicate_flag_warnings(reactions)
    assert all_sent.endswith("Imported as written.")
    (some,) = duplicate_flag_warnings(reactions, skipped_lines=frozenset({6}))
    assert "Line(s) 5 imported as written; line(s) 6 are left out with a DUPLICATE group that is not sent" in some
    (none,) = duplicate_flag_warnings(reactions, skipped_lines=frozenset({5, 6}))
    assert "None is sent" in none


# --- stoichiometric multiples are not a group ----------------------------------------------------


def test_a_multiple_is_another_reaction_so_each_marker_has_no_partner():
    built = _kinetics("2OH=>2H2O  1.0E+10 0.0 0.0\nDUP\nOH=>H2O  5.0 0.0 0.0\nDUP\n")
    assert [p["a"] for p in built.kinetics] == [1.0e10, 5.0]
    assert built.duplicate_groups_skipped == []
    assert len([w for w in built.warnings if "[duplicate_marker_without_partner]" in w]) == 2


# --- one orphan definition -----------------------------------------------------------------------


def test_a_marker_whose_only_same_participants_line_is_another_reaction_is_an_orphan_and_sent():
    body = _dup(_PLOG_A + _FORD, _PLOG_B) + "OH+O=>H+O2  1.0E+10 0.0 0.0\nDUP\n"  # an irreversible reverse line is not a swap
    built = _kinetics(body)
    (p,) = built.kinetics
    assert p["model_kind"] == "arrhenius"
    orphans = [w for w in built.warnings if "[duplicate_marker_without_partner]" in w]
    assert len(orphans) == 1 and "'OH + O => H + O2'" in orphans[0] and "Imported as written" in orphans[0]


def test_every_marker_sent_without_a_group_has_the_orphan_warning():
    """Whatever the body, the sent records that carry a DUP marker are exactly the ones warned about."""
    body = (
        _dup(_PLOG_A + _FORD, _PLOG_B)  # a skipped group: sent nowhere
        + "OH+O=>H+O2  1.0E+10 0.0 0.0\nDUP\n"
        + _dup("H+HO2=>H2+O2  1.0E+10 0.0 0.0\n", "H+HO2=>H2+O2  2.0E+10 0.0 0.0\n")  # a merged group
        + "2OH=>H2O2  1.0E+10 0.0 0.0\nDUP\n"
    )
    built = _kinetics(body)
    marked_sent = [p for p in built.kinetics if p.get("note", "").startswith("CHEMKIN DUPLICATE rate")]
    assert len(marked_sent) == 2
    assert len([w for w in built.warnings if "[duplicate_marker_without_partner]" in w]) == 2


# --- grouping across buckets ---------------------------------------------------------------------


def test_groups_stay_correct_across_participant_buckets():
    from tckdb_chemkin.duplicates import duplicate_groups, unmarked_repeats
    from tckdb_chemkin.parser import parse_mechanism

    names = [f"S{i}" for i in range(30)]
    lines = []
    for i in range(0, 30, 2):
        a, b = names[i], names[i + 1]
        # Per bucket: two marked lines of one reaction, one marked line of another, an unmarked repeat.
        lines += [f"{a}<=>{b}  1.0 0 0\nDUP\n", f"{b}<=>{a}  2.0 0 0\nDUP\n", f"2{a}=>{b}  3.0 0 0\nDUP\n", f"{a}<=>{b}  4.0 0 0\n"]
    text = "SPECIES\n" + " ".join(names) + "\nEND\nREACTIONS\n" + "".join(lines) + "END\n"
    reactions = parse_mechanism(text).reactions
    groups = duplicate_groups(reactions)
    assert len(groups) == 30  # per bucket: the swapped pair, and the multiple alone
    assert groups == sorted(groups, key=lambda g: g[0])
    assert sorted(len(g) for g in groups) == [1] * 15 + [2] * 15
    pairs = [g for g in groups if len(g) == 2]
    for g in pairs:
        i = g[0]
        assert g == [i, i + 1]
        assert unmarked_repeats(reactions, g) == [i + 3]


# --- ASCII ---------------------------------------------------------------------------------------


def test_a_non_ascii_species_name_stays_escaped_in_every_message(tmp_path, capsys):
    from tckdb_chemkin.identity import IdentityResolver, parse_species_map_csv
    from tckdb_chemkin.parser import parse_mechanism
    from tckdb_chemkin.payloads import ImportConfig, build_all_payloads

    body = (
        "Aé=>B  1.0 0 0\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\nDUP\n"
        "Aé=>B  1.0 0 0\n    PLOG / 1.0 3.0E+11 0.0 0.0 /\nDUP\n"
        "Aé=>B  1.0 0 0\n    PLOG / 1.0 3.0E+11 0.0 0.0 /\n"  # unmarked repeat
        "B=>Aé  1.0 0 0\nDUP\n"  # an orphan
    )
    text = f"SPECIES\nAé B\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv("Aé,[OH],0,2\nB,OO,0,1\n"))
    built = build_all_payloads(parse_mechanism(text), resolver, ImportConfig())
    codes = [w for w in built.warnings if "[duplicate_group_not_sent]" in w or "[undeclared_repeat]" in w
             or "[duplicate_marker_without_partner]" in w]
    assert len(codes) == 3
    assert all(w.isascii() for w in built.warnings)
    assert all("A\\xe9" in w for w in codes)
    (group,) = built.duplicate_groups_skipped
    assert group.equation.isascii() and group.message.isascii()
    # And the text the CLI prints.
    mech = tmp_path / "chem.inp"
    mech.write_text(text, encoding="utf-8")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("Aé,[OH],0,2\nB,OO,0,1\n", encoding="utf-8")
    assert cli.main([str(mech), "--species-map", str(csv_path), "--dry-run"]) == 0
    assert capsys.readouterr().out.isascii()


# --- a merge that would drop an auxiliary line ---------------------------------------------------


@pytest.mark.parametrize(
    ("aux", "keyword"),
    [("    REV / 1.0E+10 0.0 0.0 /\n", "REV"), ("    FORD / OH 1.5 /\n", "FORD"), ("    RORD / H2O2 0.5 /\n", "RORD")],
)
def test_an_arrhenius_group_with_an_auxiliary_line_the_record_drops_is_skipped(aux, keyword):
    first = "2OH=>H2O2  1.0E+12 0.0 0.0\n" + aux
    built = _kinetics(first + "DUP\n2OH=>H2O2  2.0E+11 0.0 0.0\nDUP\n")
    assert built.kinetics == []
    group = _skipped(built)
    assert group.kind == "arrhenius"
    assert "the merge would not be exact" in group.reason and f"{keyword} (reaction on line 8)" in group.reason


def test_an_aux_on_the_second_member_is_named_with_its_line():
    built = _kinetics(_dup("2OH=>H2O2  1.0E+12 0.0 0.0\n", "2OH=>H2O2  2.0E+11 0.0 0.0\n    FORD / OH 1.5 /\n"))
    assert "FORD (reaction on line 10)" in _skipped(built).reason


# --- the skip does not depend on file order ------------------------------------------------------

_ARR_FWD = _dup("H+O2=>OH+O  1.0E+10 0.0 0.0\n", "H+O2=>OH+O  2.0E+10 0.0 0.0\n")
_ARR_REV = _dup("OH+O=>H+O2  1.0E+09 0.0 0.0\n", "OH+O=>H+O2  2.0E+09 0.0 0.0\n")
_UNMARKED_BOTH = "H+O2<=>OH+O  5.0E+10 0.0 0.0\n"


@pytest.mark.parametrize("groups", [_ARR_FWD + _ARR_REV, _ARR_REV + _ARR_FWD])
def test_both_groups_beside_one_unmarked_repeat_are_skipped_whatever_the_order(groups):
    """The reversible unmarked line repeats both groups: it is left out with the first and names the second's reason."""
    built = _kinetics(groups + _UNMARKED_BOTH)
    assert built.kinetics == []
    first, second = built.duplicate_groups_skipped
    assert first.unmarked_line_numbers == [16] and second.unmarked_line_numbers == []
    assert "also written without DUPLICATE (line(s) 16)" in first.reason
    assert "also written without DUPLICATE (line(s) 16)" in second.reason


def test_an_unmarked_repeat_before_a_reversed_mergeable_pair_skips_the_pair():
    """The mini.inp shape: an unmarked reversible line, then the reverse written twice with DUP."""
    built = _kinetics(
        "H+O2<=>O+OH  5.0E+10 0.0 0.0\n" + _dup("O+OH<=>O2+H  1.0E+09 0.0 0.0\n", "O+OH<=>O2+H  2.0E+09 0.0 0.0\n")
    )
    assert built.kinetics == []
    group = _skipped(built)
    assert group.kind == "arrhenius" and group.line_numbers == [9, 11] and group.unmarked_line_numbers == [8]
    (repeat,) = [w for w in built.warnings if "[undeclared_repeat]" in w]
    assert "None is sent" in repeat
