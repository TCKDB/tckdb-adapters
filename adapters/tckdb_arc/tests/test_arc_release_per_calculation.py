"""Each calculation carries the ARC that ran its job (``job_arc_releases``), never the one that wrote output.yml.

The document is the complete reaction of ``fixtures/arc_1_4_qchem_spin``. Its jobs are given the two ARC
commits of a run that was restarted under newer code; the header holds the newer one.
"""

from pathlib import Path

import pytest
import yaml

from _contract import ROUTE_SCHEMAS, contract_validate  # noqa: F401  (the conftest hook validates every build)
from tckdb_arc.adapter import TCKDBAdapter, _calculations_of
from tckdb_arc.config import TCKDBConfig
from tckdb_arc.label_commits_cli import document_logs
from tckdb_arc.levels import _ADAPTIVE_LEVELS_KEY
from tckdb_arc.path_search import _job_logs
from tckdb_arc.provenance import _arc_release_of_logs
from test_adapter import _fake_output_doc, _full_record
from test_arc_schema_1_3_levels import _project, _record, _species_payload

FIXTURE = Path(__file__).parent / "fixtures" / "arc_1_4_qchem_spin" / "output.yml"
OLD = {"arc_version": "1.1.0", "arc_git_commit": "a" * 40}
NEW = {"arc_version": "1.1.0", "arc_git_commit": "b" * 40}
OLD_REF = {"name": "ARC", "version": "1.1.0", "git_commit": "a" * 40}
NEW_REF = {"name": "ARC", "version": "1.1.0", "git_commit": "b" * 40}
B3LYP, CCSDT = {"method": "b3lyp", "basis": "def2tzvp"}, {"method": "ccsd(t)-f12", "basis": "cc-pvtz-f12"}
CODE = "calculation_arc_release_not_stated"
#: The commit's letter of each calculation: the reactant CH3OH, H and the product H2 ran before the restart.
EXPECTED = {
    **dict.fromkeys(["r0_opt", "r0_opt_coarse", "r0_freq", "r0_sp", "r0_scan_rotor_0", "r1_sp",
                     "p1_opt", "p1_opt_coarse", "p1_freq", "p1_sp"], "a"),
    **dict.fromkeys(["p0_opt", "p0_opt_coarse", "p0_freq", "p0_sp", "p0_scan_rotor_0",
                     "ts_opt", "ts_freq", "ts_sp", "ts_irc"], "b"),
}


@pytest.fixture
def document():
    doc = yaml.safe_load(FIXTURE.read_text())
    doc.update(NEW)
    # ARC numbers jobs in the order it makes them: the restart came before job a5000.
    doc["job_arc_releases"] = {
        log: OLD if int(Path(log).parent.name.rpartition("_a")[2]) < 5000 else NEW for log in document_logs(doc)}
    return doc


def _adapter(tmp_path):
    return TCKDBAdapter(TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_NO_SUCH_API_KEY", project_label="releases", upload=False, preflight=False),
        project_directory=str(tmp_path))


def _reaction(tmp_path, doc):
    outcome = _adapter(tmp_path).submit_computed_reaction_from_output(
        output_doc=doc, reaction_record=doc["reactions"][0])
    payload = yaml.safe_load(outcome.payload_path.read_text())
    releases = {calc["key"]: calc.get("workflow_tool_release") for calc in _calculations_of(payload)}
    return payload, releases, [w for w in outcome.warnings if w["code"] == CODE]


def test_each_calculation_of_a_restarted_run_carries_the_arc_that_ran_it(tmp_path, document):
    payload, releases, warnings = _reaction(tmp_path, document)
    assert {key: release["git_commit"][0] for key, release in releases.items()} == EXPECTED
    assert set(EXPECTED.values()) == {"a", "b"}
    assert all(release in (OLD_REF, NEW_REF) for release in releases.values())
    assert warnings == []
    # The bundle, and what ARC looked up when it wrote the document, keep the writing run's ARC.
    assert payload["workflow_tool_release"] == NEW_REF


def test_an_unknown_arc_is_omitted_and_reported_never_filled_from_the_header(tmp_path, document):
    opt_log = document["species"][0]["opt_log"]
    document["job_arc_releases"][opt_log] = None
    payload, releases, [warning] = _reaction(tmp_path, document)
    unstated = [key for key, release in releases.items() if release is None]
    assert unstated == ["r0_opt"]
    assert warning["context"]["calculations"] == unstated
    assert warning["context"]["action"] == "workflow_tool_release_omitted"
    assert payload["workflow_tool_release"] == NEW_REF


def test_a_document_without_the_key_states_no_arc_on_any_calculation(tmp_path, document):
    del document["job_arc_releases"]
    payload, releases, [warning] = _reaction(tmp_path, document)
    assert set(releases.values()) == {None}
    assert set(warning["context"]["calculations"]) == set(releases)
    assert payload["workflow_tool_release"] == NEW_REF


