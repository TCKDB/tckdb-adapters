"""PySCF provenance from output.yml 1.4: the program and its version, the native log, the hand-over file.

ARC runs a PySCF job in-core and writes an ``output.yml`` for it beside PySCF's own ``pyscf.log``; the project
document's ``<job>_log`` fields point at that ``output.yml``. Output 1.4 (ARC PR #1059) states ``ess_software.<job>``
as ``pyscf``, the version in ``ess_versions``, and the ``pyscf.log`` in ``ess_native_logs`` (``conformer_ess_native_log``
for the screened conformers). What the adapter sends:

* ``software_release`` ``{name: pyscf, version: 2.13.1}`` (the banner ``PySCF 2.13.1``; no GPU information). A document
  before 1.4 states ``yaml`` for such a job and nothing else, and is sent as it states it (upgrade it with
  ``tckdb-arc-upgrade-output`` to deposit the program); no program is inferred from a level;
* a ``<job>_log`` that is a hand-over ``output.yml`` (PySCF, ASE, TorchANI, whatever the program) as an ``ancillary``
  artifact, never as the ``output_log`` (TCKDB takes ``.log``, ``.out`` and ``.orca`` names for it, parses nothing
  ancillary, and the energies are kJ/mol), inline or posted;
* the ``pyscf.log`` ARC records beside it as the ``output_log``, sent like any other program's log (TCKDB 0.216
  recognises the banner ``PySCF version``): a freq calculation's inline in the bundle, the others posted after it; a
  log without that banner (a traceback written before it) is sent as ``ancillary`` instead;
* with no native log beside the file (a null or missing entry, a document before 1.4, the coarse stage of an
  optimization): no ``output_log`` and the finding ``native_program_log_not_recorded``; nothing in the payload says that
  no log was produced.

For any program whose own log is the ``<job>_log``, ``ess_native_logs`` has no entry (``arc/output.py``
``_get_ess_native_logs``: "A program's own log names none and contributes no key"), so a Gaussian, ORCA, Q-Chem or
Molpro calculation is sent as before.

Fixtures: ``fixtures/arc_1_4_pyscf`` and ``fixtures/arc_1_3_pyscf`` (see their README).
"""

import copy
import json
import os
from pathlib import Path
from unittest import mock

import jsonschema
import pytest
import yaml

from _bundle_server import BundleServer
from _contract import contract_validate
from test_arc_schema_1_3_levels import _calcs, _project, _record, _species_payload
from tckdb_arc import native_logs
from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_arc.sweep import _sweep_artifacts_for_species
from tckdb_schemas.workflows.computed_species_upload import ComputedSpeciesUploadRequest

NO_NATIVE_LOG = "native_program_log_not_recorded"
H2O_OUTPUT_YML = {"opt": "opt_a101", "freq": "freq_a102", "sp": "sp_a103"}


def _submit(tmp_path, doc, label, *, kinds=("output_log",), artifacts=True):
    """Submit one species bundle to a stub server; ``(payload, server, outcome)``."""
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="pyscf", upload_mode="computed_species", upload=True,
        preflight=False, artifacts=TCKDBArtifactConfig(upload=artifacts, kinds=tuple(kinds)))
    server = BundleServer()
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = TCKDBAdapter(
            config, project_directory=str(tmp_path), client_factory=lambda c, k: server,
        ).submit_computed_species_from_output(
            output_doc=copy.deepcopy(doc), species_record=copy.deepcopy(_record(doc, label)))
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedSpeciesUploadRequest, payload)
    return payload, server, outcome


def _wire(server):
    """Calculation key -> the ``(kind, filename)`` of every file posted to it, in order."""
    out = {}
    for call in server.artifact_calls():
        key = call["path"].split("/")[2].removeprefix("calc_")
        out.setdefault(key, []).extend((a["kind"], a["filename"]) for a in call["json"]["artifacts"])
    return out


def _inline(payload):
    """Calculation key -> the ``(kind, filename)`` of the files that travel in the bundle."""
    return {key: [(a["kind"], a["filename"]) for a in calc.get("artifacts") or []]
            for key, calc in _every_calc(payload).items() if calc.get("artifacts")}


def _every_calc(payload):
    block = payload["conformers"]
    out = {}
    for conformer in block:
        for calc in [conformer["primary_calculation"], *conformer["additional_calculations"]]:
            out[calc["key"]] = calc
    return out


def _findings(outcome, code=NO_NATIVE_LOG):
    """The findings of the selected conformer's own jobs (the screened conformers' and the coarse stage's are apart)."""
    return [w for w in outcome.warnings
            if w["code"] == code and ".conf_opt." not in w["field"] and ".opt_coarse." not in w["field"]]


def _coarse_findings(outcome):
    return [w for w in outcome.warnings if w["code"] == NO_NATIVE_LOG and ".opt_coarse." in w["field"]]


def _conformer_findings(outcome):
    return [w for w in outcome.warnings if w["code"] == NO_NATIVE_LOG and ".conf_opt." in w["field"]]


def _same_bytes(path_a, path_b):
    return Path(path_a).read_bytes() == Path(path_b).read_bytes()


# ---------------------------------------------------------------- the program and its version

