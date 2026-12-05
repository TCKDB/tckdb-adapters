"""The ``thermodynamic_target`` of a thermo block, decided from facts output.yml states (output 1.4).

One species per branch with the literal target it must get, each refusal with its exact message,
the routes (computed species, computed reaction: one undecidable participant fails the bundle) and
the sidecar record of the branch and the facts the decision read.
"""

import copy
import json
import os
from unittest import mock

import pytest

from _contract import contract_validate
from test_adapter import _fake_output_doc, _full_record, _reaction_output_doc, _reaction_record
from test_thermo_enthalpy_declaration import _adapter
from tckdb_arc.adapter import _build_thermo_block
from tckdb_arc.thermo_target import decide_thermo_target as _decide_for_schema
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest
from tckdb_schemas.workflows.computed_species_upload import ComputedSpeciesUploadRequest

KEY = "c0"


def decide_thermo_target(record, *, conformer_key):
    """The decision for a record of an output 1.4 document (every fact is read)."""
    return _decide_for_schema(record, conformer_key=conformer_key, schema_1_3=True, schema_1_4=True)

ENSEMBLE = {"kind": "equilibrium_ensemble"}
SINGLE = {"kind": "single_conformer", "conformer_key": KEY}
CODE = "thermo_target_not_decidable"


def _rotors(identified=0, *, searched=True):
    return {"searched": searched, "identified": identified, "succeeded": identified, "failed": 0, "not_run": 0}


_UNSET = object()


def _species(*, label="X", is_cyclic=False, internal_rotors=None, statmech=_UNSET):
    record = {"label": label, "is_cyclic": is_cyclic}
    if internal_rotors is not None:
        record["internal_rotors"] = internal_rotors
    if statmech is not _UNSET:
        record["statmech"] = statmech
    return record


def _torsions(*treatments):
    return [{"treatment": t, "atom_indices": [1, 2, 3, 4], "symmetry_number": 3} for t in treatments]


def _message(label, why):
    return (f"[{CODE}] species '{label}': its thermodynamic_target cannot be decided: {why}; "
            "the species is not uploaded.")


# ---------------------------------------------------------------------------
# the branches, one species each, with the literal target
# ---------------------------------------------------------------------------

BRANCHES = [
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"torsions": _torsions("hindered_rotor", "free_rotor")}),
        ENSEMBLE, "rotor_used",
        id="a_torsion_has_a_rotor_treatment"),
    pytest.param(
        _species(internal_rotors=_rotors(3), statmech={"arkane_rotors_applied": 2, "arkane_treatment": "rrho_1d",
                                                       "torsions": _torsions("hindered_rotor", "free_rotor")}),
        ENSEMBLE, "rotor_used",
        id="arkane_applied_rotors"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"arkane_treatment": "rrho_nd", "torsions": []}),
        ENSEMBLE, "rotor_used",
        id="arkane_treatment_names_a_rotor_mode"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"arkane_rotors_applied": 0, "arkane_treatment": "rrho",
                                                       "torsions": _torsions(None, None)}),
        SINGLE, "rotors_identified_none_used",
        id="rotors_identified_arkane_applied_none"),
    pytest.param(
        _species(internal_rotors=_rotors(1), statmech={"arkane_treatment": "rrho", "torsions": []}),
        SINGLE, "rotors_identified_none_used",
        id="rotors_identified_treatment_rrho"),
    pytest.param(
        _species(internal_rotors=_rotors(0), statmech={"arkane_rotors_applied": 0, "arkane_treatment": "rrho",
                                                       "torsions": []}),
        ENSEMBLE, "no_rotor_no_ring",
        id="no_rotor_no_ring"),
    pytest.param(
        _species(internal_rotors=_rotors(0), statmech=None),
        ENSEMBLE, "no_rotor_no_ring",
        id="no_rotor_no_ring_monoatomic_without_statmech"),
    pytest.param(
        _species(is_cyclic=True, internal_rotors=_rotors(0), statmech={"arkane_rotors_applied": 0,
                                                                       "arkane_treatment": "rrho", "torsions": []}),
        SINGLE, "ring_no_rotor",
        id="ring_no_rotor"),
]


