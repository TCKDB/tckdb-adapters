"""CLI: a structure problem stops the run before any upload, with one report."""

from __future__ import annotations

import re

import pytest

from tckdb_chemkin import cli, uploader

_MECH = "SPECIES\nOXY\nCMO  ! SMILES=[C]=O{mult}\nEND\n"


class _Report:
    def summary(self):
        return {}


@pytest.fixture
def upload_calls(monkeypatch):
    calls = []

    def fake_upload(*args, **kwargs):
        calls.append((args, kwargs))
        return _Report()

    monkeypatch.setattr(uploader, "upload_payloads", fake_upload)
    return calls


def _write(tmp_path, mult, csv_text):
    mech = tmp_path / "chem.inp"
    mech.write_text(_MECH.format(mult=mult))
    csv_path = tmp_path / "map.csv"
    csv_path.write_text(csv_text)
    return str(mech), str(csv_path)


def test_missing_multiplicity_stops_before_any_upload(tmp_path, capsys, upload_calls):
    mech, csv_path = _write(tmp_path, "", "OXY,O=O\n")
    assert cli.main([mech, "--species-map", csv_path, "--dry-run"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("IDENTITY ERROR:")
    assert "OXY" in err
    assert "CMO" in err
    assert upload_calls == []


def test_stated_multiplicities_reach_the_dry_run(tmp_path, upload_calls):
    mech, csv_path = _write(tmp_path, "  MULT=1", "OXY,O=O,,3\n")
    assert cli.main([mech, "--species-map", csv_path, "--dry-run"]) == 0
    assert len(upload_calls) == 1


# --- a malformed structure source is a clean error, not a traceback ----------------


def _run(tmp_path, capsys, mech_text, csv_text=None, dict_text=None):
    mech = tmp_path / "chem.inp"
    mech.write_text(mech_text)
    argv = [str(mech), "--dry-run"]
    if csv_text is not None:
        csv_path = tmp_path / "map.csv"
        csv_path.write_text(csv_text)
        argv += ["--species-map", str(csv_path)]
    if dict_text is not None:
        dict_path = tmp_path / "dict.txt"
        dict_path.write_text(dict_text)
        argv += ["--species-dict", str(dict_path)]
    rc = cli.main(argv)
    return rc, capsys.readouterr().err


def _assert_clean_identity_error(rc, err, name, upload_calls):
    assert rc == 2
    assert err.startswith("IDENTITY ERROR:")
    assert name in err
    assert "Traceback" not in err
    assert upload_calls == []


def test_bad_mult_in_a_comment_is_a_clean_error(tmp_path, capsys, upload_calls):
    mech = "SPECIES\nOXY\nCMO  ! SMILES=[C]=O\nBAD  ! SMILES=O=O MULT=2\nEND\n"
    rc, err = _run(tmp_path, capsys, mech, "OXY,O=O\n")
    _assert_clean_identity_error(rc, err, "BAD", upload_calls)


def test_bad_csv_row_the_mechanism_never_uses_is_a_clean_error(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, "SPECIES\nOXY\nEND\n", "OXY,O=O,,3\nZZ,O=O,0,2\n")
    _assert_clean_identity_error(rc, err, "ZZ", upload_calls)


def test_bad_rmg_multiplicity_line_is_a_clean_error(tmp_path, capsys, upload_calls):
    dict_text = "CH4(1)\nmult 1\n1 C u0 p0 c0\n\n"
    rc, err = _run(tmp_path, capsys, "SPECIES\nCH4(1)\nEND\n", dict_text=dict_text)
    _assert_clean_identity_error(rc, err, "CH4(1)", upload_calls)


def test_identity_error_keeps_its_own_prefix(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, "SPECIES\nOXY\nEND\n", "OXY,O=O\n")
    assert rc == 2
    assert err.startswith("IDENTITY ERROR:")


# --- one run, one report ------------------------------------------------------------------

_ALL_PROBLEMS_MECH = (
    "SPECIES\n"
    "WRONGPAR\n"
    "CHGDIS\n"
    "NOMULTCSV\n"
    "BADMULT  ! SMILES=O=O  MULT=x\n"
    "NOMULTCMT  ! SMILES=[C]=O\n"
    "RMGBLOCK\n"
    "UNMAPPED\n"
    "END\n"
)
_ALL_PROBLEMS_CSV = (
    "name,smiles,charge,multiplicity\n"
    "WRONGPAR,O=O,0,2\n"  # wrong parity
    "CHGDIS,[CH3],1,1\n"  # the charge disagrees with the SMILES
    "NOMULTCSV,O=O\n"  # no multiplicity
    "UNUSEDBAD,CC,0,x\n"  # an invalid row the mechanism never uses
)
_ALL_PROBLEMS_DICT = (
    "RMGBLOCK\nmult 3\n1 O u1 p2 c0 {2,S}\n2 O u1 p2 c0 {1,S}\n\n"  # a mistyped multiplicity line
)

_NAMES = ("WRONGPAR", "CHGDIS", "UNUSEDBAD", "RMGBLOCK", "BADMULT", "NOMULTCSV", "NOMULTCMT", "UNMAPPED")


def _entry_lines(err, name):
    return [ln for ln in err.splitlines() if ln.startswith("  ") and re.search(rf"\b{name}\b", ln)]


def test_every_structure_problem_is_reported_once_in_one_run(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _ALL_PROBLEMS_MECH, _ALL_PROBLEMS_CSV, _ALL_PROBLEMS_DICT)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 8 problems in the structure inputs:\n")
    assert "Traceback" not in err
    assert upload_calls == []
    for name in _NAMES:
        assert len(_entry_lines(err, name)) == 1, (name, err)
    # Grouped under headings, in a fixed order; CSV rows in row order.
    headings = ["Species-map CSV:", "RMG species dictionary:", "Structure comments:",
                "Multiplicity not stated for 2 species.", "Unmapped species"]
    positions = [err.index(h) for h in headings]
    assert positions == sorted(positions)
    assert err.index("WRONGPAR") < err.index("CHGDIS") < err.index("UNUSEDBAD")


def test_the_report_is_the_same_on_every_run(tmp_path, capsys, upload_calls):
    first = _run(tmp_path, capsys, _ALL_PROBLEMS_MECH, _ALL_PROBLEMS_CSV, _ALL_PROBLEMS_DICT)
    second = _run(tmp_path, capsys, _ALL_PROBLEMS_MECH, _ALL_PROBLEMS_CSV, _ALL_PROBLEMS_DICT)
    assert first == second


def test_the_combined_report_names_no_value_to_use_for_a_missing_multiplicity(tmp_path, capsys, upload_calls):
    _rc, err = _run(tmp_path, capsys, _ALL_PROBLEMS_MECH, _ALL_PROBLEMS_CSV, _ALL_PROBLEMS_DICT)
    section = err[err.index("Multiplicity not stated"):err.index("Unmapped species")]
    # The species count and the CSV row (row 4: the header is row 1) are the only digits.
    assert re.findall(r"\d+", section) == ["2", "4"]


def test_the_report_is_ascii_for_non_ascii_input(tmp_path, capsys, upload_calls):
    e = "\u00e9"
    mech = f"SPECIES\nWP{e}\nNM{e}\nBM{e}  ! SMILES=CC{e}{e}  MULT=1\nUN{e}\nEND\n"
    csv_text = f"WP{e},O=O,0,2\nNM{e},O=O\nUB{e},CC{e},0,1\n"
    rc, err = _run(tmp_path, capsys, mech, csv_text)
    assert rc == 2
    assert err.isascii()
    assert "5 problems" in err and "not part of SMILES" in err
    assert upload_calls == []


def test_a_csv_row_with_a_problem_does_not_fall_through_to_the_dictionary(tmp_path, capsys, upload_calls):
    dict_text = "O2(1)\n1 O u1 p2 c0 {2,S}\n2 O u1 p2 c0 {1,S}\n\n"
    rc, err = _run(tmp_path, capsys, "SPECIES\nO2(1)\nEND\n", "O2(1),O=O,0,2\n", dict_text)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:")
    assert "Unmapped" not in err
    assert upload_calls == []


def test_a_charge_that_disagrees_with_the_smiles_stops_the_run(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, "SPECIES\nX\nEND\n", "X,[CH3],1,1\n")
    assert rc == 2
    assert "formal charge 0" in err
    assert upload_calls == []


# --- INPUT ERROR stays for what is not structure identity -----------------------------------

_BAD_UNITS_MECH = (
    "SPECIES\nH2  O\nEND\n"
    "REACTIONS  NOSUCHUNITS\nH2 + O <=> H2 + O  1.0E+10  0.0  1.0\nEND\n"
)


def test_an_unknown_units_token_is_still_an_input_error(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _BAD_UNITS_MECH, "H2,[H][H],0,1\nO,[O],0,3\n")
    assert rc == 2
    assert err.startswith("INPUT ERROR:")
    assert "NOSUCHUNITS" in err and "Traceback" not in err
    assert upload_calls == []


def test_a_structure_problem_is_reported_before_a_units_problem(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _BAD_UNITS_MECH, "H2,[H][H],0,2\nO,[O],0,3\n")
    assert rc == 2
    assert err.startswith("IDENTITY ERROR:")


# --- --allow-pseudo says what it sends ----------------------------------------------------------


def test_allow_pseudo_help_says_charge_and_multiplicity_are_placeholders():
    text = " ".join(cli.build_parser().format_help().split())
    assert "charge 0 and multiplicity 1" in text
    assert "placeholders" in text and "not properties of the lumped species" in text


# --- a malformed RMG atom value or element is a reported problem, not a traceback -----------


def test_a_negative_unpaired_count_is_an_identity_error_not_a_traceback(tmp_path, capsys, upload_calls):
    dict_text = "BAD(1)\n1 C u-1 p0 c0\n\n"
    rc, err = _run(tmp_path, capsys, "SPECIES\nBAD(1)\nEND\n", dict_text=dict_text)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:")
    assert "Traceback" not in err and "OverflowError" not in err
    assert "BAD(1)" in err and "unpaired" in err
    assert upload_calls == []


def test_the_report_survives_a_bad_atom_value_beside_other_problems(tmp_path, capsys, upload_calls):
    dict_text = "BAD(1)\n1 C u0 p0 c0 i70000\n\n"
    rc, err = _run(tmp_path, capsys, "SPECIES\nBAD(1)\nQQQ\nEND\n", "ZZ,O=O,0,2\n", dict_text)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 3 problems in the structure inputs:")
    assert "Traceback" not in err and upload_calls == []


def test_a_surface_element_is_a_reported_problem_and_rdkit_prints_no_stack(tmp_path, capfd, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nSURF(1)\nEND\n")
    dict_path = tmp_path / "dict.txt"
    dict_path.write_text("SURF(1)\n1 X u0 p0 c0\n\n")
    rc = cli.main([str(mech), "--species-dict", str(dict_path), "--dry-run"])
    err = capfd.readouterr().err
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:")
    assert "not in the periodic table" in err
    assert "Violation" not in err and "Stacktrace" not in err and "Traceback" not in err
    assert len(err.splitlines()) == 3  # the header, one heading and one entry: nothing else on stderr
    assert upload_calls == []
