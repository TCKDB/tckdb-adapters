"""The ``thermodynamic_target`` of a thermo block: TCKDB's own rule, run on what ARC states.

``tckdb_schemas.chemistry.thermo_target_from_structure`` decides; the adapter gives it the species' SMILES
and, where ``output.yml`` states them, the rotor facts. The species records below are real ARC output
(``tests/fixtures/arc_1_4_rotor_facts/species.yml``, ARC 713df2e72's re-export of recorded runs, trimmed to
the keys read); a record with no real counterpart (a ring, an ion) is built here and says so. Every expected
value is literal.
"""

import copy
import json
import os
from pathlib import Path
from unittest import mock

import pytest
import yaml

from _contract import contract_validate
from test_adapter import _fake_output_doc, _full_record, _reaction_output_doc, _reaction_record
from test_thermo_enthalpy_declaration import _adapter
from tckdb_arc.adapter import _build_thermo_block
from tckdb_arc.thermo_target import attach_thermo_target
from tckdb_arc.thermo_target import decide_thermo_target as _decide
from tckdb_schemas.chemistry import RotorFacts, thermo_target_from_structure
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest
from tckdb_schemas.workflows.computed_species_upload import ComputedSpeciesUploadRequest

KEY = "c0"
CODE = "thermo_target_not_decidable"
FIXTURE = yaml.safe_load((Path(__file__).parent / "fixtures" / "arc_1_4_rotor_facts" / "species.yml").read_text())

ENSEMBLE = {"kind": "equilibrium_ensemble"}
SINGLE = {"kind": "single_conformer", "conformer_key": KEY}

USED = "rotor scan used by the statmech"
UNUSED = "rotors, none used by the statmech"
RIGID = "no rotor and no ring"
RING = "ring and no rotor"


def decide(record, *, schema="1.4", hessian=True):
    """The decision for a record of a document of ``schema`` (``"1.0"``, ``"1.3"`` or ``"1.4"``)."""
    return _decide(record, conformer_key=KEY, schema_1_3=schema in ("1.3", "1.4"), schema_1_4=schema == "1.4",
                   freq_hessian_available=hessian)


def real(name):
    return copy.deepcopy(FIXTURE[name]["record"]), FIXTURE[name]["schema_version"]


def _message(label, why):
    return (f"[{CODE}] species '{label}': its thermodynamic_target cannot be decided: {why}; "
            "the species is not uploaded.")


# ---------------------------------------------------------------------------
# real records, one per branch, with the literal target, branch and source and the facts passed
# ---------------------------------------------------------------------------

REAL = [
    # name, target, TCKDB branch, source, RotorFacts passed (rotors_used, rotor_scans, delocalised_scans).
    # rotor_scans counts the succeeded scans only (TCKDB's rule, tckdb-schemas 0.200): a failed scan is not one.
    pytest.param("allyl", ENSEMBLE, RIGID, "structure", (0, 0, 0),
                 id="allyl_its_one_scan_failed_so_no_scan_counts_and_the_structure_decides"),
    pytest.param("sec_propyl_scans_failed", SINGLE, UNUSED, "structure", (0, 0, 0),
                 id="two_scans_failed_pass_no_scan_so_the_structure_counts_the_rotors"),
    pytest.param("butane_used", ENSEMBLE, USED, "producer_facts", (3, 3, 0),
                 id="three_rotors_used_is_the_ensemble_from_the_facts"),
    pytest.param("butyl_two_used_one_failed", ENSEMBLE, USED, "producer_facts", (2, 2, 0),
                 id="two_rotors_used_the_failed_one_is_not_counted"),
    pytest.param("radical_aldehyde_one_delocalised", ENSEMBLE, USED, "producer_facts", (2, 2, 0),
                 id="a_rotor_used_beside_a_delocalised_failed_one_that_is_not_counted"),
    pytest.param("radical_not_run_scans", SINGLE, UNUSED, "structure", (0, 0, 0),
                 id="one_scan_failed_and_two_not_run_so_zero_scans_are_passed"),
    pytest.param("methane", ENSEMBLE, RIGID, "structure", (0, 0, 0),
                 id="methane_no_rotor_no_ring_is_decided_by_the_structure"),
    pytest.param("hydroxyl_no_rotor", ENSEMBLE, RIGID, "structure", (0, 0, 0),
                 id="hydroxyl_no_rotor_no_ring"),
    pytest.param("propyl_scans_not_run", SINGLE, UNUSED, "structure", (0, 0, 0),
                 id="scans_not_run_so_zero_scans_are_passed_and_the_structure_counts_the_rotors"),
]


@pytest.mark.parametrize("name,target,branch,source,passed", REAL)
def test_a_real_species_gets_the_literal_target_branch_source_and_facts(name, target, branch, source, passed):
    record, schema = real(name)
    decision = decide(record, schema=schema)
    assert decision.refusal is None
    assert decision.target == target
    assert decision.branch == branch
    assert decision.source == source
    assert decision.facts["rotor_facts"] == (
        None if passed is None else dict(zip(("rotors_used", "rotor_scans", "delocalised_scans"), passed)))


@pytest.mark.parametrize("name,target,branch,source,passed", REAL)
def test_the_adapter_target_equals_a_direct_call_of_tckdbs_function(name, target, branch, source, passed):
    """Parity: the same SMILES and the same facts, through the function itself."""
    record, schema = real(name)
    direct = thermo_target_from_structure(
        record["smiles"], rotor_facts=None if passed is None else RotorFacts(*passed))
    decision = decide(record, schema=schema)
    assert (decision.target["kind"], decision.branch, decision.source) == (direct.kind, direct.branch, direct.source)
    assert (direct.kind, direct.branch, direct.source) == (target["kind"], branch, source)


