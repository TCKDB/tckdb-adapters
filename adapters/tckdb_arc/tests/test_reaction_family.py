"""The reaction-family fields of a reaction block, from ARC's ``reactions[].family``.

A name on TCKDB's list (a spelling variant included) is sent as the listed name, with no note and no
flag. A name that is not listed but for which TCKDB suggests listed names is a near match: no family
field is sent and ``reaction_family_near_match_omitted`` names the suggestions. A name close to none is
sent with ``reaction_family_not_listed: true`` and a source note saying it is the name output.yml states,
and reported as ``reaction_family_not_listed``.
"""

import copy
import json
import os
from unittest import mock

import pytest

from _contract import contract_validate
from test_adapter import _reaction_output_doc, _reaction_record
from test_thermo_enthalpy_declaration import _adapter
from tckdb_arc.adapter import _reaction_family_fields
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest
from tckdb_schemas.workflows.transition_state_upload import TransitionStateUploadRequest

NOTE = "reaction family name as ARC's output.yml states it (reactions[].family)"
NOTE_WITH_SOURCE = "reaction family name as ARC's output.yml states it (reactions[].family, family_source: {})"


@pytest.mark.parametrize("name", ["H_Abstraction", "intra_H_migration", "R_Recombination", "1+2_Cycloaddition"])
def test_a_listed_name_is_sent_alone(name):
    warnings = []
    assert _reaction_family_fields({"family": name}, warnings=warnings) == {"reaction_family": name}
    assert warnings == []


@pytest.mark.parametrize("name,listed", [
    (" H_Abstraction ", "H_Abstraction"), ("h abstraction", "H_Abstraction"),
    ("Surface_Proton_Reduction_Beta", "Surface_Proton_Electron_Reduction_Beta"),
    ("H-Abstraction", "H_Abstraction"), ("INTRA_H_MIGRATION", "intra_H_migration")])
def test_a_spelling_variant_of_a_listed_name_is_sent_as_the_listed_name_without_the_flag(name, listed):
    warnings = []
    assert _reaction_family_fields({"family": name, "family_source": "rmg"}, warnings=warnings) == {
        "reaction_family": listed}
    assert warnings == []


def test_an_unlisted_name_is_flagged_and_says_where_it_came_from():
    warnings = []
    fields = _reaction_family_fields({"family": "Made_Up_Family"}, warnings=warnings, field="reaction_family")
    assert fields == {"reaction_family": "Made_Up_Family", "reaction_family_source_note": NOTE,
                      "reaction_family_not_listed": True}
    (warning,) = warnings
    assert warning["code"] == "reaction_family_not_listed"
    assert warning["field"] == "reaction_family"
    assert warning["context"] == {
        "source": "tckdb_arc_self_check", "action": "reaction_family_not_listed_sent",
        "reaction_family": "Made_Up_Family", "family_source": None}
    assert warning["message"].isascii()


@pytest.mark.parametrize("name", ["carbonyl_based_hydrolysis", "ether_hydrolysis", "nitrile_hydrolysis"])
def test_a_hydrolysis_family_of_arcs_own_is_sent_flagged_as_not_listed(name):
    """ARC's own families stay unlisted beside the ones TCKDB defines."""
    assert _reaction_family_fields({"family": name, "family_source": "rule"}) == {
        "reaction_family": name,
        "reaction_family_source_note": NOTE_WITH_SOURCE.format("rule"),
        "reaction_family_not_listed": True,
    }


def test_the_source_note_carries_the_family_source_when_output_yml_states_one():
    fields = _reaction_family_fields({"family": "Made_Up_Family", "family_source": "rmg_database"})
    assert fields["reaction_family_source_note"] == NOTE_WITH_SOURCE.format("rmg_database")


def test_a_near_match_sends_no_family_field_and_reports_the_names_it_is_near():
    """With the flag the near-match check is skipped; without it TCKDB answers 422 reaction_family_near_match."""
    warnings = []
    record = {"label": "CHO + CH4 <=> CH2O + CH3", "family": "H_Abstract", "family_source": "rmg"}
    assert _reaction_family_fields(record, warnings=warnings, field="reaction_family") == {}
    (warning,) = warnings
    assert warning["code"] == "reaction_family_near_match_omitted"
    assert warning["field"] == "reaction_family"
    assert warning["context"] == {
        "source": "tckdb_arc_self_check", "action": "reaction_family_omitted",
        "reaction": "CHO + CH4 <=> CH2O + CH3", "reaction_family": "H_Abstract",
        "suggested_families": ["H_Abstraction", "F_Abstraction"]}
    assert warning["message"].isascii()
    assert "'CHO + CH4 <=> CH2O + CH3'" in warning["message"]
    assert "'H_Abstract'" in warning["message"]
    assert "H_Abstraction, F_Abstraction" in warning["message"]


