"""Calculation logs are uploaded by default; an explicit ``upload: false`` and an offline run send none.

A record whose calculations carry no output log is reference tier at TCKDB: its default reads leave it
out and it cannot be approved. So the shared default is to send the logs, and every way of not sending
one is stated.
"""

import logging

import pytest

from tckdb_core.config import (
    DEFAULT_ARTIFACT_KINDS,
    DEFAULT_ARTIFACT_MAX_SIZE_MB,
    TCKDBArtifactConfig,
    TCKDBConfig,
)
from tckdb_core.testing.stubs import StubClient, StubResponse, upload_calls
from tckdb_core.uploader import TCKDBUploaderBase
from tckdb_core.warning_codes import CoreWarning


class DemoAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "demo"
    PRODUCER_NAME = "Demo"
    IDEMPOTENCY_NAMESPACE = "demo"
    LOGGER_NAME = "demo_default_logger"

    def _project_label_for(self, output_doc):
        return output_doc.get("project")


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("DEMO_TCKDB_KEY", "k")


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "run.log"
    path.write_bytes(b"output bytes")
    return path


def _adapter(tmp_path, **config_fields):
    """An adapter whose config states no ``artifacts`` at all unless the test passes one."""
    client = StubClient(response=StubResponse({"warnings": []}))
    config = TCKDBConfig(
        enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
        api_key_env="DEMO_TCKDB_KEY", preflight=False, **config_fields)
    return DemoAdapter(config, project_directory=tmp_path, client_factory=lambda *a, **k: client), client


def _submit(adapter, log):
    return adapter.submit_artifacts_for_calculation(
        species_label="CH4", calculation_ref="calc_1", file_path=log)


# --- the default itself -----------------------------------------------------------------------

def test_the_artifact_config_default_uploads_the_output_log_up_to_50_mb():
    cfg = TCKDBArtifactConfig()
    assert cfg.upload is True
    assert cfg.kinds == DEFAULT_ARTIFACT_KINDS == ("output_log",)
    assert cfg.max_size_mb == DEFAULT_ARTIFACT_MAX_SIZE_MB == 50


def test_a_config_that_states_no_artifacts_uploads_them():
    assert TCKDBConfig().artifacts.upload is True


def test_an_explicit_false_stays_off():
    assert TCKDBArtifactConfig(upload=False).upload is False


# --- behaviour of the pipeline under the default ------------------------------------------------

def test_a_default_config_posts_the_log(tmp_path, log, key):
    adapter, client = _adapter(tmp_path)
    outcome = _submit(adapter, log)
    assert outcome.status == "uploaded"
    (call,) = upload_calls(client)
    assert call["path"] == "/calculations/calc_1/artifacts"
    assert [a["filename"] for a in call["json"]["artifacts"]] == ["run.log"]


def test_an_explicit_false_posts_nothing_and_says_why(tmp_path, log, key):
    adapter, client = _adapter(tmp_path, artifacts=TCKDBArtifactConfig(upload=False))
    outcome = _submit(adapter, log)
    assert outcome.status == "skipped" and outcome.skip_reason == "artifacts.upload is False"
    assert client.calls == []


def test_an_offline_config_posts_no_artifact_even_under_the_default(tmp_path, log, key):
    adapter, client = _adapter(tmp_path, upload=False)
    outcome = _submit(adapter, log)
    assert outcome.status == "skipped" and outcome.skip_reason == "config.upload is False"
    assert client.calls == []
    assert list((tmp_path / "out").rglob("*")) == []


# --- a log that cannot be attached is reported --------------------------------------------------

def _warnings_of(adapter, path, caplog):
    warnings = []
    with caplog.at_level(logging.WARNING, logger="demo_default_logger"):
        result = adapter._resolve_artifact_file(
            path, calc_role="opt", kind="output_log", label="CH4", warnings=warnings)
    return result, warnings


def test_a_missing_log_is_a_warning_in_the_sidecar_list_and_the_log(tmp_path, caplog):
    adapter, _ = _adapter(tmp_path)
    result, warnings = _warnings_of(adapter, tmp_path / "gone.log", caplog)
    assert result is None
    (warning,) = warnings
    assert warning["code"] == CoreWarning.ARTIFACT_FILE_MISSING.value == "artifact_file_missing"
    assert warning["context"]["source"] == "tckdb_core_self_check"
    assert warning["context"]["calc_role"] == "opt" and warning["context"]["kind"] == "output_log"
    assert "gone.log" in warning["message"] and warning["message"].isascii()
    assert any(r.levelno == logging.WARNING and "artifact_file_missing" in r.getMessage()
               for r in caplog.records)


def test_a_log_over_the_cap_is_a_warning_in_the_sidecar_list_and_the_log(tmp_path, log, caplog):
    log.write_bytes(b"x" * (1024 * 1024 + 1))
    adapter, _ = _adapter(tmp_path, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    result, warnings = _warnings_of(adapter, log, caplog)
    assert result is None
    (warning,) = warnings
    assert warning["code"] == CoreWarning.ARTIFACT_OVER_SIZE_CAP.value == "artifact_over_size_cap"
    assert warning["context"]["source"] == "tckdb_core_self_check"
    assert warning["context"]["max_size_mb"] == 1 and warning["context"]["bytes"] == 1024 * 1024 + 1
    assert warning["message"].isascii()
    assert any(r.levelno == logging.WARNING and "artifact_over_size_cap" in r.getMessage()
               for r in caplog.records)


def test_a_log_at_the_cap_is_resolved_and_adds_no_warning(tmp_path, log, caplog):
    log.write_bytes(b"x" * (1024 * 1024))
    adapter, _ = _adapter(tmp_path, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    result, warnings = _warnings_of(adapter, log, caplog)
    assert result == log
    assert warnings == []


def test_the_warnings_argument_is_optional(tmp_path):
    adapter, _ = _adapter(tmp_path)
    assert adapter._resolve_artifact_file(
        tmp_path / "gone.log", calc_role="opt", kind="output_log", label="CH4") is None


def test_an_input_deck_is_read_inline_with_its_hash(tmp_path):
    deck = tmp_path / "run.in"
    deck.write_bytes(b"input bytes")
    adapter, _ = _adapter(tmp_path, artifacts=TCKDBArtifactConfig(content_encoding="identity"))
    artifact = adapter._read_artifact_file(deck, calc_role="opt", kind="input", label="CH4")
    assert artifact["kind"] == "input" and artifact["filename"] == "run.in" and artifact["bytes"] == 11
    assert artifact["content_base64"] == "aW5wdXQgYnl0ZXM="
    assert len(artifact["sha256"]) == 64
    assert adapter._read_artifact_file(tmp_path / "gone.in", calc_role="opt", kind="input", label="CH4") is None
