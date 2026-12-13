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

from test_adapter import (
    _StubClient,
    _StubResponse,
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

_SPECIES_RESPONSE = {
    "species_entry_id": 7,
    "conformers": [{
        "key": "conf0", "conformer_group_id": 3, "conformer_observation_id": 11,
        "primary_calculation": {"key": "opt", "calculation_id": 100, "type": "opt", "role": "primary"},
        "additional_calculations": [
            {"key": "freq", "calculation_id": 101, "type": "freq", "role": "additional"},
            {"key": "sp", "calculation_id": 102, "type": "sp", "role": "additional"},
        ],
    }],
    "thermo": {"thermo_id": 9},
}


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


def _submit_species(tmp_path, config, record):
    client = _StubClient(response=_StubResponse(_SPECIES_RESPONSE))
    adapter = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: client)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = adapter.submit_computed_species_from_output(
            output_doc=_fake_output_doc(), species_record=record)
    payload = json.loads(outcome.payload_path.read_text())
    sidecar = json.loads(outcome.sidecar_path.read_text())
    return outcome, client, payload, sidecar


def _logs_in(payload):
    conformer = payload["conformers"][0]
    calcs = [conformer["primary_calculation"], *conformer["additional_calculations"]]
    return {c["key"]: [a["filename"] for a in c.get("artifacts", [])] for c in calcs}


# --- the bundle carries the logs by default -------------------------------------------------------

def test_no_artifacts_block_sends_the_output_logs(project):
    _, client, payload, _ = _submit_species(project, _config(project), _record())
    assert _logs_in(payload) == {"opt": ["opt.log"], "freq": ["freq.log"], "sp": ["sp.log"]}
    assert len(client.calls) > 0  # the bundle itself went up


def test_a_block_without_upload_sends_the_output_logs(project):
    config = TCKDBConfig.from_dict({**_BASE, "upload_mode": "computed_species", "artifacts": {"max_size_mb": 50},
                                    "payload_dir": str(project / "payloads"), "project_label": "proj-A"})
    _, _, payload, _ = _submit_species(project, config, _record())
    assert _logs_in(payload) == {"opt": ["opt.log"], "freq": ["freq.log"], "sp": ["sp.log"]}


def test_an_explicit_false_sends_no_log_and_reports_none_missing(project):
    config = _config(project, artifacts=TCKDBArtifactConfig(upload=False))
    _, _, payload, sidecar = _submit_species(project, config, _record(opt_log="gone.log"))
    assert _logs_in(payload) == {"opt": [], "freq": [], "sp": []}
    assert not [w for w in sidecar["warnings"] if w["code"].startswith("artifact_")]


def test_the_default_kinds_are_the_output_log_only(project):
    (project / "opt.in").write_bytes(b"deck")
    record = _record(opt_input="opt.in")
    _, _, payload, _ = _submit_species(project, _config(project), record)
    kinds = {a["kind"] for c in [payload["conformers"][0]["primary_calculation"],
                                 *payload["conformers"][0]["additional_calculations"]]
             for a in c.get("artifacts", [])}
    assert kinds == {"output_log"}


# --- offline: the bundle is written with its logs and nothing is posted --------------------------------

def test_offline_writes_the_bundle_with_its_logs_and_posts_nothing(project):
    outcome, client, payload, sidecar = _submit_species(project, _config(project, upload=False), _record())
    assert outcome.status == "skipped" and sidecar["status"] == "skipped"
    assert client.calls == []
    assert _logs_in(payload) == {"opt": ["opt.log"], "freq": ["freq.log"], "sp": ["sp.log"]}


# --- a log that cannot go up is reported ---------------------------------------------------------------

def test_a_missing_log_is_reported_in_the_sidecar_and_the_log(project, caplog):
    with caplog.at_level(logging.WARNING, logger=_logging.logger.name):
        _, _, payload, sidecar = _submit_species(project, _config(project), _record(freq_log="gone.log"))
    assert _logs_in(payload) == {"opt": ["opt.log"], "freq": [], "sp": ["sp.log"]}
    (warning,) = [w for w in sidecar["warnings"] if w["code"] == "artifact_file_missing"]
    assert warning["context"]["calc_role"] == "freq" and warning["context"]["kind"] == "output_log"
    assert "gone.log" in warning["message"]
    assert "artifact_file_missing" in caplog.text


def test_a_log_over_the_cap_is_reported_in_the_sidecar_and_the_log(project, caplog):
    (project / "sp.log").write_bytes(b"x" * (1024 * 1024 + 1))
    config = _config(project, artifacts=TCKDBArtifactConfig(max_size_mb=1))
    with caplog.at_level(logging.WARNING, logger=_logging.logger.name):
        _, _, payload, sidecar = _submit_species(project, config, _record())
    assert _logs_in(payload) == {"opt": ["opt.log"], "freq": ["freq.log"], "sp": []}
    (warning,) = [w for w in sidecar["warnings"] if w["code"] == "artifact_over_size_cap"]
    assert warning["context"]["calc_role"] == "sp" and warning["context"]["max_size_mb"] == 1
    assert "artifact_over_size_cap" in caplog.text


def test_a_calculation_with_no_recorded_log_adds_no_artifact_warning(project):
    record = _record()
    del record["sp_log"]
    _, _, payload, sidecar = _submit_species(project, _config(project), record)
    assert _logs_in(payload)["sp"] == []
    assert not [w for w in sidecar["warnings"] if w["code"].startswith("artifact_")]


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
    assert "reference tier" in text and "computed_reaction" in text
    for forbidden in ("turn off", "disable", "set upload", "upload: false", "upload=false"):
        assert forbidden not in text
    # every request's sidecar says it, even though the log line is once per adapter
    for found in sidecar_warnings:
        (entry,) = [w for w in found if w["code"] == ArcWarning.TS_ARTIFACTS_NOT_UPLOADED.value]
        assert entry["context"]["source"] == "tckdb_arc_self_check"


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
