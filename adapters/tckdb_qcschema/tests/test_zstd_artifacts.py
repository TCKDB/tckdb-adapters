"""The raw QCSchema document travels as one zstd frame, in both places it is attached.

The document is attached as an ``ancillary`` artifact: posted to ``/calculations/{ref}/artifacts`` after a
conformer upload, and inline in a scan bundle (the drive's and its parent optimization's). TCKDB reads
``content_encoding: "zstd"`` as one complete frame of the file with the raw file's ``sha256`` and ``bytes``
beside it, stores and serves the raw file, and searches artifacts by the raw file's digest, so the
duplicate pre-check is unchanged.
"""

from __future__ import annotations

import base64
import hashlib

import pytest
from tckdb_schemas.fragments.artifact import decode_zstd_frame

from tckdb_qcschema.mapping import build_conformer_upload_payload
from tckdb_qcschema.reader import read_document
from tckdb_qcschema.scan import _artifact, build_scan_bundle_payload
from tckdb_qcschema.uploader import sha256_bytes, upload_record

from conftest import load_case
from test_uploader import _CALC_REF, _StubClient

TD_V2 = "torsiondrive_v2"
PARENT_V2 = "torsiondrive_parent_opt_v2"


def _file_of(entry: dict) -> bytes:
    assert entry["content_encoding"] == "zstd"
    return decode_zstd_frame(base64.b64decode(entry["content_base64"], validate=True), entry["bytes"])


def test_the_raw_document_is_posted_as_a_zstd_frame_with_the_raw_digest_and_size():
    raw, _ = load_case("energy_v1")
    sha = sha256_bytes(raw)
    record = read_document(raw)
    payload, _report = build_conformer_upload_payload(
        record, raw_bytes=raw, raw_artifact_filename="energy_v1.qcschema.json", raw_artifact_sha256=sha,
        declared_smiles="O")
    client = _StubClient()
    upload_record(client, record, payload, raw_bytes=raw, raw_sha256=sha, artifact_filename="energy_v1.qcschema.json")
    (call,) = [c for c in client.calls if c[1] == f"/calculations/{_CALC_REF}/artifacts"]
    (entry,) = call[3]["artifacts"]
    assert entry["kind"] == "ancillary" and entry["filename"] == "energy_v1.qcschema.json"
    assert entry["sha256"] == sha and entry["bytes"] == len(raw)
    assert _file_of(entry) == raw
    assert len(base64.b64decode(entry["content_base64"])) < len(raw)


def test_the_conformer_request_carries_no_artifact():
    """The conformer route is not one that takes a frame; the document goes to the artifact route."""
    raw, _ = load_case("energy_v1")
    sha = sha256_bytes(raw)
    record = read_document(raw)
    payload, _report = build_conformer_upload_payload(
        record, raw_bytes=raw, raw_artifact_filename="energy_v1.qcschema.json", raw_artifact_sha256=sha,
        declared_smiles="O")
    assert "content_base64" not in str(payload)


def test_a_scan_bundle_carries_the_drive_and_its_parent_opt_as_zstd_frames():
    td_raw, parent_raw = load_case(TD_V2)[0], load_case(PARENT_V2)[0]
    bundle = build_scan_bundle_payload(
        read_document(td_raw), raw_bytes=td_raw, raw_artifact_filename="td.qcschema.json",
        raw_artifact_sha256=sha256_bytes(td_raw), parent_record=read_document(parent_raw),
        parent_raw_bytes=parent_raw, parent_artifact_filename="opt.qcschema.json",
        parent_artifact_sha256=sha256_bytes(parent_raw), declared_smiles="OO")
    conformer = bundle.payload["conformers"][0]
    (scan,) = conformer["additional_calculations"]
    (drive_entry,) = scan["artifacts"]
    (parent_entry,) = conformer["primary_calculation"]["artifacts"]
    assert _file_of(drive_entry) == td_raw and drive_entry["sha256"] == hashlib.sha256(td_raw).hexdigest()
    assert _file_of(parent_entry) == parent_raw and parent_entry["bytes"] == len(parent_raw)
    assert drive_entry["filename"] == "td.qcschema.json" and parent_entry["filename"] == "opt.qcschema.json"


def test_a_digest_that_is_not_the_files_is_refused():
    with pytest.raises(ValueError, match="sha256"):
        _artifact(b"{}", "x.qcschema.json", "0" * 64)


def test_the_artifact_is_deterministic_so_a_rerun_replays():
    raw, _ = load_case("energy_v1")
    sha = sha256_bytes(raw)
    assert _artifact(raw, "a.qcschema.json", sha) == _artifact(raw, "a.qcschema.json", sha)
