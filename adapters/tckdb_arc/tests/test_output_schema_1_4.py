"""ARC output schema 1.4 is a supported document, and the keys it adds are read from it alone.

1.4 adds, per species, ``is_cyclic`` and ``internal_rotors``. A 1.4 document is accepted by the
sweep, gets every 1.3 reading (a 1.4 document states what a 1.3 one does), and its thermo carries
the ``thermodynamic_target`` decided from the two new keys. An earlier document states neither key,
so they are not read from one; its target is decided only where a stated torsion treatment says a
rotor was used.
"""

import copy
import json
import shutil
from pathlib import Path

import pytest
import yaml

from _contract import ROUTE_SCHEMAS  # noqa: F401  (the conftest hook validates what the sweep builds)
from test_adapter import _StubClient, _StubResponse
from test_arc_schema_1_3_thermo import _doc as _thermo_doc, _species
from test_thermo_enthalpy_declaration import _adapter
from tckdb_arc.adapter import (
    ThermoTargetDecision,
    _is_output_schema_1_3_or_later,
    _is_output_schema_1_4_or_later,
    _output_schema_at_least,
    decide_thermo_target,
)
from tckdb_arc.evidence import SUPPORTED_OUTPUT_SCHEMA_VERSIONS, validate_output_schema
from tckdb_arc.sweep import run_upload_sweep

FIXTURE = Path(__file__).parent / "fixtures" / "arc_1_3_thermo"


@pytest.mark.parametrize("version,at_least_1_3,at_least_1_4", [
    ("1.0", False, False), ("1.2", False, False), ("1.3", True, False), ("1.4", True, True),
    ("1.10", True, True), ("2.0", True, True), (None, False, False), ("one", False, False), (1.4, False, False),
])
def test_a_version_comparison_is_numeric_and_a_malformed_version_is_the_oldest(version, at_least_1_3, at_least_1_4):
    doc = {"schema_version": version}
    assert _is_output_schema_1_3_or_later(doc) is at_least_1_3
    assert _is_output_schema_1_4_or_later(doc) is at_least_1_4
    assert _output_schema_at_least(doc, (1, 4)) is at_least_1_4


def test_schema_1_4_is_a_supported_version():
    assert "1.4" in SUPPORTED_OUTPUT_SCHEMA_VERSIONS
    assert validate_output_schema({"schema_version": "1.4"}) == "1.4"
    with pytest.raises(ValueError, match="Unsupported ARC output schema_version '1.5'"):
        validate_output_schema({"schema_version": "1.5"})


def _decide(record, **kwargs):
    return decide_thermo_target(record, conformer_key="c0", **kwargs)


def test_the_rotor_facts_are_read_from_a_1_4_document_only():
    record = {"label": "X", "is_cyclic": False,
              "internal_rotors": {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}}
    assert _decide(record, schema_1_3=True, schema_1_4=True).target == {"kind": "equilibrium_ensemble"}
    older = _decide(record, schema_1_3=True, schema_1_4=False)
    assert older.target is None and "states no internal_rotors" in older.refusal
    assert older.facts["internal_rotors.identified"] is None and older.facts["is_cyclic"] is None


def test_the_arkane_facts_are_read_from_a_1_3_document_only():
    record = {"label": "X", "is_cyclic": False,
              "internal_rotors": {"searched": True, "identified": 1, "succeeded": 0, "failed": 1, "not_run": 0},
              "statmech": {"arkane_rotors_applied": 0, "arkane_treatment": "rrho", "torsions": []}}
    assert _decide(record, schema_1_3=True, schema_1_4=True).branch == "rotors_identified_none_used"
    assert _decide(record, schema_1_3=False, schema_1_4=False).target is None


def test_a_1_3_document_whose_torsion_treatment_says_a_rotor_was_used_is_still_decided():
    record = {"label": "X", "statmech": {"torsions": [{"treatment": "hindered_rotor"}], "arkane_rotors_applied": 1}}
    decision = _decide(record, schema_1_3=True, schema_1_4=False)
    assert decision.target == {"kind": "equilibrium_ensemble"} and decision.branch == "rotor_used"
    # the treatment on a torsion is read from any version
    older = _decide({"label": "X", "statmech": {"torsions": [{"treatment": "free_rotor"}]}},
                    schema_1_3=False, schema_1_4=False)
    assert older.branch == "rotor_used"


def _project(tmp_path, version):
    doc = _thermo_doc(version)
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "output.yml").write_text(yaml.safe_dump(doc, sort_keys=False))
    shutil.copy(FIXTURE / "parser_evidence.json", tmp_path / "output" / "parser_evidence.json")
    return doc


def _sweep(tmp_path, version):
    _project(tmp_path, version)
    client = _StubClient(response=_StubResponse({"species_entry_id": 1, "conformers": [{
        "key": "c0", "primary_calculation": {"key": "opt", "calculation_id": 1, "type": "opt", "role": "primary"},
        "additional_calculations": []}]}))
    adapter = _adapter(tmp_path, mode="computed_species", client=client)
    run_upload_sweep(adapter=adapter, project_directory=str(tmp_path), tckdb_config=adapter._config)
    payloads = {}
    for path in sorted(Path(adapter._config.payload_dir).rglob("*.json")):
        if path.name.endswith(".meta.json") or "sidecar" in path.name:
            continue
        body = json.loads(path.read_text())
        if isinstance(body, dict) and "species_entry" in body:
            payloads[body["species_entry"].get("label") or path.name] = body
    return payloads


def test_a_1_4_document_goes_through_the_sweep_and_its_thermo_carries_the_target(tmp_path):
    payloads = _sweep(tmp_path, "1.4")
    targets = {}
    for body in payloads.values():
        thermo = body.get("thermo")
        if thermo:
            targets[body["conformers"][0]["key"]] = thermo["thermodynamic_target"]
    assert targets, "no thermo block was built"
    kinds = {t["kind"] for t in targets.values()}
    assert kinds <= {"equilibrium_ensemble", "single_conformer"}
    # nBuOH: every rotor was rejected, so one conformer is the thermo's target; sBuOH used rotors; NH3 has none
    by_label = {}
    for label, body in payloads.items():
        if body.get("thermo"):
            by_label[label] = body["thermo"]["thermodynamic_target"]
    assert any(t["kind"] == "single_conformer" and t["conformer_key"] for t in by_label.values())
    assert any(t["kind"] == "equilibrium_ensemble" for t in by_label.values())


def test_a_1_3_label_on_the_same_document_gives_a_thermo_without_the_1_4_facts_and_refuses_it(tmp_path):
    """The same records relabelled 1.3: no rotor facts are read, nBuOH (all rotors rejected) is not decidable."""
    doc = _thermo_doc("1.3")
    nbuoh = _species(doc, "nBuOH")
    decision = decide_thermo_target(
        nbuoh, conformer_key="c0", schema_1_3=_is_output_schema_1_3_or_later(doc),
        schema_1_4=_is_output_schema_1_4_or_later(doc))
    assert isinstance(decision, ThermoTargetDecision) and decision.target is None
