"""Every calculation a record cites for a required role carries its ESS output log.

TCKDB approves a thermo, statmech or kinetics record only when each calculation the record cites for
an energy or a frequency role has an ``output_log`` artifact (evidence label ``calculations_with_outputs``).
The bundle routes attach the logs inline: the calculation's log named by the record, a TS's IRC logs
(one per direction), and nothing for a file that is not on disk.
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


def _build(tmp_path, doc, *, stage=True, artifacts=True):
    if stage:
        for path in _log_paths(doc):
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(LOG_BYTES)
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="logs", upload_mode="computed_reaction", upload=False,
        artifacts=TCKDBArtifactConfig(upload=artifacts, kinds=("output_log",)))
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = TCKDBAdapter(config, project_directory=str(tmp_path)).submit_computed_reaction_from_output(
            output_doc=copy.deepcopy(doc), reaction_record=copy.deepcopy(doc["reactions"][0]))
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload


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


def _has_log(calc):
    return any(a["kind"] == "output_log" for a in calc.get("artifacts") or [])


def test_every_calculation_cited_for_a_logged_role_carries_its_output_log(tmp_path):
    calcs, cited = _calcs_and_citations(_build(tmp_path, _doc()))
    needing = sorted({key for key, role in cited if role in LOGGED_ROLES})
    assert needing, "the record cites no calculation for a logged role"
    assert [key for key in needing if not _has_log(calcs[key])] == []
    assert {"ts_sp", "ts_freq", "r0_sp", "p0_sp"} <= set(needing)


def test_every_calculation_the_reaction_builds_for_a_species_or_the_ts_carries_a_log(tmp_path):
    calcs, _ = _calcs_and_citations(_build(tmp_path, _doc()))
    assert [key for key, calc in calcs.items() if not _has_log(calc)] == []


def test_an_irc_calculation_carries_each_direction_log(tmp_path):
    doc = _doc()
    payload = _build(tmp_path, doc)
    calcs, _ = _calcs_and_citations(payload)
    logs = doc["transition_states"][0]["irc_logs"]
    assert len(logs) == 2
    artifacts = [a for a in calcs["ts_irc"]["artifacts"] if a["kind"] == "output_log"]
    assert [a["filename"] for a in artifacts] == [Path(p).name for p in logs]
    assert all(a["bytes"] == len(LOG_BYTES) for a in artifacts)


def test_a_log_that_is_not_on_disk_is_not_attached(tmp_path):
    doc = _doc()
    for record in doc["species"]:
        record["sp_log"] = "calcs/missing/sp.log"
    for path in _log_paths(doc):
        if "missing" not in path:
            target = tmp_path / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(LOG_BYTES)
    calcs, _ = _calcs_and_citations(_build(tmp_path, doc, stage=False))
    assert not _has_log(calcs["r0_sp"]) and _has_log(calcs["r0_freq"]) and _has_log(calcs["ts_sp"])


def test_no_log_is_attached_when_artifacts_are_off(tmp_path):
    calcs, _ = _calcs_and_citations(_build(tmp_path, _doc(), artifacts=False))
    assert not any(c.get("artifacts") for c in calcs.values())
