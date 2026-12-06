"""ARC output schema 1.4 is a supported document, and the keys it adds are read from it alone.

1.4 adds, per species, ``is_cyclic`` and ``internal_rotors``. A 1.4 document is accepted by the
sweep, gets every 1.3 reading (a 1.4 document states what a 1.3 one does), and its thermo carries
the ``thermodynamic_target`` TCKDB's rule gives for the species' SMILES and the rotor counts of
``internal_rotors``. An earlier document states no counts, so none is read from one. A 1.3 document's
torsion ``treatment`` is read (a used rotor); before 1.3 a torsion's ``treatment`` is a label ARC puts
on every rotor whose scan succeeded, so it is not read.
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
    ("1.10", True, True), ("2.0", False, False), ("0.9", False, False), (None, False, False), ("one", False, False), (1.4, False, False),
])
def test_a_version_comparison_is_numeric_within_major_1_and_a_malformed_version_is_the_oldest(version, at_least_1_3, at_least_1_4):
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
    kwargs.setdefault("freq_hessian_available", True)
    return decide_thermo_target(record, conformer_key="c0", **kwargs)


ALLYL = {"label": "X", "smiles": "[CH2]C=C", "is_cyclic": False,
         "internal_rotors": {"searched": True, "identified": 1, "delocalised": 1, "succeeded": 0, "failed": 1,
                             "not_run": 0},
         "statmech": {"arkane_rotors_applied": 0, "arkane_treatment": "rrho", "torsions": [],
                      "rejected_torsions": [{"delocalised": True}]}}


def test_the_rotor_counts_are_read_from_a_1_4_document_only():
    newer = _decide(ALLYL, schema_1_3=True, schema_1_4=True)
    # its one scan failed, so it is not a rotor scan and its delocalised mark is not counted
    assert newer.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}
    older = _decide(ALLYL, schema_1_3=True, schema_1_4=False)
    assert older.facts["rotor_facts"] is None
    assert older.facts["internal_rotors.identified"] is None and older.facts["internal_rotors.delocalised"] is None
    # the structure decides either way here (allyl has no rotor over its resonance forms)
    assert newer.target == older.target == {"kind": "equilibrium_ensemble"}
    assert newer.source == older.source == "structure"


def test_a_1_3_document_whose_torsion_treatment_says_a_rotor_was_used_is_decided_from_the_facts():
    record = {"label": "X", "smiles": "CC", "statmech": {"torsions": [{"treatment": "hindered_rotor"}]}}
    decision = _decide(record, schema_1_3=True, schema_1_4=False)
    assert decision.target == {"kind": "equilibrium_ensemble"}
    assert (decision.branch, decision.source) == ("rotor scan used by the statmech", "producer_facts")
    free = _decide({"label": "X", "smiles": "CC", "statmech": {"torsions": [{"treatment": "free_rotor"}]}},
                   schema_1_3=True, schema_1_4=False)
    assert free.target == {"kind": "equilibrium_ensemble"} and free.source == "producer_facts"


@pytest.mark.parametrize("treatment", ["hindered_rotor", "free_rotor"])
def test_a_1_2_documents_torsion_labels_are_read_as_used(treatment):
    # before 1.3 ``treatment`` is ARC's label on every rotor whose scan succeeded; it is read as Arkane's use
    record = {"label": "X", "smiles": "CC", "statmech": {"torsions": [{"treatment": treatment}, {"treatment": treatment}]}}
    decision = _decide(record, schema_1_3=False, schema_1_4=False)
    assert decision.target == {"kind": "equilibrium_ensemble"}
    assert (decision.branch, decision.source) == ("rotor scan used by the statmech", "producer_facts")
    assert decision.facts["statmech.torsions.treatment"] == [treatment, treatment]
    assert decision.facts["rotor_facts"] == {"rotors_used": 2, "rotor_scans": 2, "delocalised_scans": 0}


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
            payloads[path.name.split(".")[0]] = body
    return payloads


def test_a_1_4_document_goes_through_the_sweep_and_its_thermo_carries_the_target(tmp_path):
    payloads = _sweep(tmp_path, "1.4")
    assert sorted(payloads) == ["NH3", "nBuOH", "sBuOH"]
    target = {label: body["thermo"]["thermodynamic_target"] for label, body in payloads.items()}
    # sBuOH: Arkane applied rotors; NH3: no rotor, no ring; nBuOH: ARC found four rotors and Arkane used none,
    # so the thermo is that of the one conformer the upload carries
    assert target["sBuOH"] == {"kind": "equilibrium_ensemble"}
    assert target["NH3"] == {"kind": "equilibrium_ensemble"}
    nbuoh_conformers = [c["key"] for c in payloads["nBuOH"]["conformers"]]
    assert target["nBuOH"] == {"kind": "single_conformer", "conformer_key": nbuoh_conformers[0]}


def test_a_1_3_label_on_the_same_document_reads_the_treatments_and_not_the_rotor_counts(tmp_path):
    """The same records relabelled 1.3: nBuOH (all rotors rejected, none used) is decided from the structure."""
    doc = _thermo_doc("1.3")
    decision = decide_thermo_target(
        _species(doc, "nBuOH"), conformer_key="c0", schema_1_3=_is_output_schema_1_3_or_later(doc),
        schema_1_4=_is_output_schema_1_4_or_later(doc), freq_hessian_available=True)
    assert isinstance(decision, ThermoTargetDecision)
    assert decision.target == {"kind": "single_conformer", "conformer_key": "c0"}
    assert (decision.branch, decision.source) == ("rotors, none used by the statmech", "structure")
    assert decision.facts["rotor_facts"] is None
