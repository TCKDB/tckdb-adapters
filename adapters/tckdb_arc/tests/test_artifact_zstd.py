"""The ARC adapter sends its logs as zstd frames.

A log travels one of two ways: inline in a bundle (each ``freq`` calculation's log, which TCKDB checks the
recorded Hessian method against at deposit) or posted to its calculation after the bundle. Both are one zstd
frame of the file with the raw file's ``sha256`` and ``bytes`` beside it, unless ``tckdb.artifacts.content_encoding``
says ``identity``. ``max_size_mb`` is the size of the raw file. The core's own tests cover the cutting of a plan
and the retry; these are the ARC adapter's configuration, its bundles and its recorded payload.
"""

import base64
import copy
import hashlib
import json
import os
from unittest import mock

import pytest
from tckdb_schemas.fragments.artifact import decode_zstd_frame

from _bundle_server import BundleServer
from _contract import artifacts_request_bodies, assert_request_is_accepted
from test_adapter import _reaction_output_doc
from test_arc_artifact_default import _BASE, _config, _inline_logs, _posted, _record, _submit_species, project  # noqa: F401
from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.config import TCKDBArtifactConfig, TCKDBConfig


def _raw(path):
    return path.read_bytes()


def _decoded(entry):
    """The file a wire artifact holds, whichever way it travels."""
    content = base64.b64decode(entry["content_base64"], validate=True)
    if entry.get("content_encoding") == "zstd":
        return decode_zstd_frame(content, entry["bytes"])
    return content


def _inline_artifacts(payload):
    found = []

    def walk(node):
        if isinstance(node, dict):
            found.extend(a for a in node.get("artifacts", []) if isinstance(a, dict) and "content_base64" in a)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return found


# --- the config ---------------------------------------------------------------------------------------

def test_the_default_content_encoding_is_zstd():
    assert TCKDBArtifactConfig().content_encoding == "zstd"
    assert TCKDBArtifactConfig.from_dict(None).content_encoding == "zstd"
    assert TCKDBArtifactConfig.from_dict({"max_size_mb": 5}).content_encoding == "zstd"
    assert TCKDBConfig.from_dict({**_BASE}).artifacts.content_encoding == "zstd"


def test_a_block_can_ask_for_identity():
    config = TCKDBConfig.from_dict({**_BASE, "artifacts": {"content_encoding": "identity"}})
    assert config.artifacts.content_encoding == "identity" and config.artifacts.upload is True


@pytest.mark.parametrize("value", ["gzip", "", "ZSTD", None, 3])
def test_an_unknown_content_encoding_is_refused_when_the_config_is_read(value):
    with pytest.raises(ValueError, match=r"tckdb\.artifacts\.content_encoding must be one of"):
        TCKDBArtifactConfig.from_dict({"content_encoding": value})


# --- the logs on the wire -------------------------------------------------------------------------------

def test_the_inline_freq_log_of_a_species_bundle_is_a_zstd_frame_of_the_file(project):
    _, _, payload, _ = _submit_species(project, _config(project), _record())
    (freq,) = [a for a in _inline_artifacts(payload) if a["filename"] == "freq.log"]
    raw = _raw(project / "freq.log")
    assert freq["content_encoding"] == "zstd"
    assert freq["sha256"] == hashlib.sha256(raw).hexdigest() and freq["bytes"] == len(raw)
    assert _decoded(freq) == raw
    assert len(base64.b64decode(freq["content_base64"])) < len(raw)  # a frame, not the file


def test_the_posted_logs_are_zstd_frames_of_their_files(project):
    _, server, _, _ = _submit_species(project, _config(project), _record())
    entries = {a["filename"]: a for c in server.artifact_calls() for a in c["json"]["artifacts"]}
    assert set(entries) == {"opt.log", "sp.log"}
    for name, entry in entries.items():
        raw = _raw(project / name)
        assert entry["content_encoding"] == "zstd" and entry["bytes"] == len(raw)
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest() and _decoded(entry) == raw


def test_identity_sends_the_files_as_they_always_were(project):
    config = _config(project, artifacts=TCKDBArtifactConfig(content_encoding="identity"))
    _, server, payload, _ = _submit_species(project, config, _record())
    entries = [*_inline_artifacts(payload), *(a for c in server.artifact_calls() for a in c["json"]["artifacts"])]
    assert {a["filename"] for a in entries} == {"freq.log", "opt.log", "sp.log"}
    for entry in entries:
        assert "content_encoding" not in entry
        assert base64.b64decode(entry["content_base64"]) == _raw(project / entry["filename"])
        assert entry["sha256"] == hashlib.sha256(_raw(project / entry["filename"])).hexdigest()