def test_a_single_conformer_names_the_conformer_the_upload_is_built_from():
    record, schema = real("sec_propyl_scans_failed")
    assert _decide(record, conformer_key="r3_conf0", schema_1_3=True, schema_1_4=True,
                   freq_hessian_available=True).target == {
        "kind": "single_conformer", "conformer_key": "r3_conf0"}


def test_the_reason_names_the_function_the_kind_the_branch_and_the_source():
    record, schema = real("allyl")
    assert decide(record).reason == (
        "TCKDB's thermo_target_from_structure gave equilibrium_ensemble (no rotor and no ring), decided by structure")


# ---------------------------------------------------------------------------
# what is read from which version
# ---------------------------------------------------------------------------

PRE_1_3_NOTE = (
    "the pre-1.3 torsion treatment label was read as Arkane having used the rotor: ARC wrote that label on "
    "every successful rotor, not only those Arkane applied")
PRE_1_3_SENTENCE = (
    "thermodynamic_target read the pre-1.3 torsion treatment label as Arkane having used the rotor, which ARC "
    "wrote on every successful rotor, not only those Arkane applied.")


def test_a_1_0_documents_torsion_labels_are_read_as_used_and_the_reading_is_recorded():
    record, schema = real("butane_1_0")
    assert schema == "1.0"
    assert [t["treatment"] for t in record["statmech"]["torsions"]] == ["hindered_rotor"] * 3
    decision = decide(record, schema="1.0")
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (USED, "producer_facts")
    assert decision.facts["rotors_used"] == 3
    assert decision.facts["rotor_facts"] == {"rotors_used": 3, "rotor_scans": 3, "delocalised_scans": 0}
    assert decision.facts["statmech.torsions.treatment"] == ["hindered_rotor"] * 3
    assert decision.facts["statmech.arkane_rotors_applied"] is None
    assert decision.facts["rotor_facts_note"] == (
        "output.yml is older than 1.4 and states no internal_rotors; "
        + PRE_1_3_NOTE + "; those rotors are passed alone, as scans of their own")


def test_a_1_0_document_matches_a_direct_call_of_tckdbs_function():
    record, _ = real("butane_1_0")
    direct = thermo_target_from_structure(record["smiles"], rotor_facts=RotorFacts(3, 3, 0))
    decision = decide(record, schema="1.0")
    assert (decision.target["kind"], decision.branch, decision.source) == (direct.kind, direct.branch, direct.source)


def test_the_pre_1_3_reading_is_marked_in_the_thermo_note_and_a_1_3_reading_is_not():
    block = {}
    attach_thermo_target(block, decide(real("butane_1_0")[0], schema="1.0"), warnings=[], warning_field="thermo")
    assert block["note"] == PRE_1_3_SENTENCE
    assert PRE_1_3_SENTENCE.isascii()
    block = {}
    attach_thermo_target(block, decide(real("butane_used")[0], schema="1.3"), warnings=[], warning_field="thermo")
    assert "note" not in block


PRE_1_3_NOT_READ_NOTE = (
    "the pre-1.3 torsion treatment label was not read: no freq Hessian was found, so the statmech block sends "
    "no treatment kind (Arkane ignores every rotor without a force-constant matrix)")


def test_a_pre_1_3_label_is_not_read_when_no_freq_hessian_was_found():
    # the statmech block withholds every treatment_kind without a Hessian; the target must not count it either
    record, _ = real("butane_1_0")
    decision = decide(record, schema="1.0", hessian=False)
    assert decision.facts["rotors_used"] == 0
    assert decision.facts["rotor_facts"] is None
    assert decision.facts["statmech.torsions.treatment"] is None
    assert decision.facts["rotor_facts_note"] == (
        "output.yml is older than 1.4 and states no internal_rotors; " + PRE_1_3_NOT_READ_NOTE)
    assert decision.target == SINGLE
    assert (decision.branch, decision.source) == (UNUSED, "structure")
    assert decision.pre_1_3_label_read is False


def test_a_1_3_document_does_not_need_a_hessian_to_read_its_treatments():
    record, _ = real("butane_used")
    decision = decide(record, schema="1.3", hessian=False)
    assert decision.target == ENSEMBLE and decision.source == "producer_facts"
    assert PRE_1_3_NOT_READ_NOTE not in decision.facts["rotor_facts_note"]


def test_a_pre_1_3_species_route_reads_the_label_only_with_a_freq_hessian(tmp_path):
    for found, kind, note_sentence in ((True, "equilibrium_ensemble", PRE_1_3_SENTENCE), (False, "single_conformer", STRUCTURE_SENTENCE)):
        record = _record("butane_1_0")
        with mock.patch("tckdb_arc.adapter.TCKDBAdapter._freq_hessian_available", return_value=found), \
                mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
            doc = _fake_output_doc()
            doc["schema_version"] = "1.0"
            outcome = _adapter(tmp_path / str(found)).submit_computed_species_from_output(
                output_doc=doc, species_record=record)
        payload = json.loads(outcome.payload_path.read_text())
        assert payload["thermo"]["thermodynamic_target"]["kind"] == kind
        assert payload["thermo"]["note"] == note_sentence


@pytest.mark.parametrize("treatment", [["hindered_rotor"], {"a": 1}, 3.5, True])
def test_a_treatment_that_is_not_a_string_is_not_a_rotor_treatment(treatment):
    decision = decide(_built("CCCC", _counts(1, 0, succeeded=1), [treatment]))
    assert decision.facts["rotors_used"] is None
    assert decision.facts["statmech.torsions.treatment"] == [None]
    assert decision.facts["rotor_facts"] is None


