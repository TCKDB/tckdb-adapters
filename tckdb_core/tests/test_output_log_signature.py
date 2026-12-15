"""TCKDB's banner check on an ``output_log``, run by the core before a file is sent.

``tckdb_schemas.output_log_signature.output_log_program`` is the server's own rule (the first
``OUTPUT_LOG_SIGNATURE_WINDOW`` bytes must carry a program banner). A log it does not recognise is sent as
``ancillary`` under a ``.txt`` name instead of being refused. These tests run the real function (the rest of the core
suite accepts every log, ``conftest._every_log_is_recognised``).
"""

import json
import logging

import pytest

import tckdb_schemas.output_log_signature as shipped
from tckdb_core import artifact_signature
from tckdb_core.config import TCKDBArtifactConfig, TCKDBConfig, artifact_kind_enabled
from tckdb_core.testing.stubs import StubClient, StubResponse, upload_calls
from tckdb_core.uploader import TCKDBUploaderBase, coerce_artifact_filename
from tckdb_core.warning_codes import CoreWarning

pytestmark = pytest.mark.real_signature

CODE = "output_log_signature_unrecognized"


class DemoAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "demo"
    PRODUCER_NAME = "Demo"
    IDEMPOTENCY_NAMESPACE = "demo"
    LOGGER_NAME = "demo_logger"

    def _project_label_for(self, output_doc):
        return output_doc.get("project")


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("DEMO_TCKDB_KEY", "k")


def _adapter(tmp_path, **kw):
    client = StubClient(response=StubResponse({"warnings": []}))
    config = TCKDBConfig(
        enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
        api_key_env="DEMO_TCKDB_KEY", preflight=False,
        artifacts=TCKDBArtifactConfig(upload=True, kinds=("output_log", "input"), content_encoding="identity"), **kw)
    return DemoAdapter(config, project_directory=tmp_path, client_factory=lambda *a, **k: client), client


# ------------------------------------------------------------------ the check itself

@pytest.mark.parametrize("program", sorted(shipped.OUTPUT_LOG_SIGNATURES))
def test_each_banner_tckdb_ships_is_recognised_in_a_file(tmp_path, program):
    path = tmp_path / "run.log"
    path.write_bytes(b"preamble\n" + shipped.OUTPUT_LOG_SIGNATURES[program] + b" 1.0\nrest of the log\n")
    assert artifact_signature.output_log_program_of_file(path) == shipped.output_log_program(path.read_bytes())
    assert artifact_signature.output_log_program_of_file(path) is not None


def test_the_core_does_not_copy_the_function_or_its_table():
    assert artifact_signature.output_log_program is shipped.output_log_program
    assert artifact_signature.OUTPUT_LOG_SIGNATURE_WINDOW == shipped.OUTPUT_LOG_SIGNATURE_WINDOW


def test_a_file_without_a_banner_a_banner_past_the_window_and_a_missing_file_have_no_program(tmp_path):
    plain = tmp_path / "plain.log"
    plain.write_bytes(b"just some notes\n")
    late = tmp_path / "late.log"
    late.write_bytes(b"x" * shipped.OUTPUT_LOG_SIGNATURE_WINDOW + b"PySCF version 2.13.1\n")
    assert artifact_signature.output_log_program_of_file(plain) is None
    assert artifact_signature.output_log_program_of_file(late) is None
    assert artifact_signature.output_log_program_of_file(tmp_path / "nope.log") is None


def test_an_ancillary_name_keeps_an_accepted_extension_and_takes_txt_otherwise():
    assert coerce_artifact_filename("pyscf.log", "ancillary") == "pyscf.log.txt"
    assert coerce_artifact_filename("run.out", "ancillary") == "run.out.txt"
    assert coerce_artifact_filename("stringfile.xyz0000", "ancillary") == "stringfile.xyz0000.txt"
    for kept in ("output.yml", "output.YAML", "notes.txt", "table.csv", "data.json", "points.dat"):
        assert coerce_artifact_filename(kept, "ancillary") == kept
    # the other kinds are coerced as before
    assert coerce_artifact_filename("run.log", "output_log") == "run.log"
    assert coerce_artifact_filename("stringfile.xyz0000", "output_log") == "stringfile.xyz0000.log"
    assert coerce_artifact_filename("run.gjf", "input") == "run.gjf"


