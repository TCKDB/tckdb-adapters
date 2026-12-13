"""Logs travel as zstd frames: the form on the wire, the size rules and what a retry resends.

TCKDB reads a zstd artifact (``content_encoding: "zstd"``) as one complete frame of the file, with the raw
file's ``sha256`` and ``bytes`` beside it. These tests pin what the core sends for both of its artifact paths
(a file inline in a bundle, and the requests posted to ``/calculations/{ref}/artifacts``), the switch that turns
it off, how a plan is cut into requests (frame bytes against the wire budget, raw bytes against the API caps), and
that a retry or a replay of a written payload carries the same bytes.
"""

import base64
import dataclasses
import functools
import hashlib
import json
import os

import httpx
import pytest
from tckdb_client import TCKDBClient
from tckdb_client.builders import PlannedArtifactUpload
from tckdb_client.builders import artifact as client_artifact
from tckdb_schemas.fragments.artifact import decode_zstd_frame

from tckdb_core import uploader, validation
from tckdb_core.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_core.testing import contract
from tckdb_core.testing.stubs import StubClient, StubResponse, upload_calls
from tckdb_core.uploader import TCKDBUploaderBase, artifact_batch_digest

PREFIX = "demo:p:CH4:artifact"


class DemoAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "demo"
    PRODUCER_NAME = "Demo"
    IDEMPOTENCY_NAMESPACE = "demo"
    LOGGER_NAME = "demo_zstd_logger"

    def _project_label_for(self, output_doc):
        return output_doc.get("project")


def _config(tmp_path, *, encoding=None, max_size_mb=50, **kw):
    artifacts = {"upload": True, "kinds": ("output_log", "input"), "max_size_mb": max_size_mb}
    if encoding is not None:
        artifacts["content_encoding"] = encoding
    kw.setdefault("preflight", False)
    return TCKDBConfig(
        enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
        api_key_env="DEMO_TCKDB_KEY", project_label="proj", artifacts=TCKDBArtifactConfig(**artifacts), **kw)


def _adapter(tmp_path, client=None, **kw):
    client = client or StubClient(response=StubResponse({"warnings": []}, headers={"X-Request-ID": "req-1"}))
    return DemoAdapter(_config(tmp_path, **kw), project_directory=tmp_path, client_factory=lambda *a, **k: client), client


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("DEMO_TCKDB_KEY", "k")


@pytest.fixture
def log(tmp_path):
    """A log that compresses well, so its frame is far smaller than the file."""
    path = tmp_path / "run.log"
    path.write_bytes(b" Entering Gaussian System, Link 0\n" + b"SCF Done:  E(RHF) = -40.2\n" * 400)
    return path


def _frame_of(entry):
    return base64.b64decode(entry["content_base64"], validate=True)


def _prepare(adapter, items, ref="calc_1"):
    return [
        adapter._prepare_artifact_upload(
            output_doc={}, species_label=f"CH4{n}", calculation_id=None, calculation_ref=ref,
            kind=kind, file_path=path, artifact_cfg=adapter._config.artifacts)
        for n, (kind, path) in enumerate(items)
    ]


# --- the switch ---------------------------------------------------------------------------------------------

def test_zstd_is_the_default_encoding():
    assert TCKDBArtifactConfig().content_encoding == "zstd"
    assert TCKDBConfig().artifacts.content_encoding == "zstd"


@pytest.mark.parametrize("value", ["gzip", "", None, "ZSTD"])
def test_an_unknown_encoding_is_refused_when_the_config_is_built(value):
    with pytest.raises(ValueError, match="content_encoding"):
        TCKDBArtifactConfig(content_encoding=value)


# --- the second phase: POST /calculations/{ref}/artifacts ---------------------------------------------------

def test_a_posted_log_is_one_zstd_frame_of_the_file_with_the_raw_digest_and_size(tmp_path, log):
    adapter, client = _adapter(tmp_path)
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    assert outcome.status == "uploaded"
    (call,) = upload_calls(client)
    (entry,) = call["json"]["artifacts"]
    raw = log.read_bytes()
    assert entry["content_encoding"] == "zstd"
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest() and entry["bytes"] == len(raw)
    assert decode_zstd_frame(_frame_of(entry), entry["bytes"]) == raw
    assert len(_frame_of(entry)) < len(raw) // 4  # it is a frame, not the file
    assert set(entry) == {"kind", "filename", "content_base64", "content_encoding", "sha256", "bytes"}
    # The sidecar records the raw file, not the frame.
    sidecar = json.loads(outcome.sidecar_path.read_text())
    assert sidecar["sha256"] == entry["sha256"] and sidecar["bytes"] == len(raw)


