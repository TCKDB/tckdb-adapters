"""The transition state of a reaction bundle carries its statmech (``BundleTransitionStateIn.statmech``).

TCKDB (0.211) gives the saddle point the block a species carries on the computed-species route
(``StatmechInBundle``), written through the same code, with the same rules: source roles, the three energy
levels, scale-factor resolution. Its ``source_calculations`` and the scans its torsions cite must be the saddle
point's own calculations. The adapter builds it with the species builder (``_build_statmech_block_for_species``)
on the TS record; these tests pin what is sent and what is not.

What the block does not send, and why: it has no field for a frequency list or for E0 (the species block has
none either). The saddle point's frequencies reach TCKDB through the TS freq calculation the block cites under
the role ``freq`` (its imaginary mode listed first, as TCKDB's ``transition_state_frequency_findings`` expects),
and E0 is not a statmech field.
"""

import copy

import pytest

from _contract import contract_validate
from test_arc_1_3_reactions import _adapter, _fixture, _reaction_payload
from test_reaction_bundle_source_links import ownership_violations
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest
from tckdb_schemas.workflows.transition_state_upload import TransitionStateUploadRequest

CODE = "ts_statmech_not_sent"
TS_STATMECH_FIELDS = {
    "external_symmetry", "optical_isomers", "is_linear", "rigid_rotor_kind", "statmech_treatment",
    "point_group", "torsions", "freq_scale_factor", "source_calculations", "energy_level_of_theory",
}


def _scan(key="scan_rotor_0", atoms=(1, 2, 3, 4)):
    return {
        "key": key, "ess_software": "gaussian", "ess_version": "Gaussian 16, Revision C.01",
        "result": {
            "dimension": 1, "relaxed": True,
            "coordinate": {"coordinate_type": "dihedral", "atom_indices": list(atoms), "index_base": 1,
                           "unit": "degree", "requested_step_size": 120.0},
            "samples": [{"source_index": 0, "angle_degrees": 0.0, "relative_energy_kj_mol": 0.0},
                        {"source_index": 1, "angle_degrees": 120.0, "relative_energy_kj_mol": 2.0}],
        },
    }


def _ts(doc):
    return doc["transition_states"][0]


def _with_scan_level(doc):
    """output.yml 1.3 states the level of the scan job in the header ``scan_level``, and the program in each scan."""
    doc["scan_level"] = {"method": "wb97xd", "basis": "def2tzvp", "software": "gaussian"}


def _codes(warnings):
    return [w["code"] for w in warnings]


def _ts_calcs(payload):
    ts = payload["transition_state"]
    return {c["key"]: c for c in (ts["calculation"], *ts["calculations"])}


def test_the_reaction_bundle_gains_a_ts_statmech_that_meets_the_contract():
    payload, warnings = _reaction_payload(_fixture())
    block = payload["transition_state"]["statmech"]
    contract_validate(ComputedReactionUploadRequest, payload)
    assert CODE not in _codes(warnings)
    assert block["external_symmetry"] == 1 and block["optical_isomers"] == 1
    assert block["is_linear"] is False
    assert block["rigid_rotor_kind"] == "asymmetric_top"
    assert block["point_group"] == "C1"
    assert block["statmech_treatment"] == "rrho"           # ARC states arkane_treatment: rrho
    assert set(block) <= TS_STATMECH_FIELDS
    # Nothing species-only: a saddle point has no thermodynamic target, and the block states no
    # electronic levels (ARC exports none).
    assert not {"thermodynamic_target", "electronic_levels", "model_declaration"} & set(block)


def test_the_sources_are_the_saddle_points_own_calculations():
    payload, _ = _reaction_payload(_fixture())
    block = payload["transition_state"]["statmech"]
    assert block["source_calculations"] == [
        {"calculation_key": "ts_opt", "role": "opt"},
        {"calculation_key": "ts_freq", "role": "freq"},
        {"calculation_key": "ts_sp", "role": "sp"},
    ]
    own = _ts_calcs(payload)
    assert {link["calculation_key"] for link in block["source_calculations"]} <= set(own)
    assert ownership_violations(payload) == []
    # No species' calculation is cited, and the species' blocks do not cite the TS's.
    for species in payload["species"]:
        assert not any(link["calculation_key"].startswith("ts_")
                       for link in species["statmech"]["source_calculations"])


