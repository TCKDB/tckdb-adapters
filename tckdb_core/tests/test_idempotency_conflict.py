"""A bundle or an artifact batch is keyed on the raw content, so a change of transport is a conflict, not a duplicate.

TCKDB hashes a request body as sent. The bundle key and the key of a posted batch are over the files' raw
``sha256`` and size, so the same files under another ``content_encoding`` (or a frame made at another level)
meet the stored key with another body: 409 ``idempotency_conflict``. The core reports that with its own
registered code, ``upload_idempotency_conflict``, and not as a generic failure or as ``artifact_not_attached``.
"""

import copy
import json

import pytest
from tckdb_client.builders import artifact as client_artifact
from tckdb_client.client import TCKDBClient

from tckdb_core.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_core.idempotency import IdempotencyInputs, raw_content_view
from tckdb_core.outcomes import ArtifactPlanItem
from tckdb_core.testing.stubs import StubClient, StubResponse, upload_calls
from tckdb_core.uploader import TCKDBUploaderBase
from tckdb_core.warning_codes import CoreWarning, registry

ENDPOINT = "/uploads/demo"
CODE = "upload_idempotency_conflict"


class DemoAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "demo"
    PRODUCER_NAME = "Demo"
    IDEMPOTENCY_NAMESPACE = "demo"
    LOGGER_NAME = "demo_transport_logger"

    def _project_label_for(self, output_doc):
        return output_doc.get("project")


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("DEMO_TCKDB_KEY", "k")


def conflict():
    body = {"code": "idempotency_conflict", "detail": "same key, different body"}
    return TCKDBClient._build_http_error(
        status_code=409, parsed=body, text=json.dumps(body), headers={"X-Request-ID": "req-x"})


class Server:
    """A bundle route that names its calculations and a log route that can answer 409."""

    def __init__(self, *, bundle_error=None, artifact_error=None):
        self.calls = []
        self.bundle_error = bundle_error
        self.artifact_error = artifact_error

    def request_json(self, method, path, *, json=None, authenticated=True, idempotency_key=None):
        self.calls.append(dict(path=path, json=json, idempotency_key=idempotency_key))
        if path == "/readyz":
            return StubResponse({"status": "ready"}, status_code=200)
        if path == ENDPOINT:
            if self.bundle_error:
                raise self.bundle_error
            return StubResponse({"submission_ref": "s", "calculation_key_refs": {"opt": "calc_opt"}})
        if self.artifact_error:
            raise self.artifact_error
        return StubResponse({"artifacts": [{"artifact_ref": "a"}], "warnings": []})

    def close(self):
        pass


def _config(tmp_path, **kw):
    values = dict(
        enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
        api_key_env="DEMO_TCKDB_KEY", preflight=False, project_label="proj", validate_before_upload=False,
        artifacts=TCKDBArtifactConfig(upload=True))
    values.update(kw)
    return TCKDBConfig(**values)


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "opt.log"
    path.write_bytes(b"Gaussian output\n" * 50)
    return path


def _bundle(adapter, log, **kw):
    return adapter._write_and_upload(
        payload={"calculations": [{"key": "opt"}]}, kind="demo_bundle", endpoint=ENDPOINT, label="a.b",
        project_label="proj", species_label="a", conformer_label="b", output_doc={"project": "proj"},
        artifacts=[ArtifactPlanItem("opt", "CH4", "output_log", log)], **kw)


def _codes(outcome):
    return [w["code"] for w in json.loads(outcome.sidecar_path.read_text())["warnings"]]


# --- the code is registered and states no single cause ---------------------------------------------------------------

def test_the_code_is_registered_and_its_description_names_both_causes():
    codes = {code: description for code, description, _ in registry(CoreWarning)}
    description = codes[CODE]
    description.encode("ascii")
    for needle in ("does not match this one", "raw `sha256` and size", "another `artifacts.content_encoding`", "client timeout", "run the upload again"):
        assert needle.lower() in description.lower()
    assert "upload_transport_conflict" not in codes


WITH_FILES = ("it already holds a request under this key", "The key covers the files' raw sha256 and size, not how they travelled", "another artifacts.content_encoding",
              "client timeout let this request race its own replay", "with the earlier artifacts.content_encoding",
              "posts the logs this run did not")
WITHOUT_FILES = ("it already holds a request under this key", "The key covers the whole request", "this request's own other attempt after a client timeout", "Run the upload again")
COMMON = ("TCKDB answered 409 idempotency_conflict", "under this key that does not match this one", "stored nothing from this request")


def _finding(outcome):
    (finding,) = [w for w in json.loads(outcome.sidecar_path.read_text())["warnings"] if w["code"] == CODE]
    finding["message"].encode("ascii")
    return finding


def _says(message, needles, *, absent=()):
    for needle in (*COMMON, *needles):
        assert needle in message, needle
    for needle in absent:
        assert needle not in message, needle


# --- a bundle ----------------------------------------------------------------------------------------------------------

