"""The tckdb-mess uploader: the submit sequence, the idempotency key, strict mode, refusals and the artifact plan.

Everything runs against the core's stubs (``tckdb_core.testing.stubs``) or offline: no network. Each payload built here
passes through the contract hook of ``conftest.py`` (the route's published model and shipped JSON Schema), because the
uploader builds through ``tckdb_mess.bundle.build_barrierless_request``.
"""

import json
import shutil
from pathlib import Path

import pytest
from tckdb_client.client import TCKDBClient

from tckdb_core.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_core.constants import COMPUTED_REACTION_ENDPOINT, COMPUTED_REACTION_KIND
from tckdb_core.idempotency import raw_content_view
from tckdb_core.testing.stubs import StubClient, StubResponse, upload_calls
from tckdb_core.uploader import TCKDBUploaderBase
from tckdb_core.validation import PayloadContractError
from tckdb_core.warning_codes import CoreWarning
from tckdb_mess import MessReadError, MessReadErrorCode as E, TCKDBMessUploader, load_deposit
from tckdb_mess import bundle as bundle_module
from tckdb_mess.uploader import PLAN_SUFFIX, REFUSED_SUFFIX, deposit_label

RUNS = ["vrctst_ch3_h", "vrctst_ch3_h/rerun_sigma", "vrctst_ch3_ch3", "vrctst_ch3_ch3/rerun_sigma", "pst_ch3_h",
        "pst_ch3_h/rerun_sigma", "variational_ch4"]
KEY_ENV = "TCKDB_MESS_TEST_KEY"


def make_config(tmp_path, **overrides):
    values = dict(enabled=True, base_url="https://example.invalid", payload_dir=str(tmp_path / "out"),
                  api_key_env=KEY_ENV, preflight=False, upload=False)
    values.update(overrides)
    return TCKDBConfig(**values)


def bucket(tmp_path) -> Path:
    return tmp_path / "out" / "computed_reaction"


def sidecar_of(outcome) -> dict:
    return json.loads(outcome.sidecar_path.read_text(encoding="utf-8"))


class Server:
    """TCKDB, as far as a computed-reaction bundle and the logs posted after it go."""

    def __init__(self, calculation_keys=(), *, bundle_error=None, refs=True):
        self.calls = []
        self.keys = list(calculation_keys)
        self.bundle_error = bundle_error
        self.refs = refs

    def request_json(self, method, path, *, json=None, authenticated=True, idempotency_key=None):
        self.calls.append(dict(method=method, path=path, json=json, idempotency_key=idempotency_key))
        if path == "/readyz":
            return StubResponse({"status": "ready"}, status_code=200)
        if path == COMPUTED_REACTION_ENDPOINT:
            if self.bundle_error is not None:
                raise self.bundle_error
            keys = self.keys or calculation_keys_of(json)
            return StubResponse({"submission_ref": "sub_1",
                                 "calculation_key_refs": {k: f"calc_{k}" for k in keys} if self.refs else {}})
        return StubResponse({"artifacts": [{"artifact_ref": "a"}], "warnings": []})

    def close(self):
        pass

    def posts(self):
        return [c for c in self.calls if c["path"].startswith("/calculations/")]


def calculation_keys_of(node) -> list[str]:
    """The bundle-local keys of every calculation of a request (what TCKDB names in ``calculation_key_refs``)."""
    found: list[str] = []
    if isinstance(node, dict):
        if "key" in node and node.get("type") in ("opt", "freq", "sp", "irc", "scan"):
            found.append(node["key"])
        for value in node.values():
            found += calculation_keys_of(value)
    elif isinstance(node, list):
        for value in node:
            found += calculation_keys_of(value)
    return found


def server_error(status=422, code="request_invalid"):
    body = {"code": code, "detail": "refused"}
    return TCKDBClient._build_http_error(
        status_code=status, parsed=body, text=json.dumps(body), headers={"X-Request-ID": "req-x"})


@pytest.fixture
def work(tmp_path, fx):
    """A private copy of the fixtures, so a test can edit a file in it."""
    target = tmp_path / "fx"
    shutil.copytree(fx, target)
    return target


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv(KEY_ENV, "k")