def test_the_declared_energy_level_is_the_ts_single_points():
    payload, _ = _reaction_payload(_fixture())
    own = _ts_calcs(payload)
    block = payload["transition_state"]["statmech"]
    assert block["energy_level_of_theory"] == own["ts_sp"]["level_of_theory"]
    assert block["energy_level_of_theory"] != own["ts_opt"]["level_of_theory"]


def test_frequencies_and_e0_are_not_statmech_fields_the_freq_calculation_carries_the_frequencies():
    doc = _fixture()
    arc = _ts(doc)["statmech"]
    assert arc["harmonic_frequencies_cm1"] and "e0_kj_mol" in arc          # ARC states both
    payload, _ = _reaction_payload(doc)
    block = payload["transition_state"]["statmech"]
    flat = repr(block)
    assert "harmonic_frequencies" not in flat and "e0" not in flat.lower().replace("energy_level", "")
    assert not any("frequenc" in key for key in block)
    # The frequency calculation the block cites states the imaginary mode first and the real ones after it.
    freq = _ts_calcs(payload)["ts_freq"]
    assert freq["freq_frequencies_cm1"] == [*_ts(doc)["imaginary_frequencies_cm1"], *arc["harmonic_frequencies_cm1"]]
    assert freq["freq_n_imag"] == 1 and freq["freq_imag_freq_cm1"] == _ts(doc)["imaginary_frequencies_cm1"][0]


def test_torsions_come_from_the_ts_scans_and_cite_the_ts_scan_calculation():
    doc = _fixture()
    ts = _ts(doc)
    _with_scan_level(doc)
    ts["rotor_scans"] = [_scan()]
    ts["statmech"].update(
        arkane_rotors_applied=1, arkane_treatment="rrho_1d",
        torsions=[{"symmetry_number": 3, "treatment": "hindered_rotor", "atom_indices": [1, 2, 3, 4],
                   "source_scan_key": "scan_rotor_0"}],
        rejected_torsions=[{"rotor_index": 2, "atom_indices": [2, 3, 4, 5], "dimension": 1,
                            "invalidation_reason": "the scan is not implemented"}])
    # A species has a scan of the same ARC key and its own torsion: the two must not meet.
    doc["species"][0]["rotor_scans"] = [_scan(atoms=(1, 2, 3, 5))]
    doc["species"][0]["statmech"]["torsions"] = [
        {"symmetry_number": 1, "treatment": "free_rotor", "atom_indices": [1, 2, 3, 5],
         "source_scan_key": "scan_rotor_0"}]
    payload, _ = _reaction_payload(doc)
    contract_validate(ComputedReactionUploadRequest, payload)
    block = payload["transition_state"]["statmech"]
    assert block["statmech_treatment"] == "rrho_1d"
    first, rejected = block["torsions"]
    assert first["torsion_index"] == 1 and first["treatment_kind"] == "hindered_rotor"
    assert first["symmetry_number"] == 3
    assert first["coordinates"][0]["atom2_index"] == 2
    assert first["source_scan_calculation_key"] == "ts_scan_rotor_0"
    assert "ts_scan_rotor_0" in _ts_calcs(payload)
    assert rejected["invalidated_reason"] == "the scan is not implemented"
    assert "source_scan_calculation_key" not in rejected
    label = doc["species"][0]["label"]
    species = next(b for b in payload["species"] if b["key"].endswith(f"_{label}"))
    assert species["statmech"]["torsions"][0]["source_scan_calculation_key"] == f"{species['key'][:2]}_scan_rotor_0"
    assert ownership_violations(payload) == []


def test_a_ts_scan_the_adapter_could_not_build_is_dropped_from_its_torsion_with_a_warning():
    doc = _fixture()                      # the fixture states no scan level: the scan cannot be built
    ts = _ts(doc)
    ts["rotor_scans"] = [_scan()]
    ts["statmech"].update(
        arkane_rotors_applied=1, arkane_treatment="rrho_1d",
        torsions=[{"symmetry_number": 3, "treatment": "hindered_rotor", "atom_indices": [1, 2, 3, 4],
                   "source_scan_key": "scan_rotor_0"}])
    payload, warnings = _reaction_payload(doc)
    assert "ts_scan_rotor_0" not in _ts_calcs(payload)
    torsion = payload["transition_state"]["statmech"]["torsions"][0]
    assert "source_scan_calculation_key" not in torsion and torsion["treatment_kind"] == "hindered_rotor"
    unbuilt = [w for w in warnings if w["code"] == "torsion_scan_not_built"]
    assert [w["field"] for w in unbuilt] == ["transition_state.statmech"]
    contract_validate(ComputedReactionUploadRequest, payload)


