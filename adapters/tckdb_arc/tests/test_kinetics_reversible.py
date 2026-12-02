"""The kinetics block's ``reversible``: true only where Arkane's kinetics output reports a reverse rate.

ARC's Arkane kinetics job writes ``<project>/calcs/statmech/kinetics/output.py``. For a reaction it
computed, that file holds the reverse rate (a ``k_rev (TST+T)`` Arrhenius fit and a table); for a
reaction whose rate was supplied it holds none. output.yml names the file nowhere, so the adapter looks
for it in the project directory. Nothing is sent as true on the general rule that ARC treats reactions as
reversible, and the reverse rate itself is not uploaded.
"""

import shutil
from pathlib import Path

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

from _contract import contract_validate
from test_arc_schema_1_3_levels import _adapter, _reaction_payload
from test_kinetics_declarations import _doc
from tckdb_arc.arkane_kinetics import ARKANE_KINETICS_OUTPUT, ReverseRate, read_reverse_rates

FIXTURE = Path(__file__).parent / "fixtures" / "arkane_kinetics" / "output.py"
COMPUTED = "CHO + CH4 <=> CH2O + CH3"
SUPPLIED = "OH + CH4 <=> H2O + CH3"


def _arkane_output(tmp_path, text=None):
    target = tmp_path / ARKANE_KINETICS_OUTPUT
    target.parent.mkdir(parents=True, exist_ok=True)
    if text is None:
        shutil.copy(FIXTURE, target)
    else:
        target.write_text(text)
    return target


def _build(tmp_path, *, label=COMPUTED, **doc_changes):
    doc = _doc()
    doc["reactions"][0]["label"] = label
    doc["reactions"][0].update(doc_changes)
    warnings = []
    payload = _reaction_payload(_adapter(tmp_path), doc, warnings)
    contract_validate(ComputedReactionUploadRequest, payload)
    (block,) = payload["kinetics"]
    return payload, block, [w for w in warnings if w["code"].startswith("kinetics_reversible_")]


# --- the reader --------------------------------------------------------------


def test_the_reader_returns_the_reverse_fit_of_each_reaction_that_has_one(tmp_path):
    _arkane_output(tmp_path)
    assert read_reverse_rates(tmp_path) == {
        COMPUTED: ReverseRate(a=0.862654, a_units="cm^3/(mol*s)", n=4.09154, ea=5.91515, ea_units="kJ/mol")}


def test_the_reader_finds_nothing_without_a_project_directory_or_a_file(tmp_path):
    assert read_reverse_rates(None) is None
    assert read_reverse_rates(tmp_path) is None


def test_a_forward_block_without_reverse_lines_is_absent_even_after_a_reaction_that_has_them(tmp_path):
    _arkane_output(tmp_path)
    assert SUPPLIED not in read_reverse_rates(tmp_path)


def test_the_first_block_of_a_repeated_label_is_the_one_read(tmp_path):
    text = FIXTURE.read_text()
    repeated = text.replace("A=(0.862654,", "A=(9.0,") + "\n" + text
    _arkane_output(tmp_path, repeated)
    assert read_reverse_rates(tmp_path)[COMPUTED].a == 9.0


def test_reverse_lines_of_a_block_with_an_unreadable_label_are_not_given_to_the_next_label(tmp_path):
    text = FIXTURE.read_text().replace("label = 'CHO + CH4 <=> CH2O + CH3',", "label = 5,")
    assert "label = 5," in text
    _arkane_output(tmp_path, text)
    assert read_reverse_rates(tmp_path) == {}


def test_a_malformed_reverse_line_is_not_a_reverse_rate(tmp_path):
    _arkane_output(tmp_path, FIXTURE.read_text().replace("n=4.09154,", "n=,"))
    assert read_reverse_rates(tmp_path) == {}


# --- what the adapter sends --------------------------------------------------


def test_a_reaction_with_a_reverse_rate_in_the_arkane_output_states_reversible_true(tmp_path):
    _arkane_output(tmp_path)
    _, block, found = _build(tmp_path)
    assert block["reversible"] is True
    (note,) = found
    assert note["code"] == "kinetics_reversible_read_from_arkane_output"
    assert note["field"] == "kinetics[0]"
    assert note["context"]["source_file"] == "calcs/statmech/kinetics/output.py"
    assert note["context"]["source_field"] == "k_rev (TST+T)"
    assert note["context"]["reverse_a"] == 0.862654


def test_the_reverse_rate_is_not_deposited(tmp_path):
    _arkane_output(tmp_path)
    payload, block, _ = _build(tmp_path)
    assert len(payload["kinetics"]) == 1
    assert block["direction"] == "forward"
    assert block["a"] == pytest.approx(0.204432)
    assert "0.862654" not in repr(payload)


def test_a_reaction_without_a_reverse_rate_states_no_reversible(tmp_path):
    _arkane_output(tmp_path)
    _, block, found = _build(tmp_path, label=SUPPLIED)
    assert "reversible" not in block
    (warning,) = found
    assert warning["code"] == "kinetics_reversible_not_stated"
    assert warning["context"]["reason"] == "no_reverse_rate_for_reaction"


def test_without_an_arkane_output_nothing_is_stated_whatever_output_yml_says_of_the_reaction(tmp_path):
    _, block, found = _build(tmp_path, reversible=True)
    assert "reversible" not in block
    (warning,) = found
    assert warning["context"]["reason"] == "arkane_output_not_found"


def test_a_reverse_rate_beside_a_reaction_output_yml_states_one_way_is_not_sent_as_true(tmp_path):
    _arkane_output(tmp_path)
    payload, block, found = _build(tmp_path, reversible=False)
    assert "reversible" not in block
    assert payload["reversible"] is False
    (warning,) = found
    assert warning["context"]["reason"] == "reaction_states_one_way"


def test_the_reaction_level_reversible_is_what_output_yml_states(tmp_path):
    _arkane_output(tmp_path)
    for stated in (True, False):
        payload, _, _ = _build(tmp_path, reversible=stated)
        assert payload["reversible"] is stated
    payload, _, _ = _build(tmp_path)
    assert "reversible" not in payload


def test_a_fit_without_the_arkane_stamp_is_not_read_from_the_output(tmp_path):
    """A stale output.py could not have covered a fit that did not come from this Arkane run."""
    _arkane_output(tmp_path)
    for stamp in (None, "", "  "):
        doc = _doc(tunneling=stamp)
        doc["reactions"][0]["label"] = COMPUTED
        warnings = []
        payload = _reaction_payload(_adapter(tmp_path), doc, warnings)
        (block,) = payload["kinetics"]
        assert "direction" not in block
        assert "reversible" not in block
        (warning,) = [w for w in warnings if w["code"].startswith("kinetics_reversible_")]
        assert warning["code"] == "kinetics_reversible_not_stated"
        assert warning["context"]["reason"] == "fit_not_from_arkane_run"