@pytest.mark.parametrize("record,target,branch", BRANCHES)
def test_the_branch_gets_the_literal_target(record, target, branch):
    decision = decide_thermo_target(record, conformer_key=KEY)
    assert decision.refusal is None
    assert decision.target == target
    assert decision.branch == branch


def test_a_ring_with_rotors_used_is_an_ensemble_whatever_is_cyclic_says():
    record = _species(is_cyclic=True, internal_rotors=_rotors(1), statmech={"torsions": _torsions("hindered_rotor")})
    assert decide_thermo_target(record, conformer_key=KEY).target == ENSEMBLE


def test_a_ring_that_has_rotors_none_used_names_the_conformer():
    record = _species(is_cyclic=True, internal_rotors=_rotors(1), statmech={"arkane_rotors_applied": 0})
    assert decide_thermo_target(record, conformer_key="r3_conf0").target == {
        "kind": "single_conformer", "conformer_key": "r3_conf0"}


def test_a_listed_torsion_is_not_a_used_one():
    """ARC lists rotors Arkane then dropped; only a stated treatment says one was used."""
    record = _species(internal_rotors=_rotors(2), statmech={
        "arkane_rotors_applied": 0, "arkane_treatment": "rrho", "torsions": _torsions(None, None)})
    assert decide_thermo_target(record, conformer_key=KEY).branch == "rotors_identified_none_used"


# ---------------------------------------------------------------------------
# the refusals, each with its exact message
# ---------------------------------------------------------------------------

NO_INTERNAL_ROTORS = (
    "output.yml states no internal_rotors (a species record of schema 1.4 or later has it), and no "
    "statmech.torsions treatment or statmech.arkane_rotors_applied (schema 1.3 or later) says a rotor was used")

REFUSALS = [
    pytest.param(
        _species(), NO_INTERNAL_ROTORS, id="no_internal_rotors"),
    pytest.param(
        _species(internal_rotors={"identified": 1}), NO_INTERNAL_ROTORS, id="internal_rotors_without_searched"),
    pytest.param(
        _species(internal_rotors=_rotors(0, searched=False)),
        "output.yml states internal_rotors.searched is false, so ARC records no rotor search for this species "
        "and the rule has no rotor count to read",
        id="searched_false"),
    pytest.param(
        _species(internal_rotors={"searched": True}),
        "output.yml states internal_rotors.searched is true but no internal_rotors.identified count",
        id="no_identified_count"),
    pytest.param(
        _species(is_cyclic=None, internal_rotors=_rotors(0)),
        "ARC identified no rotor but output.yml states no is_cyclic (null or absent), so it does not say "
        "whether the species has a ring",
        id="no_rotor_and_is_cyclic_null"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"torsions": _torsions(None, None)}),
        "ARC identified 2 rotor(s) but output.yml does not state whether the statistical mechanics used any: "
        "statmech.arkane_rotors_applied is not stated, statmech.arkane_treatment is not stated and no "
        "statmech.torsions treatment is stated as hindered_rotor or free_rotor",
        id="rotors_identified_and_the_treatment_is_not_stated"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech=None),
        "ARC identified 2 rotor(s) but output.yml does not state whether the statistical mechanics used any: "
        "statmech.arkane_rotors_applied is not stated, statmech.arkane_treatment is not stated and no "
        "statmech.torsions treatment is stated as hindered_rotor or free_rotor",
        id="rotors_identified_and_statmech_is_null"),
    pytest.param(
        _species(internal_rotors=_rotors(1), statmech={"torsions": []}),
        "ARC identified 1 rotor(s) but output.yml does not state whether the statistical mechanics used any: "
        "statmech.arkane_rotors_applied is not stated, statmech.arkane_treatment is not stated and no "
        "statmech.torsions treatment is stated as hindered_rotor or free_rotor",
        id="an_empty_rotor_list_is_not_read_as_none_used"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"arkane_treatment": "rrao", "torsions": _torsions(None)}),
        "ARC identified 2 rotor(s) but output.yml does not state whether the statistical mechanics used any: "
        "statmech.arkane_rotors_applied is not stated, statmech.arkane_treatment is rrao and no "
        "statmech.torsions treatment is stated as hindered_rotor or free_rotor",
        id="an_unrecognised_arkane_treatment_is_not_read_as_none_used"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"arkane_rotors_applied": 0,
                                                       "torsions": _torsions("hindered_rotor")}),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor (a statmech.torsions "
        "entry has a hindered_rotor or free_rotor treatment, but statmech.arkane_rotors_applied is 0)",
        id="a_rotor_treatment_beside_zero_rotors_applied"),
    pytest.param(
        _species(internal_rotors=_rotors(2), statmech={"arkane_rotors_applied": 2, "arkane_treatment": "rrho"}),
        "output.yml contradicts itself about whether the statistical mechanics used a rotor "
        "(statmech.arkane_rotors_applied is 2, but statmech.arkane_treatment is rrho)",
        id="rotors_applied_beside_rrho"),
    pytest.param(
        _species(internal_rotors=_rotors(0), statmech={"arkane_rotors_applied": 1}),
        "output.yml states that ARC identified no rotor (internal_rotors.identified is 0) and that the "
        "statistical mechanics used one (statmech.arkane_rotors_applied is 1)",
        id="a_rotor_used_though_none_identified"),
]


