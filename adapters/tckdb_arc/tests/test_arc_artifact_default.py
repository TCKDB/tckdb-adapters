"""The ARC adapter uploads calculation logs by default.

A record whose calculations carry no output log is reference tier at TCKDB: its default reads leave it
out and it cannot be approved. So a run uploaded with the defaults sends the logs. The rules, one test
each: no ``artifacts`` block uploads; a block that omits ``upload`` uploads; ``upload: false`` does not;
the top-level ``upload: false`` (offline) sends nothing; a log that cannot go up is reported; a
standalone transition-state upload says its logs cannot travel.
"""

import ast
import copy
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from _bundle_server import BundleServer
from test_adapter import (
    _fake_output_doc,
    _full_record,
    _reaction_output_doc,
)
from tckdb_arc import _logging
from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_arc.sweep import _run_species_sweep, _sweep_artifacts_for_species
from tckdb_arc.warning_codes import ArcWarning

_BASE = {"enabled": True, "base_url": "http://localhost:8000/api/v1"}

def _config(tmp_path, *, artifacts=None, upload=True, upload_mode="computed_species"):
    """A config that states ``artifacts`` only when the test passes one."""
    kwargs = {} if artifacts is None else {"artifacts": artifacts}
    return TCKDBConfig(
        enabled=True, base_url=_BASE["base_url"], payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="proj-A", upload_mode=upload_mode,
        upload=upload, **kwargs)


@pytest.fixture
def project(tmp_path):
    for name in ("opt.log", "freq.log", "sp.log"):
        (tmp_path / name).write_bytes(b" Entering Gaussian System, Link 0\n" + b"x" * 256)
    return tmp_path


def _record(**logs):
    record = _full_record()
    record.update({"opt_log": "opt.log", "freq_log": "freq.log", "sp_log": "sp.log", **logs})
    return record


def _submit_species(tmp_path, config, record, *, server=None, doc=None):
    server = server or BundleServer()
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: server)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = adapter.submit_computed_species_from_output(
            output_doc=doc or _fake_output_doc(), species_record=record)
    payload = json.loads(outcome.payload_path.read_text())
    sidecar = json.loads(outcome.sidecar_path.read_text())
    return outcome, server, payload, sidecar


def _posted(server):
    """Calculation key -> the log file names posted to it."""
    return {ref.removeprefix("calc_"): names for ref, names in server.posted().items()}


def _findings(sidecar, code):
    return [w for w in sidecar["warnings"] if w["code"] == code]


#: A freq log travels inside the bundle (TCKDB checks the recorded Hessian method against it at deposit); every
#: other log is posted to its calculation after the bundle.
POSTED_LOGS = {"opt": ["opt.log"], "sp": ["sp.log"]}
INLINE_LOGS = {"opt": [], "freq": ["freq.log"], "sp": []}


def _inline_logs(payload):
    conformer = payload["conformers"][0]
    calcs = [conformer["primary_calculation"], *conformer["additional_calculations"]]
    return {c["key"]: [a["filename"] for a in c.get("artifacts", []) if a["kind"] == "output_log"] for c in calcs}


# --- the bundle carries no log; each log is posted to its calculation by default ----------------------

def test_no_artifacts_block_posts_the_output_logs_after_the_bundle(project):
    outcome, server, payload, _ = _submit_species(project, _config(project), _record())
    assert _posted(server) == POSTED_LOGS
    # the freq log is in the bundle and is not posted afterwards; no other log is in the bundle
    assert _inline_logs(payload) == INLINE_LOGS
    assert [c["path"] for c in server.calls if c["path"] != "/readyz"][0] == "/uploads/computed-species"
    assert [o.status for o in outcome.artifact_outcomes] == ["uploaded"] * 2