def test_the_freq_scale_factor_keeps_the_arc_that_wrote_the_document(tmp_path):
    """ARC looks the factor up in its own table when it writes the output, whichever ARC ran the freq job."""
    doc = _fake_output_doc()
    record = {**_full_record(), "freq_log": "calcs/Species/X/freq_a2/output.out"}
    doc.update(NEW, freq_scale_factor=0.99, freq_scale_factor_source="J. Chem. Theory Comput. 2010, 6, 2872",
               freq_level={"method": "wb97xd", "basis": "def2-tzvp", "software": "gaussian"},
               job_arc_releases={record["freq_log"]: OLD})
    outcome = _adapter(tmp_path).submit_computed_species_from_output(output_doc=doc, species_record=record)
    payload = yaml.safe_load(outcome.payload_path.read_text())
    assert payload["statmech"]["freq_scale_factor"]["workflow_tool_release"] == NEW_REF
    freq = [calc for calc in _calculations_of(payload) if calc["type"] == "freq"]
    assert [calc["workflow_tool_release"] for calc in freq] == [OLD_REF]


@pytest.mark.parametrize("role,record,expected", [
    ("opt", {"opt_log": "old"}, OLD_REF),
    ("opt_coarse", {"coarse_opt_log": "old", "opt_log": "new"}, OLD_REF),
    ("opt", {"composite_log": "old"}, OLD_REF),
    ("freq", {"freq_log": "new", "opt_log": "old"}, NEW_REF),
    ("freq", {"opt_log": "old"}, None),
    ("sp", {"sp_log": "new", "opt_log": "old"}, NEW_REF),
    ("sp", {"sp_log": None, "opt_log": "old", "levels": {"opt": B3LYP}}, OLD_REF),
    ("sp", {"sp_log": None, "opt_log": "old", "levels": {"opt": B3LYP, "sp": B3LYP}}, OLD_REF),
    ("sp", {"sp_log": None, "opt_log": "old", "levels": {"opt": B3LYP, "sp": CCSDT}}, None),
    ("sp", {"sp_log": None, "composite_log": "old", "levels": {"composite": {"method": "cbs-qb3"}}}, OLD_REF),
    ("sp", {"sp_log": None, "opt_log": "old"}, None),
    ("irc", {"irc_logs": ["old", "old2"]}, OLD_REF),
    ("irc", {"irc_logs": ["old", "new"]}, None),
    ("irc", {"irc_logs": ["old", "unknown"]}, None),
    ("irc", {"irc_logs": []}, None),
    ("ts_guess", {"chosen_ts_method": "orca_neb", "neb_log": "old"}, OLD_REF),
    ("ts_guess", {"chosen_ts_method": "xtb_gsm", "gsm_log": "new"}, NEW_REF),
])
def test_the_arc_of_a_calculation_is_that_of_the_job_it_was_read_from(role, record, expected):
    doc = {**NEW, "job_arc_releases": {"old": OLD, "old2": OLD, "new": NEW, "unknown": None}}
    assert _arc_release_of_logs(doc, _job_logs(doc, role, record)) == expected


@pytest.mark.parametrize("header,expected", [
    ({"opt_level": B3LYP, "sp_level": B3LYP}, OLD_REF),
    ({"opt_level": B3LYP, "sp_level": None}, OLD_REF),
    ({"opt_level": B3LYP, "sp_level": CCSDT}, None),
    ({"opt_level": B3LYP, "sp_level": None, _ADAPTIVE_LEVELS_KEY: {"named": ["sp"]}}, None),
])
def test_before_1_3_the_header_levels_say_whether_an_sp_is_reused(header, expected):
    """An sp at a level of its own ran a job whose log is not recorded; the opt job's ARC is not its ARC."""
    doc = {**header, "job_arc_releases": {"old": OLD}}
    assert _arc_release_of_logs(doc, _job_logs(doc, "sp", {"sp_log": None, "opt_log": "old"})) == expected


def test_a_scan_is_looked_up_by_its_own_log():
    doc = {"job_arc_releases": {"scan": OLD, "opt": NEW}}
    assert _arc_release_of_logs(doc, _job_logs(doc, "scan", {"opt_log": "opt"}, "scan")) == OLD_REF


def test_a_release_without_a_commit_states_the_version_only():
    doc = {"job_arc_releases": {"opt": {"arc_version": "1.1.0", "arc_git_commit": None}}}
    assert _arc_release_of_logs(doc, ["opt"]) == {"name": "ARC", "version": "1.1.0"}


def test_a_screened_conformer_carries_the_arc_of_its_own_jobs(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    sp_level = {"method": "ccsd(t)-f12", "basis": "cc-pvtz-f12"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "molpro"}

    def conformer_releases():
        payload = _species_payload(_adapter(tmp_path), doc, "nC3H7")
        [alt] = [c for c in payload["conformers"] if c["key"].startswith("alt")]
        return [calc.get("workflow_tool_release") for calc in _calculations_of(alt)]

    assert conformer_releases() == [None, None]
    count = len(record["conformers"])
    record["conformer_arc_releases"] = [OLD] * count
    record["conformer_energy_arc_releases"] = [NEW] * count
    assert conformer_releases() == [OLD_REF, NEW_REF]
    record["conformer_energy_arc_releases"] = [None] * count
    assert conformer_releases() == [OLD_REF, None]