@pytest.mark.parametrize("record,why", REFUSALS)
def test_the_refusal_names_the_species_and_the_missing_fact(record, why):
    record = dict(record, label="CH3NH2")
    decision = decide_thermo_target(record, conformer_key=KEY)
    assert decision.target is None
    assert decision.refusal == why
    block = {}
    warnings = []
    from tckdb_arc.thermo_target import attach_thermo_target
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


def test_the_message_is_ascii():
    for param in REFUSALS:
        decision = decide_thermo_target(dict(param.values[0], label="X"), conformer_key=KEY)
        assert decision.refusal.isascii()


def test_the_decision_never_reads_smiles_or_geometry():
    """A methane SMILES and a ring-shaped geometry change nothing: the facts are the species' own keys."""
    base = _species(internal_rotors=_rotors(0), is_cyclic=False)
    decorated = dict(base, smiles="C1CCCCC1", xyz="C 0 0 0\nH 1 0 0", formula="C6H12", adjlist="1 C u0 p0 c0")
    assert decide_thermo_target(decorated, conformer_key=KEY).target == ENSEMBLE
    bare = dict(_species(), smiles="C", xyz=None)
    assert decide_thermo_target(bare, conformer_key=KEY).target is None


# ---------------------------------------------------------------------------
# the thermo block and the routes
# ---------------------------------------------------------------------------

THERMO = {"h298_kj_mol": -74.6, "s298_j_mol_k": 186.3, "tmin_k": 100.0, "tmax_k": 5000.0,
          "standard_state_pressure_pa": 101325.0,
          "thermo_points": [{"temperature_k": 300.0, "cp_j_mol_k": 35.7, "h_kj_mol": -74.5,
                             "s_j_mol_k": 186.5, "g_kj_mol": -130.5}]}


def test_a_refused_species_leaves_no_thermo_block():
    decision = decide_thermo_target(_species(), conformer_key=KEY)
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


def _record(**changes):
    record = _full_record()
    record.update(label="ethanol", is_cyclic=False, internal_rotors=_rotors(0))
    record.update(changes)
    return record


def test_the_species_route_sends_the_ensemble_target_and_records_the_branch_and_facts(tmp_path):
    payload, outcome = _submit_species(tmp_path, _record())
    assert payload["thermo"]["thermodynamic_target"] == ENSEMBLE
    (warning,) = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert json.loads(outcome.sidecar_path.read_text())["warnings"] == outcome.warnings
    assert warning["field"] == "thermo.thermodynamic_target"
    assert warning["context"] == {
        "source": "tckdb_arc_self_check", "action": "thermo_target_declared", "label": "ethanol",
        "kind": "equilibrium_ensemble", "branch": "no_rotor_no_ring",
        "is_cyclic": False, "internal_rotors.searched": True, "internal_rotors.identified": 0,
        "internal_rotors.succeeded": 0, "internal_rotors.delocalised_stated": False,
            "internal_rotors.delocalised": None, "internal_rotors.not_delocalised": 0,
            "statmech.torsions": None, "statmech.torsions.treatment": None,
        "statmech.arkane_rotors_applied": None, "statmech.arkane_treatment": None}
    assert "depositor's declaration" in warning["message"]


