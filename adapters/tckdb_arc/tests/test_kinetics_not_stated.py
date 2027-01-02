"""``kinetics_not_stated``: a computed-reaction bundle sent without a rate that output.yml does not state.

An ARC run whose rate step fails still ends normally and writes ``kinetics: null``. The payload is
the same with or without the warning.
"""

import copy
import json
import os
from unittest import mock

import pytest
import yaml

from tckdb_arc import adapter as adapter_module
from tckdb_arc.adaptive import arc_flag, read_compute_rates, read_restart_info
from tckdb_arc.sweep import _run_reaction_sweep

from test_arc_schema_1_3_thermo import _doc, build_reaction
from test_g4_gaussian_a03_guard import CODE as G4_CODE, _g4_doc
from test_thermo_enthalpy_declaration import _adapter

CODE = "kinetics_not_stated"
A_NOT_POSITIVE = "kinetics_not_sent_a_not_positive"
MISSING = object()


def _rate_doc(kinetics=MISSING):
    """The 1.4 fixture document; its reaction's ``kinetics`` is replaced when one is given."""
    doc = _doc()
    if kinetics is not MISSING:
        doc["reactions"][0]["kinetics"] = kinetics
    return doc


def _no_rate_key_doc():
    doc = _doc()
    del doc["reactions"][0]["kinetics"]
    return doc


def _submit(tmp_path, doc, *, record=None, adapter=None, **kwargs):
    adapter = adapter or _adapter(tmp_path)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        return adapter.submit_computed_reaction_from_output(
            output_doc=doc, reaction_record=copy.deepcopy(record or doc["reactions"][0]), **kwargs)


def _found(warnings, code=CODE):
    return [w for w in warnings if w["code"] == code]


def _write(path, document):
    path.write_text(yaml.safe_dump(document))


def test_the_fixture_states_a_rate(tmp_path):
    payload, warnings = build_reaction(tmp_path, _doc())
    assert payload["kinetics"]
    assert not _found(warnings)


@pytest.mark.parametrize("kinetics, state", [
    (None, "absent"),
    (MISSING, "absent"),
    ({}, "empty"),
    ({"A": None, "n": None, "Ea": None, "Tmin_k": None, "Tmax_k": None}, "empty"),
    ([1.0], "unreadable"),
])
def test_one_warning_names_the_reaction(tmp_path, kinetics, state):
    doc = _no_rate_key_doc() if kinetics is MISSING else _rate_doc(kinetics)
    reaction = doc["reactions"][0]
    with mock.patch.object(adapter_module.logger, "warning") as log:
        outcome = _submit(tmp_path, doc)
    (warning,) = _found(outcome.warnings)
    assert warning["field"] == "kinetics"
    assert warning["context"] == {
        "source": "tckdb_arc_self_check", "action": "reaction_sent_without_kinetics",
        "reaction": reaction["label"], "ts_label": reaction["ts_label"], "kinetics_record": state}
    assert warning["message"].isascii() and repr(reaction["label"]) in warning["message"]
    assert json.loads(outcome.sidecar_path.read_text())["warnings"] == outcome.warnings
    assert any(CODE in call.args for call in log.call_args_list)
    assert "kinetics" not in json.loads(outcome.payload_path.read_text())


def test_the_payload_and_status_are_unchanged(tmp_path):
    with_rate = _submit(tmp_path / "rate", _doc())
    without = _submit(tmp_path / "none", _rate_doc(None))
    expected = json.loads(with_rate.payload_path.read_text())
    del expected["kinetics"]
    assert json.loads(without.payload_path.read_text()) == expected
    doc = _rate_doc(None)
    built = _adapter(tmp_path / "build")._build_computed_reaction_payload(
        output_doc=doc, reaction_record=doc["reactions"][0])
    assert json.loads(json.dumps(built)) == expected
    assert without.status == with_rate.status


def test_a_rate_withheld_for_its_a_is_reported_once(tmp_path):
    doc = _doc()
    doc["reactions"][0]["kinetics"]["A"] = 0.0
    _, warnings = build_reaction(tmp_path, doc)
    assert len(_found(warnings, A_NOT_POSITIVE)) == 1
    assert not _found(warnings)


def test_a_rate_withheld_by_the_g4_guard_is_not_reported_again(tmp_path):
    payload, warnings = build_reaction(tmp_path, _g4_doc())
    assert "kinetics" not in payload
    assert any(w["field"] == "kinetics" for w in _found(warnings, G4_CODE))
    assert not _found(warnings)


def test_a_g4_reaction_without_a_rate_is_reported(tmp_path):
    # The guard withholds nothing here, as there is no rate to withhold.
    doc = _g4_doc()
    doc["reactions"][0]["kinetics"] = None
    _, warnings = build_reaction(tmp_path, doc)
    assert not [w for w in _found(warnings, G4_CODE) if w["field"] == "kinetics"]
    assert len(_found(warnings)) == 1


def _g4_other_reaction_doc(label_a, label_b):
    """Two reactions: A states a rate and has a G4 reactant; B has no G4 participant and ``kinetics: null``."""
    doc = _g4_doc()
    g4_record = next(s for s in doc["species"] if s["label"] == "sBuOH")
    plain = next(s for s in _doc()["species"] if s["label"] == "sBuOH")
    doc["species"] = [plain if s is g4_record else s for s in doc["species"]]
    doc["species"].append({**g4_record, "label": "sBuOH_G4"})
    b = doc["reactions"][0]
    a = copy.deepcopy(b)
    for key in ("reactant_labels", "product_labels"):
        a[key] = ["sBuOH_G4" if x == "sBuOH" else x for x in a[key]]
    a["label"], b["label"] = label_a, label_b
    b["kinetics"] = None
    doc["reactions"] = [a, b]
    return doc