def test_a_pre_1_3_torsion_outside_the_treatment_set_is_not_a_used_rotor():
    record, _ = real("butane_1_0")
    for torsion in record["statmech"]["torsions"]:
        torsion["treatment"] = "rigid_top"
    decision = decide(record, schema="1.0")
    assert decision.facts["rotors_used"] == 0
    assert (decision.target, decision.source) == (SINGLE, "structure")
    assert PRE_1_3_NOTE not in (decision.facts["rotor_facts_note"] or "")


def test_a_pre_1_3_document_without_torsions_is_decided_from_the_structure_with_no_reading_recorded():
    record, _ = real("methane")
    del record["internal_rotors"], record["statmech"]
    decision = decide(record, schema="1.0")
    assert (decision.target, decision.source) == (ENSEMBLE, "structure")
    assert PRE_1_3_NOTE not in decision.facts["rotor_facts_note"]


def test_a_1_3_document_reads_the_treatments_and_passes_the_used_rotors_alone():
    record, _ = real("butane_used")
    del record["internal_rotors"]
    decision = decide(record, schema="1.3")
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (USED, "producer_facts")
    assert decision.facts["rotor_facts"] == {"rotors_used": 3, "rotor_scans": 3, "delocalised_scans": 0}
    assert decision.facts["rotor_facts_note"] == (
        "output.yml is older than 1.4 and states no internal_rotors; "
        "the used rotors output.yml states are passed alone, as scans of their own")


def test_the_same_treatments_in_a_1_2_document_are_read_the_same_way():
    record, _ = real("butane_used")
    decision = decide(record, schema="1.0")  # neither 1.3 nor 1.4: a 1.2 document reads the same
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (USED, "producer_facts")
    assert decision.facts["statmech.torsions.treatment"] == ["hindered_rotor"] * 3
    assert decision.facts["statmech.arkane_rotors_applied"] is None  # the Arkane keys are read from 1.3 on only
    assert decision.facts["statmech.arkane_treatment"] is None
    assert PRE_1_3_NOTE in decision.facts["rotor_facts_note"]


NOT_COUNTABLE = (
    "the delocalised scans cannot be counted: statmech.torsions does not hold a boolean delocalised mark "
    "for each succeeded scan (an ion, or a document written before ARC stated the marks)")


def test_a_1_4_document_whose_succeeded_entries_state_no_delocalised_mark_passes_no_scan_counts():
    record, _ = real("butyl_two_used_one_failed")
    del record["statmech"]["torsions"][1]["delocalised"]
    decision = decide(record)
    assert decision.facts["rotor_facts"] == {"rotors_used": 2, "rotor_scans": 2, "delocalised_scans": 0}
    assert decision.facts["rotor_facts_note"] == (
        NOT_COUNTABLE + "; the used rotors output.yml states are passed alone, as scans of their own")
    assert decision.target == ENSEMBLE


def test_the_delocalised_scans_are_counted_from_the_succeeded_entries_not_from_internal_rotors_delocalised():
    record, _ = real("butane_used")
    record["internal_rotors"]["delocalised"] = 0
    record["statmech"]["torsions"][2]["delocalised"] = True  # one succeeded scan is delocalised
    assert decide(record).facts["rotor_facts"] == {"rotors_used": 3, "rotor_scans": 3, "delocalised_scans": 1}


def test_a_species_with_two_failed_scans_and_no_succeeded_one_passes_zero_rotor_scans():
    record, _ = real("sec_propyl_scans_failed")
    assert (record["internal_rotors"]["succeeded"], record["internal_rotors"]["failed"]) == (0, 2)
    decision = decide(record)
    assert decision.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}
    assert decision.facts["rotor_facts_note"] is None


def test_a_failed_delocalised_scan_is_not_counted():
    record, _ = real("radical_aldehyde_one_delocalised")
    assert [e["delocalised"] for e in record["statmech"]["rejected_torsions"]] == [True]  # the failed scan
    assert decide(record).facts["rotor_facts"] == {"rotors_used": 2, "rotor_scans": 2, "delocalised_scans": 0}


def test_a_delocalised_mark_on_a_rejected_torsion_does_not_make_the_count_depend_on_it():
    record, _ = real("butyl_two_used_one_failed")
    record["statmech"]["rejected_torsions"][0]["delocalised"] = True
    unmarked, _ = real("butyl_two_used_one_failed")
    del unmarked["statmech"]["rejected_torsions"][0]["delocalised"]
    expected = {"rotors_used": 2, "rotor_scans": 2, "delocalised_scans": 0}
    assert decide(record).facts["rotor_facts"] == decide(unmarked).facts["rotor_facts"] == expected


def test_all_scans_failed_on_a_structure_with_no_rotor_and_no_ring_is_the_ensemble_from_the_structure():
    """The case the two readings gave different targets: a failed scan used to make ``rotor_scans`` 1."""
    record = _built("C", _counts(1, 0, failed=1))  # built here: the counts alone, on a structure with no rotor
    decision = decide(record)
    assert decision.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (RIGID, "structure")
    # what the failed scan used to say: one scan, not delocalised, so one conformer from the facts
    old = thermo_target_from_structure("C", rotor_facts=RotorFacts(0, 1, 0))
    assert (old.kind, old.branch, old.source) == ("single_conformer", UNUSED, "producer_facts")


def test_searched_false_passes_no_facts():
    record, _ = real("allyl")
    record["internal_rotors"] = {"searched": False, "identified": None, "delocalised": None,
                                 "succeeded": None, "failed": None, "not_run": None}
    decision = decide(record)
    assert decision.facts["rotor_facts"] is None
    assert decision.facts["rotor_facts_note"] == "internal_rotors.searched is not true"
    assert decision.source == "structure"


