"""A bundle carries no log: its logs are posted to its calculations by the refs the bundle response returns.

Tested on a producer that knows no ARC. The stub plays TCKDB: it names every calculation of a bundle
(``calculation_key_refs``), takes the logs at ``/calculations/<ref>/artifacts`` and can refuse one calculation's.
"""

import json
import logging

import pytest
from tckdb_client.client import TCKDBClient

from tckdb_core.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_core.outcomes import ArtifactPlanItem
from tckdb_core.testing.stubs import StubResponse
from tckdb_core.uploader import TCKDBUploaderBase, extract_bundle_calculation_refs
from tckdb_core.warning_codes import CoreWarning

ENDPOINT = "/uploads/computed-reaction"


class DemoAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "demo"
    PRODUCER_NAME = "Demo"
    IDEMPOTENCY_NAMESPACE = "demo"
    LOGGER_NAME = "demo_bundle_logger"

    def _project_label_for(self, output_doc):
        return output_doc.get("project")


class Server:
    """TCKDB, as far as a bundle and its logs go."""

    def __init__(self, *, refuse=None, refs=True, bundle_error=None):
        self.calls = []
        self.refuse = refuse or {}
        self.refs = refs
        self.bundle_error = bundle_error

    def request_json(self, method, path, *, json=None, authenticated=True, idempotency_key=None):
        self.calls.append(dict(method=method, path=path, json=json, idempotency_key=idempotency_key))
        if path == "/readyz":
            return StubResponse({"status": "ready"}, status_code=200)
        if path == ENDPOINT:
            if self.bundle_error:
                raise self.bundle_error
            keys = [c["key"] for c in json["calculations"]]
            return StubResponse({
                "submission_ref": "sub_1",
                "calculation_key_refs": {k: f"calc_{k}" for k in keys} if self.refs else {}})
        ref = path.split("/")[2]
        if ref in self.refuse:
            raise self.refuse[ref]
        return StubResponse({"artifacts": [{"artifact_ref": "a"}], "warnings": []})

    def close(self):
        pass

    def posts(self):
        return [c for c in self.calls if c["path"].startswith("/calculations/")]


def refusal(status=409, code="calculation_already_approved"):
    body = {"code": code, "detail": "refused"}
    return TCKDBClient._build_http_error(
        status_code=status, parsed=body, text=json_dumps(body), headers={"X-Request-ID": "req-x"})


def json_dumps(body):
    return json.dumps(body)


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("DEMO_TCKDB_KEY", "k")


@pytest.fixture
def logs(tmp_path):
    out = {}
    for name in ("opt", "freq", "sp"):
        path = tmp_path / f"{name}.log"
        path.write_bytes(f"{name} output".encode())
        out[name] = path
    return out


def _adapter(tmp_path, server, **overrides):
    values = dict(
        enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
        api_key_env="DEMO_TCKDB_KEY", preflight=False, project_label="proj",
        validate_before_upload=False)  # the demo payload is not a real request
    values.update(overrides)
    return DemoAdapter(TCKDBConfig(**values), project_directory=tmp_path, client_factory=lambda *a, **k: server)


def _payload():
    return {"calculations": [{"key": "opt"}, {"key": "freq"}, {"key": "sp"}]}


def _submit(adapter, logs, *, plan=True, **overrides):
    items = [ArtifactPlanItem(name, "CH4", "output_log", path) for name, path in logs.items()] if plan else None
    values = dict(
        payload=_payload(), kind="demo_bundle", endpoint=ENDPOINT, label="a.b", project_label="proj",
        species_label="a", conformer_label="b", artifacts=items, output_doc={"project": "proj"})
    values.update(overrides)
    return adapter._write_and_upload(**values)


def _sidecar(outcome):
    return json.loads(outcome.sidecar_path.read_text())


def _findings(outcome):
    return [w for w in _sidecar(outcome)["warnings"] if w["code"] == CoreWarning.ARTIFACT_NOT_ATTACHED.value]


# --- the refs -----------------------------------------------------------------------------------

def test_the_refs_of_a_reaction_response_are_its_key_map():
    assert extract_bundle_calculation_refs(
        {"calculation_key_refs": {"a": "calc_1", "b": "calc_2", "c": 3}}) == {"a": "calc_1", "b": "calc_2"}


def test_the_refs_of_a_species_response_are_its_conformers_calculations():
    response = {"conformers": [
        {"key": "c0", "primary_calculation": {"key": "opt", "calculation_ref": "calc_1"},
         "additional_calculations": [{"key": "freq", "calculation_ref": "calc_2"}, {"key": "sp"}]},
        {"key": "c1", "primary_calculation": {"key": "opt_c1", "calculation_ref": "calc_9"}}]}
    assert extract_bundle_calculation_refs(response) == {"opt": "calc_1", "freq": "calc_2", "opt_c1": "calc_9"}