def test_a_block_without_upload_posts_the_output_logs(project):
    config = TCKDBConfig.from_dict({**_BASE, "upload_mode": "computed_species", "artifacts": {"max_size_mb": 50},
                                    "payload_dir": str(project / "payloads"), "project_label": "proj-A",
                                    "api_key_env": "X_TCKDB_API_KEY"})
    _, server, _, _ = _submit_species(project, config, _record())
    assert _posted(server) == POSTED_LOGS


def test_an_explicit_false_posts_no_log_and_reports_none_missing(project):
    config = _config(project, artifacts=TCKDBArtifactConfig(upload=False))
    _, server, _, sidecar = _submit_species(project, config, _record(opt_log="gone.log"))
    assert server.artifact_calls() == []
    assert not [w for w in sidecar["warnings"] if w["code"].startswith("artifact_")
                or w["code"] == "required_role_log_not_recorded"]


def test_the_default_kinds_are_the_output_log_only(project):
    (project / "opt.in").write_bytes(b"deck")
    record = _record(opt_input="opt.in")
    _, server, payload, _ = _submit_species(project, _config(project), record)
    kinds = {a["kind"] for c in server.artifact_calls() for a in c["json"]["artifacts"]}
    inline_kinds = {a["kind"] for c in [payload["conformers"][0]["primary_calculation"],
                                        *payload["conformers"][0]["additional_calculations"]]
                    for a in c.get("artifacts", [])}
    assert kinds == {"output_log"} and inline_kinds == {"output_log"}  # no deck is sent unless asked for


def test_the_bundle_payload_and_key_depend_on_the_inline_freq_log_and_on_no_other(project, tmp_path_factory):
    first = _submit_species(project, _config(project), _record())
    # another opt and sp log, the same freq log: the same bundle and key
    other = tmp_path_factory.mktemp("elsewhere")
    for name in ("opt.log", "sp.log"):
        (other / name).write_bytes(b"different content " + name.encode())
    (other / "freq.log").write_bytes((project / "freq.log").read_bytes())
    same = _submit_species(other, _config(other), _record())
    assert same[0].idempotency_key == first[0].idempotency_key and same[2] == first[2]
    # another freq log: another bundle and key
    (other / "freq.log").write_bytes(b" Entering Gaussian System, Link 0=g16\n a different freq log")
    changed = _submit_species(other, _config(other), _record())
    # the replacement is a recognised log, so it is still inline (a diverted one would leave the bundle)
    assert _inline_logs(changed[2])["freq"], "the changed freq log must travel inline for this check to mean anything"
    assert changed[0].idempotency_key != first[0].idempotency_key and changed[2] != first[2]
    # no artifacts at all: the bundle without the freq log
    off = tmp_path_factory.mktemp("off")
    without = _submit_species(off, _config(off, artifacts=TCKDBArtifactConfig(upload=False)), _record())
    assert without[0].idempotency_key != first[0].idempotency_key
    assert _inline_logs(without[2]) == {"opt": [], "freq": [], "sp": []}


def test_a_freq_log_is_inline_and_every_other_log_is_posted_not_inline(project):
    _, server, payload, _ = _submit_species(project, _config(project), _record())
    (freq_artifact,) = [a for c in payload["conformers"][0]["additional_calculations"] if c["key"] == "freq"
                        for a in c["artifacts"]]
    assert freq_artifact["filename"] == "freq.log" and freq_artifact["bytes"] == (project / "freq.log").stat().st_size
    assert "content_base64" in freq_artifact
    assert "calc_freq" not in server.posted()
    assert set(_posted(server)) == {"opt", "sp"}
    for call in server.artifact_calls():
        assert all(a["filename"] != "freq.log" for a in call["json"]["artifacts"])