# ---------------------------------------------------------------------------
# records built here: a ring and an ion have no real counterpart in the recorded runs
# ---------------------------------------------------------------------------

def _built(smiles, rotors, torsions=None, **statmech):
    """A species record; each torsion is a treatment (a succeeded scan, not delocalised)."""
    record = {"label": "X", "smiles": smiles, "is_cyclic": False, "internal_rotors": rotors}
    if torsions is not None or statmech:
        record["statmech"] = {
            "torsions": [{"treatment": t, "delocalised": False} for t in torsions or []], **statmech}
    return record


def _counts(identified, delocalised, *, succeeded=0, failed=0, not_run=0, searched=True):
    return {"searched": searched, "identified": identified, "delocalised": delocalised,
            "succeeded": succeeded, "failed": failed, "not_run": not_run}


def test_a_ring_with_no_rotor_is_one_conformer_from_the_structure():
    decision = decide(_built("C1CCCCC1", _counts(0, 0)))
    assert decision.target == SINGLE
    assert (decision.branch, decision.source) == (RING, "structure")
    assert decision.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}


def test_an_ion_with_a_null_delocalised_and_a_succeeded_scan_is_decided_from_the_structure():
    ion = _counts(1, None, succeeded=1)
    decision = decide(_built("CC[NH3+]", ion))
    assert decision.facts["rotor_facts"] is None
    assert decision.facts["rotor_facts_note"] == NOT_COUNTABLE
    assert decision.target == SINGLE
    assert (decision.branch, decision.source) == (UNUSED, "structure")


def test_an_ion_whose_only_scan_failed_has_no_scan_to_mark_so_zero_scans_are_passed():
    ion = _counts(1, None, failed=1)
    decision = decide(_built("CC[NH3+]", ion))
    assert decision.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}
    assert decision.facts["rotor_facts_note"] is None
    assert (decision.target, decision.branch, decision.source) == (SINGLE, UNUSED, "structure")


def test_an_ion_whose_torsion_states_a_used_rotor_is_the_ensemble_from_the_facts():
    ion = _counts(1, None, succeeded=1)
    decision = decide(_built("CC[NH3+]", ion, ["hindered_rotor"]))
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (USED, "producer_facts")
    assert decision.facts["rotor_facts"] == {"rotors_used": 1, "rotor_scans": 1, "delocalised_scans": 0}


@pytest.mark.parametrize("treatment,used", [
    ("hindered_rotor", 1), ("free_rotor", 1), ("hindered_rotor_dos", 1), ("rigid_top", 0),
])
def test_a_torsion_counts_as_used_by_TCKDBs_treatment_set(treatment, used):
    decision = decide(_built("CCCC", _counts(1, 0, succeeded=1), [treatment]))
    assert decision.facts["rotors_used"] == used
    assert decision.facts["rotor_facts"] == {"rotors_used": used, "rotor_scans": 1, "delocalised_scans": 0}


# ---------------------------------------------------------------------------
# what states that Arkane used a rotor: the torsion treatment, arkane_rotors_applied, arkane_treatment
# ---------------------------------------------------------------------------

BUTANE_TWO_ROTORS = _counts(2, 0, succeeded=2)


def test_an_nd_rotor_with_null_treatments_is_used_per_arkane_rotors_applied_and_arkane_treatment():
    # ARC null-s a torsion's treatment when Arkane used a multi-dimensional rotor
    record = _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=1, arkane_treatment="rrho_nd")
    decision = decide(record)
    assert decision.target == ENSEMBLE
    assert (decision.branch, decision.source) == (USED, "producer_facts")
    assert decision.facts["rotors_used"] == 1
    assert decision.facts["rotor_facts"] == {"rotors_used": 1, "rotor_scans": 2, "delocalised_scans": 0}
    assert decision.facts["statmech.arkane_rotors_applied"] == 1
    assert decision.facts["statmech.arkane_treatment"] == "rrho_nd"


def test_arkane_rotors_applied_alone_states_the_use():
    record = _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=2)
    decision = decide(record)
    assert decision.target == ENSEMBLE and decision.source == "producer_facts"
    assert decision.facts["rotors_used"] == 2


@pytest.mark.parametrize("arkane", ["rrho_1d", "rrho_nd", "rrho_1d_nd"])
def test_arkane_treatment_alone_states_at_least_one_rotor_used(arkane):
    record = _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_treatment=arkane)
    decision = decide(record)
    assert decision.target == ENSEMBLE and decision.source == "producer_facts"
    assert decision.facts["rotors_used"] == 1
    assert decision.facts["rotor_facts"] == {"rotors_used": 1, "rotor_scans": 2, "delocalised_scans": 0}


def test_the_largest_of_the_three_statements_is_the_used_count():
    record = _built("CCCC", _counts(3, 0, succeeded=3), ["hindered_rotor"] * 3,
                    arkane_rotors_applied=2, arkane_treatment="rrho_1d")
    assert decide(record).facts["rotors_used"] == 3
    record = _built("CCCC", _counts(3, 0, succeeded=3), ["hindered_rotor", None, None],
                    arkane_rotors_applied=2, arkane_treatment="rrho_1d")
    assert decide(record).facts["rotors_used"] == 2


def test_arkane_rotors_applied_zero_states_no_rotor_used():
    record = _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=0, arkane_treatment="rrho")
    decision = decide(record)
    assert decision.target == SINGLE
    assert (decision.branch, decision.source) == (UNUSED, "producer_facts")
    assert decision.facts["rotor_facts"] == {"rotors_used": 0, "rotor_scans": 2, "delocalised_scans": 0}