def test_the_inline_log_of_a_reaction_bundle_is_a_zstd_frame_too(tmp_path):
    doc = copy.deepcopy(_reaction_output_doc())
    for record in (*doc["species"], *doc["transition_states"]):
        record["converged"] = True
        record["freq_log"] = f"calcs/{record['label']}/freq.log"
        path = tmp_path / record["freq_log"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b" Entering Gaussian System, Link 0=g16\n Gaussian 16\n" + record["label"].encode() * 300)
    config = _config(tmp_path, upload_mode="computed_reaction")
    server = BundleServer()
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: server)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = adapter.submit_computed_reaction_from_output(output_doc=doc, reaction_record=doc["reactions"][0])
    assert outcome.status == "uploaded"
    payload = json.loads(outcome.payload_path.read_text())
    freq_logs = [a for a in _inline_artifacts(payload) if a["filename"] == "freq.log"]
    assert freq_logs and {a["content_encoding"] for a in freq_logs} == {"zstd"}
    for entry in freq_logs:
        assert hashlib.sha256(_decoded(entry)).hexdigest() == entry["sha256"] and len(_decoded(entry)) == entry["bytes"]


# --- what is recorded is what is sent ------------------------------------------------------------------

def test_the_payload_file_holds_the_frame_that_was_posted(project):
    outcome, server, payload, _ = _submit_species(project, _config(project), _record())
    (posted,) = [c for c in server.bundle_calls()]
    assert posted["json"] == payload  # the written payload is the request body
    assert posted["idempotency_key"] == outcome.idempotency_key


def test_the_same_run_built_twice_is_the_same_bundle_and_key(project, tmp_path_factory):
    first = _submit_species(project, _config(project), _record())
    other = tmp_path_factory.mktemp("again")
    for name in ("opt.log", "freq.log", "sp.log"):
        (other / name).write_bytes(_raw(project / name))
    second = _submit_species(other, _config(other), _record())
    assert second[0].idempotency_key == first[0].idempotency_key and second[2] == first[2]


def test_the_bundle_key_does_not_change_with_the_encoding_it_was_sent_in(project, tmp_path_factory):
    zstd = _submit_species(project, _config(project), _record())
    other = tmp_path_factory.mktemp("identity")
    for name in ("opt.log", "freq.log", "sp.log"):
        (other / name).write_bytes(_raw(project / name))
    config = _config(other, artifacts=TCKDBArtifactConfig(content_encoding="identity"))
    identity = _submit_species(other, config, _record())
    assert identity[0].idempotency_key == zstd[0].idempotency_key
    assert identity[2] != zstd[2]  # the written payloads differ, the key does not


# --- the contract check -----------------------------------------------------------------------------------

def test_every_wire_body_passes_the_contract_in_both_encodings(project):
    """The conftest hook checks each bundle and each batch the adapter builds; this checks the batches directly."""
    for encoding in ("zstd", "identity"):
        config = _config(project, artifacts=TCKDBArtifactConfig(content_encoding=encoding))
        adapter = TCKDBAdapter(config, project_directory=str(project), client_factory=lambda c, k: BundleServer())
        prepared = [
            adapter._prepare_artifact_upload(
                output_doc={}, species_label=f"ethanol{n}", calculation_id=None, calculation_ref=f"calc_{n}",
                kind="output_log", file_path=project / name, artifact_cfg=adapter._config.artifacts)
            for n, name in enumerate(("opt.log", "sp.log"))
        ]
        bodies = artifacts_request_bodies(prepared)
        assert len(bodies) == 2
        for body in bodies:
            assert_request_is_accepted(body, "ArtifactsUploadRequest")
            assert all(("content_encoding" in a) is (encoding == "zstd") for a in body["artifacts"])


def test_max_size_mb_is_the_raw_size_of_the_log(project):
    (project / "sp.log").write_bytes(b"0" * (2 * 1024 * 1024))  # a few dozen bytes as a frame
    config = _config(project, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    _, server, _, sidecar = _submit_species(project, config, _record())
    assert _posted(server) == {"opt": ["opt.log"]}
    (warning,) = [w for w in sidecar["warnings"] if w["code"] == "artifact_over_size_cap"]
    assert warning["context"]["bytes"] == 2 * 1024 * 1024