def test_the_frame_is_the_clients_at_its_default_level(tmp_path, log):
    adapter, client = _adapter(tmp_path)
    adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    (entry,) = upload_calls(client)[0]["json"]["artifacts"]
    assert entry == {"kind": "output_log", "filename": "run.log",
                     **client_artifact.zstd_wire_fields(log.read_bytes(), client_artifact.DEFAULT_ZSTD_LEVEL)}


def test_identity_sends_the_file_as_it_always_did(tmp_path, log):
    adapter, client = _adapter(tmp_path, encoding="identity")
    adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    (entry,) = upload_calls(client)[0]["json"]["artifacts"]
    raw = log.read_bytes()
    assert entry == {"kind": "output_log", "filename": "run.log",
                     "content_base64": base64.b64encode(raw).decode("ascii"),
                     "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def test_a_file_that_changed_since_it_was_planned_fails_its_request_before_a_frame_is_sent(tmp_path, log):
    adapter, client = _adapter(tmp_path, validate_before_upload=False)
    prepared = _prepare(adapter, [("output_log", log)])
    raw = log.read_bytes()
    log.write_bytes(b"#" + raw[1:])  # the same size, another file
    (outcome,) = adapter._upload_artifact_batch(prepared=prepared, idempotency_key_prefix=PREFIX)
    assert outcome.status == "failed" and "declared sha256 does not match" in outcome.error
    assert upload_calls(client) == []


def test_max_size_mb_is_measured_on_the_raw_file(tmp_path):
    big = tmp_path / "big.log"
    big.write_bytes(b"0" * (2 * 1024 * 1024))  # a frame of this is a few dozen bytes
    adapter, client = _adapter(tmp_path, max_size_mb=1)
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", big)])
    assert outcome.status == "skipped" and "MB cap" in outcome.skip_reason and upload_calls(client) == []
    # Inline too: the cap is the same
    assert adapter._read_artifact_file(
        big, calc_role="freq", kind="output_log", label="CH4") is None


# --- how a plan is cut: frame bytes against the wire budget, raw bytes against the API caps -------------------

@pytest.fixture
def compressible(tmp_path):
    """Three 1000-byte files whose frames are a few dozen bytes."""
    paths = {}
    for name in "abc":
        path = tmp_path / f"{name}.log"
        path.write_bytes(name.encode() * 1000)
        paths[name] = path
    return paths


@pytest.fixture
def incompressible(tmp_path):
    """Two 200-byte files that do not compress: their frames are longer than they are."""
    paths = {}
    for name in "ab":
        path = tmp_path / f"{name}.log"
        path.write_bytes(os.urandom(200))
        paths[name] = path
    return paths


def _filenames(call):
    return [a["filename"] for a in call["json"]["artifacts"]]


def _frame_bytes(path):
    return len(_frame_of(client_artifact.zstd_wire_fields(path.read_bytes(), client_artifact.DEFAULT_ZSTD_LEVEL)))


def test_the_wire_budget_counts_the_frame_so_files_that_pass_it_raw_still_fit(tmp_path, compressible, monkeypatch):
    frame = _frame_bytes(compressible["a"])
    assert frame * 3 < 1500 < 3000  # three frames fit a budget the three raw files pass
    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", 1500)
    adapter, client = _adapter(tmp_path)
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in compressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log", "b.log", "c.log"]]
    # The same plan sent as it is does not fit.
    adapter, client = _adapter(tmp_path / "ident", encoding="identity")
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in compressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log"], ["b.log"], ["c.log"]]


def test_the_wire_budget_counts_frame_bytes_not_their_base64_length(tmp_path, incompressible, monkeypatch):
    one = _frame_bytes(incompressible["a"])
    two = one + _frame_bytes(incompressible["b"])
    encoded_two = len(client_artifact.zstd_wire_fields(incompressible["a"].read_bytes(), 3)["content_base64"]) * 2
    assert two < encoded_two
    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", two)  # exactly the two frames
    adapter, client = _adapter(tmp_path)
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in incompressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log", "b.log"]]


def test_a_frame_longer_than_its_file_can_pass_the_wire_budget_the_raw_files_fit(tmp_path, incompressible, monkeypatch):
    raw_total = 400
    assert _frame_bytes(incompressible["a"]) * 2 > raw_total + 1
    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", raw_total + 1)
    adapter, client = _adapter(tmp_path)
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in incompressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log"], ["b.log"]]
    adapter, client = _adapter(tmp_path / "ident", encoding="identity")
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in incompressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log", "b.log"]]


def test_the_raw_files_of_a_request_are_held_to_the_apis_total_whatever_their_frames_weigh(
        tmp_path, compressible, monkeypatch):
    monkeypatch.setattr(client_artifact, "MAX_TOTAL_UPLOAD_BYTES", 2500)  # two raw files fit, three do not
    adapter, client = _adapter(tmp_path)
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in compressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log", "b.log"], ["c.log"]]


def test_the_raw_total_is_at_the_cap_exactly_when_the_request_still_fits(tmp_path, compressible, monkeypatch):
    monkeypatch.setattr(client_artifact, "MAX_TOTAL_UPLOAD_BYTES", 3000)
    adapter, client = _adapter(tmp_path)
    adapter._upload_artifact_batch(
        prepared=_prepare(adapter, [("output_log", p) for p in compressible.values()]), idempotency_key_prefix=PREFIX)
    assert [_filenames(c) for c in upload_calls(client)] == [["a.log", "b.log", "c.log"]]


def _recording_client(seen):
    def handler(request):
        if request.url.path.endswith("/readyz"):
            return httpx.Response(200, json={"status": "ready"})
        seen.append((request.url.path, request.headers.get("Idempotency-Key"), json.loads(request.content)))
        return httpx.Response(201, json={"warnings": []})
    return TCKDBClient("http://tckdb.test/api/v1", api_key="k", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("budget, raw_cap", [
    (10_000, 10_000),   # one request
    (1500, 10_000),     # the frames fit, the raw files would not
    (10_000, 2500),     # the raw cap cuts, the frames would fit
    (10_000, 3000),     # exactly at the raw cap
    (40, 10_000),       # two frames
    (1, 10_000),        # every file alone
])
def test_the_core_cuts_and_sends_what_the_client_does_for_the_same_zstd_plan(
        tmp_path, compressible, monkeypatch, budget, raw_cap):
    """Drift guard: ``TCKDBClient.upload_artifacts(batch_by_calculation=True)`` is the reference."""
    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", budget)
    monkeypatch.setattr(client_artifact, "MAX_TOTAL_UPLOAD_BYTES", raw_cap)
    adapter, _ = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", p) for p in compressible.values()], ref="calc_7")
    assert {p.content_encoding for p in prepared} == {"zstd"}
    plan = [
        PlannedArtifactUpload(
            calculation_key=p.calculation_key, calculation_id=7, path=p.path, kind=p.kind, label=p.label,
            sha256=p.sha256, bytes=p.bytes, calculation_ref="calc_7",
            content_encoding=p.content_encoding, zstd_level=p.zstd_level)
        for p in prepared
    ]
    from_client, from_core = [], []
    _recording_client(from_client).upload_artifacts(plan, idempotency_key_prefix=PREFIX, batch_by_calculation=True)
    adapter._post_artifact_batches(_recording_client(from_core), prepared, idempotency_key_prefix=PREFIX)
    assert from_core == from_client and from_core
    assert [b["artifacts"][0]["content_encoding"] for _, _, b in from_core] == ["zstd"] * len(from_core)


def test_a_frame_is_made_at_the_level_the_item_names(tmp_path):
    import random

    words = random.Random(7)
    log = tmp_path / "level.log"
    log.write_text(" ".join(f"w{words.randrange(900)}" for _ in range(20000)))  # text the levels compress differently
    adapter, _ = _adapter(tmp_path)
    (item,) = _prepare(adapter, [("output_log", log)])
    other = dataclasses.replace(item, zstd_level=19)
    raw = log.read_bytes()
    for planned in (item, other):
        (body,) = [b for _, _, b in uploader._artifact_batch_bodies([planned])]
        assert body["artifacts"][0]["content_base64"] == client_artifact.zstd_wire_fields(
            raw, planned.zstd_level)["content_base64"]
    assert client_artifact.zstd_wire_fields(raw, 3)["content_base64"] != client_artifact.zstd_wire_fields(
        raw, 19)["content_base64"]


def test_the_contract_kit_builds_the_same_zstd_bodies_the_core_posts(tmp_path, compressible, monkeypatch):
    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", 40)  # two frames of 19 bytes
    adapter, _ = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", p) for p in compressible.values()])
    kit = contract.artifacts_request_bodies(prepared)
    assert kit == [body for _, _, body in uploader._artifact_batch_bodies(prepared)] and len(kit) > 1
    for body in kit:
        contract.assert_request_is_accepted(body, "ArtifactsUploadRequest")
        assert {a["content_encoding"] for a in body["artifacts"]} == {"zstd"}


def test_the_contract_kit_cuts_on_the_raw_cap_as_the_core_does(tmp_path, compressible, monkeypatch):
    monkeypatch.setattr(client_artifact, "MAX_TOTAL_UPLOAD_BYTES", 2500)  # two raw files fit, three do not
    adapter, _ = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", p) for p in compressible.values()])
    kit = contract.artifacts_request_bodies(prepared)
    assert [[a["filename"] for a in body["artifacts"]] for body in kit] == [["a.log", "b.log"], ["c.log"]]
    assert kit == [body for _, _, body in uploader._artifact_batch_bodies(prepared)]


def test_the_contract_kit_cuts_on_the_raw_cap_for_files_sent_as_they_are(tmp_path, compressible, monkeypatch):
    monkeypatch.setattr(client_artifact, "MAX_TOTAL_UPLOAD_BYTES", 2500)
    adapter, _ = _adapter(tmp_path, encoding="identity")
    kit = contract.artifacts_request_bodies(_prepare(adapter, [("output_log", p) for p in compressible.values()]))
    assert [len(body["artifacts"]) for body in kit] == [2, 1]


def test_the_contract_check_refuses_a_frame_that_does_not_match_its_declaration(tmp_path, log):
    adapter, _ = _adapter(tmp_path)
    (body,) = contract.artifacts_request_bodies(_prepare(adapter, [("output_log", log)]))
    contract.assert_request_is_accepted(body, "ArtifactsUploadRequest")
    (entry,) = body["artifacts"]
    with pytest.raises(ValueError):
        contract.assert_request_is_accepted({"artifacts": [{**entry, "sha256": "0" * 64}]}, "ArtifactsUploadRequest")
    with pytest.raises(ValueError):
        contract.assert_request_is_accepted(
            {"artifacts": [{k: v for k, v in entry.items() if k != "bytes"}]}, "ArtifactsUploadRequest")


# --- the check before the POST builds the zstd form too -------------------------------------------------------

def test_the_pre_post_check_validates_the_zstd_form_with_the_real_frames(tmp_path, log, monkeypatch):
    seen = []
    real = validation.artifact_item_findings
    monkeypatch.setattr(validation, "artifact_item_findings", lambda *a, **k: seen.append(a[0]) or real(*a, **k))
    adapter, client = _adapter(tmp_path)
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
    assert outcome.status == "uploaded"
    (entry,) = seen
    assert entry["content_encoding"] == "zstd"
    assert decode_zstd_frame(_frame_of(entry), entry["bytes"]) == log.read_bytes()


def test_a_plan_the_contract_refuses_in_zstd_form_posts_nothing(tmp_path, log):
    bad = log.rename(log.with_name("run.exe"))
    adapter, client = _adapter(tmp_path)
    (outcome,) = adapter.submit_artifact_batch_for_calculation(
        species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", bad)])
    assert outcome.status == "failed" and upload_calls(client) == []


def test_a_file_that_changed_since_it_was_planned_is_refused_by_the_check_before_any_request(tmp_path, log):
    adapter, client = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", log)])
    log.write_bytes(b"something else entirely\n")
    (outcome,) = adapter._upload_artifact_batch(prepared=prepared, idempotency_key_prefix=PREFIX)
    assert outcome.status == "failed" and "declared bytes=" in outcome.error  # the size is what differs first
    assert "changed after it was planned" in outcome.error and upload_calls(client) == []
    assert "1 finding(s)" in outcome.error


class _Frame(str):
    """A ``content_base64`` that counts how many are alive at once, wherever the check keeps them."""

    alive = 0
    peak = 0

    def __new__(cls, text):
        cls.alive += 1
        cls.peak = max(cls.peak, cls.alive)
        return super().__new__(cls, text)

    def __del__(self):
        type(self).alive -= 1


def test_the_check_holds_one_frame_at_a_time(tmp_path, compressible, monkeypatch):
    _Frame.alive = _Frame.peak = 0
    real = validation.artifact_wire.item_zstd_fields
    monkeypatch.setattr(
        validation.artifact_wire, "item_zstd_fields",
        lambda item: (lambda f: {**f, "content_base64": _Frame(f["content_base64"])})(real(item)))
    adapter, _ = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", p) for p in compressible.values()])
    assert adapter._refuse_invalid_artifact_batch(prepared) is None  # three real frames were checked
    assert _Frame.peak == 1, _Frame.peak


def test_a_finding_after_a_skipped_item_names_the_items_own_index(tmp_path, compressible):
    adapter, client = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", p) for p in compressible.values()])
    compressible["a"].write_bytes(b"changed")                          # artifacts/0: changed since it was planned
    prepared[2] = dataclasses.replace(prepared[2], kind="not_a_kind")  # artifacts/2: the contract refuses it
    (outcome, *_) = adapter._upload_artifact_batch(prepared=prepared, idempotency_key_prefix=PREFIX)
    assert outcome.status == "failed" and upload_calls(client) == []
    assert "artifacts/0: " in outcome.error and "changed after it was planned" in outcome.error
    assert "artifacts/2/kind" in outcome.error and "artifacts/1" not in outcome.error
    assert "2 finding(s)" in outcome.error


def test_a_file_deleted_after_it_was_planned_is_a_finding_of_its_own(tmp_path, log):
    adapter, client = _adapter(tmp_path)
    prepared = _prepare(adapter, [("output_log", log)])
    log.unlink()
    (outcome,) = adapter._upload_artifact_batch(prepared=prepared, idempotency_key_prefix=PREFIX)
    assert outcome.status == "failed" and upload_calls(client) == []
    assert "artifacts/0: " in outcome.error and "could not be read" in outcome.error
    assert "1 finding(s)" in outcome.error
    outcome.error.encode("ascii")
    sidecar_codes = [w["code"] for w in json.loads(outcome.sidecar_path.read_text())["warnings"]]
    assert sidecar_codes == ["payload_failed_local_validation"]  # not the checker-unavailable code


# --- inline: a file in a bundle ---------------------------------------------------------------------------------

@pytest.fixture
def varied_log(tmp_path):
    """A log the compression levels treat differently (the small repetitive one gives one frame at every level)."""
    import random

    words = random.Random(11)
    path = tmp_path / "varied.log"
    path.write_text(" ".join(f"w{words.randrange(900)}" for _ in range(20000)))
    return path


def test_an_inline_file_is_made_at_the_default_level_and_no_other(tmp_path, varied_log):
    raw = varied_log.read_bytes()
    default = client_artifact.zstd_wire_fields(raw, client_artifact.DEFAULT_ZSTD_LEVEL)
    assert default["content_base64"] != client_artifact.zstd_wire_fields(raw, 19)["content_base64"]
    assert default["content_base64"] != client_artifact.zstd_wire_fields(raw, 1)["content_base64"]
    adapter, _ = _adapter(tmp_path)
    entry = adapter._read_artifact_file(varied_log, calc_role="freq", kind="output_log", label="CH4")
    assert entry["content_base64"] == default["content_base64"]


def test_an_inline_file_is_a_zstd_frame_of_the_file(tmp_path, log):
    adapter, _ = _adapter(tmp_path)
    entry = adapter._read_artifact_file(log, calc_role="freq", kind="output_log", label="CH4")
    raw = log.read_bytes()
    assert entry["content_encoding"] == "zstd"
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest() and entry["bytes"] == len(raw)
    assert decode_zstd_frame(_frame_of(entry), entry["bytes"]) == raw
    assert entry == {"kind": "output_log", "filename": "run.log",
                     **client_artifact.zstd_wire_fields(raw, client_artifact.DEFAULT_ZSTD_LEVEL)}


def test_an_inline_file_is_sent_as_it_is_when_the_config_says_identity(tmp_path, log):
    adapter, _ = _adapter(tmp_path, encoding="identity")
    entry = adapter._read_artifact_file(log, calc_role="freq", kind="output_log", label="CH4")
    raw = log.read_bytes()
    assert entry == {"kind": "output_log", "filename": "run.log",
                     "content_base64": base64.b64encode(raw).decode("ascii"),
                     "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def test_an_inline_files_name_is_still_coerced_to_an_allowed_extension(tmp_path):
    path = tmp_path / "stringfile.xyz0000"
    path.write_bytes(b"a log " * 20)
    adapter, _ = _adapter(tmp_path)
    entry = adapter._read_artifact_file(path, calc_role="gsm", kind="output_log", label="CH4")
    assert entry["filename"] == "stringfile.xyz0000.log" and entry["content_encoding"] == "zstd"


# --- a retry or a replay sends the written payload's bytes -------------------------------------------------------

def _bundle_with_inline_log(adapter, log):
    inline = adapter._read_artifact_file(log, calc_role="freq", kind="output_log", label="CH4")
    return {"calculations": [{"key": "freq", "artifacts": [inline]}]}


def _write_and_upload(adapter, payload):
    return adapter._write_and_upload(
        payload=payload, kind="demo_bundle", endpoint="/uploads/demo", label="a.b", project_label="proj",
        species_label="a", conformer_label="b", output_doc={"project": "proj"})


def test_a_retried_bundle_resends_the_written_payloads_bytes(tmp_path, log, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(503, json={"code": "object_store_unavailable", "detail": "no"})
        return httpx.Response(201, json={"warnings": []})

    monkeypatch.setattr(uploader, "TCKDBClient", functools.partial(TCKDBClient, transport=httpx.MockTransport(handler)))
    adapter = DemoAdapter(_config(tmp_path, validate_before_upload=False), project_directory=tmp_path)
    adapter._sleep_between_retries = lambda _seconds: None
    outcome = _write_and_upload(adapter, _bundle_with_inline_log(adapter, log))
    assert outcome.status == "uploaded" and len(seen) == 2
    assert seen[0].content == seen[1].content  # the retry is the same bytes
    assert seen[0].headers["Idempotency-Key"] == seen[1].headers["Idempotency-Key"]
    written = json.loads(outcome.payload_path.read_text())
    sent = json.loads(seen[1].content)
    assert written["calculations"][0]["artifacts"][0]["content_base64"] == (
        sent["calculations"][0]["artifacts"][0]["content_base64"])
    assert sent == written  # what is written is what is sent


def test_a_written_payload_read_back_and_posted_again_is_the_same_request(tmp_path, log):
    adapter, client = _adapter(tmp_path, validate_before_upload=False)
    outcome = _write_and_upload(adapter, _bundle_with_inline_log(adapter, log))
    written = json.loads(outcome.payload_path.read_text())
    posted = [c for c in upload_calls(client) if c["path"] == "/uploads/demo"]
    assert [c["json"] for c in posted] == [written]


def test_two_builds_of_the_same_log_are_the_same_bundle_and_key(tmp_path, log):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, _ = _adapter(tmp_path / "a", validate_before_upload=False)
    second, _ = _adapter(tmp_path / "b", validate_before_upload=False)
    one = _write_and_upload(first, _bundle_with_inline_log(first, log))
    two = _write_and_upload(second, _bundle_with_inline_log(second, log))
    assert one.idempotency_key == two.idempotency_key
    assert one.payload_path.read_text() == two.payload_path.read_text()


def test_the_bundle_key_is_over_the_raw_file_so_the_encoding_does_not_change_it(tmp_path, log):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    zstd, _ = _adapter(tmp_path / "a", validate_before_upload=False)
    identity, _ = _adapter(tmp_path / "b", encoding="identity", validate_before_upload=False)
    one = _write_and_upload(zstd, _bundle_with_inline_log(zstd, log))
    two = _write_and_upload(identity, _bundle_with_inline_log(identity, log))
    assert one.idempotency_key == two.idempotency_key
    assert one.payload_path.read_text() != two.payload_path.read_text()  # the bodies differ, the key does not


def test_a_changed_file_is_another_bundle_key_in_either_encoding(tmp_path, log):
    for encoding in ("zstd", "identity"):
        (tmp_path / encoding).mkdir()
        adapter, _ = _adapter(tmp_path / encoding, encoding=encoding, validate_before_upload=False)
        first = _write_and_upload(adapter, _bundle_with_inline_log(adapter, log)).idempotency_key
        log.write_bytes(log.read_bytes() + b"one more line\n")
        second = _write_and_upload(adapter, _bundle_with_inline_log(adapter, log)).idempotency_key
        assert first != second


# --- the key of a posted batch ------------------------------------------------------------------------------------

def test_the_key_of_a_posted_batch_is_over_the_raw_files_and_not_the_body_so_the_encoding_does_not_change_it(
        tmp_path, log):
    keys = {}
    for encoding in ("zstd", "identity"):
        adapter, client = _adapter(tmp_path / encoding, encoding=encoding)
        adapter.submit_artifact_batch_for_calculation(
            species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])
        keys[encoding] = upload_calls(client)[0]["idempotency_key"]
    assert keys["zstd"] == keys["identity"]


def test_the_same_files_posted_in_the_other_encoding_under_the_same_key_are_a_conflict_the_server_reports(
        tmp_path, log, monkeypatch):
    """TCKDB hashes the body as sent: a rerun under another encoding meets the stored key with another body."""
    stored = {}

    def handler(request):
        if request.url.path.endswith("/readyz"):
            return httpx.Response(200, json={"status": "ready"})
        key = request.headers["Idempotency-Key"]
        if key in stored and stored[key] != request.content:
            return httpx.Response(409, json={"code": "idempotency_conflict", "detail": "same key, different body"})
        stored[key] = request.content
        return httpx.Response(201, json={"warnings": []})

    monkeypatch.setattr(uploader, "TCKDBClient", functools.partial(TCKDBClient, transport=httpx.MockTransport(handler)))
    outcomes = {}
    for encoding in ("zstd", "zstd", "identity"):
        adapter = DemoAdapter(_config(tmp_path / f"{len(outcomes)}", encoding=encoding), project_directory=tmp_path)
        outcomes[len(outcomes)] = adapter.submit_artifact_batch_for_calculation(
            species_label="CH4", calculation_ref="calc_1", artifacts=[("output_log", log)])[0]
    assert [o.status for o in outcomes.values()] == ["uploaded", "uploaded", "failed"]  # a rerun replays, a flip conflicts
    assert outcomes[1].server_error_code is None and outcomes[2].server_error_code == "idempotency_conflict"


def test_the_batch_digest_is_what_it_always_was(tmp_path, log):
    for encoding in ("identity", "zstd"):
        adapter, _ = _adapter(tmp_path / encoding, encoding=encoding)
        (item,) = _prepare(adapter, [("output_log", log)])
        h = hashlib.sha256()
        for part in (str(item.handle), item.kind, item.filename, item.sha256, str(item.bytes)):
            h.update(part.encode("utf-8"))
            h.update(b"\0")
        assert artifact_batch_digest([item]) == h.hexdigest()[:16]


def test_an_earlier_requests_frames_are_released_before_the_next_request_is_posted(tmp_path, monkeypatch):
    """Frames are made once, while the plan is cut, and held only until their request's body is built."""
    import gc

    monkeypatch.setattr(client_artifact, "INLINE_TOTAL_BUDGET_BYTES", 19)  # one 19-byte frame per request
    adapter, _ = _adapter(tmp_path)
    own = {}
    for name in "xyz":
        own[name] = tmp_path / f"{name}.log"
        own[name].write_bytes(name.encode() * 1000)
    prepared = _prepare(adapter, [("output_log", own[n]) for n in "xyz"])
    letters = {client_artifact.zstd_wire_fields(own[n].read_bytes(), 3)["content_base64"]: n for n in "xyz"}
    made = []
    real = client_artifact.zstd_wire_fields
    monkeypatch.setattr(
        "tckdb_core.artifact_wire.client_artifact.zstd_wire_fields",
        lambda content, level: made.append(content[:1]) or real(content, level))

    def live_requests():
        return sorted(
            "".join(letters[e["content_base64"]] for e in obj)
            for obj in gc.get_objects()
            if type(obj) is list and obj and all(type(e) is dict and e.get("content_base64") in letters for e in obj))

    posting = []

    class _Client:
        def request_json(self, method, path, **kwargs):
            posting.append(live_requests())
            return StubResponse({"warnings": []})

    adapter._post_artifact_batches(_Client(), prepared, idempotency_key_prefix=PREFIX)
    assert posting == [["x"], ["y"], ["z"]]
    assert made == [b"x", b"y", b"z"]  # each file is compressed once for the cut and the body
