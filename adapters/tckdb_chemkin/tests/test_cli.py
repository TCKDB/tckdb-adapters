"""CLI: a species with no stated multiplicity stops the run before any upload."""

from __future__ import annotations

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


def _assert_clean_input_error(rc, err, name, upload_calls):
    assert rc == 2
    assert err.startswith("INPUT ERROR:")
    assert name in err
    assert "Traceback" not in err
    assert upload_calls == []


def test_bad_mult_in_a_comment_is_a_clean_error(tmp_path, capsys, upload_calls):
    mech = "SPECIES\nOXY\nCMO  ! SMILES=[C]=O\nBAD  ! SMILES=O=O MULT=2\nEND\n"
    rc, err = _run(tmp_path, capsys, mech, "OXY,O=O\n")
    _assert_clean_input_error(rc, err, "BAD", upload_calls)


def test_bad_csv_row_the_mechanism_never_uses_is_a_clean_error(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, "SPECIES\nOXY\nEND\n", "OXY,O=O,,3\nZZ,O=O,0,2\n")
    _assert_clean_input_error(rc, err, "ZZ", upload_calls)


def test_bad_rmg_multiplicity_line_is_a_clean_error(tmp_path, capsys, upload_calls):
    dict_text = "CH4(1)\nmult 1\n1 C u0 p0 c0\n\n"
    rc, err = _run(tmp_path, capsys, "SPECIES\nCH4(1)\nEND\n", dict_text=dict_text)
    _assert_clean_input_error(rc, err, "CH4(1)", upload_calls)


def test_identity_error_keeps_its_own_prefix(tmp_path, capsys, upload_calls):
    rc, err = _run(tmp_path, capsys, "SPECIES\nOXY\nEND\n", "OXY,O=O\n")
    assert rc == 2
    assert err.startswith("IDENTITY ERROR:")
