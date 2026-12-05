"""CLI: a structure problem stops the run before any upload, with one report."""

from __future__ import annotations

import json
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


# A problem only the normaliser finds (a fall-off reaction with no LOW), so it is reported after the
# structure report.
_BAD_NORMALIZE_MECH = (
    "SPECIES\nH2  O\nEND\n"
    "REACTIONS  CAL/MOLE  MOLES\nH2 + O (+M) <=> H2 + O (+M)  1.0E+10  0.0  1.0\nEND\n"
)


def test_an_unknown_units_word_is_an_input_error_naming_the_reactions_line(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _BAD_UNITS_MECH, "H2,[H][H],0,1\nO,[O],0,3\n")
    assert rc == 2
    assert err.startswith("INPUT ERROR: cannot parse the mechanism file")
    assert "Reaction section line 4" in err and "'NOSUCHUNITS'" in err and "Traceback" not in err
    assert upload_calls == []


def test_a_problem_found_when_the_mechanism_is_normalised_is_still_an_input_error(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _BAD_NORMALIZE_MECH, "H2,[H][H],0,1\nO,[O],0,3\n")
    assert rc == 2
    assert err.startswith("INPUT ERROR:") and "has no LOW/ block" in err and "Traceback" not in err
    assert upload_calls == []


def test_a_structure_problem_is_reported_before_a_normalisation_problem(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, _BAD_NORMALIZE_MECH, "H2,[H][H],0,2\nO,[O],0,3\n")
    assert rc == 2
    assert err.startswith("IDENTITY ERROR:")


# --- --allow-pseudo says what it sends ----------------------------------------------------------


def test_allow_pseudo_help_says_the_species_map_declares_the_pseudo_species():
    text = " ".join(cli.build_parser().format_help().split())
    assert "no SMILES" in text and "stated charge and multiplicity" in text
    assert "placeholder" not in text and "charge 0 and multiplicity 1" not in text


def test_allow_pseudo_with_no_map_row_leaves_the_species_unmapped(tmp_path, capsys, upload_calls):
    rc, out, err = _go(tmp_path, capsys, "SPECIES\nLUMP\nEND\n", extra=("--allow-pseudo",))
    assert rc == 2 and out == ""
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\nUnmapped species")
    assert "LUMP" in err and "a pseudo species needs a species-map row name,,charge,multiplicity" in err
    assert upload_calls == []


def test_allow_pseudo_with_a_map_row_builds_the_pseudo_species(tmp_path, capsys, upload_calls):
    mech = "SPECIES\nLUMP\nEND\nREACTIONS\nLUMP=>LUMP  1.0 0.0 0.0\nEND\n"
    rc, out, err = _go(tmp_path, capsys, mech, csv_text="LUMP,,0,2\n", extra=("--allow-pseudo",))
    assert rc == 0 and err == ""
    assert "Parsed 1 species" in out and len(upload_calls) == 1
    (payloads,), _kwargs = upload_calls[0]
    (kinetics,) = payloads.kinetics
    assert kinetics["reaction"]["reactants"][0]["species_entry"] == {
        "molecule_kind": "pseudo", "smiles": "LUMP", "charge": 0, "multiplicity": 2,
    }


def test_a_pseudo_map_row_without_allow_pseudo_names_the_flag(tmp_path, capsys, upload_calls):
    rc, out, err = _go(tmp_path, capsys, "SPECIES\nLUMP\nEND\n", csv_text="LUMP,,0,2\n")
    assert rc == 2 and out == ""
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\nSpecies-map CSV:")
    assert "--allow-pseudo" in err and upload_calls == []


def test_a_map_row_with_no_smiles_and_no_values_keeps_the_missing_smiles_message_without_the_flag(
    tmp_path, capsys, upload_calls
):
    rc, out, err = _go(tmp_path, capsys, "SPECIES\nCH4\nEND\n", csv_text="CH4,\n")
    assert rc == 2 and out == ""
    assert "needs at least name,smiles" in err and "pseudo" not in err
    assert upload_calls == []