def test_a_nothing_stated_case_passes_no_rotor_use_as_a_fact():
    # two rotors were scanned, every treatment is null (not parsed) and Arkane's two keys are null
    record = _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=None, arkane_treatment=None)
    decision = decide(record)
    assert decision.facts["rotors_used"] is None
    assert decision.facts["rotor_facts"] is None
    assert decision.facts["rotor_facts_note"] == (
        "rotors were scanned and output.yml does not state whether Arkane used any (no torsion treatment, "
        "arkane_rotors_applied or arkane_treatment), so no rotor facts are passed")
    assert decision.target == SINGLE and decision.source == "structure"


@pytest.mark.parametrize("record", [
    pytest.param(_built("CCCC", BUTANE_TWO_ROTORS, [None, None]), id="keys_absent"),
    pytest.param({"label": "X", "smiles": "CCCC", "internal_rotors": BUTANE_TWO_ROTORS}, id="no_statmech"),
    pytest.param({"label": "X", "smiles": "CCCC", "internal_rotors": BUTANE_TWO_ROTORS,
                  "statmech": {"torsions": "none"}}, id="torsions_not_a_list"),
])
def test_scanned_rotors_with_no_statement_of_use_pass_no_facts_whatever_the_shape(record):
    decision = decide(record)
    assert decision.facts["rotors_used"] is None
    assert decision.facts["rotor_facts"] is None
    assert decision.source == "structure"


def test_no_rotor_scanned_and_nothing_stated_is_zero_used():
    decision = decide(_built("CCCC", _counts(2, 0, not_run=2)))
    assert decision.facts["rotors_used"] == 0


# ---------------------------------------------------------------------------
# refusals, each with its exact message
# ---------------------------------------------------------------------------

# A species with no usable SMILES: TCKDB's rule has nothing to read, so the thermo block is sent without a target.
OMISSIONS = [
    pytest.param(
        {"label": "X", "internal_rotors": _counts(0, 0)},
        "output.yml states no smiles for the species, and TCKDB's rule decides from the structure whatever its "
        "rotor facts do not decide",
        id="no_smiles"),
    pytest.param(
        _built("  ", _counts(0, 0)),
        "output.yml states no smiles for the species, and TCKDB's rule decides from the structure whatever its "
        "rotor facts do not decide",
        id="blank_smiles"),
    pytest.param(
        _built("xx", _counts(0, 0)),
        "TCKDB's rule could not read the species: SMILES 'xx' does not parse",
        id="smiles_that_does_not_parse"),
]

REFUSALS = [
    pytest.param(
        _built("CCCC", _counts(1, 2, failed=1)),
        "output.yml states an internal_rotors.delocalised that contradicts the rotor count "
        "(internal_rotors.delocalised is 2, internal_rotors.identified is 1): it must not exceed the identified "
        "count",
        id="delocalised_above_the_identified"),
    pytest.param(
        _built("CCCC", _counts(1, -1, failed=1)),
        "output.yml states internal_rotors.delocalised as -1, which is not a non-negative integer",
        id="negative_delocalised"),
    pytest.param(
        _built("CCCC", _counts(1, 1.5, failed=1)),
        "output.yml states internal_rotors.delocalised as 1.5, which is not a non-negative integer",
        id="fractional_delocalised"),
    pytest.param(
        _built("CCCC", _counts(1, True, failed=1)),
        "output.yml states internal_rotors.delocalised as True, which is not a non-negative integer",
        id="boolean_delocalised"),
    pytest.param(
        _built("CCCC", _counts(None, 0, failed=1)),
        "output.yml states internal_rotors.identified as None beside scan counts, and it is not a "
        "non-negative integer",
        id="scan_counts_without_identified"),
    pytest.param(
        _built("CCCC", _counts(3, 0, succeeded=1, failed=1)),
        "output.yml states internal_rotors.succeeded + failed + not_run = 2 but internal_rotors.identified = 3",
        id="the_scan_counts_do_not_sum_to_identified"),
    pytest.param(
        _built("CCCC", _counts(1, 0, succeeded=1), ["hindered_rotor", "free_rotor"]),
        "output.yml states 2 rotor(s) the statistical mechanics used but only 1 succeeded rotor scan(s) "
        "(internal_rotors.succeeded)",
        id="more_rotors_used_than_scans"),
    pytest.param(
        _built("CCCC", _counts(2, 0, succeeded=1, not_run=1), arkane_rotors_applied=2),
        "output.yml states 2 rotor(s) the statistical mechanics used but only 1 succeeded rotor scan(s) "
        "(internal_rotors.succeeded)",
        id="more_rotors_applied_than_succeeded_scans"),
    pytest.param(
        _built("CCCC", _counts(2, 0, succeeded=1, failed=1), arkane_rotors_applied=2),
        "output.yml states 2 rotor(s) the statistical mechanics used but only 1 succeeded rotor scan(s) "
        "(internal_rotors.succeeded)",
        id="a_failed_scan_is_not_a_scan_the_rotors_used_can_come_from"),
    pytest.param(
        _built("CCCC", {"searched": True, "identified": 2, "delocalised": 0, "succeeded": 1, "failed": None,
                        "not_run": 1}),
        "output.yml states internal_rotors.succeeded, failed and not_run as 1, None and 1: ARC states them all "
        "or none (null when no scan was run), so these contradict each other",
        id="scan_counts_partly_null"),
    pytest.param(
        _built("CCCC", BUTANE_TWO_ROTORS, ["hindered_rotor", "hindered_rotor"], arkane_rotors_applied=0),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor (a statmech.torsions "
        "entry has a hindered_rotor or free_rotor treatment, but statmech.arkane_rotors_applied is 0)",
        id="a_rotor_treatment_beside_arkane_rotors_applied_zero"),
    pytest.param(
        _built("CCCC", BUTANE_TWO_ROTORS, ["free_rotor", None], arkane_treatment="rrho"),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor (a statmech.torsions "
        "entry has a hindered_rotor or free_rotor treatment, but statmech.arkane_treatment is rrho)",
        id="a_rotor_treatment_beside_rrho"),
    pytest.param(
        _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=2, arkane_treatment="rrho"),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor "
        "(statmech.arkane_rotors_applied is 2, but statmech.arkane_treatment is rrho)",
        id="rotors_applied_beside_rrho"),
    pytest.param(
        _built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=0, arkane_treatment="rrho_1d"),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor "
        "(statmech.arkane_treatment is rrho_1d, but statmech.arkane_rotors_applied is 0)",
        id="rrho_1d_beside_rotors_applied_zero"),
]