def test_a_1_4_pyscf_calculation_is_sent_as_pyscf_with_the_version_the_banner_states(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    calcs = _calcs(_species_payload(TCKDBAdapter(_config(tmp_path), project_directory=str(tmp_path)), doc, "H2O"))
    assert {key: calcs[key]["software_release"] for key in ("opt", "freq", "sp")} == {
        key: {"name": "pyscf", "version": "2.13.1"} for key in ("opt", "freq", "sp")}
    assert "gpu" not in json.dumps({key: calc["software_release"] for key, calc in calcs.items()}).lower()


def test_the_banner_splits_into_the_version_alone():
    from tckdb_arc.core_aliases import _split_ess_version_banner
    assert _split_ess_version_banner("pyscf", "PySCF 2.13.1") == {"version": "2.13.1"}


def test_a_pyscf_job_with_no_stated_version_is_sent_with_none(tmp_path):
    """OH's jobs state a program but no ``ess_versions`` entry of their own in a document with none: no version is guessed."""
    doc = _project(tmp_path, "arc_1_4_pyscf")
    _record(doc, "OH")["ess_versions"] = None
    calcs = _calcs(_species_payload(TCKDBAdapter(_config(tmp_path), project_directory=str(tmp_path)), doc, "OH"))
    assert calcs["opt"]["software_release"] == {"name": "pyscf"}


def test_a_document_before_1_4_is_sent_as_it_states_the_program(tmp_path):
    """Before 1.4 ARC records ``yaml`` for a PySCF job (and for ASE and TorchANI): no program is inferred from a level."""
    doc = _project(tmp_path, "arc_1_3_pyscf")
    assert _record(doc, "H2O")["ess_software"] == {"opt": "yaml", "freq": "yaml", "sp": "yaml"}
    assert doc["opt_level"]["software"] == "pyscf"
    calcs = _calcs(_species_payload(TCKDBAdapter(_config(tmp_path), project_directory=str(tmp_path)), doc, "H2O"))
    assert {key: calcs[key]["software_release"] for key in ("opt", "freq", "sp")} == {
        key: {"name": "yaml"} for key in ("opt", "freq", "sp")}


def test_a_1_4_document_keeps_a_recorded_yaml(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    record = _record(doc, "OH")
    record["ess_software"] = {"opt": "yaml", "freq": "yaml", "sp": "yaml"}
    record["ess_versions"] = None
    calcs = _calcs(_species_payload(TCKDBAdapter(_config(tmp_path), project_directory=str(tmp_path)), doc, "OH"))
    assert {calcs[key]["software_release"]["name"] for key in ("opt", "freq", "sp")} == {"yaml"}


# ---------------------------------------------------------------- the artifacts of a 1.4 document

def test_the_native_log_is_the_output_log_and_the_output_yml_is_ancillary(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    record = _record(doc, "H2O")
    # TCKDB recognises a PySCF log (tckdb-schemas 0.216: banner "PySCF version"), so the freq calculation's native
    # log travels in the bundle like any other program's, and every other calculation's is posted after it
    assert _inline(payload) == {"freq": [("output_log", "pyscf.log")]}
    wire = _wire(server)
    assert wire["opt"] == [("output_log", "pyscf.log"), ("ancillary", "output.yml")]
    assert wire["sp"] == [("output_log", "pyscf.log"), ("ancillary", "output.yml")]
    assert wire["freq"] == [("ancillary", "output.yml")]
    # never the output.yml as an output_log, in any calculation
    sent = [(kind, name) for files in (*wire.values(), *_inline(payload).values()) for kind, name in files]
    assert ("output_log", "output.yml") not in sent and ("output_log", "output.yml.log") not in sent
    # the files are the ones the record names: the pyscf.log beside each job's output.yml
    for job, folder in H2O_OUTPUT_YML.items():
        assert record[f"{job}_log"] == f"calcs/Species/H2O/{folder}/output.yml"
        assert record["ess_native_logs"][job] == f"calcs/Species/H2O/{folder}/pyscf.log"
    assert not _findings(outcome)
    assert all(o.status == "uploaded" for o in outcome.artifact_outcomes)


def test_a_yml_input_deck_is_posted_as_ancillary_never_as_input_or_inline(tmp_path):
    """ARC 1.4 records a PySCF job's ``input.yml`` as its ``<job>_input``; TCKDB's ``input`` kind takes .gjf and .in only."""
    doc = _project(tmp_path, "arc_1_4_pyscf")
    record = _record(doc, "H2O")
    assert record["opt_input"] == "calcs/Species/H2O/opt_a101/input.yml"
    # the bundle validates (an inline .yml input would fail the request's own check), and carries no .yml
    payload, server, outcome = _submit(tmp_path, doc, "H2O", kinds=("output_log", "input"))
    wire = _wire(server)
    assert _inline(payload) == {"freq": [("output_log", "pyscf.log")]}
    for key in ("opt", "sp"):
        assert wire[key] == [("output_log", "pyscf.log"), ("ancillary", "output.yml"), ("ancillary", "input.yml")]
    assert wire["freq"] == [("ancillary", "output.yml"), ("ancillary", "input.yml")]
    sent = [pair for files in wire.values() for pair in files]
    assert not [pair for pair in sent if pair[0] == "input"]
    assert all(o.status == "uploaded" for o in outcome.artifact_outcomes)
    assert not _findings(outcome)
    # the file is the one the record names
    assert _same_bytes(tmp_path / record["opt_input"], tmp_path / "calcs/Species/H2O/opt_a101/input.yml")


def test_a_gaussian_gjf_input_deck_is_still_an_input(tmp_path):
    doc = _gaussian(_project(tmp_path, "arc_1_4_pyscf"))
    record = _record(doc, "H2O")
    for job in ("opt", "freq", "sp"):
        record[f"{job}_input"] = f"calcs/Species/H2O/{job}/input.gjf"
        for name in ("output.log", "input.gjf"):
            path = tmp_path / f"calcs/Species/H2O/{job}/{name}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(" Entering Gaussian System\n")
    payload, server, outcome = _submit(tmp_path, doc, "H2O", kinds=("output_log", "input"))
    assert _inline(payload)["freq"] == [("output_log", "output.log"), ("input", "input.gjf")]
    assert _inline(payload)["opt"] == [("input", "input.gjf")]
    assert _wire(server) == {"opt": [("output_log", "output.log")], "sp": [("output_log", "output.log")]}
    assert not any(kind == "ancillary" for files in _wire(server).values() for kind, _ in files)


def test_the_artifact_bytes_are_the_native_log_and_the_hand_over_file(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    adapter = TCKDBAdapter(_config(tmp_path, upload_artifacts=True), project_directory=str(tmp_path))
    record = _record(doc, "H2O")
    with adapter._collecting_artifacts() as collector:
        _species_payload(adapter, doc, "H2O")
    by_calc = {}
    for item in collector.items:
        by_calc.setdefault(item.calculation_key, []).append((item.kind, item.path))
    folder = tmp_path / "calcs/Species/H2O"
    assert by_calc["opt"] == [("output_log", folder / "opt_a101/pyscf.log"), ("ancillary", folder / "opt_a101/output.yml")]
    assert by_calc["sp"] == [("output_log", folder / "sp_a103/pyscf.log"), ("ancillary", folder / "sp_a103/output.yml")]
    # a freq calculation's native log travels in the bundle (it is not planned), its hand-over file is posted
    assert by_calc["freq"] == [("ancillary", folder / "freq_a102/output.yml")]
    assert collector.inline_logged == {"freq"}
    assert record["ess_native_logs"]["opt"] == "calcs/Species/H2O/opt_a101/pyscf.log"


def test_ancillary_follows_the_output_log_kind_and_is_off_with_artifacts_off(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    _, server, _ = _submit(tmp_path, doc, "H2O", kinds=("input",))
    # no output_log asked for: no log, no hand-over file; the .yml deck is the one thing sent, as ancillary
    assert _wire(server) == {key: [("ancillary", "input.yml")] for key in ("opt", "freq", "sp")}
    _, server, outcome = _submit(tmp_path / "off", _project(tmp_path / "off", "arc_1_4_pyscf"), "H2O", artifacts=False)
    assert server.artifact_calls() == [] and outcome.artifact_outcomes == []
    assert not _findings(outcome)


# ---------------------------------------------------------------- no native log

def test_a_null_native_log_gives_no_output_log_and_the_finding(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    assert _record(doc, "OH")["ess_native_logs"] is None
    payload, server, outcome = _submit(tmp_path, doc, "OH")
    # the output.yml of each job is still sent, as ancillary
    assert _wire(server) == {"opt": [("ancillary", "output.yml")], "freq": [("ancillary", "output.yml")],
                             "sp": [("ancillary", "output.yml")]}
    assert _inline(payload) == {}
    found = _findings(outcome)
    assert sorted(w["field"] for w in found) == ["calculation.freq.artifacts", "calculation.opt.artifacts",
                                                 "calculation.sp.artifacts"]
    assert all(w["context"]["action"] == "log_not_sent" and w["context"]["program"] == "pyscf" for w in found)
    assert "ancillary" in found[0]["message"] and "null" in found[0]["message"]
    # the finding says it: the required-role report does not say it again
    assert not _findings(outcome, "required_role_log_not_recorded")
    # nothing in the payload says that no log was produced
    text = json.dumps(payload).lower()
    assert "not_produced" not in text and "no_log" not in text and "native" not in text


def test_a_job_missing_from_the_native_log_mapping_gets_the_finding_for_that_job_alone(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    del _record(doc, "H2O")["ess_native_logs"]["sp"]
    _, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _wire(server)["sp"] == [("ancillary", "output.yml")]
    assert _wire(server)["opt"][0] == ("output_log", "pyscf.log")
    (found,) = _findings(outcome)
    assert found["field"] == "calculation.sp.artifacts" and "no ess_native_logs entry for the sp job" in found["message"]


def test_the_coarse_stage_does_not_take_the_fine_stages_native_log(tmp_path):
    """ARC records one native log per job type, the fine optimization's, in another folder than the coarse stage's."""
    doc = _project(tmp_path, "arc_1_4_pyscf")
    record = _record(doc, "H2O")
    assert record["coarse_opt_log"] == "calcs/Species/H2O/opt_a104/output.yml"
    assert record["ess_native_logs"]["opt"] == "calcs/Species/H2O/opt_a101/pyscf.log"
    assert (tmp_path / "calcs/Species/H2O/opt_a104/pyscf.log").is_file()    # a log is there; ARC states none for the stage
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert "opt_coarse" in _every_calc(payload)
    wire = _wire(server)
    assert wire["opt_coarse"] == [("ancillary", "output.yml")]
    assert wire["opt"] == [("output_log", "pyscf.log"), ("ancillary", "output.yml")]
    (found,) = _coarse_findings(outcome)
    assert "coarse-stage opt" in found["message"] and "not beside this stage's output.yml" in found["message"]
    assert "calcs/Species/H2O/opt_a101/pyscf.log" in found["message"]
    assert found["context"]["program"] == "pyscf" and found["field"] == "calculation.opt_coarse.artifacts"


def test_the_finding_advises_the_upgrader_only_where_a_native_log_can_be_there(tmp_path):
    """The upgrader adds a PySCF job's native log; an ASE or TorchANI job writes none."""
    doc = _project(tmp_path, "arc_1_3_pyscf")             # program ``yaml``, no ess_native_logs key
    _, _, outcome = _submit(tmp_path, doc, "H2O")
    messages = " ".join(w["message"] for w in _findings(outcome))
    assert "a PySCF job's native log is added by upgrading a 1.3 document with tckdb-arc-upgrade-output" in messages
    assert "an ASE or TorchANI job writes none" in messages
    # a 1.4 document that states a ``yaml`` job (ASE, TorchANI): there is no native log to find
    doc = _project(tmp_path / "ase", "arc_1_4_pyscf")
    record = _record(doc, "OH")
    record["ess_software"] = {"opt": "yaml", "freq": "yaml", "sp": "yaml"}
    record["ess_versions"] = None
    _, _, outcome = _submit(tmp_path / "ase", doc, "OH")
    messages = [w["message"] for w in _findings(outcome)]
    assert messages and all("an ASE or TorchANI job writes no native log" in m and "upgrad" not in m for m in messages)
    # a PySCF job states none of that
    doc = _project(tmp_path / "py", "arc_1_4_pyscf")
    _, _, outcome = _submit(tmp_path / "py", doc, "OH")
    assert all("ASE" not in w["message"] and "upgrad" not in w["message"] for w in _findings(outcome))


def test_a_native_log_is_taken_only_from_beside_its_hand_over_file():
    assert native_logs.beside("c/opt_a1/pyscf.log", "c/opt_a1/output.yml")
    assert not native_logs.beside("c/opt_a1/pyscf.log", "c/opt_a0/output.yml")
    routed = native_logs.route_files([("output_log", "c/opt_a0/output.yml")], "c/opt_a1/pyscf.log")
    assert routed.sources == [("ancillary", "c/opt_a0/output.yml")]
    assert routed.native_log_missing and routed.elsewhere == "c/opt_a1/pyscf.log"
    routed = native_logs.route_files([("output_log", "c/opt_a1/output.yml")], "c/opt_a1/pyscf.log")
    assert routed.sources == [("output_log", "c/opt_a1/pyscf.log"), ("ancillary", "c/opt_a1/output.yml")]
    assert not routed.native_log_missing and routed.elsewhere is None


def test_every_pyscf_job_of_a_document_before_1_4_has_no_native_log(tmp_path):
    doc = _project(tmp_path, "arc_1_3_pyscf")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _wire(server) == {key: [("ancillary", "output.yml")] for key in ("opt", "opt_coarse", "freq", "sp")}
    assert _inline(payload) == {}
    found = _findings(outcome)
    assert sorted(w["field"] for w in found) == [
        "calculation.freq.artifacts", "calculation.opt.artifacts", "calculation.sp.artifacts"]
    assert len(_coarse_findings(outcome)) == 1
    assert all("older than 1.4" in w["message"] for w in found)
    assert all(c["software_release"] == {"name": "yaml"} for c in _every_calc(payload).values())
    assert {w["context"]["program"] for w in found} == {"yaml"}


def test_a_native_log_that_is_not_on_disk_has_its_own_finding(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    (tmp_path / "calcs/Species/H2O/opt_a101/pyscf.log").unlink()
    _, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _wire(server)["opt"] == [("ancillary", "output.yml")]
    assert [w["code"] for w in outcome.warnings if w["code"] == "artifact_file_missing"] == ["artifact_file_missing"]
    assert not _findings(outcome)                       # named but absent is that finding's case


# ---------------------------------------------------------------- screened conformers

def test_a_pyscf_conformer_is_sent_its_native_log_and_a_null_entry_is_reported(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    record = _record(doc, "H2O")
    assert record["conformer_ess_native_log"] == ["calcs/Species/H2O/conf_opt_a100/pyscf.log", None, None]
    assert record["conformer_ess_software"] == ["pyscf", "pyscf", None]
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    alts = {key: calc for key, calc in _every_calc(payload).items() if key.startswith("alt")}
    assert sorted(alts) == ["alt0_opt", "alt1_opt"]            # the third conformer names no program: not filed
    assert all(calc["software_release"] == {"name": "pyscf", "version": "2.13.1"} for calc in alts.values())
    wire = _wire(server)
    assert wire["alt0_opt"] == [("output_log", "pyscf.log")]
    assert "alt1_opt" not in wire
    (found,) = _conformer_findings(outcome)
    assert found["field"] == "calculation.conf_opt.artifacts" and "screened conformer" in found["message"]
    assert "null conformer_ess_native_log entry" in found["message"]
    # a screened conformer is never cited for an energy or frequency role: the sentence about it does not apply
    assert "reference tier" not in found["message"]


def test_conformer_native_log_helpers_read_aligned_lists_only():
    record = {"conformers": ["a", "b"], "conformer_ess_native_log": ["x/pyscf.log", None]}
    assert native_logs.native_log_of_conformer(record, 0) == "x/pyscf.log"
    assert native_logs.native_log_of_conformer(record, 1) is None
    assert native_logs.native_log_of_conformer(record, 2) is None
    assert native_logs.native_log_of_conformer({**record, "conformer_ess_native_log": ["x/pyscf.log"]}, 0) is None
    assert native_logs.native_log_of_conformer({"conformers": ["a"]}, 0) is None


def test_a_conformer_of_another_program_is_not_touched(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    record = _record(doc, "H2O")
    record["conformer_ess_software"] = ["gaussian", "gaussian", None]
    record["conformer_ess_version"] = ["Gaussian 16, Revision A.03", "Gaussian 16, Revision A.03", None]
    record["conformer_ess_native_log"] = [None, None, None]
    doc["conformer_opt_level"] = None
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert not _conformer_findings(outcome)
    assert not [key for key in _wire(server) if key.startswith("alt")]


# ---------------------------------------------------------------- other programs and other hand-over files

def _gaussian(doc):
    """Make H2O's jobs Gaussian ones, as a 1.4 writer records them: the program, no native log, the log itself."""
    record = _record(doc, "H2O")
    record["ess_software"] = {"opt": "gaussian", "freq": "gaussian", "sp": "gaussian"}
    record["ess_versions"] = {k: "Gaussian 16, Revision A.03" for k in ("opt", "freq", "sp")}
    record["ess_native_logs"] = None
    record["conformers"] = record["conformers"][:0] or None
    for key in ("conformer_levels", "conformer_energies", "conformers_isotopes", "conformer_ess_software",
                "conformer_ess_version", "conformer_ess_native_log", "coarse_opt_log", "coarse_opt_input_xyz",
                "coarse_opt_output_xyz"):
        record[key] = None
    for job in ("opt", "freq", "sp"):
        record[f"{job}_log"] = f"calcs/Species/H2O/{job}/output.log"
    for header in ("opt_level", "freq_level", "sp_level"):
        doc[header] = {**doc[header], "software": "gaussian"}
    return doc


def test_a_gaussian_calculation_is_sent_as_before_with_its_own_log_as_the_output_log(tmp_path):
    doc = _gaussian(_project(tmp_path, "arc_1_4_pyscf"))
    for job in ("opt", "freq", "sp"):
        log = tmp_path / f"calcs/Species/H2O/{job}/output.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(" Entering Gaussian System\n")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _inline(payload) == {"freq": [("output_log", "output.log")]}
    assert _wire(server) == {"opt": [("output_log", "output.log")], "sp": [("output_log", "output.log")]}
    assert not _findings(outcome)
    assert {c["software_release"]["name"] for c in _every_calc(payload).values()} == {"gaussian"}


def test_an_ase_or_torchani_hand_over_file_is_ancillary_and_never_an_output_log(tmp_path):
    """A hand-over file that names no program stays ``yaml``; its ``output.yml`` is no more an ``output_log`` than a PySCF job's.

    TCKDB's ``output_log`` kind takes ``.log``, ``.out`` and ``.orca`` names; an inline freq log named ``output.yml`` made the
    whole bundle invalid, and a posted one was refused.
    """
    doc = _project(tmp_path, "arc_1_3_pyscf")
    for header in ("opt_level", "freq_level", "sp_level", "conformer_opt_level"):
        doc[header] = {**doc[header], "software": "ase"}
    record = _record(doc, "H2O")
    for key in ("conformers", "conformer_levels", "conformer_energies", "conformers_isotopes",
                "conformer_ess_software", "conformer_ess_version"):
        record[key] = None
    adapter = TCKDBAdapter(_config(tmp_path, upload_artifacts=True), project_directory=str(tmp_path))
    warnings = []
    with adapter._collecting_artifacts() as collector:
        payload = _species_payload(adapter, doc, "H2O", warnings)
    assert {c["software_release"]["name"] for c in _every_calc(payload).values()} == {"yaml"}
    assert {(item.calculation_key, item.kind, item.path.name) for item in collector.items} == {
        (key, "ancillary", "output.yml") for key in ("opt", "freq", "sp", "opt_coarse")}
    assert collector.inline_logged == set()
    assert not any(calc.get("artifacts") for calc in _every_calc(payload).values())
    found = [w for w in warnings if w["code"] == NO_NATIVE_LOG]
    assert sorted(w["field"] for w in found) == [f"calculation.{key}.artifacts" for key in ("freq", "opt", "opt_coarse", "sp")]
    assert {w["context"]["program"] for w in found} == {"yaml"}


def test_a_freq_calculation_that_ran_in_pyscf_carries_its_native_log_inline_like_any_other_programs(tmp_path):
    """TCKDB 0.216 recognises a PySCF log (banner ``PySCF version``), so it is checked at deposit like a Gaussian one."""
    doc = _project(tmp_path, "arc_1_4_pyscf")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    (log,) = _every_calc(payload)["freq"]["artifacts"]
    assert (log["kind"], log["filename"]) == ("output_log", "pyscf.log")
    assert ("output_log", "pyscf.log") not in _wire(server).get("freq", [])
    assert not _findings(outcome, "output_log_signature_unrecognized")


# ---------------------------------------------------------------- a log TCKDB does not recognise is not an output_log

UNRECOGNIZED = "output_log_signature_unrecognized"
TRACEBACK_LOG = Path(__file__).parent / "fixtures" / "arc_1_4_pyscf_failed_exception" / "pyscf.log"
TERACHEM_LOG = Path(__file__).parent / "fixtures" / "terachem" / "output.out"


def _sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _posted_entries(server):
    """Calculation key -> ``[{kind, filename, sha256, bytes}]`` of the files posted to it, in order."""
    out = {}
    for call in server.artifact_calls():
        key = call["path"].split("/")[2].removeprefix("calc_")
        out.setdefault(key, []).extend(call["json"]["artifacts"])
    return out


def test_a_pyscf_traceback_without_the_banner_is_sent_as_ancillary_txt_never_inline(tmp_path):
    """A job that raised before PySCF printed its banner leaves a traceback in ``pyscf.log``: TCKDB refuses it as an ``output_log``."""
    import shutil
    doc = _project(tmp_path, "arc_1_4_pyscf")
    log = tmp_path / "calcs/Species/H2O/freq_a102/pyscf.log"
    shutil.copy(TRACEBACK_LOG, log)
    assert b"PySCF version" not in log.read_bytes()
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    # nothing of it travels in the bundle: a refusal inside the bundle would refuse the whole deposit
    assert _inline(payload) == {}
    wire = _wire(server)
    assert wire["freq"] == [("ancillary", "pyscf.log.txt"), ("ancillary", "output.yml")]
    # the other calculations' logs are recognised and sent as before
    assert wire["opt"] == [("output_log", "pyscf.log"), ("ancillary", "output.yml")]
    # the content is the file's, unchanged; only the name carries the suffix
    entry = _posted_entries(server)["freq"][0]
    assert entry["sha256"] == _sha(TRACEBACK_LOG) and entry["bytes"] == TRACEBACK_LOG.stat().st_size
    # the finding names the program the calculation is sent as, the file and the action
    (found,) = _findings(outcome, UNRECOGNIZED)
    assert found["field"] == "calculation.freq.artifacts"
    assert found["context"]["action"] == "sent_as_ancillary"
    assert found["context"]["program"] == "pyscf"
    assert found["context"]["filename"] == "pyscf.log" and found["context"]["sent_as"] == "pyscf.log.txt"
    assert found["context"]["kind"] == "ancillary" and found["context"]["calc_role"] == "freq"
    assert "4096" in found["message"] and "banner" in found["message"]
    # the calculation has no output_log, which the finding says; the required-role report does not repeat it
    assert not _findings(outcome, "required_role_log_not_recorded")
    assert all(o.status == "uploaded" for o in outcome.artifact_outcomes)


def _terachem(doc):
    """Make H2O's jobs TeraChem ones: the program and the log of each job (``output.out``, as ARC's TeraChem adapter names it)."""
    record = _record(doc, "H2O")
    record["ess_software"] = {"opt": "terachem", "freq": "terachem", "sp": "terachem"}
    record["ess_versions"] = {k: "TeraChem v1.9-2018.07-dev" for k in ("opt", "freq", "sp")}
    record["ess_native_logs"] = None
    record["conformers"] = record["conformers"][:0] or None
    for key in ("conformer_levels", "conformer_energies", "conformers_isotopes", "conformer_ess_software",
                "conformer_ess_version", "conformer_ess_native_log", "coarse_opt_log", "coarse_opt_input_xyz",
                "coarse_opt_output_xyz"):
        record[key] = None
    for job in ("opt", "freq", "sp"):
        record[f"{job}_log"] = f"calcs/Species/H2O/{job}/output.out"
    for header in ("opt_level", "freq_level", "sp_level"):
        doc[header] = {**doc[header], "software": "terachem"}
    return doc


def test_a_terachem_freq_calculation_carries_its_log_inline_as_output_log_from_tckdb_0_218(tmp_path):
    """TCKDB 0.218 recognises the ``TeraChem v`` banner: the log is no longer diverted to ``ancillary`` ``.txt``."""
    import shutil
    doc = _terachem(_project(tmp_path, "arc_1_4_pyscf"))
    for job in ("opt", "freq", "sp"):
        log = tmp_path / f"calcs/Species/H2O/{job}/output.out"
        log.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(TERACHEM_LOG, log)
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _inline(payload) == {"freq": [("output_log", "output.out")]}
    assert _wire(server) == {"opt": [("output_log", "output.out")], "sp": [("output_log", "output.out")]}
    entry = _every_calc(payload)["freq"]["artifacts"][0]
    assert entry["sha256"] == _sha(TERACHEM_LOG) and entry["bytes"] == TERACHEM_LOG.stat().st_size
    assert not _findings(outcome, UNRECOGNIZED)
    assert not _findings(outcome, "required_role_log_not_recorded")
    assert {c["software_release"]["name"] for c in _every_calc(payload).values()} == {"terachem"}


def test_a_text_file_named_log_that_is_no_program_log_is_diverted_for_any_program(tmp_path):
    doc = _gaussian(_project(tmp_path, "arc_1_4_pyscf"))
    for job in ("opt", "freq", "sp"):
        log = tmp_path / f"calcs/Species/H2O/{job}/output.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(" Entering Gaussian System\n" if job != "freq" else "some notes, not a program log\n")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _inline(payload) == {}                                   # the freq file is not inline
    assert _wire(server) == {"opt": [("output_log", "output.log")], "sp": [("output_log", "output.log")],
                             "freq": [("ancillary", "output.log.txt")]}
    (found,) = _findings(outcome, UNRECOGNIZED)
    assert found["context"]["program"] == "gaussian" and found["context"]["filename"] == "output.log"
    assert not _findings(outcome, "required_role_log_not_recorded")


def test_a_banner_after_the_first_4096_bytes_is_not_recognised(tmp_path):
    """TCKDB reads a window of the file; a PySCF log that opens with a long dumped script is not recognised."""
    doc = _project(tmp_path, "arc_1_4_pyscf")
    log = tmp_path / "calcs/Species/H2O/freq_a102/pyscf.log"
    log.write_bytes(b"# script\n" * 600 + b"PySCF version 2.13.1\n")
    payload, server, outcome = _submit(tmp_path, doc, "H2O")
    assert _inline(payload) == {}
    assert _wire(server)["freq"][0] == ("ancillary", "pyscf.log.txt")
    assert len(_findings(outcome, UNRECOGNIZED)) == 1


def test_a_diverted_screened_conformer_log_is_sent_as_ancillary_with_the_finding(tmp_path):
    import shutil
    doc = _project(tmp_path, "arc_1_4_pyscf")
    shutil.copy(TRACEBACK_LOG, tmp_path / "calcs/Species/H2O/conf_opt_a100/pyscf.log")
    adapter = TCKDBAdapter(_config(tmp_path, upload_artifacts=True), project_directory=str(tmp_path))
    warnings = []
    with adapter._collecting_artifacts() as collector:
        _species_payload(adapter, doc, "H2O", warnings)
    conformer = [item for item in collector.items if item.path.parent.name == "conf_opt_a100"]
    assert [(item.kind, item.path.name) for item in conformer] == [("ancillary", "pyscf.log")]
    found = [w for w in warnings if w["code"] == UNRECOGNIZED]
    assert [w["field"] for w in found] == ["calculation.conf_opt.artifacts"]
    assert found[0]["context"]["program"] == "pyscf"


def test_a_recognised_log_is_never_reported(tmp_path):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    _, _, outcome = _submit(tmp_path, doc, "H2O")
    assert not _findings(outcome, UNRECOGNIZED)


def test_the_conformer_sweep_keeps_one_sidecar_per_file_and_the_finding_in_them_and_in_the_conformer_sidecar(tmp_path):
    """Two diverted logs and the hand-over files of one species: no sidecar overwrites another's, and no finding is lost."""
    import shutil
    from types import SimpleNamespace
    doc = _project(tmp_path, "arc_1_4_pyscf")
    for job in ("opt_a101", "freq_a102"):
        shutil.copy(TRACEBACK_LOG, tmp_path / f"calcs/Species/H2O/{job}/pyscf.log")
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="pyscf", upload_mode="conformer", upload=True, preflight=False,
        artifacts=TCKDBArtifactConfig(upload=True, kinds=("output_log",)))
    server = BundleServer()
    conformer_sidecar = tmp_path / "H2O.conformer.meta.json"
    conformer_sidecar.write_text(json.dumps({"status": "uploaded", "warnings": []}))
    outcome = SimpleNamespace(
        status="uploaded", sidecar_path=conformer_sidecar,
        primary_calculation={"calculation_ref": "calc_opt", "calculation_id": 1, "type": "opt"},
        additional_calculations=[{"calculation_ref": "calc_freq", "calculation_id": 2, "type": "freq"},
                                 {"calculation_ref": "calc_sp", "calculation_id": 3, "type": "sp"}])
    counts, failures = {}, []
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        adapter = TCKDBAdapter(config, project_directory=str(tmp_path), client_factory=lambda c, k: server)
        _sweep_artifacts_for_species(
            adapter=adapter, output_doc=doc, species_record=_record(doc, "H2O"), outcome=outcome,
            counts=counts, failures=failures, kinds=("output_log",))
    assert failures == [] and counts == {"uploaded": 6}
    assert server.posted() == {
        "calc_opt": ["pyscf.log.txt", "output.yml"], "calc_freq": ["pyscf.log.txt", "output.yml"],
        "calc_sp": ["pyscf.log", "output.yml"]}
    # one sidecar per posted file, each recording its own file
    sidecars = [json.loads(p.read_text()) for p in sorted((tmp_path / "payloads").rglob("*.artifact.meta.json"))]
    assert len(sidecars) == 6
    assert sorted((sc["calculation_ref"], sc["kind"], sc["filename"]) for sc in sidecars) == [
        ("calc_freq", "ancillary", "output.yml"), ("calc_freq", "ancillary", "pyscf.log.txt"),
        ("calc_opt", "ancillary", "output.yml"), ("calc_opt", "ancillary", "pyscf.log.txt"),
        ("calc_sp", "ancillary", "output.yml"), ("calc_sp", "output_log", "pyscf.log")]
    assert all(sc["status"] == "uploaded" for sc in sidecars)
    # the finding is in the sidecar of each diverted file, naming the real calculation role
    found = {sc["calculation_ref"]: [w for w in sc["warnings"] if w["code"] == UNRECOGNIZED]
             for sc in sidecars if sc["filename"] == "pyscf.log.txt"}
    assert sorted(found) == ["calc_freq", "calc_opt"] and all(len(v) == 1 for v in found.values())
    assert found["calc_opt"][0]["field"] == "calculation.opt.artifacts"
    assert found["calc_freq"][0]["context"]["calc_role"] == "freq"
    assert "freq log pyscf.log" in found["calc_freq"][0]["message"]
    assert not [w for sc in sidecars if sc["filename"] != "pyscf.log.txt" for w in sc["warnings"]
                if w.get("code") == UNRECOGNIZED]
    # and in the conformer upload's own sidecar, once each
    held = [w for w in json.loads(conformer_sidecar.read_text())["warnings"] if w["code"] == UNRECOGNIZED]
    assert sorted(w["context"]["calc_role"] for w in held) == ["freq", "opt"]


def test_route_files_keeps_a_log_that_is_not_a_hand_over_file():
    routed = native_logs.route_files([("output_log", "c/opt.log"), ("input", "c/in.in")], "c/pyscf.log")
    assert routed.sources == [("output_log", "c/opt.log"), ("input", "c/in.in")]
    assert not routed.handover and not routed.native_log_missing
    routed = native_logs.route_files([("output_log", "c/output.yaml"), ("input", "c/in.in")], None)
    assert routed.sources == [("ancillary", "c/output.yaml"), ("input", "c/in.in")]
    assert routed.native_log_missing


# ---------------------------------------------------------------- the conformer sweep

class _RecordingAdapter:
    def __init__(self):
        self.batches = []

    def submit_artifact_batch_for_calculation(self, **kwargs):
        self.batches.append((kwargs["calculation_ref"], kwargs["artifacts"]))
        return []


class _Outcome:
    primary_calculation = {"calculation_ref": "calc_opt", "calculation_id": 1, "type": "opt"}
    additional_calculations = [{"calculation_ref": "calc_freq", "calculation_id": 2, "type": "freq"},
                               {"calculation_ref": "calc_sp", "calculation_id": 3, "type": "sp"}]


def _sweep(doc, label, capsys):
    adapter, counts, failures = _RecordingAdapter(), {}, []
    _sweep_artifacts_for_species(
        adapter=adapter, output_doc=doc, species_record=_record(doc, label), outcome=_Outcome(),
        counts=counts, failures=failures, kinds=("output_log",))
    return dict(adapter.batches), counts, capsys.readouterr().out


def test_the_conformer_sweep_posts_the_native_log_and_the_hand_over_file(tmp_path, capsys):
    doc = _project(tmp_path, "arc_1_4_pyscf")
    batches, counts, out = _sweep(doc, "H2O", capsys)
    assert batches == {
        "calc_opt": [("output_log", "calcs/Species/H2O/opt_a101/pyscf.log"),
                     ("ancillary", "calcs/Species/H2O/opt_a101/output.yml")],
        "calc_freq": [("output_log", "calcs/Species/H2O/freq_a102/pyscf.log"),
                      ("ancillary", "calcs/Species/H2O/freq_a102/output.yml")],
        "calc_sp": [("output_log", "calcs/Species/H2O/sp_a103/pyscf.log"),
                    ("ancillary", "calcs/Species/H2O/sp_a103/output.yml")]}
    assert counts == {} and "skipped" not in out


def test_the_conformer_sweep_says_when_a_pyscf_job_has_no_native_log(tmp_path, capsys):
    for name in ("arc_1_4_pyscf", "arc_1_3_pyscf"):
        doc = _project(tmp_path / name, name)
        label = "OH" if name == "arc_1_4_pyscf" else "H2O"
        batches, counts, out = _sweep(doc, label, capsys)
        assert all(kinds == [("ancillary", kinds[0][1])] for kinds in batches.values())
        assert counts == {"skipped": 3}
        assert out.count("native_program_log_not_recorded") == 3


# ---------------------------------------------------------------- the core accepts the kind

def test_the_core_sends_ancillary_wherever_the_output_log_is_asked_for():
    from tckdb_core.config import IMPLEMENTED_ARTIFACT_KINDS, artifact_kind_enabled
    assert "ancillary" in IMPLEMENTED_ARTIFACT_KINDS
    assert artifact_kind_enabled(("output_log",), "ancillary")
    assert artifact_kind_enabled(("ancillary",), "ancillary")
    assert artifact_kind_enabled(("input",), "ancillary")       # a .yml input deck is ancillary, asked for by input
    assert not artifact_kind_enabled(("ancillary",), "output_log")
    assert not artifact_kind_enabled(("ancillary",), "input")
    assert not artifact_kind_enabled(("ancillary",), "output_log")


def _config(tmp_path, *, upload_artifacts=False):
    kwargs = {"artifacts": TCKDBArtifactConfig(upload=True, kinds=("output_log",))} if upload_artifacts else {}
    return TCKDBConfig(
        enabled=True, upload=False, base_url="http://localhost", payload_dir=str(tmp_path / "payloads"),
        api_key_env="X_TCKDB_API_KEY", **kwargs)


def test_no_fixture_file_names_a_person_a_host_or_a_cluster():
    """The fixtures are public: they hold the placeholders ARC's examples were sanitised to, and nothing else."""
    import re
    root = Path(__file__).parent / "fixtures"
    pattern = re.compile(
        r"/home/|/gpfs/|/cm/|/Users/|/scratch/|@\w+\.\w+|node='(?!<host>)|\.(?:edu|ac\.[a-z]{2,})\b|\.local\b|worktrees"
        # a TeraChem log's compiling user, machine and license host ids, each only ever its placeholder
        r"|Compiled by (?!<user>)|^ On (?!<host>)|Host id: (?!<id>)", re.I | re.M)
    hits = [str(path.relative_to(root)) for name in ("arc_1_4_pyscf", "arc_1_3_pyscf", "arc_1_4_pyscf_failed_exception", "terachem")
            for path in (root / name).rglob("*") if path.is_file() and pattern.search(path.read_text())]
    assert hits == []


ARC_SCHEMA_14 = Path(__file__).parent / "fixtures" / "arc_output_yml_schema_60d5df5b7.json"


def test_the_provenance_keys_of_the_1_4_fixture_validate_against_arcs_1_4_schema():
    """The keys ARC 1.4 adds for these jobs are checked against ARC's own schema (vendored verbatim).

    The rest of the fixture is hand-composed from the key set of an older writer snapshot and does not validate as a
    whole (it lacks the 1.4 deck and block keys and carries keys the schema has since dropped); inventing those values
    would add nothing to what these tests read.
    """
    schema = json.loads(ARC_SCHEMA_14.read_text())
    common = schema["$defs"]["common_species_fields"]
    keys = ("ess_software", "ess_versions", "ess_native_logs", "conformers", "conformer_energies",
            "conformers_isotopes", "conformer_ess_software", "conformer_ess_version", "conformer_ess_native_log")
    subschema = {
        "$schema": schema["$schema"], "$defs": schema["$defs"], "type": "object", "required": ["ess_native_logs"],
        "properties": {key: common["properties"][key] for key in keys},
        "dependentRequired": common["dependentRequired"],
    }
    validator = jsonschema.Draft202012Validator(subschema)
    doc = yaml.safe_load((Path(__file__).parent / "fixtures" / "arc_1_4_pyscf" / "output.yml").read_text())
    for record in doc["species"]:
        # the fixture writes null for the conformer keys ARC leaves out of a record with no conformers
        provenance = {key: record[key] for key in keys
                      if key in record and not (record[key] is None and key.startswith("conformer"))}
        assert list(validator.iter_errors(provenance)) == [], record["label"]
    # the schema does constrain them: a native log of a job type ARC has no such job for is refused
    bad = {"ess_native_logs": {"scan": "calcs/x/pyscf.log"}}
    assert list(validator.iter_errors(bad))


def test_kinds_naming_ancillary_without_output_log_or_input_is_warned_about(caplog):
    with caplog.at_level("WARNING", logger="tckdb_arc"):
        TCKDBArtifactConfig.from_dict({"kinds": ["ancillary"]})
    assert any("'ancillary' without 'output_log' or 'input'" in record.getMessage() for record in caplog.records)
    for kinds in (["output_log", "ancillary"], ["input", "ancillary"]):
        caplog.clear()
        with caplog.at_level("WARNING", logger="tckdb_arc"):
            TCKDBArtifactConfig.from_dict({"kinds": kinds})
        assert not caplog.records