def test_the_species_route_names_its_conformer_for_a_single_conformer_target(tmp_path):
    record = _record(is_cyclic=True)
    payload, outcome = _submit_species(tmp_path, record)
    target = payload["thermo"]["thermodynamic_target"]
    assert target["kind"] == "single_conformer"
    assert target["conformer_key"] in {c["key"] for c in payload["conformers"]}
    (warning,) = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert warning["context"]["branch"] == "ring_no_rotor"
    assert warning["context"]["conformer_key"] == target["conformer_key"]


def test_the_species_route_refuses_an_undecidable_species_and_writes_nothing(tmp_path):
    record = _record()
    del record["internal_rotors"]
    with pytest.raises(ValueError) as caught:
        _submit_species(tmp_path, record)
    assert str(caught.value) == _message("ethanol", NO_INTERNAL_ROTORS)
    assert not list(tmp_path.rglob("*.json"))


def test_a_species_without_thermo_needs_no_target(tmp_path):
    record = _record()
    del record["internal_rotors"]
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
        sp["is_cyclic"] = False
        sp["internal_rotors"] = _rotors(0)
    return doc


def test_the_reaction_bundle_states_a_target_for_every_participant(tmp_path):
    payload, outcome = _submit_reaction(tmp_path, _reaction_doc())
    assert [sp["thermo"]["thermodynamic_target"] for sp in payload["species"] if "thermo" in sp] == [ENSEMBLE] * 4
    declared = [w for w in outcome.warnings if w["code"] == "thermo_target_declared"]
    assert [w["field"] for w in declared] == [
        f"species[{sp['key']}].thermo.thermodynamic_target" for sp in payload["species"]]


def test_a_ring_participant_names_its_own_conformer_in_the_bundle(tmp_path):
    doc = _reaction_doc()
    doc["species"][1]["is_cyclic"] = True
    payload, _ = _submit_reaction(tmp_path, doc)
    block = payload["species"][1]
    target = block["thermo"]["thermodynamic_target"]
    assert target["kind"] == "single_conformer"
    assert target["conformer_key"] in {c["key"] for c in block["conformers"]}


def test_one_undecidable_participant_fails_the_bundle_and_names_it(tmp_path):
    doc = _reaction_doc()
    victim = doc["species"][2]
    del victim["internal_rotors"]
    with pytest.raises(ValueError) as caught:
        _submit_reaction(tmp_path, doc)
    assert str(caught.value) == _message(victim["label"], NO_INTERNAL_ROTORS)
    assert not list(tmp_path.rglob("*.json"))


# ---------------------------------------------------------------------------
# an older document's thermo is refused even when the record carries the 1.4 keys (no stand-in here)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("version", ["1.2", "1.3"])
def test_the_species_route_does_not_read_the_1_4_keys_of_an_older_document(tmp_path, version):
    """``is_cyclic`` and ``internal_rotors`` on a 1.2 or 1.3 record are not a statement of that document."""
    doc = _fake_output_doc()
    doc["schema_version"] = version
    with pytest.raises(ValueError) as caught:
        with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
            _adapter(tmp_path).submit_computed_species_from_output(
                output_doc=doc, species_record=_record())
    assert str(caught.value) == _message("ethanol", NO_INTERNAL_ROTORS)
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("version", ["1.2", "1.3"])
def test_the_reaction_bundle_does_not_read_the_1_4_keys_of_an_older_document(tmp_path, version):
    doc = _reaction_doc()
    doc["schema_version"] = version
    first = next(sp for sp in doc["species"] if sp.get("thermo"))
    with pytest.raises(ValueError) as caught:
        _submit_reaction(tmp_path, doc)
    assert str(caught.value) == _message(first["label"], NO_INTERNAL_ROTORS)
    assert not list(tmp_path.rglob("*.json"))


def test_the_schema_flags_have_no_default():
    with pytest.raises(TypeError):
        _decide_for_schema(_species(internal_rotors=_rotors(0)), conformer_key=KEY)