@pytest.mark.parametrize("record,why", REFUSALS)
def test_the_refusal_names_the_species_and_the_reason(record, why):
    record = dict(record, label="CH3NH2")
    decision = decide(record)
    assert decision.target is None and decision.branch is None and decision.source is None
    assert decision.refusal == why
    assert why.isascii()
    block, warnings = {}, []
    with pytest.raises(ValueError) as caught:
        attach_thermo_target(block, decision, warnings=warnings, warning_field="thermo")
    assert str(caught.value) == _message("CH3NH2", why)
    assert block == {}
    (warning,) = warnings
    assert warning["code"] == CODE
    assert warning["message"] == _message("CH3NH2", why)
    assert warning["field"] == "thermo.thermodynamic_target"
    assert warning["context"]["action"] == "species_not_uploaded"
    assert warning["context"]["label"] == "CH3NH2"


def _omission_message(label, why):
    return (f"[{CODE}] species '{label}': its thermodynamic_target cannot be decided: {why}; the thermo block is "
            "sent without thermodynamic_target, so TCKDB records thermo_target_not_stated and holds the record "
            "back from approval.")


@pytest.mark.parametrize("record,why", OMISSIONS)
def test_no_usable_smiles_is_an_omission_and_not_a_refusal(record, why):
    decision = decide(dict(record, label="CH3NH2"))
    assert decision.target is None and decision.branch is None and decision.source is None
    assert decision.refusal is None
    assert decision.omission == why
    assert why.isascii()


@pytest.mark.parametrize("record,why", OMISSIONS)
def test_an_omitted_target_adds_no_key_no_note_and_one_coded_warning(record, why):
    decision = decide(dict(record, label="CH3NH2"))
    block, warnings = {"h298_kj_mol": -74.6}, []
    attach_thermo_target(block, decision, warnings=warnings, warning_field="thermo")
    assert block == {"h298_kj_mol": -74.6}
    (warning,) = warnings
    assert warning["code"] == CODE
    assert warning["message"] == _omission_message("CH3NH2", why)
    assert warning["message"].isascii()
    assert warning["field"] == "thermo.thermodynamic_target"
    assert warning["context"]["action"] == "thermodynamic_target_omitted"
    assert warning["context"]["label"] == "CH3NH2"
    assert warning["context"]["smiles"] == ((record.get("smiles") or "").strip() or None)


def test_an_omitted_target_leaves_a_note_that_was_already_there_alone():
    block = {"note": "ARC thermo"}
    attach_thermo_target(block, decide({"label": "X", "smiles": "xx", "internal_rotors": _counts(0, 0)}),
                         warnings=[], warning_field="thermo")
    assert block == {"note": "ARC thermo"}


@pytest.mark.parametrize("smiles", [None, "  ", "xx"])
def test_contradictory_facts_refuse_whether_or_not_the_smiles_is_usable(smiles):
    record = _built(smiles, BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=2, arkane_treatment="rrho")
    decision = decide(dict(record, label="CH3NH2"))
    assert decision.omission is None and decision.target is None
    assert decision.refusal == (
        "output.yml contradicts itself about whether the statistical mechanics used a rotor "
        "(statmech.arkane_rotors_applied is 2, but statmech.arkane_treatment is rrho)")


def test_the_schema_flags_have_no_default():
    record, _ = real("methane")
    with pytest.raises(TypeError):
        _decide(record, conformer_key=KEY)


# ---------------------------------------------------------------------------
# the thermo block and the routes
# ---------------------------------------------------------------------------

THERMO = {"h298_kj_mol": -74.6, "s298_j_mol_k": 186.3, "tmin_k": 100.0, "tmax_k": 5000.0,
          "standard_state_pressure_pa": 101325.0,
          "thermo_points": [{"temperature_k": 300.0, "cp_j_mol_k": 35.7, "h_kj_mol": -74.5,
                             "s_j_mol_k": 186.5, "g_kj_mol": -130.5}]}


def test_a_species_with_no_usable_smiles_keeps_its_thermo_block_without_a_target():
    decision = decide({"label": "X", "smiles": None})
    warnings = []
    block = _build_thermo_block(copy.deepcopy(THERMO), calc_keys_by_role={}, target_model="ThermoInBundle",
                                warnings=warnings, energy_level={"method": "wb97xd", "basis": "def2tzvp"},
                                thermodynamic_target=decision)
    assert block is not None and "thermodynamic_target" not in block
    assert block["h298_kj_mol"] == -74.6
    assert [w["code"] for w in warnings if w["code"] == CODE] == [CODE]


def test_a_species_with_contradictory_facts_leaves_no_thermo_block():
    decision = decide(_built("CCCC", BUTANE_TWO_ROTORS, [None, None], arkane_rotors_applied=2,
                              arkane_treatment="rrho"))
    with pytest.raises(ValueError):
        _build_thermo_block(copy.deepcopy(THERMO), calc_keys_by_role={}, target_model="ThermoInBundle",
                            warnings=[], energy_level={"method": "wb97xd", "basis": "def2tzvp"},
                            thermodynamic_target=decision)


