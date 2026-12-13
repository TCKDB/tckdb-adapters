"""Every calculation a record cites for a required role carries its ESS output log.

TCKDB approves a thermo, statmech or kinetics record only when each calculation the record cites for
an energy or a frequency role has an ``output_log`` artifact (evidence label ``calculations_with_outputs``).
The bundle routes post the logs after the bundle, to the ``calc_`` refs it returns: the calculation's log
named by the record, a TS's IRC logs (one per direction), and nothing for a file that is not on disk. The
bundle itself carries none.
"""

import copy
import json
import os
import shutil
from pathlib import Path
from unittest import mock

import pytest
import yaml

from _contract import contract_validate
from _bundle_server import BundleServer
from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

FIXTURE = Path(__file__).parent / "fixtures" / "arc_1_3_reactions" / "output.yml"
LOG_BYTES = b" Entering Gaussian System, Link 0=g16\n Gaussian 16:  ES64L-G16RevA.03\n"
#: The roles a record cites that need an output log (thermo and statmech: energy and freq; kinetics: the four).
LOGGED_ROLES = {"sp", "freq", "composite", "reactant_energy", "product_energy", "ts_energy"}


def _doc():
    doc = yaml.safe_load(FIXTURE.read_text())
    for record in (*doc["species"], *doc["transition_states"]):
        for key in ("opt_route", "freq_route", "sp_route"):
            if key in record:
                record[key] = None
        if record.get("irc_log_routes"):
            record["irc_log_routes"] = [None] * len(record["irc_log_routes"])
    return doc


def _log_paths(doc):
    paths = set()
    for record in (*doc["species"], *doc["transition_states"]):
        for key, value in record.items():
            if key in ("opt_log", "freq_log", "sp_log", "coarse_opt_log") and isinstance(value, str):
                paths.add(value)
        paths.update(p for p in record.get("irc_logs") or [] if isinstance(p, str))
    return sorted(paths)


def _build(tmp_path, doc, *, stage=True, artifacts=True, server=None):
    """Submit the reaction bundle to a stub server; returns the payload and the server."""
    if stage:
        for path in _log_paths(doc):
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(LOG_BYTES)
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="logs", upload_mode="computed_reaction", upload=True,
        preflight=False, artifacts=TCKDBArtifactConfig(upload=artifacts, kinds=("output_log",)))
    server = server or BundleServer()
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = TCKDBAdapter(
            config, project_directory=str(tmp_path), client_factory=lambda c, k: server,
        ).submit_computed_reaction_from_output(
            output_doc=copy.deepcopy(doc), reaction_record=copy.deepcopy(doc["reactions"][0]))
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload, server, outcome


def _walk(node, found):
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            _walk(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, found)


def _calcs_and_citations(payload):
    nodes = []
    _walk(payload, nodes)
    calcs = {n["key"]: n for n in nodes if "key" in n and "type" in n and "software_release" in n}
    cited = [(link["calculation_key"], link["role"])
             for n in nodes for link in (n.get("source_calculations") or []) if isinstance(link, dict)]
    return calcs, cited


def _posted(server):
    """Calculation keys that were posted an output log after the bundle."""
    return {ref.removeprefix("calc_") for ref in server.posted()}


def _inline(payload):
    """Calculation keys whose output log travels in the bundle."""
    calcs, _ = _calcs_and_citations(payload)
    return {key for key, calc in calcs.items() if any(a["kind"] == "output_log" for a in calc.get("artifacts") or [])}


def _logged(server, payload):
    """Calculation keys that were sent an output log, inline or after the bundle."""
    return _posted(server) | _inline(payload)


def test_only_the_freq_logs_travel_in_the_bundle_and_every_other_log_is_posted(tmp_path):
    payload, server, outcome = _build(tmp_path, _doc())
    calcs, _ = _calcs_and_citations(payload)
    freq_keys = {key for key, calc in calcs.items() if calc["type"] == "freq"}
    assert freq_keys == {"r0_freq", "r1_freq", "p0_freq", "p1_freq", "ts_freq"}
    # a freq calculation carries its log inline and is posted nothing; no other calculation carries a log
    assert _inline(payload) == freq_keys
    assert not any(a for key, calc in calcs.items() if key not in freq_keys for a in calc.get("artifacts") or [])
    assert not freq_keys & _posted(server)
    assert _posted(server) == set(calcs) - freq_keys
    (bundle,) = server.bundle_calls()
    assert bundle["path"] == "/uploads/computed-reaction"
    assert [o.status for o in outcome.artifact_outcomes].count("uploaded") == len(outcome.artifact_outcomes)


def test_every_calculation_cited_for_a_logged_role_is_sent_its_output_log(tmp_path):
    payload, server, _ = _build(tmp_path, _doc())
    calcs, cited = _calcs_and_citations(payload)
    needing = sorted({key for key, role in cited if role in LOGGED_ROLES})
    assert needing, "the record cites no calculation for a logged role"
    assert [key for key in needing if key not in _logged(server, payload)] == []
    assert {"ts_sp", "ts_freq", "r0_sp", "p0_sp"} <= set(needing)