def test_a_map_row_with_no_smiles_and_no_values_is_reported_with_its_row(tmp_path, capsys, upload_calls):
    rc, out, err = _go(tmp_path, capsys, "SPECIES\nLUMP\nEND\n", csv_text="LUMP,\n", extra=("--allow-pseudo",))
    assert rc == 2 and out == ""
    assert "species-map row 1" in err and "must state its charge and multiplicity" in err
    assert upload_calls == []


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
    assert "surface species are not supported" in err
    assert "Violation" not in err and "Stacktrace" not in err and "Traceback" not in err
    assert len(err.splitlines()) == 3  # the header, one heading and one entry: nothing else on stderr
    assert upload_calls == []


# --- only the dictionary blocks the mechanism uses are checked ------------------------------


def _ch4(label):
    return f"{label}\n1 C u0 p0 c0 {{2,S}} {{3,S}} {{4,S}} {{5,S}}\n" + "".join(
        f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5)
    ) + "\n"


def _ch3(label):
    return f"{label}\n1 C u1 p0 c0 {{2,S}} {{3,S}} {{4,S}}\n" + "".join(
        f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4)
    ) + "\n"


_SURFACE = "SURF(3)\n1 X u0 p0 c0\n\n"
_MALFORMED = _ch4("BAD(4)").replace("BAD(4)\n", "BAD(4)\nmult 1\n")
_O2_BLOCK = "O2(5)\n1 O u1 p2 c0 {2,S}\n2 O u1 p2 c0 {1,S}\n\n"
_FIVE = _ch4("CH4(1)") + _ch3("CH3(2)") + _SURFACE + _MALFORMED + _O2_BLOCK
_TWO_USED = "SPECIES\nCH4(1)\nCH3(2)\nEND\n"


def _note(count):
    return f"Species dictionary: {count} blocks the mechanism does not use were not checked.\n"


def _go(tmp_path, capsys, mech_text, *, csv_text=None, dict_text=None, extra=()):
    mech = tmp_path / "chem.inp"
    mech.write_text(mech_text)
    argv = [str(mech), "--dry-run", *extra]
    if csv_text is not None:
        (tmp_path / "map.csv").write_text(csv_text)
        argv += ["--species-map", str(tmp_path / "map.csv")]
    if dict_text is not None:
        (tmp_path / "dict.txt").write_text(dict_text)
        argv += ["--species-dict", str(tmp_path / "dict.txt")]
    rc = cli.main(argv)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def test_a_gas_mechanism_runs_with_a_dictionary_that_holds_surface_and_malformed_blocks(
    tmp_path, capsys, upload_calls
):
    rc, out, err = _go(tmp_path, capsys, _TWO_USED, dict_text=_FIVE)
    assert rc == 0
    assert err == _note(3)  # exactly one line, on stderr
    assert "Parsed 2 species" in out and len(upload_calls) == 1


