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