@pytest.mark.parametrize("response", [None, [], {}, {"conformers": "x"}, {"calculation_key_refs": []}])
def test_a_response_with_no_refs_gives_an_empty_map(response):
    assert extract_bundle_calculation_refs(response) == {}


# --- the second phase ----------------------------------------------------------------------------

def test_the_bundle_carries_no_log_and_each_log_goes_to_its_calculation_by_ref(tmp_path, logs):
    server = Server()
    outcome = _submit(_adapter(tmp_path, server), logs)
    assert outcome.status == "uploaded"
    assert [c["path"] for c in server.calls if c["path"] != "/readyz"] == [
        ENDPOINT, "/calculations/calc_opt/artifacts", "/calculations/calc_freq/artifacts",
        "/calculations/calc_sp/artifacts"]
    bundle = server.calls[0] if server.calls[0]["path"] == ENDPOINT else server.calls[1]
    assert "artifacts" not in json.dumps(bundle["json"]) and "content_base64" not in json.dumps(bundle["json"])
    assert [(p["path"].split("/")[2], p["json"]["artifacts"][0]["filename"]) for p in server.posts()] == [
        ("calc_opt", "opt.log"), ("calc_freq", "freq.log"), ("calc_sp", "sp.log")]
    assert [o.status for o in outcome.artifact_outcomes] == ["uploaded"] * 3
    assert [o.calculation_ref for o in outcome.artifact_outcomes] == ["calc_opt", "calc_freq", "calc_sp"]
    assert _findings(outcome) == []


def test_the_plan_does_not_change_the_bundles_payload_or_key(tmp_path, logs):
    with_plan = _submit(_adapter(tmp_path / "a", Server()), logs)
    without = _submit(_adapter(tmp_path / "b", Server()), logs, plan=False)
    assert with_plan.idempotency_key == without.idempotency_key
    assert with_plan.payload_path.read_text() == without.payload_path.read_text()


def test_a_second_run_posts_the_same_artifact_keys(tmp_path, logs):
    first, second = Server(), Server()
    _submit(_adapter(tmp_path / "a", first), logs)
    _submit(_adapter(tmp_path / "b", second), logs)
    keys = [p["idempotency_key"] for p in first.posts()]
    assert keys and keys == [p["idempotency_key"] for p in second.posts()]
    assert len(set(keys)) == len(keys)