def planned_calculation_keys(payload_dir_plan: Path) -> list[str]:
    plan = json.loads(payload_dir_plan.read_text(encoding="utf-8"))
    return list(dict.fromkeys(item["calculation_key"] for item in plan["artifacts"]))


# ------------------------------------------------------------------------------------------------ the class


def test_the_uploader_is_a_core_uploader_with_its_own_constants():
    assert issubclass(TCKDBMessUploader, TCKDBUploaderBase)
    assert (TCKDBMessUploader.PRODUCER_TAG, TCKDBMessUploader.PRODUCER_NAME, TCKDBMessUploader.IDEMPOTENCY_NAMESPACE,
            TCKDBMessUploader.LOGGER_NAME) == ("tckdb_mess", "tckdb-mess", "mess", "tckdb_mess")
    assert bundle_module.PRODUCER_TAG == TCKDBMessUploader.PRODUCER_TAG  # the findings and the self-check agree


def test_a_disabled_config_posts_and_writes_nothing(tmp_path, fx):
    uploader = TCKDBMessUploader(make_config(tmp_path, enabled=False))
    assert uploader.submit_barrierless(fx / "vrctst_ch3_h/deposit.yml") is None
    assert not (tmp_path / "out").exists()


def test_the_label_is_the_map_name_in_the_writers_form():
    assert deposit_label("/a/b/deposit.yml") == "deposit"
    assert deposit_label("x y/CH3 + H.v2.yaml") == "CH3-H.v2"
    assert deposit_label("/a/---.yml") == "unlabeled"


# ------------------------------------------------------------------------------------------------ offline


@pytest.mark.parametrize("run", RUNS)
def test_offline_writes_the_payload_the_sidecar_and_the_plan(tmp_path, fx, run):
    uploader = TCKDBMessUploader(make_config(tmp_path))
    deposit = load_deposit(fx / run / "deposit.yml")
    outcome = uploader.submit_barrierless(deposit)

    assert outcome.status == "skipped"
    assert sorted(p.name for p in bucket(tmp_path).iterdir()) == [
        "deposit.artifact_plan.json", "deposit.meta.json", "deposit.payload.json"]
    payload = json.loads(outcome.payload_path.read_text(encoding="utf-8"))
    built = bundle_module.build_barrierless_request(deposit)  # contract-checked by the conftest hook
    assert payload == json.loads(json.dumps(built.payload))
    sidecar = sidecar_of(outcome)
    assert sidecar["status"] == "skipped" and sidecar["endpoint"] == COMPUTED_REACTION_ENDPOINT
    assert sidecar["payload_kind"] == COMPUTED_REACTION_KIND
    assert sidecar["idempotency_key"] == outcome.idempotency_key
    assert sidecar["idempotency_key"].startswith("mess:")
    assert sidecar["warnings"] == json.loads(json.dumps(list(built.warnings))) and sidecar["warnings"]
    plan = json.loads((bucket(tmp_path) / ("deposit" + PLAN_SUFFIX)).read_text(encoding="utf-8"))
    assert plan["method"] == built.method and plan["barrier"] == built.report.barrier
    assert [(i["calculation_key"], i["kind"], Path(i["path"]).name) for i in plan["artifacts"]] == [
        (i.calculation_key, i.kind, i.path.name) for i in built.artifact_plan] and plan["artifacts"]
    assert plan["warning_codes"] == [w["code"] for w in built.warnings]
    assert plan["content_encoding"] == "zstd"


def test_offline_contacts_nothing(tmp_path, fx):
    client = StubClient(response=StubResponse({}))
    uploader = TCKDBMessUploader(make_config(tmp_path), client_factory=lambda cfg, key: client)
    uploader.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert client.calls == []


def test_the_plan_is_written_before_the_payload_and_survives_a_strict_failure(tmp_path, fx):
    server = Server(bundle_error=server_error())
    uploader = TCKDBMessUploader(make_config(tmp_path, upload=True, strict=True), client_factory=lambda *a, **k: server)
    with pytest.raises(Exception):
        uploader.submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    assert (bucket(tmp_path) / ("deposit" + PLAN_SUFFIX)).is_file()
    assert (bucket(tmp_path) / "deposit.payload.json").is_file()