def test_the_skipped_block_line_says_one_block_in_the_singular(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nCH4(1)\nEND\n", dict_text=_ch4("CH4(1)") + _SURFACE)
    assert rc == 0
    assert err == "Species dictionary: 1 block the mechanism does not use was not checked.\n"


def test_no_skipped_block_line_when_every_block_is_used(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(tmp_path, capsys, _TWO_USED, dict_text=_ch4("CH4(1)") + _ch3("CH3(2)"))
    assert rc == 0 and err == ""
    rc, _out, err = _go(tmp_path, capsys, _TWO_USED, csv_text="CH4(1),C,0,1\nCH3(2),[CH3],0,2\n")
    assert rc == 0 and err == ""


def test_a_surface_species_the_mechanism_uses_is_refused(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nCH4(1)\nSURF(3)\nEND\n", dict_text=_FIVE)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\n")
    assert "surface species are not supported" in err
    assert "'SURF(3)'" in err and "Species dictionary line 14" in err
    assert "periodic table" not in err and "Traceback" not in err
    assert err.count("Species dictionary: ") == 1 and err.endswith(_note(3))
    assert upload_calls == []


def test_the_skipped_block_line_also_appears_with_a_report_and_is_not_a_problem(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(
        tmp_path, capsys, "SPECIES\nCH4(1)\nZZ\nEND\n", csv_text="ZZ,O=O,0,2\n", dict_text=_FIVE
    )
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\n")
    assert err.count(_note(4)) == 1 and err.endswith(_note(4))  # CH3(2), SURF(3), BAD(4) and O2(5)
    assert "SURF" not in err and "BAD(4)" not in err
    assert upload_calls == []


def test_the_skipped_block_line_also_appears_with_an_input_error(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(
        tmp_path,
        capsys,
        _BAD_NORMALIZE_MECH.replace("H2  O", "CH4(1)  CH3(2)").replace(
            "H2 + O (+M) <=> H2 + O (+M)", "CH4(1) (+M) <=> CH3(2) (+M)"
        ),
        dict_text=_FIVE,
    )
    assert rc == 2
    assert err.startswith("INPUT ERROR:") and err.count(_note(3)) == 1


def test_a_malformed_block_for_a_name_the_species_map_maps_is_not_a_problem(tmp_path, capsys, upload_calls):
    mech = "SPECIES\nO2(1)\nEND\n"
    dict_text = "O2(1)\nmult 1\n1 O u1 p2 c0 {2,S}\n2 O u1 p2 c0 {1,S}\n\n"
    rc, _out, err = _go(tmp_path, capsys, mech, csv_text="O2(1),O=O,0,3\n", dict_text=dict_text)
    assert rc == 0
    assert err == "Species dictionary: 1 block the mechanism does not use was not checked.\n"


def test_an_unused_repeated_label_is_skipped_and_a_used_one_is_refused(tmp_path, capsys, upload_calls):
    dict_text = _ch4("CH4(1)") + _O2_BLOCK + _O2_BLOCK
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nCH4(1)\nEND\n", dict_text=dict_text)
    assert rc == 0 and err == _note(2)
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nCH4(1)\nO2(5)\nEND\n", dict_text=dict_text)
    assert rc == 2 and "is the label of 2 blocks" in err and "'O2(5)'" in err


def test_the_json_output_stays_pure_when_blocks_are_skipped(tmp_path, capsys, upload_calls):
    rc, out, err = _go(tmp_path, capsys, _TWO_USED, dict_text=_FIVE, extra=("--json",))
    assert rc == 0
    assert "counts" in json.loads(out)
    assert err == _note(3)


# --- a stated multiplicity that contradicts the source that resolves the species ------------


def test_a_lone_mult_that_contradicts_the_bath_gas_table_stops_the_run(tmp_path, capsys, upload_calls):
    rc, out, err = _go(tmp_path, capsys, "SPECIES\nAR  ! MULT=3\nEND\n")
    assert rc == 2 and out == ""
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\n")
    assert "'AR'" in err and "MULT=3" in err and "bath-gas table" in err and "multiplicity 1" in err
    assert "Unmapped" not in err and upload_calls == []


# --- an unreadable file or a mechanism parse error is one INPUT ERROR line --------------------


def _assert_one_input_error(rc, err, upload_calls, *fragments):
    assert rc == 2
    assert err.endswith("\n") and len(err.splitlines()) == 1, err
    assert err.startswith("INPUT ERROR: ")
    assert err.isascii() and "Traceback" not in err
    for fragment in fragments:
        assert fragment in err, (fragment, err)
    assert upload_calls == []


def _argv(tmp_path, **paths):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nCH4\nEND\n")
    argv = [str(mech), "--dry-run"]
    for flag, path in paths.items():
        argv += [f"--{flag.replace('_', '-')}", str(path)]
    return argv


_FILE_OPTIONS = ["thermo", "transport", "species_map", "species_dict"]


def test_a_missing_mechanism_file_is_one_input_error_line(tmp_path, capsys, upload_calls):
    path = tmp_path / "nope.inp"
    rc = cli.main([str(path), "--dry-run"])
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(path)), "No such file")


@pytest.mark.parametrize("option", _FILE_OPTIONS)
def test_a_missing_option_file_is_one_input_error_line(tmp_path, capsys, upload_calls, option):
    path = tmp_path / "nope.txt"
    rc = cli.main(_argv(tmp_path, **{option: path}))
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(path)), "No such file")


def test_an_input_that_is_a_directory_is_one_input_error_line(tmp_path, capsys, upload_calls):
    rc = cli.main([str(tmp_path), "--dry-run"])
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(tmp_path)), "directory")


def test_a_file_that_is_not_utf8_is_one_input_error_line(tmp_path, capsys, upload_calls):
    bad = tmp_path / "bad.inp"
    bad.write_bytes(b"SPECIES\n\xff\xfe\nEND\n")
    rc = cli.main([str(bad), "--dry-run"])
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(bad)), "not valid UTF-8")