def test_a_409_on_a_bundle_with_an_inline_file_names_both_causes(tmp_path, log):
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(bundle_error=conflict()))
    inline = adapter._read_artifact_file(log, calc_role="freq", kind="output_log", label="CH4")
    outcome = adapter._write_and_upload(
        payload={"calculations": [{"key": "opt", "artifacts": [inline]}]}, kind="demo_bundle", endpoint=ENDPOINT,
        label="a.b", project_label="proj", species_label="a", conformer_label="b", output_doc={"project": "proj"})
    assert outcome.status == "failed" and outcome.server_error_code == "idempotency_conflict"
    finding = _finding(outcome)
    _says(finding["message"], WITH_FILES)
    assert finding["context"]["source"] == "tckdb_core_self_check"
    assert finding["context"]["server_error_code"] == "idempotency_conflict" and finding["context"]["carried_files"] is True


def test_a_409_on_a_bundle_with_no_file_is_the_timeout_race_and_says_nothing_about_encodings(tmp_path, log):
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(bundle_error=conflict()))
    outcome = adapter._write_and_upload(
        payload={"calculations": [{"key": "opt"}]}, kind="demo_bundle", endpoint=ENDPOINT, label="a.b",
        project_label="proj", species_label="a", conformer_label="b", output_doc={"project": "proj"})
    finding = _finding(outcome)
    _says(finding["message"], WITHOUT_FILES, absent=("content_encoding", "zstd", "raw sha256", "posts the logs"))
    assert finding["context"]["carried_files"] is False


def test_a_bundle_whose_logs_are_all_posted_afterwards_carries_no_file_when_it_is_refused(tmp_path, log):
    """The plan holds logs, but the bundle body does not: a 409 on it is the without-files text."""
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(bundle_error=conflict()))
    outcome = _bundle(adapter, log)
    _says(_finding(outcome)["message"], WITHOUT_FILES, absent=("content_encoding",))


def test_a_409_on_a_standalone_record_is_the_without_files_text(tmp_path):
    client = StubClient(raise_exc=conflict())
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path, client_factory=lambda *a, **k: client)
    outcome = adapter._write_and_upload(
        payload={"thermo": {"h298": 1.0}}, kind="demo_thermo", endpoint="/uploads/thermo", label="a.b",
        project_label="proj", species_label="a", conformer_label="b", output_doc={"project": "proj"})
    assert outcome.status == "failed"
    _says(_finding(outcome)["message"], WITHOUT_FILES, absent=("content_encoding",))


def test_strict_mode_still_raises_on_a_bundle_conflict(tmp_path, log):
    adapter = DemoAdapter(_config(tmp_path, strict=True), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(bundle_error=conflict()))
    with pytest.raises(Exception) as caught:
        _bundle(adapter, log)
    assert getattr(caught.value, "code", None) == "idempotency_conflict"


def test_another_409_on_a_bundle_is_not_an_idempotency_conflict(tmp_path, log):
    other = TCKDBClient._build_http_error(
        status_code=409, parsed={"code": "calculation_already_approved", "detail": "x"}, text="{}", headers={})
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(bundle_error=other))
    assert CODE not in _codes(_bundle(adapter, log))


# --- the logs posted after a bundle ---------------------------------------------------------------------------------

def test_a_409_on_a_posted_log_is_the_idempotency_conflict_not_artifact_not_attached(tmp_path, log):
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(artifact_error=conflict()))
    outcome = _bundle(adapter, log)
    assert outcome.status == "uploaded"  # the bundle itself is deposited
    codes = _codes(outcome)
    assert CODE in codes and CoreWarning.ARTIFACT_NOT_ATTACHED.value not in codes
    (finding,) = [w for w in json.loads(outcome.sidecar_path.read_text())["warnings"] if w["code"] == CODE]
    assert finding["context"]["calculation_ref"] == "calc_opt" and finding["context"]["filename"] == "opt.log"
    finding["message"].encode("ascii")
    _says(finding["message"], ("holds an earlier request under this key", "files posted to this calculation",
                               *WITH_FILES[2:4]), absent=("the same content", "it already holds a request under"))


def test_another_refusal_of_a_posted_log_stays_artifact_not_attached(tmp_path, log):
    other = TCKDBClient._build_http_error(
        status_code=409, parsed={"code": "calculation_already_approved", "detail": "x"}, text="{}", headers={})
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(artifact_error=other))
    codes = _codes(_bundle(adapter, log))
    assert CoreWarning.ARTIFACT_NOT_ATTACHED.value in codes and CODE not in codes


def test_strict_mode_still_raises_on_a_posted_log_conflict(tmp_path, log):
    adapter = DemoAdapter(_config(tmp_path, strict=True), project_directory=tmp_path,
                          client_factory=lambda *a, **k: Server(artifact_error=conflict()))
    with pytest.raises(Exception) as caught:
        _bundle(adapter, log)
    assert getattr(caught.value, "code", None) == "idempotency_conflict"


# --- a batch posted on its own ---------------------------------------------------------------------------------------