def test_a_pre_1_3_ts_rotor_treatment_is_withheld_without_a_hessian_and_says_so():
    """Before output 1.3 the Arkane keys do not exist; the species rule (a freq Hessian is needed) applies to the TS."""
    doc = _fixture()
    doc["schema_version"] = "1.2"
    ts = _ts(doc)
    for key in ("arkane_treatment", "arkane_rotors_applied"):
        ts["statmech"].pop(key, None)
    ts["statmech"]["torsions"] = [{"symmetry_number": 3, "treatment": "hindered_rotor",
                                   "atom_indices": [1, 2, 3, 4]}]
    payload, warnings = _reaction_payload(doc)
    block = payload["transition_state"]["statmech"]
    assert "statmech_treatment" not in block
    assert "treatment_kind" not in block["torsions"][0]
    not_stated = [w for w in warnings if w["code"] == "statmech_treatment_not_stated"
                  and w["field"].startswith("transition_state.statmech")]
    assert not_stated


@pytest.mark.parametrize("record", [
    pytest.param("absent", id="no statmech recorded"),
    pytest.param(None, id="statmech null"),
    pytest.param("not a mapping", id="malformed"),
    pytest.param(["torsions"], id="a list"),
    pytest.param({}, id="empty"),
    pytest.param({"external_symmetry": 0, "optical_isomers": 0, "is_linear": "no", "rigid_rotor_kind": "bent",
                  "point_group": " "}, id="nothing the adapter can send"),
])
def test_a_ts_without_a_usable_statmech_is_sent_without_one_and_the_warning_says_why(record):
    doc = _fixture()
    doc.update(freq_scale_factor=0.97, freq_scale_factor_source="a table")     # a run-wide factor must not stand in
    if record == "absent":
        _ts(doc).pop("statmech")
    else:
        _ts(doc)["statmech"] = record
    payload, warnings = _reaction_payload(doc)
    assert "statmech" not in payload["transition_state"]
    contract_validate(ComputedReactionUploadRequest, payload)
    found = [w for w in warnings if w["code"] == CODE]
    assert [w["field"] for w in found] == ["transition_state.statmech"]
    assert found[0]["context"]["action"] == "ts_statmech_omitted" and found[0]["context"]["reason"]
    assert "'TS0'" in found[0]["message"] and found[0]["message"].isascii()
    # The rest of the reaction is sent as before.
    assert payload["transition_state"]["calculations"] and payload["kinetics"]


def test_species_statmech_is_unchanged_by_the_ts_statmech():
    with_ts, _ = _reaction_payload(_fixture())
    doc = _fixture()
    _ts(doc).pop("statmech")
    without_ts, _ = _reaction_payload(doc)
    assert with_ts["species"] == without_ts["species"]
    assert with_ts["species"][0]["statmech"]["source_calculations"][0]["calculation_key"].startswith("r0_")
    # Only the TS block differs, by exactly the statmech.
    stripped = copy.deepcopy(with_ts["transition_state"])
    stripped.pop("statmech")
    assert stripped == without_ts["transition_state"]


def test_the_standalone_transition_state_request_has_no_statmech_slot_and_gets_none():
    doc = _fixture()
    payload = _adapter()._compose_transition_state_request(
        output_doc=doc, ts_record=_ts(doc), reaction_record=doc["reactions"][0], warnings=[])
    assert "statmech" not in payload
    contract_validate(TransitionStateUploadRequest, payload)


@pytest.mark.parametrize("record", ["x", ["a"]])
def test_a_species_statmech_that_is_not_a_mapping_is_reported_not_silently_dropped(record):
    doc = _fixture()
    doc["species"][0]["statmech"] = record
    label = doc["species"][0]["label"]
    payload, warnings = _reaction_payload(doc)
    found = [w for w in warnings if w["code"] == "statmech_record_not_read"]
    assert len(found) == 1 and found[0]["field"].startswith("species[") and found[0]["field"].endswith(".statmech")
    assert label in found[0]["field"] and found[0]["context"]["action"] == "statmech_record_ignored"
    assert found[0]["message"].isascii()
    block = next(b for b in payload["species"] if b["key"].endswith(f"_{label}"))
    assert "external_symmetry" not in block.get("statmech", {})
    contract_validate(ComputedReactionUploadRequest, payload)