def _submit_species(tmp_path, record):
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = _adapter(tmp_path).submit_computed_species_from_output(
            output_doc=_fake_output_doc(), species_record=record)
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedSpeciesUploadRequest, payload)
    return payload, outcome


def _record(name="allyl", **changes):
    """The adapter test species given the real record's SMILES and rotor facts."""
    real_record, _ = real(name)
    record = _full_record()
    record.update(label="ethanol", smiles=real_record["smiles"], statmech=real_record["statmech"])
    record.pop("internal_rotors", None)
    if "internal_rotors" in real_record:  # a schema 1.0 record states none
        record["internal_rotors"] = real_record["internal_rotors"]
    record.update(changes)
    return record


def test_the_species_route_sends_the_target_and_records_kind_branch_source_and_facts(tmp_path):
    payload, outcome = _submit_species(tmp_path, _record("allyl"))
    assert payload["thermo"]["thermodynamic_target"] == ENSEMBLE
    (warning,) = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert json.loads(outcome.sidecar_path.read_text())["warnings"] == outcome.warnings
    assert warning["field"] == "thermo.thermodynamic_target"
    assert warning["context"] == {
        "source": "structure", "action": "thermo_target_declared", "label": "ethanol",
        "kind": "equilibrium_ensemble", "branch": "no rotor and no ring",
        "smiles": "[CH2]C=C",
        "internal_rotors.searched": True, "internal_rotors.identified": 1, "internal_rotors.delocalised": 1,
        "internal_rotors.succeeded": 0, "internal_rotors.failed": 1, "internal_rotors.not_run": 0,
        "statmech.torsions.treatment": [], "statmech.arkane_rotors_applied": 0, "statmech.arkane_treatment": "rrho",
        "rotors_used": 0,
        "rotor_facts": {"rotors_used": 0, "rotor_scans": 0, "delocalised_scans": 0}, "rotor_facts_note": None}
    assert "TCKDB's own rule" in warning["message"]


def test_the_sidecar_context_names_why_no_facts_were_passed(tmp_path):
    record = _record("allyl", internal_rotors={"searched": False, "identified": None, "delocalised": None,
                                                "succeeded": None, "failed": None, "not_run": None})
    _, outcome = _submit_species(tmp_path, record)
    (warning,) = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert warning["context"]["rotor_facts"] is None
    assert warning["context"]["rotor_facts_note"] == "internal_rotors.searched is not true"


def test_the_species_route_names_its_conformer_for_a_single_conformer_target(tmp_path):
    payload, outcome = _submit_species(tmp_path, _record("sec_propyl_scans_failed"))
    target = payload["thermo"]["thermodynamic_target"]
    assert target["kind"] == "single_conformer"
    assert target["conformer_key"] in {c["key"] for c in payload["conformers"]}
    (warning,) = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    # its two failed scans are not scans, so the structure (not a scan count) decides it
    assert (warning["context"]["branch"], warning["context"]["source"]) == (UNUSED, "structure")
    assert warning["context"]["conformer_key"] == target["conformer_key"]
    assert payload["thermo"]["note"].endswith(STRUCTURE_SENTENCE)


SMILES_NOT_READ = "TCKDB's rule could not read the species: SMILES 'xx' does not parse"