def test_a_409_on_a_standalone_batch_records_the_finding_on_the_artifact_sidecar(tmp_path, log):
    client = StubClient(raise_exc=conflict())
    adapter = DemoAdapter(_config(tmp_path), project_directory=tmp_path, client_factory=lambda *a, **k: client)
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    assert outcome.status == "failed" and outcome.server_error_code == "idempotency_conflict"
    assert CODE in _codes(outcome)
    _says(_finding(outcome)["message"], ("holds an earlier request under this key", "files posted to this calculation"))


# --- the key is over the raw content, not the transport form -----------------------------------------------------------

def _entry(raw, encoding, level=client_artifact.DEFAULT_ZSTD_LEVEL):
    import base64
    import hashlib

    if encoding == "zstd":
        return {"kind": "output_log", "filename": "opt.log", **client_artifact.zstd_wire_fields(raw, level)}
    return {"kind": "output_log", "filename": "opt.log", "content_base64": base64.b64encode(raw).decode(),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def _key_of(entry):
    payload = {"calculations": [{"key": "freq", "artifacts": [entry]}]}
    return IdempotencyInputs.from_payload(
        project_label="p", species_label="s", conformer_label="c", payload_kind="k", payload=payload).payload_hash


RAW = b"SCF Done:  E(RHF) = -40.2\n" * 300 + bytes(range(256)) * 20


def test_the_same_file_has_the_same_bundle_key_in_either_encoding_and_at_any_level():
    keys = {_key_of(_entry(RAW, "identity")), _key_of(_entry(RAW, "zstd")), _key_of(_entry(RAW, "zstd", level=19)),
            _key_of(_entry(RAW, "zstd", level=1))}
    assert len(keys) == 1


def test_a_changed_file_has_another_bundle_key_in_every_encoding():
    changed = RAW[:-1] + b"!"
    for encoding in ("identity", "zstd"):
        assert _key_of(_entry(RAW, encoding)) != _key_of(_entry(changed, encoding))
    assert _key_of(_entry(RAW, "identity")) != _key_of(_entry(RAW[:100], "zstd"))


def test_a_renamed_or_re_kinded_file_has_another_key():
    base = _entry(RAW, "zstd")
    assert _key_of(base) != _key_of({**base, "filename": "other.log"})
    assert _key_of(base) != _key_of({**base, "kind": "input"})


def test_the_view_reduces_every_artifact_entry_wherever_it_is_and_leaves_the_payload_alone():
    payload = {"a": [{"artifacts": [_entry(RAW, "zstd")]}], "b": {"c": {"artifacts": [_entry(RAW, "identity")]}},
               "other": {"content_base64": "x", "note": "kept"}, "plain": [1, 2, {"artifacts": []}]}
    before = copy.deepcopy(payload)
    view = raw_content_view(payload)
    assert payload == before
    for entry in (view["a"][0]["artifacts"][0], view["b"]["c"]["artifacts"][0]):
        assert set(entry) == {"kind", "filename", "sha256", "bytes"}
    assert view["plain"] == [1, 2, {"artifacts": []}]


def test_an_identity_entry_without_a_declared_digest_is_hashed_by_its_content():
    import base64

    entry = {"kind": "output_log", "filename": "opt.log", "content_base64": base64.b64encode(RAW).decode()}
    declared = _entry(RAW, "identity")
    assert _key_of(entry) == _key_of(declared)
    assert _key_of(entry) != _key_of({**entry, "content_base64": base64.b64encode(RAW[:-1] + b"!").decode()})


def test_the_bundle_key_the_uploader_builds_is_the_same_in_both_encodings(tmp_path, log):
    keys = {}
    for encoding in ("zstd", "identity"):
        adapter = DemoAdapter(
            _config(tmp_path / encoding, artifacts=TCKDBArtifactConfig(upload=True, content_encoding=encoding)),
            project_directory=tmp_path, client_factory=lambda *a, **k: StubClient(response=StubResponse({})))
        inline = adapter._read_artifact_file(log, calc_role="freq", kind="output_log", label="CH4")
        assert ("content_encoding" in inline) is (encoding == "zstd")
        keys[encoding] = adapter._write_and_upload(
            payload={"calculations": [{"key": "freq", "artifacts": [inline]}]}, kind="demo_bundle",
            endpoint=ENDPOINT, label="a.b", project_label="proj", species_label="a", conformer_label="b",
            output_doc={"project": "proj"}).idempotency_key
    assert keys["zstd"] == keys["identity"]


def test_a_request_carries_a_file_when_any_entry_anywhere_holds_content():
    from tckdb_core.idempotency import carries_files

    assert carries_files({"calculations": [{"key": "freq", "artifacts": [_entry(RAW, "zstd")]}]})
    assert carries_files({"a": {"b": [{"c": [_entry(RAW, "identity")]}]}})
    assert not carries_files({"calculations": [{"key": "opt", "artifacts": []}], "note": "content_base64"})
    assert not carries_files({"a": [1, "x", None, {"b": {"content_base64": 3}}]})