def test_the_rights_of_the_config_are_attached_before_the_key_is_built(tmp_path, fx):
    rights = {"license": "CC-BY-4.0", "depositor_attests_right_to_license": True}
    uploader = TCKDBMessUploader(make_config(tmp_path, rights=rights))
    outcome = uploader.submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    payload = json.loads(outcome.payload_path.read_text(encoding="utf-8"))
    assert payload["rights"] == rights


# ------------------------------------------------------------------------------------------------ idempotency


def test_the_key_is_stable_across_runs_and_does_not_depend_on_the_transport(tmp_path, fx):
    keys = []
    for index, encoding in enumerate(("zstd", "zstd", "identity")):
        config = make_config(tmp_path / str(index), artifacts=TCKDBArtifactConfig(content_encoding=encoding))
        keys.append(TCKDBMessUploader(config).submit_barrierless(fx / "vrctst_ch3_h/deposit.yml").idempotency_key)
    assert keys[0] == keys[1] == keys[2]
    namespace, label, barrier, kind, digest = keys[0].split(":")
    assert (namespace, barrier, kind) == ("mess", "B1", COMPUTED_REACTION_KIND)
    assert label == "CH3-H_to_W1" and len(digest) == 16


def test_the_key_changes_when_the_payload_changes(tmp_path, work):
    base = TCKDBMessUploader(make_config(tmp_path / "a")).submit_barrierless(work / "vrctst_ch3_h/deposit.yml")
    deposit = work / "vrctst_ch3_h/deposit.yml"
    deposit.write_text(deposit.read_text(encoding="utf-8") + 'mess_version: "2026.11.0"\n', encoding="utf-8")
    changed = TCKDBMessUploader(make_config(tmp_path / "b")).submit_barrierless(deposit)
    assert changed.idempotency_key != base.idempotency_key
    assert changed.idempotency_key.rsplit(":", 1)[0] == base.idempotency_key.rsplit(":", 1)[0]  # only the hash moved