@pytest.mark.parametrize("option", _FILE_OPTIONS)
def test_an_option_file_that_is_not_utf8_is_one_input_error_line(tmp_path, capsys, upload_calls, option):
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xc3\x28 not utf-8\n")
    rc = cli.main(_argv(tmp_path, **{option: bad}))
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(bad)), "not valid UTF-8")


def test_a_path_with_a_non_ascii_character_is_echoed_in_ascii(tmp_path, capsys, upload_calls):
    path = tmp_path / "caf\u00e9.inp"
    rc = cli.main([str(path), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, ascii(str(path)))
    assert "caf\\xe9" in err


_PARSE_CASES = {
    "chemkin_parse_error": "SPECIES\nH\nEND\nREACTIONS\nH<=>H2\nEND\n",
    "float_value": "SPECIES\nH H2\nEND\nREACTIONS\nH + H <=> H2  a b c\nEND\n",
    "short_aux_line": "SPECIES\nH H2\nEND\nREACTIONS\nH + H <=> H2  1 0 0\n    LOW / 1 2 /\nEND\n",
    "non_integer_coefficient": "SPECIES\nH2 O2 H2O\nEND\nREACTIONS\nH2+0.5 O2<=>H2O  1 0 0\nEND\n",
}


@pytest.mark.parametrize("case", sorted(_PARSE_CASES))
def test_a_mechanism_parse_error_is_one_input_error_line(tmp_path, capsys, upload_calls, case):
    mech = tmp_path / "chem.inp"
    mech.write_text(_PARSE_CASES[case])
    rc = cli.main([str(mech), "--dry-run"])
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(mech)), "mechanism")


def test_a_zero_coefficient_is_one_input_error_line_naming_the_line(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nH2 O2 H2O\nEND\nREACTIONS\n0H2+O2<=>H2O  1 0 0\nEND\n")
    rc = cli.main([str(mech), "--dry-run"])
    _assert_one_input_error(
        rc, capsys.readouterr().err, upload_calls, ascii(str(mech)), "line 5", "'0H2'", "coefficient of 0"
    )


@pytest.mark.parametrize("coefficient", ["1000000000000", "32768", "9" * 5000])
def test_a_coefficient_above_the_largest_one_tckdb_stores_is_one_input_error_line(
    tmp_path, capsys, upload_calls, coefficient
):
    mech = tmp_path / "chem.inp"
    mech.write_text(f"SPECIES\nH2 H2O\nEND\nREACTIONS\nH2=>{coefficient}H2O  1 0 0\nEND\n")
    rc = cli.main([str(mech), "--dry-run"])
    _assert_one_input_error(
        rc, capsys.readouterr().err, upload_calls, ascii(str(mech)), "line 5", "coefficient above 32767"
    )


def test_a_mechanism_parse_error_that_echoes_non_ascii_input_is_ascii(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nH\nEND\nREACTIONS\nH<=>caf\u00e9\nEND\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, "too few tokens")
    assert "caf\\xe9" in err


def test_a_thermo_file_parse_error_is_one_input_error_line(tmp_path, capsys, upload_calls):
    thermo = tmp_path / "therm.dat"
    thermo.write_text(
        "THERMO ALL\n   300.000  1000.000  5000.000\n"
        "H                 TCKGENH   1               G   300.000  5000.0001000.000      1\n"
        " 1.00000000E+00 1.01000000E+00                                              2\n"
        " 1.05000000E+00                                                             3\n"
        " 2.03000000E+00                                                             4\n"
    )
    rc = cli.main(_argv(tmp_path, thermo=thermo))
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(thermo)), "thermo")


def test_a_transport_file_parse_error_is_one_input_error_line(tmp_path, capsys, upload_calls):
    transport = tmp_path / "tran.dat"
    transport.write_text("H 1 2\n")
    rc = cli.main(_argv(tmp_path, transport=transport))
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, ascii(str(transport)), "transport", "row 1")