def test_the_ancillary_gate_is_open_whenever_output_log_is_enabled():
    """A diverted log is allowed wherever the log itself was asked for."""
    assert artifact_kind_enabled(("output_log",), "ancillary")
    assert artifact_kind_enabled(("input",), "ancillary")
    assert not artifact_kind_enabled(("checkpoint",), "ancillary")


def test_the_code_is_registered():
    assert CoreWarning.OUTPUT_LOG_SIGNATURE_UNRECOGNIZED.value == CODE


# ------------------------------------------------------------------ the screen a producer calls

def test_the_screen_passes_a_recognised_log_silently_and_reports_one_that_is_not(tmp_path, caplog):
    adapter, _ = _adapter(tmp_path)
    good = tmp_path / "good.log"
    good.write_bytes(b" Entering Gaussian System, Link 0=g16\n")
    bad = tmp_path / "bad.log"
    bad.write_bytes(b"Traceback (most recent call last):\n")
    warnings = []
    assert adapter._screen_output_log(good, calc_role="opt", label="CH4", program="gaussian", warnings=warnings)
    assert warnings == []
    with caplog.at_level(logging.WARNING, logger="demo_logger"):
        assert not adapter._screen_output_log(bad, calc_role="freq", label="CH4", program="pyscf", warnings=warnings)
    (finding,) = warnings
    assert finding["code"] == CODE and finding["field"] == "calculation.freq.artifacts"
    assert finding["context"] == {
        "source": "tckdb_core_self_check", "action": "sent_as_ancillary", "calc_role": "freq", "label": "CH4",
        "program": "pyscf", "filename": "bad.log", "sent_as": "bad.log.txt", "kind": "ancillary"}
    assert finding["message"].isascii() and "4096" in finding["message"]
    assert CODE in caplog.text


# ------------------------------------------------------------------ the last gate, for every caller

def test_a_log_without_a_banner_posted_directly_goes_up_as_ancillary_txt_with_its_content(tmp_path):
    adapter, client = _adapter(tmp_path)
    log = tmp_path / "pyscf.log"
    log.write_bytes(b"Traceback (most recent call last):\nValueError: no basis\n")
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    (call,) = upload_calls(client)
    (entry,) = call["json"]["artifacts"]
    assert (entry["kind"], entry["filename"]) == ("ancillary", "pyscf.log.txt")
    import base64
    assert base64.b64decode(entry["content_base64"]) == log.read_bytes()      # content unchanged
    assert outcome.status == "uploaded" and outcome.kind == "ancillary"
    sidecar = json.loads(outcome.sidecar_path.read_text())
    assert sidecar["kind"] == "ancillary" and sidecar["filename"] == "pyscf.log.txt"
    (finding,) = [w for w in sidecar["warnings"] if w.get("code") == CODE]
    assert finding["context"]["filename"] == "pyscf.log" and finding["context"]["sent_as"] == "pyscf.log.txt"


def test_a_recognised_log_posted_directly_is_sent_as_an_output_log_under_its_own_name(tmp_path):
    adapter, client = _adapter(tmp_path)
    log = tmp_path / "run.log"
    log.write_bytes(b"\n Entering Gaussian System, Link 0=g16\n")
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    (entry,) = upload_calls(client)[0]["json"]["artifacts"]
    assert (entry["kind"], entry["filename"]) == ("output_log", "run.log")
    assert outcome.kind == "output_log"
    assert not [w for w in json.loads(outcome.sidecar_path.read_text())["warnings"] if w.get("code") == CODE]


def test_an_input_deck_and_a_planned_ancillary_are_not_screened(tmp_path):
    adapter, client = _adapter(tmp_path)
    deck = tmp_path / "run.in"
    deck.write_bytes(b"no banner here\n")
    note = tmp_path / "output.yml"
    note.write_bytes(b"no banner here\n")
    outcomes = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("input", deck), ("ancillary", note)])
    entries = upload_calls(client)[0]["json"]["artifacts"]
    assert [(e["kind"], e["filename"]) for e in entries] == [("input", "run.in"), ("ancillary", "output.yml")]
    assert [o.status for o in outcomes] == ["uploaded", "uploaded"]