@pytest.mark.parametrize("label_a, label_b", [("A", "B"), ("same", "same"), (None, None)])
def test_another_reactions_g4_warning_does_not_hide_this_one(tmp_path, label_a, label_b):
    doc = _g4_other_reaction_doc(label_a, label_b)
    outcome = _submit(tmp_path, doc, record=doc["reactions"][1])
    (g4,) = [w for w in _found(outcome.warnings, G4_CODE) if w["field"] == "kinetics"]
    assert g4["context"]["withheld"] == ["sBuOH_G4"]
    (warning,) = _found(outcome.warnings)
    assert warning["context"]["reaction"] == label_b
    assert warning["context"]["kinetics_record"] == "absent"


def test_an_empty_record_withheld_by_the_g4_guard_is_not_reported_again(tmp_path):
    doc = _g4_doc()
    doc["reactions"][0]["kinetics"] = {}
    _, warnings = build_reaction(tmp_path, doc)
    assert len([w for w in _found(warnings, G4_CODE) if w["field"] == "kinetics"]) == 1
    assert not _found(warnings)


def test_a_partial_bundle_is_quiet(tmp_path):
    doc = _doc()
    record = copy.deepcopy(doc["reactions"][0])
    record["ts_label"] = None
    record["kinetics"] = None
    outcome = _submit(tmp_path, doc, record=record, is_partial=True)
    assert not _found(outcome.warnings)


def test_the_sweeps_partial_reaction_is_quiet(tmp_path):
    doc = _doc()
    doc["transition_states"][0]["converged"] = False
    adapter = _adapter(tmp_path)
    assert adapter._config.allow_partial_uploads
    outcomes = []
    real = adapter.submit_computed_reaction_from_output

    def submit(**kwargs):
        outcomes.append((kwargs, real(**kwargs)))
        return outcomes[-1][1]

    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}), \
            mock.patch.object(adapter, "submit_computed_reaction_from_output", side_effect=submit):
        _run_reaction_sweep(adapter=adapter, output_doc=doc, tckdb_config=adapter._config)
    ((kwargs, outcome),) = outcomes
    assert kwargs["is_partial"]
    assert not _found(outcome.warnings)


@pytest.mark.parametrize("restart, input_yml, input_dict, warns", [
    ({"compute_rates": False}, None, None, False),
    ({"compute_rates": 0}, None, None, False),
    ({}, {"compute_rates": False}, None, True),
    (None, None, {"compute_rates": False}, False),
    (None, {"compute_rates": False}, {"tckdb": {}}, False),
    (None, None, None, True),
    ({"compute_rates": "false"}, None, None, True),
])
def test_a_run_that_asked_for_no_rates_is_quiet(tmp_path, restart, input_yml, input_dict, warns):
    if restart is not None:
        _write(tmp_path / "restart.yml", restart)
    if input_yml is not None:
        _write(tmp_path / "input.yml", input_yml)
    adapter = _adapter(tmp_path)
    adapter._input_dict = input_dict
    outcome = _submit(tmp_path, _rate_doc(None), adapter=adapter)
    assert len(_found(outcome.warnings)) == int(warns)


@pytest.mark.parametrize("value, expected", [
    (True, True), (False, False), (0, False), (1, True), ("false", None), (None, None), (2, None), (0.0, None),
])
def test_arc_flag(value, expected):
    assert arc_flag(value) is expected


def test_compute_rates_sources_in_order(tmp_path):
    no, yes = {"compute_rates": False}, {"compute_rates": True}
    assert read_compute_rates(None, tmp_path) is None
    assert read_compute_rates(None, None, no) is False
    _write(tmp_path / "input.yml", no)
    assert read_compute_rates(None, tmp_path) is False
    assert read_compute_rates(None, tmp_path, yes) is True
    _write(tmp_path / "restart.yml", {})
    assert read_compute_rates(read_restart_info(tmp_path), tmp_path, no) is True
    _write(tmp_path / "restart.yml", {"compute_rates": "false"})
    assert read_compute_rates(read_restart_info(tmp_path), tmp_path, yes) is True
    assert read_compute_rates(read_restart_info(tmp_path), tmp_path) is False


def test_reading_compute_rates_changes_nothing_when_a_rate_is_stated(tmp_path):
    results = []
    for name, restart in (("no", {"compute_rates": False}), ("unsaid", {})):
        directory = tmp_path / name
        directory.mkdir()
        _write(directory / "restart.yml", restart)
        payload, warnings = build_reaction(directory, _doc())
        results.append((payload, warnings))
    assert results[0] == results[1]


def test_compute_rates_is_read_once_per_adapter(tmp_path):
    adapter = _adapter(tmp_path)
    assert len(_found(_submit(tmp_path, _rate_doc(None), adapter=adapter).warnings)) == 1
    _write(tmp_path / "input.yml", {"compute_rates": False})
    assert len(_found(_submit(tmp_path, _rate_doc(None), adapter=adapter).warnings)) == 1


def test_the_ts_only_route_is_quiet(tmp_path):
    doc = _rate_doc(None)
    adapter = _adapter(tmp_path)
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        outcome = adapter.submit_computed_ts_from_output(
            output_doc=doc, ts_record=copy.deepcopy(doc["transition_states"][0]),
            reaction_record=copy.deepcopy(doc["reactions"][0]))
    assert not _found(outcome.warnings)