def test_an_unreadable_file_stops_the_run_before_a_structure_report(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nOXY\nEND\n")  # unmapped: there would be a structure report
    rc = cli.main([str(mech), "--dry-run", "--species-map", str(tmp_path / "nope.csv")])
    _assert_one_input_error(rc, capsys.readouterr().err, upload_calls, "nope.csv")


# --- a lone MULT= on a species no source resolves, with and without --allow-pseudo -----------


@pytest.mark.parametrize("comment", ["MULT=abc", "MULT=1 MULT=2"])
def test_a_lone_mult_on_an_unmapped_species_is_reported_as_unmapped_once(tmp_path, capsys, upload_calls, comment):
    rc, out, err = _go(tmp_path, capsys, f"SPECIES\nQQ  ! {comment}\nEND\n")
    assert rc == 2 and out == ""
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\nUnmapped species")
    assert err.count("QQ") == 1 and "Structure comments" not in err
    assert upload_calls == []


@pytest.mark.parametrize("comment", ["MULT=abc", "MULT=1 MULT=2"])
def test_a_lone_mult_on_an_unmapped_species_is_ignored_with_allow_pseudo(tmp_path, capsys, upload_calls, comment):
    rc, out, err = _go(tmp_path, capsys, f"SPECIES\nQQ  ! {comment}\nEND\n", extra=("--allow-pseudo",))
    assert rc == 2 and out == ""
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\nUnmapped species")
    assert err.count("QQ") == 1 and "Structure comments" not in err and upload_calls == []


def test_an_invalid_lone_mult_on_a_resolved_species_is_still_a_problem(tmp_path, capsys, upload_calls):
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nAR  ! MULT=abc\nEND\n", extra=("--allow-pseudo",))
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\nStructure comments:")
    assert "'AR'" in err and "MULT" in err


# --- a surface site with a bond order the adapter does not read -----------------------------


def test_a_surface_site_with_a_vdw_bond_gets_the_surface_message(tmp_path, capsys, upload_calls):
    dict_text = "SURF(1)\n1 X u0 p0 c0 {2,vdW}\n2 C u0 p0 c0 {1,vdW}\n\n"
    rc, _out, err = _go(tmp_path, capsys, "SPECIES\nSURF(1)\nEND\n", dict_text=dict_text)
    assert rc == 2
    assert err.startswith("IDENTITY ERROR: 1 problem in the structure inputs:\n")
    assert "surface species are not supported" in err and "Malformed" not in err


# --- an IndexError from the parser names the line --------------------------------------------


def test_a_keyword_line_with_too_few_values_names_the_line_and_its_text(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text(_PARSE_CASES["short_aux_line"])
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, ascii(str(mech)), "line 6", "'LOW / 1 2 /'")
    assert "list index out of range" not in err


# --- a thermo card the parser cannot read ------------------------------------------------------

_NE_CARD = (
    "PS_scission_tail_2_mu0        Ne  1               G   200.000  6000.000 1000.00      1\n"
    " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2\n"
    "-7.45375000E+02 3.35532000E+00 2.50000000E+00 0.00000000E+00 0.00000000E+00    3\n"
    " 0.00000000E+00 0.00000000E+00-7.45375000E+02 3.35532000E+00                   4\n"
)
_HE_CARD = (
    "He                      He  1               G   200.000  6000.000 1000.00      1\n"
    " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2\n"
    "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3\n"
    " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4\n"
)
_THERMO_HEAD = "THERMO ALL\n   300.000  1000.000  5000.000\n"


def test_a_thermo_card_that_cannot_be_read_is_one_input_error_line_naming_the_line(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    # The stray line is line 10: it is refused as a first line, not taken for a card.
    mech.write_text("SPECIES\nHe\nEND\n" + _THERMO_HEAD + _NE_CARD + "++++++++++++++++++++++++++++\n" + _HE_CARD + "END\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(
        rc, err, upload_calls, ascii(str(mech)), "Thermo section line 10", "is not the first line of a NASA-7 card"
    )
    assert err.startswith("INPUT ERROR: cannot parse the mechanism file")
    assert "list index out of range" not in err and "could not convert" not in err


def test_a_card_with_unreadable_temperatures_is_one_input_error_line_naming_the_species(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    bad = _HE_CARD.replace("6000.000", "6xyz.000", 1)
    mech.write_text("SPECIES\nHe\nEND\n" + _THERMO_HEAD + bad + "END\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, ascii(str(mech)), "Thermo section line 6", "'He'", "high temperature field")
    assert err.startswith("INPUT ERROR: cannot parse the mechanism file")


def test_a_card_with_a_blank_high_temperature_is_refused_in_a_dry_run(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    # T_high is blank: before, the common temperature moved into its place and the run went on.
    bad = _HE_CARD.replace("  6000.000 1000.00", "           1000.00", 1)
    assert bad != _HE_CARD
    mech.write_text("SPECIES\nHe\nEND\n" + _THERMO_HEAD + bad + "END\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(
        rc, err, upload_calls, ascii(str(mech)), "Thermo section line 6", "'He'", "no high temperature in columns 56-65"
    )


def test_a_card_with_a_blank_coefficient_field_is_refused_in_a_dry_run(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    # The third field of line 2 is blank: before, the later numbers moved left and the index was read.
    bad = _HE_CARD.replace("0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2", "0.00000000E+00 0.00000000E+00                0.00000000E+00    2", 1)
    assert bad != _HE_CARD
    mech.write_text("SPECIES\nHe\nEND\n" + _THERMO_HEAD + bad + "END\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(
        rc, err, upload_calls, ascii(str(mech)), "Thermo section line 7", "'He'", "coefficient field 4", "is blank"
    )


def test_a_thermo_file_with_a_card_that_cannot_be_read_names_the_line(tmp_path, capsys, upload_calls):
    thermo = tmp_path / "therm.dat"
    thermo.write_text(_THERMO_HEAD + _HE_CARD.rsplit("\n", 2)[0] + "\nEND\n")
    rc = cli.main(_argv(tmp_path, thermo=thermo))
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, ascii(str(thermo)), "Thermo section line 3", "'He'", "3 of its 4 lines")
    assert err.startswith("INPUT ERROR: cannot parse the thermo file")


def test_a_shifted_long_name_card_is_read_in_a_dry_run(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nPS_scission_tail_2_mu0\nEND\n" + _THERMO_HEAD + _NE_CARD + "END\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("PS_scission_tail_2_mu0,[Ne],,1\n")
    rc = cli.main([str(mech), "--species-map", str(csv_path), "--dry-run"])
    err = capsys.readouterr().err
    assert rc == 0, err
    assert len(upload_calls) == 1
    built = upload_calls[0][0][0]
    assert built.thermo_names == ["PS_scission_tail_2_mu0"]
    assert len(built.thermo) == 1


# --- a species name that starts with a digit --------------------------------------------------


def test_a_digit_leading_species_name_imports_in_a_dry_run(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text(
        "SPECIES\n1-C11H23(151)\nC11H22(7)\nH(3)\nEND\n"
        "REACTIONS\n1-C11H23(151) <=> C11H22(7) + H(3)  1.0E10 0.0 0.0\nEND\n"
    )
    csv_path = tmp_path / "map.csv"
    csv_path.write_text(
        "1-C11H23(151),[CH2]CCCCCCCCCC,,2\nC11H22(7),C=CCCCCCCCCC,,1\nH(3),[H],,2\n"
    )
    rc = cli.main([str(mech), "--species-map", str(csv_path), "--dry-run"])
    err = capsys.readouterr().err
    assert rc == 0, err
    assert "-C11H23" not in err
    assert len(upload_calls) == 1
    reaction = upload_calls[0][0][0].kinetics[0]["reaction"]
    assert len(reaction["reactants"]) == 1


# --- a surface mechanism is refused with one line --------------------------------------------

_SURFACE_WITH_REACTIONS = (
    "ELEMENTS\nH O\nEND\nSPECIES\nH2\nO2\nEND\n"
    "SITE   SDEN/2.4830E-09/ ! mol/cm^2\n    site(6)\nEND\nREACTIONS KCAL/MOLE MOLES\n"
    "site(6)+H2<=>H2+site(6)   8.000e-03 0.000 0.000\n    STICK\nEND\n"
)


def test_a_surface_mechanism_with_reactions_is_one_input_error_line_naming_its_site_section(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text(_SURFACE_WITH_REACTIONS)
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(
        rc, err, upload_calls, ascii(str(mech)), "Line 8", "starts a SITE section of a surface mechanism",
        "reads gas-phase mechanisms only",
    )
    assert err.startswith("INPUT ERROR: cannot parse the mechanism file")


def test_a_mechanism_with_only_a_site_section_is_refused_not_read_as_an_empty_one(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SITE   SDEN/2.4830E-09/ ! mol/cm^2\n    site(6)\nEND\nREACTIONS KCAL/MOLE MOLES\nEND\n")
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(rc, err, upload_calls, ascii(str(mech)), "Line 1", "SITE section", "gas-phase mechanisms only")
    assert "Parsed 0 species" not in err


def test_a_surface_keyword_with_no_site_section_is_one_input_error_line_naming_the_reaction_line(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text(
        "ELEMENTS\nH O\nEND\nSPECIES\nH2\nO2\nEND\nREACTIONS\nH2 + O2 = H2 + O2   8.0e-03 0.0 0.0\n  COV / O*(11) 0 0 -57.5 /\nEND\n"
    )
    rc = cli.main([str(mech), "--dry-run"])
    err = capsys.readouterr().err
    _assert_one_input_error(
        rc, err, upload_calls, ascii(str(mech)), "Reaction section line 10", "COV is a surface-reaction keyword",
        "gas-phase mechanisms only",
    )
    assert "is not a number" not in err


# --- two CHEMKIN names that TCKDB stores as one species ---------------------------------------------------


def test_cli_prints_the_one_species_warning(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nA\nB\nEND\nREACTIONS  CAL/MOLE  MOLES\nEND\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("name,smiles,charge,multiplicity\nA,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n")
    rc = cli.main([str(mech), "--species-map", str(csv_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert upload_calls == []
    (line,) = [ln for ln in out.splitlines() if ln.startswith("  WARN:") and "as one species" in ln]
    assert "'A'" in line and "'B'" in line
    assert "DUPLICATE" not in line


def test_the_json_summary_carries_the_one_species_warning(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nA\nB\nEND\nREACTIONS  CAL/MOLE  MOLES\nEND\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("name,smiles,charge,multiplicity\nA,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n")
    assert cli.main([str(mech), "--species-map", str(csv_path), "--json"]) == 0
    warnings = json.loads(capsys.readouterr().out)["warnings"]
    assert len([w for w in warnings if "as one species" in w]) == 1


# --- a key problem is one input error, after the warnings ---------------------------------------------------


_KEY_MECH = "SPECIES\nA\nB\nH\nEND\nREACTIONS  CAL/MOLE  MOLES\nA+H=>B  1.0E+10 0.0 0.0\nEND\n"
_KEY_CSV = "name,smiles,charge,multiplicity\nA,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\nH,[H],0,2\n"


def _key_run(tmp_path, extra):
    mech = tmp_path / "chem.inp"
    mech.write_text(_KEY_MECH)
    csv_path = tmp_path / "map.csv"
    csv_path.write_text(_KEY_CSV)
    return [str(mech), "--species-map", str(csv_path), *extra]


def _assert_one_key_error(capsys, rc):
    out, err = capsys.readouterr()
    assert rc == 2
    assert "Traceback" not in err
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1 and lines[0].startswith("INPUT ERROR:")
    assert lines[0].isascii()
    assert "Parsed 3 species" in out
    assert any(ln.startswith("  WARN:") and "as one species" in ln for ln in out.splitlines())
    return lines[0]


def test_an_over_long_key_is_one_input_error_after_the_warnings_on_a_dry_run(tmp_path, capsys):
    rc = cli.main(_key_run(tmp_path, ["--dry-run", "--mechanism-id", "m" * 190]))
    line = _assert_one_key_error(capsys, rc)
    assert "exceeds 200 characters" in line


def test_an_over_long_key_is_one_input_error_on_an_upload_and_nothing_is_sent(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("TCKDB_API_KEY", "not-used")
    sent = []
    from tckdb_client import TCKDBClient

    real = TCKDBClient.request_json
    monkeypatch.setattr(TCKDBClient, "request_json", lambda self, *a, **k: sent.append((a, k)) or real(self, *a, **k))
    argv = _key_run(tmp_path, ["--upload", "--base-url", "http://127.0.0.1:9", "--mechanism-id", "m" * 190])
    rc = cli.main(argv)
    _assert_one_key_error(capsys, rc)
    assert sent == []


def test_a_shared_key_is_one_input_error_after_the_warnings(tmp_path, capsys, monkeypatch):
    def refuse(*args, **kwargs):
        raise ValueError(
            "thermo record 1 ('A') and thermo record 2 ('A') would share the idempotency key m:thermo:x:m2:y; "
            "TCKDB would refuse the second. Nothing was sent."
        )

    monkeypatch.setattr(uploader, "upload_payloads", refuse)
    rc = cli.main(_key_run(tmp_path, ["--dry-run"]))
    line = _assert_one_key_error(capsys, rc)
    assert "would share the idempotency key" in line


def test_a_key_error_keeps_the_json_output_and_the_one_error_line(tmp_path, capsys):
    rc = cli.main(_key_run(tmp_path, ["--dry-run", "--json", "--mechanism-id", "m" * 190]))
    out, err = capsys.readouterr()
    assert rc == 2 and "Traceback" not in err
    assert [ln for ln in err.splitlines() if ln.strip()][0].startswith("INPUT ERROR:")
    assert len(err.splitlines()) == 1
    assert any("as one species" in w for w in json.loads(out)["warnings"])


# --- a comment wrapped by hand in a thermo file ------------------------------------------------


def test_a_wrapped_comment_in_the_thermo_file_is_reported_as_a_warning_in_a_dry_run(tmp_path, capsys, upload_calls):
    mech = tmp_path / "chem.inp"
    mech.write_text("SPECIES\nHe\nEND\n")
    thermo = tmp_path / "therm.dat"
    thermo.write_text(_THERMO_HEAD + "! He from the tables,\nfitted over a wide range\n" + _HE_CARD + "END\n")
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("He,[He],,1\n")
    rc = cli.main([str(mech), "--thermo", str(thermo), "--species-map", str(csv_path), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    (line,) = [ln for ln in out.splitlines() if ln.startswith("  WARN:") and "continuation" in ln]
    assert "skipped (line 4)" in line


# --- thermo cards that are not sent are listed in the run report ---------------------------------------------

_PHASE_HE_CARD = (
    "He                      He  1               {phase}   200.000  6000.000 1000.00      1\n"
    " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2\n"
    "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3\n"
    " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4\n"
)


def _thermo_run(tmp_path, capsys, phase, extra=()):
    mech = tmp_path / "chem.inp"
    mech.write_text(
        "SPECIES\nHe\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n" + _PHASE_HE_CARD.format(phase=phase)
        + "END\nREACTIONS  CAL/MOLE  MOLES\nEND\n"
    )
    csv_path = tmp_path / "map.csv"
    csv_path.write_text("name,smiles,charge,multiplicity\nHe,[He],0,1\n")
    rc = cli.main([str(mech), "--species-map", str(csv_path), *extra])
    return rc, capsys.readouterr().out


def test_a_liquid_card_is_listed_in_the_text_summary_and_warned(tmp_path, capsys):
    rc, out = _thermo_run(tmp_path, capsys, "L")
    assert rc == 0
    assert "Payloads: {'thermo': 0, 'transport': 0, 'kinetics': 0}" in out
    assert "Thermo cards not sent (1; phase is not gas):\n  'He' (phase 'L')\n" in out
    assert "  WARN: [thermo_not_sent_not_gas_phase] Thermo of species 'He' not sent:" in out


def test_a_liquid_card_is_listed_in_the_json_summary(tmp_path, capsys):
    rc, out = _thermo_run(tmp_path, capsys, "L", extra=("--json",))
    assert rc == 0
    summary = json.loads(out)
    assert summary["thermo_withheld"] == [{"species": "He", "phase": "L"}]
    assert summary["counts"]["thermo"] == 0


def test_a_blank_phase_card_is_sent_and_warned_once_in_the_summary(tmp_path, capsys):
    rc, out = _thermo_run(tmp_path, capsys, " ", extra=("--json",))
    assert rc == 0
    summary = json.loads(out)
    assert summary["thermo_withheld"] == []
    assert summary["counts"]["thermo"] == 1
    assert summary["warnings"] == [
        "[thermo_blank_phase_read_as_gas] 1 thermo card ('He') has a blank phase column and was read as gas "
        "phase, sent with phase gas and the equilibrium_ensemble thermodynamic target declared by the CHEMKIN "
        "format."
    ]