def test_the_messages_escape_a_non_ascii_family_name_and_reaction_label():
    near = []
    _reaction_family_fields(
        {"label": "H + CH4 \u2192 H2 + CH3", "family": "H_Abstract\u00e9"}, warnings=near)
    (warning,) = near
    assert warning["code"] == "reaction_family_near_match_omitted"
    assert warning["message"].isascii()
    assert "'H + CH4 \\u2192 H2 + CH3'" in warning["message"] and "'H_Abstract\\xe9'" in warning["message"]
    assert "H_Abstraction" in warning["message"]
    far = []
    _reaction_family_fields({"family": "Famille invent\u00e9e"}, warnings=far)
    (warning,) = far
    assert warning["code"] == "reaction_family_not_listed"
    assert warning["message"].isascii() and "'Famille invent\\xe9e'" in warning["message"]


def test_a_far_off_name_is_flagged_and_carries_its_note():
    fields = _reaction_family_fields({"family": "An invented family"})
    assert fields == {"reaction_family": "An invented family", "reaction_family_source_note": NOTE,
                      "reaction_family_not_listed": True}


@pytest.mark.parametrize("record", [{}, {"family": None}, {"family": ""}, {"family": "  "}, {"family": 7}])
def test_no_family_sends_no_family_fields(record):
    warnings = []
    assert _reaction_family_fields(record, warnings=warnings) == {}
    assert warnings == []


def _bundle(tmp_path, family):
    doc = _reaction_output_doc()
    record = {**_reaction_record(), "family": family}
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = _adapter(tmp_path).submit_computed_reaction_from_output(output_doc=doc, reaction_record=record)
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload, outcome.warnings


def _ts(tmp_path, family):
    doc = _reaction_output_doc()
    doc["transition_states"][0]["converged"] = True
    record = {**_reaction_record(), "family": family}
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = _adapter(tmp_path).submit_computed_ts_from_output(
            output_doc=copy.deepcopy(doc), ts_record=doc["transition_states"][0], reaction_record=record)
    payload = json.loads(outcome.payload_path.read_text())
    contract_validate(TransitionStateUploadRequest, payload)
    return payload["reaction"], outcome.warnings


def _family_keys(block):
    return {k: v for k, v in block.items() if k.startswith("reaction_family")}


def test_the_bundle_route_sends_a_listed_family_alone(tmp_path):
    payload, warnings = _bundle(tmp_path, "H_Abstraction")
    assert _family_keys(payload) == {"reaction_family": "H_Abstraction"}
    assert "reaction_family_not_listed" not in [w["code"] for w in warnings]


def test_the_bundle_route_flags_an_unlisted_family(tmp_path):
    payload, warnings = _bundle(tmp_path, "Made_Up_Family")
    assert _family_keys(payload) == {
        "reaction_family": "Made_Up_Family", "reaction_family_source_note": NOTE,
        "reaction_family_not_listed": True}
    (warning,) = [w for w in warnings if w["code"] == "reaction_family_not_listed"]
    assert warning["field"] == "reaction_family"


def test_the_standalone_ts_route_sends_a_listed_family_alone(tmp_path):
    reaction, warnings = _ts(tmp_path, "intra_H_migration")
    assert _family_keys(reaction) == {"reaction_family": "intra_H_migration"}
    assert "reaction_family_not_listed" not in [w["code"] for w in warnings]


def test_the_standalone_ts_route_flags_an_unlisted_family(tmp_path):
    reaction, warnings = _ts(tmp_path, "Made_Up_Family")
    assert _family_keys(reaction) == {
        "reaction_family": "Made_Up_Family", "reaction_family_source_note": NOTE,
        "reaction_family_not_listed": True}
    (warning,) = [w for w in warnings if w["code"] == "reaction_family_not_listed"]
    assert warning["field"] == "reaction.reaction_family"


def test_the_bundle_route_omits_a_near_match_and_uploads_the_rest(tmp_path):
    payload, warnings = _bundle(tmp_path, "H_Abstract")
    assert _family_keys(payload) == {}
    assert payload["species"] and payload["reactant_keys"] and payload["product_keys"]
    (warning,) = [w for w in warnings if w["code"] == "reaction_family_near_match_omitted"]
    assert warning["context"]["suggested_families"] == ["H_Abstraction", "F_Abstraction"]
    assert "reaction_family_not_listed" not in [w["code"] for w in warnings]


def test_the_standalone_ts_route_omits_a_near_match_and_uploads_the_rest(tmp_path):
    reaction, warnings = _ts(tmp_path, "H_Abstract")
    assert _family_keys(reaction) == {}
    assert reaction["reactants"] and reaction["products"]
    (warning,) = [w for w in warnings if w["code"] == "reaction_family_near_match_omitted"]
    assert warning["field"] == "reaction.reaction_family"


def test_the_bundle_route_sends_a_variant_of_a_listed_name_as_the_listed_name(tmp_path):
    payload, warnings = _bundle(tmp_path, "h abstraction")
    assert _family_keys(payload) == {"reaction_family": "H_Abstraction"}
    assert warnings == [] or all(not w["code"].startswith("reaction_family") for w in warnings)