def test_the_freq_log_obeys_the_size_cap_and_the_findings_of_a_posted_log(project, caplog):
    (project / "freq.log").write_bytes(b"x" * (1024 * 1024 + 1))
    config = _config(project, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    with caplog.at_level(logging.WARNING, logger=_logging.logger.name):
        _, server, payload, sidecar = _submit_species(project, config, _record())
    assert _inline_logs(payload)["freq"] == [] and "calc_freq" not in server.posted()
    (warning,) = _findings(sidecar, "artifact_over_size_cap")
    assert warning["context"]["calc_role"] == "freq" and warning["context"]["bytes"] == 1024 * 1024 + 1
    assert "artifact_over_size_cap" in caplog.text
    # named and over the cap: that finding is the report, not "no log recorded"
    assert not [w for w in _findings(sidecar, "required_role_log_not_recorded")
                if w["context"]["calculation_key"] == "freq"]


def test_a_missing_freq_log_is_reported_once_as_a_missing_file(project):
    _, _, payload, sidecar = _submit_species(project, _config(project), _record(freq_log="gone.log"))
    assert _inline_logs(payload)["freq"] == []
    (warning,) = _findings(sidecar, "artifact_file_missing")
    assert warning["context"]["calc_role"] == "freq"
    assert not [w for w in _findings(sidecar, "required_role_log_not_recorded")
                if w["context"]["calculation_key"] == "freq"]


def test_a_freq_calculation_with_no_recorded_log_is_reported_as_a_required_role(project):
    record = _record()
    del record["freq_log"]
    _, _, payload, sidecar = _submit_species(project, _config(project), record)
    assert _inline_logs(payload)["freq"] == []
    (finding,) = _findings(sidecar, "required_role_log_not_recorded")
    assert finding["context"]["calculation_key"] == "freq" and "freq" in finding["context"]["roles"]


# --- offline: the bundle is written and nothing is posted -----------------------------------------------

def test_offline_writes_the_bundle_with_its_freq_log_only_and_posts_nothing(project):
    outcome, server, payload, sidecar = _submit_species(project, _config(project, upload=False), _record())
    assert outcome.status == "skipped" and sidecar["status"] == "skipped"
    assert server.calls == []
    # the payload file holds the inline freq log and no other
    assert _inline_logs(payload) == INLINE_LOGS


# --- a log that cannot go up is reported ---------------------------------------------------------------

def test_a_missing_log_is_reported_in_the_sidecar_and_the_log(project, caplog):
    with caplog.at_level(logging.WARNING, logger=_logging.logger.name):
        _, server, _, sidecar = _submit_species(project, _config(project), _record(opt_log="gone.log"))
    assert _posted(server) == {"sp": ["sp.log"]}
    (warning,) = _findings(sidecar, "artifact_file_missing")
    assert warning["context"]["calc_role"] == "opt" and warning["context"]["kind"] == "output_log"
    assert "gone.log" in warning["message"]
    assert "artifact_file_missing" in caplog.text
    # the file ARC named is absent: that finding is the report, not "no log recorded"
    # opt is cited for no energy or frequency role, and the file ARC named is absent: no second finding
    assert _findings(sidecar, "required_role_log_not_recorded") == []


def test_a_log_over_the_cap_is_reported_in_the_sidecar_and_the_log(project, caplog):
    (project / "sp.log").write_bytes(b"x" * (1024 * 1024 + 1))
    config = _config(project, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    with caplog.at_level(logging.WARNING, logger=_logging.logger.name):
        _, server, _, sidecar = _submit_species(project, config, _record())
    assert _posted(server) == {"opt": ["opt.log"]}
    (warning,) = _findings(sidecar, "artifact_over_size_cap")
    assert warning["context"]["calc_role"] == "sp" and warning["context"]["max_size_mb"] == 1
    assert "artifact_over_size_cap" in caplog.text


def test_a_refused_log_post_is_a_sidecar_finding_with_the_calculation_and_the_server_code(project):
    from tckdb_client.client import TCKDBClient
    body = {"code": "calculation_already_approved", "detail": "approved"}
    refusal = TCKDBClient._build_http_error(
        status_code=409, parsed=body, text=json.dumps(body), headers={"X-Request-ID": "r"})
    outcome, server, _, sidecar = _submit_species(
        project, _config(project), _record(), server=BundleServer(refuse={"opt": refusal}))
    assert outcome.status == "uploaded" and sidecar["status"] == "uploaded"
    assert _posted(server) == POSTED_LOGS  # the other calculation's log still went up (attempted for both)
    (finding,) = _findings(sidecar, "artifact_not_attached")
    assert finding["context"]["calculation_key"] == "opt" and finding["context"]["filename"] == "opt.log"
    assert finding["context"]["server_error_code"] == "calculation_already_approved"
    assert "reference tier" in finding["message"]
    assert [o.status for o in outcome.artifact_outcomes] == ["failed", "uploaded"]


def test_a_bundle_response_with_no_refs_is_a_finding_per_log(project):
    outcome, server, _, sidecar = _submit_species(
        project, _config(project), _record(), server=BundleServer(no_refs=True))
    assert server.artifact_calls() == []
    assert sorted(f["context"]["calculation_key"] for f in _findings(sidecar, "artifact_not_attached")) == [
        "opt", "sp"]  # the freq log is inline: nothing is posted for it


# --- a calculation a record cites for an energy or frequency role, with no log recorded --------------------

def test_a_required_role_calculation_with_no_recorded_log_is_reported(project):
    record = _record()
    del record["sp_log"]
    _, server, _, sidecar = _submit_species(project, _config(project), record)
    assert _posted(server) == {"opt": ["opt.log"]}  # nothing is attached that ARC did not record
    (finding,) = _findings(sidecar, "required_role_log_not_recorded")
    assert finding["context"]["calculation_key"] == "sp" and "sp" in finding["context"]["roles"]
    assert "thermo:sp" in finding["context"]["cited_by"]
    assert finding["context"]["source"] == "tckdb_arc_self_check"
    assert "reference tier" in finding["message"] and finding["message"].isascii()


def test_a_species_with_every_required_log_gets_no_finding(project):
    _, _, _, sidecar = _submit_species(project, _config(project), _record())
    assert _findings(sidecar, "required_role_log_not_recorded") == []


def test_a_calculation_cited_for_no_required_role_gets_no_finding(project):
    """The opt calculation is not cited for an energy or frequency role: no log recorded, no finding."""
    record = _record()
    del record["opt_log"]
    _, _, _, sidecar = _submit_species(project, _config(project), record)
    assert _findings(sidecar, "required_role_log_not_recorded") == []


def test_the_roles_the_finding_reads_are_the_evidence_basis_roles():
    from tckdb_arc.artifact_plan import REQUIRED_LOG_ROLES
    assert REQUIRED_LOG_ROLES == {"sp", "composite", "freq", "ts_energy", "reactant_energy", "product_energy"}


# --- conformer mode: the sweep posts the logs by default, and not offline --------------------------------

class _ArtifactAdapter:
    def __init__(self):
        self.artifact_calls = []

    def submit_from_output(self, **kwargs):
        return SimpleNamespace(
            status="uploaded", error=None,
            primary_calculation={"calculation_ref": "calc_1", "calculation_id": 1, "type": "opt"},
            additional_calculations=[])

    def submit_artifact_batch_for_calculation(self, **kwargs):
        self.artifact_calls.append(kwargs["artifacts"])
        return [SimpleNamespace(status="uploaded", kind=kind, skip_reason=None, error=None)
                for kind, _ in kwargs["artifacts"]]


def _sweep(tmp_path, tckdb_raw, capsys):
    config = TCKDBConfig.from_dict({**_BASE, "payload_dir": str(tmp_path), **tckdb_raw})
    adapter = _ArtifactAdapter()
    doc = {"species": [{"label": "CH4", "converged": True, "opt_log": "opt.log"}]}
    _run_species_sweep(adapter=adapter, output_doc=doc, tckdb_config=config)
    return adapter, capsys.readouterr().out


def test_the_conformer_sweep_posts_the_logs_with_no_artifacts_block(tmp_path, capsys):
    adapter, out = _sweep(tmp_path, {}, capsys)
    assert adapter.artifact_calls == [[("output_log", "opt.log")]]
    assert "artifacts: uploaded 1" in out


def test_the_conformer_sweep_posts_the_logs_when_the_block_omits_upload(tmp_path, capsys):
    adapter, _ = _sweep(tmp_path, {"artifacts": {"kinds": ["output_log"]}}, capsys)
    assert adapter.artifact_calls == [[("output_log", "opt.log")]]


def test_the_conformer_sweep_posts_nothing_for_an_explicit_false(tmp_path, capsys):
    adapter, out = _sweep(tmp_path, {"artifacts": {"upload": False}}, capsys)
    assert adapter.artifact_calls == []
    assert "artifacts:" not in out


def test_an_offline_conformer_sweep_posts_no_log_and_prints_no_artifact_line(tmp_path, capsys):
    class _Offline(_ArtifactAdapter):
        def submit_from_output(self, **kwargs):
            return SimpleNamespace(status="skipped", error=None)

    config = TCKDBConfig.from_dict({**_BASE, "payload_dir": str(tmp_path), "upload": False})
    adapter = _Offline()
    doc = {"species": [{"label": "CH4", "converged": True, "opt_log": "opt.log"}]}
    _run_species_sweep(adapter=adapter, output_doc=doc, tckdb_config=config)
    assert adapter.artifact_calls == []
    assert "artifacts:" not in capsys.readouterr().out


def test_a_conformer_log_the_record_names_no_path_for_is_counted_as_skipped(capsys):
    counts, failures = {}, []
    _sweep_artifacts_for_species(
        adapter=_ArtifactAdapter(), output_doc={}, species_record={"label": "CH4"},
        outcome=SimpleNamespace(primary_calculation={"calculation_ref": "calc_1", "calculation_id": 1, "type": "opt"},
                                additional_calculations=[]),
        counts=counts, failures=failures, kinds=("output_log",))
    assert counts == {"skipped": 1}
    assert "artifact skipped: CH4 output_log: no output_log file is recorded for the opt calculation" in capsys.readouterr().out


# --- bundle modes: the sweep tallies the logs posted after each bundle ----------------------------------

def _bundle_sweep(project, capsys, *, server=None, upload_mode="computed_species", config=None):
    server = server or BundleServer()
    config = config or _config(project, upload_mode=upload_mode)
    adapter = TCKDBAdapter(config, project_directory=str(project), client_factory=lambda c, k: server)
    doc = _fake_output_doc()
    doc["species"] = [_record(converged=True)]
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        _run_species_sweep(adapter=adapter, output_doc=doc, tckdb_config=config)
    return server, capsys.readouterr().out


def test_the_species_bundle_sweep_prints_the_artifact_tally(project, capsys):
    server, out = _bundle_sweep(project, capsys)
    assert "uploaded: 1  skipped: 0  failed: 0" in out
    assert "artifacts: uploaded 2  skipped 0  failed 0" in out
    assert "artifact not attached" not in out
    assert _posted(server) == POSTED_LOGS


def test_the_species_bundle_sweep_names_a_log_that_was_not_attached(project, capsys):
    from tckdb_client.client import TCKDBClient
    body = {"code": "calculation_already_approved", "detail": "approved"}
    refusal = TCKDBClient._build_http_error(
        status_code=409, parsed=body, text=json.dumps(body), headers={"X-Request-ID": "r"})
    _, out = _bundle_sweep(project, capsys, server=BundleServer(refuse={"opt": refusal}))
    assert "uploaded: 1  skipped: 0  failed: 0" in out  # the bundle itself was accepted
    assert "artifacts: uploaded 1  skipped 0  failed 1" in out
    (line,) = [ln for ln in out.splitlines() if ln.startswith("  artifact not attached:")]
    assert "ethanol (output_log)" in line and "calc_opt" in line and "calculation_already_approved" in line
    assert "stay reference tier until the logs are attached" in out
    assert "30-day idempotency window" in out and "409 on an approved calculation and a 403 are permanent" in out
    assert "Attach a log by the calculation ref" in out and "re-running the upload posts them again" not in out


def test_an_offline_bundle_sweep_prints_no_artifact_line_and_posts_nothing(project, capsys):
    server, out = _bundle_sweep(project, capsys, config=_config(project, upload=False))
    assert server.calls == [] and "artifacts:" not in out


def test_an_explicit_false_bundle_sweep_prints_no_artifact_line(project, capsys):
    config = _config(project, artifacts=TCKDBArtifactConfig(upload=False))
    server, out = _bundle_sweep(project, capsys, config=config)
    assert server.artifact_calls() == [] and "artifacts:" not in out


def test_the_reaction_bundle_sweep_prints_the_artifact_tally_and_the_logs_not_attached(tmp_path, capsys):
    from tckdb_arc.sweep import _run_reaction_sweep
    doc = copy.deepcopy(_reaction_output_doc())
    for record in (*doc["species"], *doc["transition_states"]):
        record["converged"] = True
        record["opt_log"] = f"calcs/{record['label']}/opt.out"
        (tmp_path / record["opt_log"]).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / record["opt_log"]).write_bytes(b" Entering Gaussian System, Link 0=g16\n Gaussian 16\n")
    config = _config(tmp_path, upload_mode="computed_reaction")
    server = BundleServer(refuse={"ts_opt": RuntimeError("HTTP 403: not the owner")})
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: server)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        _run_reaction_sweep(adapter=adapter, output_doc=doc, tckdb_config=config)
    out = capsys.readouterr().out
    assert "uploaded: 1  skipped: 0  failed: 0" in out
    assert "artifacts: uploaded 4  skipped 0  failed 1" in out
    (line,) = [ln for ln in out.splitlines() if ln.startswith("  artifact not attached:")]
    assert "(output_log)" in line and "calc_ts_opt" in line and "403" in line
    assert "stay reference tier until the logs are attached" in out