def test_an_irc_calculation_is_sent_each_direction_log(tmp_path):
    doc = _doc()
    _, server, _ = _build(tmp_path, doc)
    logs = doc["transition_states"][0]["irc_logs"]
    assert len(logs) == 2
    assert server.posted()["calc_ts_irc"] == [Path(p).name for p in logs]
    (call,) = [c for c in server.artifact_calls() if c["path"] == "/calculations/calc_ts_irc/artifacts"]
    assert all(a["bytes"] == len(LOG_BYTES) for a in call["json"]["artifacts"])


def test_a_log_that_is_not_on_disk_is_not_posted(tmp_path):
    doc = _doc()
    for record in doc["species"]:
        record["sp_log"] = "calcs/missing/sp.log"
    for path in _log_paths(doc):
        if "missing" not in path:
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(LOG_BYTES)
    payload, server, outcome = _build(tmp_path, doc, stage=False)
    logged = _logged(server, payload)
    assert "r0_sp" not in logged and "r0_freq" in logged and "ts_sp" in logged
    codes = [w["code"] for w in outcome.warnings]
    assert "artifact_file_missing" in codes
    # the file named but absent is that finding's case, not "no log recorded"
    assert not [w for w in outcome.warnings
                if w["code"] == "required_role_log_not_recorded" and w["context"]["calculation_key"] == "r0_sp"]


def test_no_log_is_posted_when_artifacts_are_off(tmp_path):
    _, server, outcome = _build(tmp_path, _doc(), artifacts=False)
    assert server.artifact_calls() == [] and outcome.artifact_outcomes == []


# --- a calculation cited for an energy or frequency role with no log recorded ------------------------------

def _required_findings(outcome):
    return {w["context"]["calculation_key"]: w for w in outcome.warnings if w["code"] == "required_role_log_not_recorded"}


def test_a_complete_reaction_run_reports_no_missing_required_log(tmp_path):
    _, _, outcome = _build(tmp_path, _doc())
    assert _required_findings(outcome) == {}


def test_the_ts_and_reactant_energies_with_no_recorded_log_are_reported_with_their_roles(tmp_path):
    doc = _doc()
    for record in (*doc["species"], *doc["transition_states"]):
        if record["label"] in ("TS0", "CH4"):
            record["sp_log"] = None
    payload, server, outcome = _build(tmp_path, doc)
    found = _required_findings(outcome)
    assert set(found) == {"ts_sp", "r0_sp"}, sorted(found)
    assert "reactant_energy" in found["r0_sp"]["context"]["roles"]
    assert "ts_energy" in found["ts_sp"]["context"]["roles"]
    assert "kinetics:ts_energy" in found["ts_sp"]["context"]["cited_by"]
    assert not {"ts_sp"} & _logged(server, payload)  # nothing is posted that ARC did not record
    assert all(w["context"]["source"] == "tckdb_arc_self_check" for w in found.values())


def test_a_calculation_that_no_record_cites_for_a_required_role_is_never_reported(tmp_path):
    """The IRC, the coarse opt, a scan or an alternative are not cited for an energy or frequency role."""
    doc = _doc()
    for path in doc["transition_states"][0]["irc_logs"]:  # the IRC logs ARC names are not on disk
        assert not (tmp_path / path).exists()
    payload, server, outcome = _build(tmp_path, doc, stage=False)  # nothing staged: every log is missing
    calcs, cited = _calcs_and_citations(payload)
    needing = {key for key, role in cited if role in LOGGED_ROLES}
    assert "ts_irc" in calcs and "ts_irc" not in needing
    # every log is absent from disk, so the required-role calculations are reported by artifact_file_missing
    # and the IRC calculation (cited for no energy or frequency role) never gets the required-role finding
    assert "ts_irc" not in _required_findings(outcome)
    assert set(_required_findings(outcome)) <= needing


def test_nothing_is_reported_for_a_required_role_when_artifacts_are_off(tmp_path):
    doc = _doc()
    doc["transition_states"][0]["sp_log"] = None
    _, _, outcome = _build(tmp_path, doc, artifacts=False)
    assert _required_findings(outcome) == {}


def test_the_size_cap_applies_to_an_inline_freq_log(tmp_path):
    doc = _doc()
    big = doc["transition_states"][0]["freq_log"]
    payload, server, outcome = _build(tmp_path, doc)  # stages the logs
    (tmp_path / big).write_bytes(b"x" * (2 * 1024 * 1024))
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads2"),
        api_key_env="X_TCKDB_API_KEY", project_label="logs", upload_mode="computed_reaction", upload=True,
        preflight=False, artifacts=TCKDBArtifactConfig(upload=True, kinds=("output_log",), max_size_mb=1))
    server = BundleServer()
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: server
                               ).submit_computed_reaction_from_output(
            output_doc=copy.deepcopy(doc), reaction_record=copy.deepcopy(doc["reactions"][0]))
    payload = json.loads(outcome.payload_path.read_text())
    assert "ts_freq" not in _inline(payload)
    (finding,) = [w for w in outcome.warnings if w["code"] == "artifact_over_size_cap"]
    assert finding["context"]["calc_role"] == "freq" and finding["context"]["bytes"] == 2 * 1024 * 1024
    assert "ts_freq" not in _required_findings(outcome)  # named and over the cap: that finding is the report