def test_a_refused_calculation_is_reported_and_the_others_are_still_posted(tmp_path, logs, caplog):
    server = Server(refuse={"calc_freq": refusal()})
    with caplog.at_level(logging.WARNING, logger="demo_bundle_logger"):
        outcome = _submit(_adapter(tmp_path, server), logs)
    assert outcome.status == "uploaded"  # the bundle was accepted
    assert [p["path"].split("/")[2] for p in server.posts()] == ["calc_opt", "calc_freq", "calc_sp"]
    assert [o.status for o in outcome.artifact_outcomes] == ["uploaded", "failed", "uploaded"]
    (finding,) = _findings(outcome)
    assert finding["code"] == "artifact_not_attached"
    assert finding["context"]["calculation_key"] == "freq" and finding["context"]["calculation_ref"] == "calc_freq"
    assert finding["context"]["kind"] == "output_log" and finding["context"]["filename"] == "freq.log"
    assert finding["context"]["server_error_code"] == "calculation_already_approved"
    assert finding["message"].isascii() and "reference tier" in finding["message"]
    assert any("artifact_not_attached" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert _sidecar(outcome)["status"] == "uploaded"


def test_a_response_that_names_no_ref_is_reported_and_posts_nothing(tmp_path, logs):
    server = Server(refs=False)
    outcome = _submit(_adapter(tmp_path, server), logs)
    assert outcome.status == "uploaded" and server.posts() == []
    assert sorted(f["context"]["calculation_key"] for f in _findings(outcome)) == ["freq", "opt", "sp"]
    assert all(o.status == "skipped" and "calculation_ref_not_returned" in o.skip_reason
               for o in outcome.artifact_outcomes)


def test_an_offline_config_posts_nothing_and_writes_the_bundle(tmp_path, logs):
    server = Server()
    outcome = _submit(_adapter(tmp_path, server, upload=False), logs)
    assert outcome.status == "skipped" and server.calls == []
    assert outcome.artifact_outcomes == []
    assert [p.name for p in (tmp_path / "out").rglob("*.json")]


def test_artifact_upload_false_posts_no_log_and_reports_no_failure(tmp_path, logs):
    server = Server()
    outcome = _submit(_adapter(tmp_path, server, artifacts=TCKDBArtifactConfig(upload=False)), logs)
    assert outcome.status == "uploaded" and server.posts() == []
    assert _findings(outcome) == []


def test_a_partial_bundle_is_never_posted_with_logs(tmp_path, logs):
    server = Server()
    outcome = _submit(_adapter(tmp_path, server), logs, is_partial=True)
    assert outcome.status == "skipped" and server.calls == []


def test_a_failed_bundle_posts_no_log(tmp_path, logs):
    server = Server(bundle_error=refusal(status=422, code="payload_invalid"))
    outcome = _submit(_adapter(tmp_path, server), logs)
    assert outcome.status == "failed" and server.posts() == []
    assert outcome.artifact_outcomes == []


def test_strict_mode_records_every_failure_and_then_raises(tmp_path, logs):
    server = Server(refuse={"calc_opt": refusal(), "calc_sp": refusal(403, "forbidden")})
    adapter = _adapter(tmp_path, server, strict=True)
    with pytest.raises(Exception):
        _submit(adapter, logs)
    assert [p["path"].split("/")[2] for p in server.posts()] == ["calc_opt", "calc_freq", "calc_sp"]
    (sidecar_path,) = [p for p in (tmp_path / "out").rglob("*.meta.json") if "artifact" not in p.name]
    codes = [w["context"]["calculation_key"] for w in json.loads(sidecar_path.read_text())["warnings"]
             if w["code"] == "artifact_not_attached"]
    assert codes == ["opt", "sp"]


# --- an unexpected error of the second phase never loses the deposited bundle ---------------------------

def _break_one_calculation(adapter, bad_ref):
    real = adapter._submit_artifact_batch

    def submit(**kwargs):
        if kwargs["calculation_ref"] == bad_ref:
            raise OSError("cannot read the log")  # a local error, not a server refusal
        return real(**kwargs)

    adapter._submit_artifact_batch = submit


def test_a_local_error_of_one_calculation_is_a_finding_and_the_bundle_stays_uploaded(tmp_path, logs):
    server = Server()
    adapter = _adapter(tmp_path, server)
    _break_one_calculation(adapter, "calc_freq")
    outcome = _submit(adapter, logs)  # does not raise
    assert outcome.status == "uploaded" and _sidecar(outcome)["status"] == "uploaded"
    assert [p["path"].split("/")[2] for p in server.posts()] == ["calc_opt", "calc_sp"]
    (finding,) = _findings(outcome)
    assert finding["context"]["calculation_key"] == "freq" and "cannot read the log" in finding["context"]["error"]
    assert [o.status for o in outcome.artifact_outcomes] == ["uploaded", "failed", "uploaded"]


def test_in_strict_mode_a_local_error_is_raised_after_every_finding_is_recorded(tmp_path, logs):
    server = Server()
    adapter = _adapter(tmp_path, server, strict=True)
    _break_one_calculation(adapter, "calc_freq")
    with pytest.raises(OSError, match="cannot read the log"):
        _submit(adapter, logs)
    assert [p["path"].split("/")[2] for p in server.posts()] == ["calc_opt", "calc_sp"]
    (sidecar_path,) = [p for p in (tmp_path / "out").rglob("*.meta.json") if "artifact" not in p.name]
    assert [w["context"]["calculation_key"] for w in json.loads(sidecar_path.read_text())["warnings"]
            if w["code"] == "artifact_not_attached"] == ["freq"]


def test_a_sidecar_that_cannot_be_written_does_not_lose_the_outcome(tmp_path, logs, monkeypatch):
    adapter = _adapter(tmp_path, Server())
    real = adapter._writer.update_sidecar
    state = {"after_bundle": False}

    def update(path, sidecar):
        if state["after_bundle"]:
            raise OSError("disk full")
        return real(path, sidecar)

    original = adapter._post_planned_artifacts

    def post(*args, **kwargs):
        state["after_bundle"] = True
        return original(*args, **kwargs)

    monkeypatch.setattr(adapter._writer, "update_sidecar", update)
    adapter._post_planned_artifacts = post
    outcome = _submit(adapter, logs)
    assert outcome.status == "uploaded" and len(outcome.artifact_outcomes) == 3


def test_the_not_attached_finding_says_what_a_rerun_does_and_names_the_ref(tmp_path, logs):
    server = Server(refuse={"calc_freq": refusal()})
    outcome = _submit(_adapter(tmp_path, server), logs)
    (finding,) = _findings(outcome)
    message = finding["message"]
    assert "30-day idempotency window" in message and "a 409 on an approved calculation and a 403 are permanent" in message
    assert "calc_freq" in message and "re-running the upload replays the bundle" not in message


# --- a result belongs to the file it was made for, whatever order the batch returns them in ---------------

def _two_files_of_one_calculation(tmp_path, *, second_bytes=2 * 1024 * 1024):
    first = tmp_path / "opt.log"
    first.write_bytes(b"opt output")
    second = tmp_path / "opt.inp"
    second.write_bytes(b"x" * second_bytes)
    return [ArtifactPlanItem("opt", "CH4", "output_log", first), ArtifactPlanItem("opt", "CH4", "input", second)]


def _payload_with_opt():
    return {"calculations": [{"key": "opt"}]}


def test_a_failed_file_is_reported_under_its_own_kind_and_name_when_a_later_file_is_skipped(tmp_path):
    """One calculation, two planned files: the first is refused by the server, the second is over the cap.

    ``_submit_artifact_batch`` returns the files skipped in preparation before the ones it posted, so a
    result paired with a plan item by position named the wrong file in the finding.
    """
    server = Server(refuse={"calc_opt": refusal()})
    adapter = _adapter(tmp_path, server, artifacts=TCKDBArtifactConfig(kinds=("output_log", "input"), max_size_mb=1))
    outcome = adapter._write_and_upload(
        payload=_payload_with_opt(), kind="demo_bundle", endpoint=ENDPOINT, label="a.b", project_label="proj",
        species_label="a", conformer_label="b", artifacts=_two_files_of_one_calculation(tmp_path),
        output_doc={"project": "proj"})
    assert outcome.status == "uploaded"
    # the outcomes are in plan order and each is the answer for its own file
    assert [(o.kind, o.status) for o in outcome.artifact_outcomes] == [("output_log", "failed"), ("input", "skipped")]
    by_kind = {w["context"]["kind"]: w for w in _findings(outcome)}
    assert set(by_kind) == {"output_log", "input"}
    failed = by_kind["output_log"]["context"]
    assert failed["filename"] == "opt.log" and failed["status"] == "failed"
    assert failed["server_error_code"] == "calculation_already_approved"
    skipped = by_kind["input"]["context"]
    assert skipped["filename"] == "opt.inp" and skipped["status"] == "skipped" and "cap" in skipped["error"]
    assert "server_error_code" not in skipped


def test_a_plan_item_with_no_result_is_reported_not_dropped(tmp_path, logs):
    adapter = _adapter(tmp_path, Server())
    adapter._submit_artifact_batch = lambda **kwargs: []  # a batch that answers for none of its files
    outcome = _submit(adapter, logs)
    assert outcome.status == "uploaded"
    assert sorted(w["context"]["calculation_key"] for w in _findings(outcome)) == ["freq", "opt", "sp"]
    assert [o.status for o in outcome.artifact_outcomes] == ["failed"] * 3


def test_a_batch_answering_for_some_files_leaves_the_others_reported(tmp_path):
    adapter = _adapter(tmp_path, Server(), artifacts=TCKDBArtifactConfig(kinds=("output_log", "input")))
    real = adapter._submit_artifact_batch

    def only_the_first(**kwargs):
        return real(**{**kwargs, "artifacts": kwargs["artifacts"][:1]})

    adapter._submit_artifact_batch = only_the_first
    outcome = adapter._write_and_upload(
        payload=_payload_with_opt(), kind="demo_bundle", endpoint=ENDPOINT, label="a.b", project_label="proj",
        species_label="a", conformer_label="b", artifacts=_two_files_of_one_calculation(tmp_path, second_bytes=10),
        output_doc={"project": "proj"})
    assert [(o.kind, o.status) for o in outcome.artifact_outcomes] == [("output_log", "uploaded"), ("input", "failed")]
    (finding,) = _findings(outcome)
    assert finding["context"]["kind"] == "input" and finding["context"]["filename"] == "opt.inp"


def test_two_files_of_one_kind_keep_their_own_results_when_the_second_is_skipped(tmp_path):
    """An IRC calculation has one log per direction: same calculation, same kind, told apart by their place."""
    first = tmp_path / "irc_forward.log"
    first.write_bytes(b"forward")
    second = tmp_path / "irc_reverse.log"
    second.write_bytes(b"x" * (2 * 1024 * 1024))
    plan = [ArtifactPlanItem("opt", "CH4", "output_log", first), ArtifactPlanItem("opt", "CH4", "output_log", second)]
    adapter = _adapter(tmp_path, Server(refuse={"calc_opt": refusal()}), artifacts=TCKDBArtifactConfig(max_size_mb=1))
    outcome = adapter._write_and_upload(
        payload=_payload_with_opt(), kind="demo_bundle", endpoint=ENDPOINT, label="a.b", project_label="proj",
        species_label="a", conformer_label="b", artifacts=plan, output_doc={"project": "proj"})
    assert [o.status for o in outcome.artifact_outcomes] == ["failed", "skipped"]
    by_name = {w["context"]["filename"]: w["context"]["status"] for w in _findings(outcome)}
    assert by_name == {"irc_forward.log": "failed", "irc_reverse.log": "skipped"}