# --- computed_ts: a standalone transition state has no artifact slot ------------------------------------

def _ts_doc(tmp_path):
    doc = copy.deepcopy(_reaction_output_doc(with_irc=True))
    doc["transition_states"][0]["converged"] = True
    return doc


def _compose_ts(adapter, doc):
    warnings = []
    adapter._compose_transition_state_request(
        output_doc=doc, ts_record=doc["transition_states"][0], reaction_record=doc["reactions"][0],
        warnings=warnings)
    return warnings


def _ts_warning_lines(warning_mock):
    return [c for c in warning_mock.call_args_list
            if "artifact upload" in str(c).lower() and "transition-state" in str(c).lower()]


def test_computed_ts_under_the_default_says_once_that_the_logs_cannot_go_up(tmp_path):
    adapter = TCKDBAdapter(_config(tmp_path, upload_mode="computed_ts"), project_directory=str(tmp_path))
    doc = _ts_doc(tmp_path)
    with mock.patch.object(_logging.logger, "warning") as warning:
        sidecar_warnings = [_compose_ts(adapter, doc) for _ in range(3)]
    (line,) = _ts_warning_lines(warning)
    text = str(line).lower()
    assert "calculations_with_outputs" in text and "computed_reaction" in text
    for forbidden in ("turn off", "disable", "set upload", "upload: false", "upload=false"):
        assert forbidden not in text
    # every request's sidecar says it, even though the log line is once per adapter
    for found in sidecar_warnings:
        (entry,) = [w for w in found if w["code"] == ArcWarning.TS_ARTIFACTS_NOT_UPLOADED.value]
        assert entry["context"]["source"] == "tckdb_arc_self_check"
        message = entry["message"]
        # a kinetics record citing the TS calculations is what cannot reach the basis; the TS entry is no product record
        assert "kinetics record that cites them cannot reach the basis calculations_with_outputs" in message
        assert "no calculation refs" in message and "computed_reaction mode uploads the TS with its logs" in message
        assert "transition state TS" in message and "record is reference tier" not in message