def test_the_species_route_sends_the_thermo_without_a_target_for_a_smiles_rdkit_cannot_read(tmp_path):
    payload, outcome = _submit_species(tmp_path, _record("allyl", smiles="xx"))
    assert "thermodynamic_target" not in payload["thermo"]
    assert payload["thermo"]["h298_kj_mol"] is not None
    assert STRUCTURE_SENTENCE not in payload["thermo"].get("note", "")
    (warning,) = [w for w in outcome.warnings if w["code"] == CODE]
    assert warning["message"] == _omission_message("ethanol", SMILES_NOT_READ)
    assert warning["context"]["action"] == "thermodynamic_target_omitted"
    assert not [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert json.loads(outcome.sidecar_path.read_text())["warnings"] == outcome.warnings


def test_a_species_with_no_smiles_is_still_stopped_by_its_species_entry(tmp_path):
    # TCKDB requires a SMILES on the species entry, so the thermo block is never built for such a species
    with pytest.raises(ValueError, match="has no smiles"):
        _submit_species(tmp_path, _record("allyl", smiles=None))
    assert not list(tmp_path.rglob("*.json"))


CONTRADICTION = (
    "output.yml contradicts itself about whether the statistical mechanics used a rotor "
    "(statmech.arkane_rotors_applied is 2, but statmech.arkane_treatment is rrho)")


def test_the_species_route_refuses_contradictory_facts_and_writes_nothing(tmp_path):
    record = _record("allyl")
    record["statmech"] = dict(record["statmech"], arkane_rotors_applied=2, arkane_treatment="rrho")
    with pytest.raises(ValueError) as caught:
        _submit_species(tmp_path, record)
    assert str(caught.value) == _message("ethanol", CONTRADICTION)
    assert not list(tmp_path.rglob("*.json"))


def test_contradictory_facts_on_a_species_with_an_unreadable_smiles_still_refuse(tmp_path):
    record = _record("allyl", smiles="xx")
    record["statmech"] = dict(record["statmech"], arkane_rotors_applied=2, arkane_treatment="rrho")
    with pytest.raises(ValueError) as caught:
        _submit_species(tmp_path, record)
    assert str(caught.value) == _message("ethanol", CONTRADICTION)
    assert not list(tmp_path.rglob("*.json"))


STRUCTURE_SENTENCE = (
    "thermodynamic_target was decided by TCKDB's thermo_target_from_structure from the species' SMILES, "
    "because the rotor facts output.yml states, if any, do not decide it.")


def test_a_target_decided_by_the_structure_says_so_in_the_thermo_note(tmp_path):
    payload, _ = _submit_species(tmp_path, _record("allyl"))
    assert payload["thermo"]["note"].endswith(STRUCTURE_SENTENCE)
    assert STRUCTURE_SENTENCE.isascii()


def test_a_target_decided_by_the_structure_is_appended_to_a_note_already_there():
    block = {"note": "ARC thermo"}
    decision = decide(real("allyl")[0])
    attach_thermo_target(block, decision, warnings=[], warning_field="thermo")
    assert block["note"] == f"ARC thermo; {STRUCTURE_SENTENCE}"


def test_a_target_decided_from_the_facts_adds_no_sentence_to_the_note(tmp_path):
    payload, _ = _submit_species(tmp_path, _record("butyl_two_used_one_failed"))
    assert STRUCTURE_SENTENCE not in payload["thermo"].get("note", "")
    block = {}
    attach_thermo_target(block, decide(real("butane_used")[0]), warnings=[], warning_field="thermo")
    assert "note" not in block


def test_the_reaction_bundle_marks_a_structure_decided_participant_in_its_thermo_note(tmp_path):
    payload, _ = _submit_reaction(tmp_path, _reaction_doc())
    thermos = [sp["thermo"] for sp in payload["species"] if "thermo" in sp]
    assert thermos and all(STRUCTURE_SENTENCE in t["note"] for t in thermos)  # every participant: no rotor, no ring


def test_a_species_without_thermo_needs_no_rdkit_and_no_smiles_check(tmp_path):
    record = _record("allyl", smiles="xx")
    record["thermo"] = None
    with _chemistry_import_blocked():
        payload, _ = _submit_species(tmp_path, record)
    assert "thermo" not in payload


def _chemistry_import_blocked():
    """Importing tckdb_schemas.chemistry (RDKit) raises while this is active."""
    import sys
    blocked = {name: None for name in list(sys.modules) if name.startswith("tckdb_schemas.chemistry")}
    blocked["tckdb_schemas.chemistry"] = None
    return mock.patch.dict(sys.modules, blocked)


def test_a_species_with_thermo_does_need_the_chemistry_toolkit(tmp_path):
    with _chemistry_import_blocked(), pytest.raises(ImportError):
        _submit_species(tmp_path, _record("allyl"))


def test_a_species_without_thermo_needs_no_target(tmp_path):
    record = _record("allyl", smiles="xx")
    record["thermo"] = None
    payload, _ = _submit_species(tmp_path, record)
    assert "thermo" not in payload


def _submit_reaction(tmp_path, doc):
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = _adapter(tmp_path).submit_computed_reaction_from_output(
            output_doc=doc, reaction_record=_reaction_record())
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload, outcome


def _reaction_doc():
    doc = _reaction_output_doc()
    for sp in doc["species"]:
        sp["thermo"] = copy.deepcopy(_full_record()["thermo"])
        sp["internal_rotors"] = _counts(0, 0)
        sp["is_cyclic"] = False
    return doc


def test_the_reaction_bundle_states_a_target_for_every_participant(tmp_path):
    doc = _reaction_doc()
    payload, outcome = _submit_reaction(tmp_path, doc)
    expected = {sp["label"]: thermo_target_from_structure(sp["smiles"], rotor_facts=RotorFacts(0, 0)).kind
                for sp in doc["species"]}
    assert [sp["thermo"]["thermodynamic_target"]["kind"] for sp in payload["species"] if "thermo" in sp] == [
        expected[sp["label"]] for sp in doc["species"] if sp.get("thermo")]
    declared = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert [w["field"] for w in declared] == [
        f"species[{sp['key']}].thermo.thermodynamic_target" for sp in payload["species"]]


def test_a_reaction_bundle_without_thermo_needs_no_rdkit(tmp_path):
    doc = _reaction_doc()
    for sp in doc["species"]:
        sp["thermo"] = None
        sp["smiles"] = "xx"
    with _chemistry_import_blocked():
        payload, _ = _submit_reaction(tmp_path, doc)
    assert not any("thermo" in sp for sp in payload["species"])


def test_one_participant_rdkit_cannot_read_is_sent_without_a_target_and_the_bundle_goes(tmp_path):
    doc = _reaction_doc()
    victim = doc["species"][2]
    victim["smiles"] = "xx"
    payload, outcome = _submit_reaction(tmp_path, doc)
    thermos = {sp["key"]: sp["thermo"] for sp in payload["species"] if "thermo" in sp}
    without = [key for key, thermo in thermos.items() if "thermodynamic_target" not in thermo]
    assert len(thermos) == len(doc["species"]) and len(without) == 1
    (warning,) = [w for w in outcome.warnings if w["code"] == CODE]
    assert warning["field"] == f"species[{without[0]}].thermo.thermodynamic_target"
    assert warning["message"] == _omission_message(victim["label"], SMILES_NOT_READ)
    declared = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert len(declared) == len(doc["species"]) - 1


def test_one_participant_with_contradictory_facts_fails_the_bundle_and_names_it(tmp_path):
    doc = _reaction_doc()
    victim = doc["species"][2]
    victim["statmech"] = {"torsions": [], "arkane_rotors_applied": 2, "arkane_treatment": "rrho"}
    with pytest.raises(ValueError) as caught:
        _submit_reaction(tmp_path, doc)
    assert str(caught.value) == _message(victim["label"], CONTRADICTION)
    assert not list(tmp_path.rglob("*.json"))