def test_the_key_changes_when_an_attached_file_changes(tmp_path, work):
    base = TCKDBMessUploader(make_config(tmp_path / "a")).submit_barrierless(work / "vrctst_ch3_h/deposit.yml")
    flux = work / "vrctst_ch3_h/ch3_h_rotd.flux"
    flux.write_text(flux.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    changed = TCKDBMessUploader(make_config(tmp_path / "b")).submit_barrierless(work / "vrctst_ch3_h/deposit.yml")
    assert changed.idempotency_key != base.idempotency_key


def test_a_barrier_label_is_part_of_the_payload_that_is_hashed(fx, tmp_path):
    outcome = TCKDBMessUploader(make_config(tmp_path)).submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    payload = json.loads(outcome.payload_path.read_text(encoding="utf-8"))
    view = raw_content_view(payload)
    labels = [f for f in view["kinetics"][0]["barrierless"]["files"] if "mess_barrier_label" in f]
    assert [f["kind"] for f in labels] == ["vrc_flux"] and labels[0]["mess_barrier_label"] == "B1"


# ------------------------------------------------------------------------------------------------ upload


def test_an_upload_posts_the_bundle_then_the_logs_of_its_calculations(tmp_path, fx):
    offline = TCKDBMessUploader(make_config(tmp_path / "pre")).submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    keys = planned_calculation_keys(bucket(tmp_path / "pre") / ("deposit" + PLAN_SUFFIX))
    server = Server(keys)
    config = make_config(tmp_path, upload=True, project_label="proj")
    outcome = TCKDBMessUploader(config, client_factory=lambda *a, **k: server).submit_barrierless(
        fx / "vrctst_ch3_h/deposit.yml")

    assert outcome.status == "uploaded"
    [bundle_call] = [c for c in server.calls if c["path"] == COMPUTED_REACTION_ENDPOINT]
    assert bundle_call["method"] == "POST" and bundle_call["idempotency_key"] == outcome.idempotency_key
    assert outcome.idempotency_key.startswith("mess:proj:CH3-H_to_W1:B1:")
    assert bundle_call["json"] == json.loads(outcome.payload_path.read_text(encoding="utf-8"))
    assert server.calls.index(bundle_call) < server.calls.index(server.posts()[0])
    posted_refs = sorted(c["path"].split("/")[2] for c in server.posts())
    assert posted_refs == sorted(f"calc_{k}" for k in keys)
    assert len(outcome.artifact_outcomes) == len(
        json.loads((bucket(tmp_path / "pre") / ("deposit" + PLAN_SUFFIX)).read_text())["artifacts"])
    assert all(item.status == "uploaded" for item in outcome.artifact_outcomes)
    sidecar = sidecar_of(outcome)
    assert sidecar["status"] == "uploaded" and sidecar["public_refs"]
    assert offline.idempotency_key.split(":")[-1] != "" and offline.status == "skipped"


def test_a_failed_upload_is_recorded_and_the_outcome_says_so(tmp_path, fx):
    server = Server(bundle_error=server_error())
    outcome = TCKDBMessUploader(make_config(tmp_path, upload=True), client_factory=lambda *a, **k: server) \
        .submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    assert outcome.status == "failed" and outcome.server_error_code == "request_invalid"
    assert sidecar_of(outcome)["status"] == "failed" and server.posts() == []


def test_a_missing_api_key_is_a_recorded_failure(tmp_path, fx, monkeypatch):
    monkeypatch.delenv(KEY_ENV)
    outcome = TCKDBMessUploader(make_config(tmp_path, upload=True)).submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert outcome.status == "failed" and "API key not configured" in outcome.error


# ------------------------------------------------------------------------------------------------ strict mode


def test_strict_mode_raises_on_a_refused_request_and_lax_mode_records_it(tmp_path, fx):
    server = Server(bundle_error=server_error())
    lax = TCKDBMessUploader(make_config(tmp_path / "lax", upload=True), client_factory=lambda *a, **k: server)
    assert lax.submit_barrierless(fx / "pst_ch3_h/deposit.yml").status == "failed"
    strict = TCKDBMessUploader(make_config(tmp_path / "strict", upload=True, strict=True),
                               client_factory=lambda *a, **k: server)
    with pytest.raises(Exception) as raised:
        strict.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert getattr(raised.value, "code", None) == "request_invalid"
    sidecar = json.loads((bucket(tmp_path / "strict") / "deposit.meta.json").read_text(encoding="utf-8"))
    assert sidecar["status"] == "failed"  # the failure is on disk even when it raised


def _break_the_request(monkeypatch):
    """Make the built request fail the shipped contract (a required field removed), as the core's check sees it."""
    build = bundle_module.build_barrierless_request

    def broken(*args, **kwargs):
        built = build(*args, **kwargs)
        del built.payload["species"][0]["species_entry"]["smiles"]
        return built

    monkeypatch.setattr(bundle_module, "build_barrierless_request", broken)


def test_strict_mode_raises_on_a_payload_that_fails_the_contract_before_the_post(tmp_path, fx, monkeypatch):
    _break_the_request(monkeypatch)
    server = Server()
    lax = TCKDBMessUploader(make_config(tmp_path / "lax", upload=True), client_factory=lambda *a, **k: server)
    outcome = lax.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert outcome.status == "failed" and "payload_failed_local_validation" in outcome.error
    codes = [w["code"] for w in sidecar_of(outcome)["warnings"]]
    assert CoreWarning.PAYLOAD_FAILED_LOCAL_VALIDATION.value in codes
    strict = TCKDBMessUploader(make_config(tmp_path / "strict", upload=True, strict=True),
                               client_factory=lambda *a, **k: server)
    with pytest.raises(PayloadContractError):
        strict.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert upload_calls(server) == [] and server.calls == []  # not even a readiness probe


def test_strict_mode_raises_when_a_log_cannot_be_attached_and_lax_mode_reports_it(tmp_path, fx):
    server = Server(refs=False)  # the bundle response names no calc_ ref
    lax = TCKDBMessUploader(make_config(tmp_path / "lax", upload=True), client_factory=lambda *a, **k: server)
    outcome = lax.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert outcome.status == "uploaded"
    codes = [w["code"] for w in sidecar_of(outcome)["warnings"]]
    assert CoreWarning.ARTIFACT_NOT_ATTACHED.value in codes
    strict = TCKDBMessUploader(make_config(tmp_path / "strict", upload=True, strict=True),
                               client_factory=lambda *a, **k: Server(refs=False))
    with pytest.raises(ValueError):
        strict.submit_barrierless(fx / "pst_ch3_h/deposit.yml")


def test_strict_mode_does_not_turn_the_adapters_findings_into_refusals(tmp_path, fx):
    server = Server()
    config = make_config(tmp_path, upload=True, strict=True, artifacts=TCKDBArtifactConfig(upload=False))
    outcome = TCKDBMessUploader(config, client_factory=lambda *a, **k: server).submit_barrierless(
        fx / "vrctst_ch3_h/deposit.yml")
    assert outcome.status == "uploaded" and sidecar_of(outcome)["warnings"]  # findings, and still posted


# ------------------------------------------------------------------------------------------------ refusals


def _drop_a_species(work, run="vrctst_ch3_h"):
    deposit = work / run / "deposit.yml"
    text = deposit.read_text(encoding="utf-8")
    line = '  CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}\n'
    assert line in text
    deposit.write_text(text.replace(line, ""), encoding="utf-8")
    return deposit


@pytest.mark.parametrize("strict", [False, True])
def test_a_refused_deposit_writes_the_refusal_sidecar_posts_nothing_and_raises(tmp_path, work, strict):
    deposit = _drop_a_species(work)
    client = StubClient(response=StubResponse({}))
    uploader = TCKDBMessUploader(make_config(tmp_path, upload=True, strict=strict), client_factory=lambda *a, **k: client)
    with pytest.raises(MessReadError) as raised:
        uploader.submit_barrierless(deposit)
    assert raised.value.code == E.SPECIES_NOT_MAPPED
    assert client.calls == []
    assert sorted(p.name for p in bucket(tmp_path).iterdir()) == ["deposit" + REFUSED_SUFFIX]
    document = json.loads((bucket(tmp_path) / ("deposit" + REFUSED_SUFFIX)).read_text(encoding="utf-8"))
    assert document["status"] == "refused" and document["error_code"] == "mess_species_not_mapped"
    assert document["endpoint"] == COMPUTED_REACTION_ENDPOINT and document["deposit"] == str(deposit)
    assert [r["code"] for r in document["refusals"]] == ["mess_species_not_mapped"]
    assert document["refusals"][0]["message"] and document["barrier"] == "B1" and document["method"] == "vrc_tst"
    assert isinstance(document["warnings"], list)
    assert "created_at" in document and document["error"].startswith("[mess_species_not_mapped]")


def test_a_refused_deposit_leaves_an_earlier_payload_alone(tmp_path, work):
    uploader = TCKDBMessUploader(make_config(tmp_path))
    first = uploader.submit_barrierless(work / "vrctst_ch3_h/deposit.yml")
    before = first.payload_path.read_bytes()
    _drop_a_species(work)
    with pytest.raises(MessReadError):
        uploader.submit_barrierless(work / "vrctst_ch3_h/deposit.yml")
    assert first.payload_path.read_bytes() == before
    assert (bucket(tmp_path) / ("deposit" + REFUSED_SUFFIX)).is_file()


def test_a_map_that_does_not_load_is_a_refusal_too(tmp_path, work):
    deposit = work / "vrctst_ch3_h/deposit.yml"
    deposit.write_text("mess_input: [unclosed\n", encoding="utf-8")
    uploader = TCKDBMessUploader(make_config(tmp_path))
    with pytest.raises(MessReadError) as raised:
        uploader.submit_barrierless(deposit)
    assert raised.value.code == E.DEPOSIT_SYNTAX
    document = json.loads((bucket(tmp_path) / ("deposit" + REFUSED_SUFFIX)).read_text(encoding="utf-8"))
    assert document["status"] == "refused" and document["refusals"] == [] and "barrier" not in document


def test_the_pre_checks_refuse_a_payload_changed_after_the_build(tmp_path, fx, monkeypatch):
    build = bundle_module.build_barrierless_request

    def changed(*args, **kwargs):
        built = build(*args, **kwargs)
        for species in built.payload["species"]:
            for calc in species["calculations"]:
                if calc["type"] == "freq" and calc.get("artifacts"):
                    calc["artifacts"][0]["filename"] = "x.log"
                    calc["artifacts"][0]["content_base64"] = "bm90IGEgbG9n"
                    calc["artifacts"][0]["content_encoding"] = "identity"
        return built

    monkeypatch.setattr(bundle_module, "build_barrierless_request", changed)
    uploader = TCKDBMessUploader(make_config(tmp_path))
    with pytest.raises(MessReadError) as raised:
        uploader.submit_barrierless(fx / "vrctst_ch3_h/deposit.yml")
    assert raised.value.code == E.MODEL_INCONSISTENT and "output_log_signature_unrecognized" in str(raised.value)
    assert (bucket(tmp_path) / ("deposit" + REFUSED_SUFFIX)).is_file()
    assert not (bucket(tmp_path) / "deposit.payload.json").exists()


@pytest.mark.parametrize("run", RUNS)
def test_every_fixture_deposit_uploads_through_the_stub_with_every_log_attached(tmp_path, fx, run):
    server = Server()
    outcome = TCKDBMessUploader(make_config(tmp_path, upload=True), client_factory=lambda *a, **k: server) \
        .submit_barrierless(fx / run / "deposit.yml")
    assert outcome.status == "uploaded"
    plan = json.loads((bucket(tmp_path) / ("deposit" + PLAN_SUFFIX)).read_text(encoding="utf-8"))
    assert plan["artifacts"] and len(outcome.artifact_outcomes) == len(plan["artifacts"])
    assert {i.status for i in outcome.artifact_outcomes} == {"uploaded"}
    assert len(server.posts()) == len({i["calculation_key"] for i in plan["artifacts"]})
    codes = {w["code"] for w in sidecar_of(outcome)["warnings"]}
    assert CoreWarning.ARTIFACT_NOT_ATTACHED.value not in codes


# ------------------------------------------------------------------------------------------------ artifact settings


def inline_logs(payload) -> list[str]:
    """The keys of the calculations that carry a file inside the bundle."""
    found: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("artifacts") and node.get("type") in ("opt", "freq", "sp", "irc", "scan"):
                found.append(node["key"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return found


def plan_of(tmp_path) -> dict:
    return json.loads((bucket(tmp_path) / ("deposit" + PLAN_SUFFIX)).read_text(encoding="utf-8"))


@pytest.mark.parametrize("run", ["pst_ch3_h", "variational_ch4"])
def test_a_log_over_the_size_cap_is_attached_nowhere_and_reported_once_per_file(tmp_path, fx, run):
    settings = TCKDBArtifactConfig(max_size_mb=0)  # every log is over the cap
    default = TCKDBMessUploader(make_config(tmp_path / "d")).submit_barrierless(fx / run / "deposit.yml")
    assert inline_logs(json.loads(default.payload_path.read_text())) and plan_of(tmp_path / "d")["artifacts"]

    outcome = TCKDBMessUploader(make_config(tmp_path / "o", artifacts=settings)).submit_barrierless(
        fx / run / "deposit.yml")
    payload = json.loads(outcome.payload_path.read_text(encoding="utf-8"))
    assert inline_logs(payload) == [] and plan_of(tmp_path / "o")["artifacts"] == []
    capped = [w for w in sidecar_of(outcome)["warnings"] if w["code"] == CoreWarning.ARTIFACT_OVER_SIZE_CAP.value]
    logs = {c["context"]["filename"] for c in capped}
    assert capped and len(capped) == len(logs)  # each file is reported once, not once per calculation
    assert all(w["context"]["action"] == "artifact_omitted" for w in capped)

    server = Server()
    uploaded = TCKDBMessUploader(make_config(tmp_path / "u", upload=True, artifacts=settings),
                                 client_factory=lambda *a, **k: server).submit_barrierless(fx / run / "deposit.yml")
    assert uploaded.status == "uploaded" and server.posts() == [] and uploaded.artifact_outcomes == []
    [bundle_call] = [c for c in server.calls if c["path"] == COMPUTED_REACTION_ENDPOINT]
    assert inline_logs(bundle_call["json"]) == []


@pytest.mark.parametrize("run", ["pst_ch3_h", "variational_ch4"])
@pytest.mark.parametrize("settings", [TCKDBArtifactConfig(upload=False), TCKDBArtifactConfig(kinds=("input",))])
def test_no_log_is_attached_when_the_artifact_settings_do_not_ask_for_logs(tmp_path, fx, run, settings):
    server = Server()
    outcome = TCKDBMessUploader(make_config(tmp_path, upload=True, strict=True, artifacts=settings),
                                client_factory=lambda *a, **k: server).submit_barrierless(fx / run / "deposit.yml")
    assert outcome.status == "uploaded" and server.posts() == []
    [bundle_call] = [c for c in server.calls if c["path"] == COMPUTED_REACTION_ENDPOINT]
    assert inline_logs(bundle_call["json"]) == [] and plan_of(tmp_path)["artifacts"] == []
    codes = {w["code"] for w in sidecar_of(outcome)["warnings"]}
    assert CoreWarning.ARTIFACT_OVER_SIZE_CAP.value not in codes and CoreWarning.ARTIFACT_NOT_ATTACHED.value not in codes


def test_a_log_that_is_not_on_disk_is_left_out_with_the_cores_finding(tmp_path, work):
    # The checks read the log first, so a log that vanishes between the build and the gate is simulated at the gate.
    uploader = TCKDBMessUploader(make_config(tmp_path))
    gate = uploader._artifact_gate()
    sink: list = []
    assert gate(work / "nope.log", kind="output_log", calc_role="opt", label="X", warnings=sink) is False
    assert [w["code"] for w in sink] == [CoreWarning.ARTIFACT_FILE_MISSING.value]


def test_the_default_build_is_the_one_with_no_gate(fx):
    deposit = load_deposit(fx / "pst_ch3_h/deposit.yml")
    plain = bundle_module.build_barrierless_request(deposit)
    gated = bundle_module.build_barrierless_request(deposit, artifact_gate=lambda *a, **k: True)
    assert plain.payload == gated.payload and plain.artifact_plan == gated.artifact_plan


# ------------------------------------------------------------------------------------------------ files and refusals


def test_a_key_the_core_refuses_is_a_refusal_and_leaves_no_plan_file(tmp_path, fx):
    uploader = TCKDBMessUploader(make_config(tmp_path, project_label="p" * 400))
    with pytest.raises(MessReadError) as raised:
        uploader.submit_barrierless(fx / "pst_ch3_h/deposit.yml")
    assert raised.value.code == E.DEPOSIT_VALUE_INVALID and "idempotency key" in str(raised.value)
    assert sorted(p.name for p in bucket(tmp_path).iterdir()) == ["deposit" + REFUSED_SUFFIX]


def test_a_refusal_file_of_an_earlier_run_is_removed_once_a_payload_is_written(tmp_path, work):
    deposit = work / "vrctst_ch3_h/deposit.yml"
    good = deposit.read_text(encoding="utf-8")
    deposit.write_text("mess_input: [unclosed\n", encoding="utf-8")
    uploader = TCKDBMessUploader(make_config(tmp_path))
    with pytest.raises(MessReadError):
        uploader.submit_barrierless(deposit)
    refused = bucket(tmp_path) / ("deposit" + REFUSED_SUFFIX)
    assert refused.is_file()
    deposit.write_text(good, encoding="utf-8")
    assert uploader.submit_barrierless(deposit).status == "skipped"
    assert not refused.exists() and (bucket(tmp_path) / "deposit.payload.json").is_file()