def test_computed_ts_with_an_explicit_upload_true_says_it_too(tmp_path):
    config = _config(tmp_path, upload_mode="computed_ts", artifacts=TCKDBArtifactConfig(upload=True))
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path))
    doc = _ts_doc(tmp_path)
    with mock.patch.object(_logging.logger, "warning") as warning:
        found = _compose_ts(adapter, doc)
    assert len(_ts_warning_lines(warning)) == 1
    assert [w["code"] for w in found].count("ts_artifacts_not_uploaded") == 1


def test_computed_ts_with_an_explicit_false_stays_quiet(tmp_path):
    config = _config(tmp_path, upload_mode="computed_ts", artifacts=TCKDBArtifactConfig(upload=False))
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path))
    doc = _ts_doc(tmp_path)
    with mock.patch.object(_logging.logger, "warning") as warning:
        found = _compose_ts(adapter, doc)
    assert _ts_warning_lines(warning) == []
    assert "ts_artifacts_not_uploaded" not in [w["code"] for w in found]


# --- the reaction bundle reports a log it cannot send, for the species and the transition state ----------

def test_a_computed_reaction_bundle_reports_every_missing_log_of_species_and_ts(tmp_path):
    doc = copy.deepcopy(_reaction_output_doc(with_irc=True))
    records = [*doc["species"], *doc["transition_states"]]
    for record in records:
        record["converged"] = True
        for field in ("opt_log", "freq_log", "sp_log"):
            record[field] = f"calcs/{record['label']}/{field}.out"
    adapter = TCKDBAdapter(_config(tmp_path, upload_mode="computed_reaction", upload=False),
                           project_directory=str(tmp_path))
    warnings = []
    adapter._build_computed_reaction_payload(
        output_doc=doc, reaction_record=doc["reactions"][0], warnings=warnings)
    found = {(w["context"]["label"], w["context"]["calc_role"])
             for w in warnings if w["code"] == "artifact_file_missing"}
    ts_label = doc["transition_states"][0]["label"]
    for role in ("opt", "freq", "sp"):
        assert (ts_label, role) in found, (ts_label, role, sorted(found))
    for species in doc["species"]:
        assert (species["label"], "opt") in found


def test_every_calculation_builder_in_reach_of_a_warning_list_passes_it_on():
    """A calculation's log is read inside ``_build_calc_in_bundle``; a caller that does not hand the list down
    leaves the skipped log out of the sidecar. The behaviour is tested above for the opt, freq, sp and TS roles;
    this holds the other call sites (coarse opt, monatomic sp, rotor scans, path search, IRC) to the same rule."""
    import tckdb_arc.adapter as adapter_module

    tree = ast.parse(Path(adapter_module.__file__).read_text())
    builders = {"_build_calc_in_bundle", "_build_monatomic_primary_sp", "_build_opt_coarse_calc"}
    missing = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef):
            continue
        names = {a.arg for a in function.args.args + function.args.kwonlyargs}
        names |= {n.id for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        if "warnings" not in names:
            continue
        for call in ast.walk(function):
            if (isinstance(call, ast.Call) and getattr(call.func, "attr", "") in builders
                    and "warnings" not in {k.arg for k in call.keywords}):
                missing.append(f"{function.name}:{call.lineno}")
    assert missing == []


def test_the_primary_opt_log_of_a_species_is_reported_when_missing(project):
    _, _, _, sidecar = _submit_species(project, _config(project), _record(opt_log="gone.log"))
    (warning,) = [w for w in sidecar["warnings"] if w["code"] == "artifact_file_missing"]
    assert warning["context"]["calc_role"] == "opt"
