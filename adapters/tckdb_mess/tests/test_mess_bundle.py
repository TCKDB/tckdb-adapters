"""The barrierless bundle builder, on the real runs (sanitised fixtures) and on edited copies of them.

Every payload built here also passes through the contract hook of ``conftest.py`` (the route's published model and
shipped JSON Schema); the tests below add the rules pre-checks, what each run omits and reports, the two
interpretations (the adapter's rate fit and the reused single point), the files, and the refusals.
"""

import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

from tckdb_core.adapter_warnings import WarningSink
from tckdb_core.artifact_signature import inline_output_log_findings
from tckdb_core.ess_logs import read_gaussian_log
from tckdb_core.rules import geometry_anchor_refusals, undeclarable_input_geometries
from tckdb_core.testing.contract import contract_validate
from tckdb_core.warning_codes import CoreWarning
from tckdb_mess import (
    MessReadError,
    MessReadErrorCode as E,
    MessWarning as W,
    build_barrierless_bundle,
    build_barrierless_request,
    load_deposit,
)

RUNS = ["vrctst_ch3_h", "vrctst_ch3_h/rerun_sigma", "vrctst_ch3_ch3", "vrctst_ch3_ch3/rerun_sigma", "pst_ch3_h",
        "pst_ch3_h/rerun_sigma"]
ORIGINAL_RUNS = ["vrctst_ch3_h", "pst_ch3_h"]
READER_NOISE = {"varecof_keyword_not_read_by_multi"}  # one per tst.inp keyword multi ignores, on every VRC-TST run

VRC_FILES = ["mess_input", "mess_output", "vrc_flux", "vrc_tst_input", "vrc_dividing_surfaces", "vrc_structure_input"]
#: run -> (the fields of the barrierless block that are sent, the kinds of the files attached)
EXPECTED_BLOCK = {
    "vrctst_ch3_h": (
        ["method", "sampling_level_of_theory", "correction_level", "fragment_symmetry_numbers", "identical_fragments",
         "facets_sampled", "facets_total", "master_equation_symmetry_factor"], VRC_FILES),
    "vrctst_ch3_ch3": (
        ["method", "fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
         "master_equation_symmetry_factor"], VRC_FILES),
    "pst_ch3_h": (
        ["method", "fragment_symmetry_numbers", "identical_fragments", "master_equation_symmetry_factor",
         "potential_prefactor_au", "potential_exponent", "tst_level"], ["mess_input", "mess_output"]),
}
#: run -> every finding the builder reports besides the reader noise: (code, field of the context or the file)
EXPECTED_WARNINGS = {
    "vrctst_ch3_h": [
        (W.BARRIERLESS_FIELD_NOT_STATED, "dynamical_correction_factor"), (W.KINETICS_FIT_BY_ADAPTER, None),
        (W.FILE_NOT_ATTACHED, "mc_flux.inp"), (W.SYMMETRY_FACTOR_MISMATCH, None),
        (W.ANALYSIS_RELEASE_NOT_STATED, None)],
    "vrctst_ch3_ch3": [
        (W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG, None),
        (W.BARRIERLESS_FIELD_NOT_STATED, "sampling_level_of_theory"), (W.BARRIERLESS_FIELD_NOT_STATED, "correction_level"),
        (W.BARRIERLESS_FIELD_NOT_STATED, "dynamical_correction_factor"), (W.KINETICS_FIT_BY_ADAPTER, None),
        (W.FILE_NOT_ATTACHED, "mc_flux.inp"), (W.ANALYSIS_RELEASE_NOT_STATED, None)],
    "pst_ch3_h": [
        (W.BARRIERLESS_FIELD_NOT_STATED, "prefactor_source"), (W.KINETICS_FIT_BY_ADAPTER, None),
        (W.FILE_NOT_ATTACHED, "mess_pst.log"), (W.SYMMETRY_FACTOR_MISMATCH, None),
        (W.ANALYSIS_RELEASE_NOT_STATED, None)],
}
#: What a kinetics entry of these runs carries; nothing else is sent.
KINETICS_KEYS = {
    "reactant_keys", "product_keys", "scientific_origin", "model_kind", "pressure_context", "note", "a", "a_units", "n",
    "reported_ea", "reported_ea_units", "tmin_k", "tmax_k", "barrierless", "source_calculations",
    "energy_level_of_theory"}
#: Fields of the contract no MESS file or map entry states in these runs: never sent.
NEVER_SENT_KINETICS = {
    "reversible", "direction", "determination", "applicability", "protocol", "degeneracy", "degeneracy_convention",
    "tunneling_model", "tunneling_application", "bath_gas", "pressure_bar", "t0_k", "a_uncertainty", "n_uncertainty",
    "d_reported_ea", "interpretation_assignments", "network_kinetics_ref", "is_third_body", "literature"}
NEVER_SENT_ROOT = {"reaction_family", "reaction_family_source_note", "reaction_family_not_listed", "transition_state",
                   "atom_map", "rights", "workflow_tool_release", "literature"}
NEVER_SENT_BARRIERLESS = {"sampling_relative_error", "path_coordinate", "capture_model", "polarizability_angstrom3",
                          "dipole_debye", "high_pressure_kinetics_ref"}


def expected_for(run, table):
    return table[run.split("/")[0]]


def build(fx, run):
    return build_barrierless_request(load_deposit(fx / run / "deposit.yml"))


def reported(built):
    """``[(code, field-or-file), ...]`` of the findings besides the reader noise, in order."""
    out = []
    for w in built.warnings:
        if w["code"] in READER_NOISE:
            continue
        context = w["context"]
        out.append((w["code"], context.get("field") or context.get("file")))
    return out


def codes(built):
    return [w["code"] for w in built.warnings]


# --------------------------------------------------------------------------------------------- an edited copy


@pytest.fixture
def work(tmp_path, fx):
    """A private copy of the fixtures, so a test can edit a file in it."""
    target = tmp_path / "fx"
    shutil.copytree(fx, target)
    return target


def edit(path: Path, old: str, new: str, *, count: int = 1) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) >= 1, f"{old!r} is not in {path.name}"
    path.write_text(text.replace(old, new, count if count > 0 else -1), encoding="utf-8")


def refused(work: Path, run: str = "vrctst_ch3_h/rerun_sigma") -> MessReadError:
    with pytest.raises(MessReadError) as raised:
        build_barrierless_request(load_deposit(work / run / "deposit.yml"))
    return raised.value


# --------------------------------------------------------------------------------------------- the real runs


@pytest.mark.parametrize("run", RUNS)
def test_a_real_run_builds_a_payload_the_contract_and_the_rules_accept(fx, run):
    payload, sink = build_barrierless_bundle(load_deposit(fx / run / "deposit.yml"))
    assert isinstance(sink, WarningSink)
    contract_validate(ComputedReactionUploadRequest, payload)  # the model, then the shipped JSON Schema
    assert geometry_anchor_refusals(payload, "computed_reaction") == []
    assert undeclarable_input_geometries(payload, "computed_reaction") == []
    assert inline_output_log_findings(payload) == []
    assert json.loads(json.dumps(payload)) == payload  # plain JSON values only


@pytest.mark.parametrize("run", RUNS)
def test_the_payload_is_the_same_every_time(fx, run):
    """The payload hash is part of the idempotency key of the upload step, so the build must not vary."""
    deposit = load_deposit(fx / run / "deposit.yml")
    assert build_barrierless_bundle(deposit)[0] == build_barrierless_bundle(deposit)[0]


@pytest.mark.parametrize("run", RUNS)
def test_the_block_and_files_each_run_sends(fx, run):
    built = build(fx, run)
    block = built.payload["kinetics"][0]["barrierless"]
    fields, kinds = expected_for(run, EXPECTED_BLOCK)
    assert [name for name in block if name != "files"] == fields
    assert [f["kind"] for f in block["files"]] == kinds
    assert not set(block) & NEVER_SENT_BARRIERLESS


@pytest.mark.parametrize("run", RUNS)
def test_the_findings_each_run_reports(fx, run):
    assert reported(build(fx, run)) == [(str(c), f) for c, f in expected_for(run, EXPECTED_WARNINGS)
                                        if not (run.endswith("rerun_sigma") and c == W.SYMMETRY_FACTOR_MISMATCH)]


@pytest.mark.parametrize("run", RUNS)
def test_the_symmetry_result(fx, run):
    """TCKDB's own judgement of the factor: the original CH3 + H runs state a factor that is not the product of its
    parts (6 against 3 for VRC-TST, 3 against 6 for PST); the reruns and CH3 + CH3 (18) are clean. It is a warning,
    never a refusal, and the stated factor is sent as stated."""
    built = build(fx, run)
    mismatches = [w for w in built.warnings if w["code"] == W.SYMMETRY_FACTOR_MISMATCH]
    factor = built.payload["kinetics"][0]["barrierless"]["master_equation_symmetry_factor"]
    if run in ORIGINAL_RUNS:
        assert len(mismatches) == 1
        context = mismatches[0]["context"]
        stated, product = {"vrctst_ch3_h": (6.0, 3.0), "pst_ch3_h": (3.0, 6.0)}[run]
        assert (context["stated"], context["product"], factor) == (stated, product, stated)
        assert context["tckdb_code"] == "kinetics_barrierless_symmetry_factor_mismatch"
        assert context["source"] == "tckdb_mess_self_check"
    else:
        assert mismatches == []
    assert factor == {"vrctst_ch3_h": 6.0, "vrctst_ch3_h/rerun_sigma": 3.0, "vrctst_ch3_ch3": 18.0,
                      "vrctst_ch3_ch3/rerun_sigma": 18.0, "pst_ch3_h": 3.0, "pst_ch3_h/rerun_sigma": 6.0}[run]


@pytest.mark.parametrize("run", RUNS)
def test_nothing_is_sent_that_no_file_or_map_entry_states(fx, run):
    payload = build(fx, run).payload
    kinetics = payload["kinetics"][0]
    assert set(kinetics) == KINETICS_KEYS
    assert not set(kinetics) & NEVER_SENT_KINETICS
    assert not set(payload) & NEVER_SENT_ROOT
    assert set(payload) == {"software_release", "species", "reactant_keys", "product_keys", "kinetics"}
    assert "analysis_software_release" not in payload  # the map states no mess_version
    assert len(payload["kinetics"]) == 1
    for species in payload["species"]:
        assert set(species) == {"key", "species_entry", "conformers", "calculations"}
        assert set(species["species_entry"]) == {"smiles", "charge", "multiplicity"}
        assert "thermo" not in species and "statmech" not in species


@pytest.mark.parametrize("run", RUNS)
def test_every_warning_is_registered_ascii_and_in_the_sidecar_shape(fx, run):
    from tckdb_mess.warning_codes import MessReadErrorCode, MessWarning

    registered = {m.value for m in MessWarning} | {m.value for m in CoreWarning}
    built = build(fx, run)
    assert built.warnings and all(w["code"] in registered for w in built.warnings)
    for w in built.warnings:
        assert set(w) == {"code", "message", "field", "context"}
        assert w["context"]["source"] == "tckdb_mess_self_check" and w["message"].isascii()
    assert built.payload["kinetics"][0]["note"].isascii()
    assert not {m.value for m in MessReadErrorCode} & set(codes(built))


def test_the_reader_findings_are_in_the_sink_too(fx):
    built = build(fx, "vrctst_ch3_h/rerun_sigma")
    assert codes(built).count("varecof_keyword_not_read_by_multi") == 5
    assert [str(f.code) for f in built.report.findings] == ["barrierless_field_not_stated"]


# --------------------------------------------------------------------------------------------- species and calculations


def test_a_molecule_has_opt_freq_and_a_reused_sp_and_an_atom_has_its_own_sp(fx):
    payload = build(fx, "vrctst_ch3_h/rerun_sigma").payload
    species = {s["key"]: s for s in payload["species"]}
    assert list(species) == ["CH3", "H", "W1"]
    assert (payload["reactant_keys"], payload["product_keys"]) == (["CH3", "H"], ["W1"])
    ch3 = species["CH3"]
    assert ch3["species_entry"] == {"smiles": "[CH3]", "charge": 0, "multiplicity": 2}
    primary = ch3["conformers"][0]["calculation"]
    assert primary["type"] == "opt" and primary["output_geometries"][0]["role"] == "final"
    freq, sp = ch3["calculations"]
    assert (freq["type"], sp["type"]) == ("freq", "sp")
    assert freq["freq_n_imag"] == 0 and len(freq["freq_frequencies_cm1"]) == 6 and freq["freq_zpe_hartree"] == 0.029845
    assert freq["depends_on"] == [{"parent_calculation_key": "CH3_opt", "role": "freq_on"}]
    assert sp["depends_on"] == [{"parent_calculation_key": "CH3_opt", "role": "single_point_on"}]
    assert sp["sp_electronic_energy_hartree"] == -39.838291533
    origin = sp["parameters_json"]["tckdb_origin"]
    assert origin["origin_kind"] == "reused_result" and origin["reused_from"] == {"calculation_type": "opt"}
    assert origin["independent_ess_job"] is False and origin["producer"] == "tckdb-mess"
    assert "parameters_json" not in freq and "parameters_json" not in primary
    for calc in (primary, freq, sp):
        assert calc["level_of_theory"] == {"method": "b3lyp", "basis": "6-31g(d)", "spin_treatment": "unrestricted"}
        assert calc["software_release"] == {"name": "gaussian", "version": "16", "revision": "C.01"}
    # the atom: no opt, no freq; its one calculation is its own sp, the conformer's primary, with no reuse marker
    atom = species["H"]
    assert atom["species_entry"] == {"smiles": "[H]", "charge": 0, "multiplicity": 2}
    assert atom["calculations"] == []
    atom_sp = atom["conformers"][0]["calculation"]
    assert atom_sp["type"] == "sp" and atom_sp["key"] == "H_sp" and atom_sp["sp_electronic_energy_hartree"] == -0.500272784186
    assert "parameters_json" not in atom_sp and "depends_on" not in atom_sp
    assert atom["conformers"][0]["geometry"]["xyz_text"].splitlines()[0] == "1"


def test_the_geometry_is_the_logs_final_one(fx):
    payload = build(fx, "vrctst_ch3_h/rerun_sigma").payload
    log = read_gaussian_log(fx / "g16_ch4" / "ch3_opt_freq.log")
    ch3 = next(s for s in payload["species"] if s["key"] == "CH3")
    lines = ch3["conformers"][0]["geometry"]["xyz_text"].splitlines()
    assert lines[0] == str(len(log.geometry.symbols)) and lines[1] == "CH3"
    for line, symbol, xyz in zip(lines[2:], log.geometry.symbols, log.geometry.coordinates_angstrom):
        parts = line.split()
        assert parts[0] == symbol and [float(p) for p in parts[1:]] == pytest.approx(xyz, abs=1e-8)
    assert ch3["conformers"][0]["calculation"]["output_geometries"][0]["geometry"]["xyz_text"] == "\n".join(lines)


def test_identical_fragments_are_one_species_listed_twice(fx):
    payload = build(fx, "vrctst_ch3_ch3").payload
    assert [s["key"] for s in payload["species"]] == ["CH3_1", "W1"]
    assert payload["reactant_keys"] == payload["kinetics"][0]["reactant_keys"] == ["CH3_1", "CH3_1"]
    block = payload["kinetics"][0]["barrierless"]
    assert block["identical_fragments"] is True and block["fragment_symmetry_numbers"] == [6, 6]
    assert payload["kinetics"][0]["source_calculations"] == [
        {"calculation_key": "CH3_1_sp", "role": "reactant_energy"}, {"calculation_key": "W1_sp", "role": "product_energy"}]


def test_distinct_fragments_are_not_identical(fx):
    block = build(fx, "vrctst_ch3_h/rerun_sigma").payload["kinetics"][0]["barrierless"]
    assert block["identical_fragments"] is False and block["fragment_symmetry_numbers"] == [6, 1]  # an atom is 1


def test_the_energy_links_and_the_declared_level(fx):
    kinetics = build(fx, "vrctst_ch3_h/rerun_sigma").payload["kinetics"][0]
    assert kinetics["source_calculations"] == [
        {"calculation_key": "CH3_sp", "role": "reactant_energy"}, {"calculation_key": "H_sp", "role": "reactant_energy"},
        {"calculation_key": "W1_sp", "role": "product_energy"}]
    assert kinetics["energy_level_of_theory"] == {"method": "b3lyp", "basis": "6-31g(d)", "spin_treatment": "unrestricted"}


def test_a_level_that_differs_between_participants_declares_none(work):
    log = work / "g16_ch4" / "ch4_opt_freq.log"
    edit(log, "ub3lyp/6-31g(d)", "ub3lyp/6-31g", count=-1)
    edit(log, "UB3LYP/6-31G(d)", "UB3LYP/6-31G", count=-1)
    built = build_barrierless_request(load_deposit(work / "vrctst_ch3_h/rerun_sigma" / "deposit.yml"))
    assert "energy_level_of_theory" not in built.payload["kinetics"][0]
    [warning] = [w for w in built.warnings if w["code"] == W.ENERGY_LEVEL_NOT_DECLARED]
    assert warning["context"]["reason"] == "levels_differ" and warning["field"] == "kinetics[0].energy_level_of_theory"


def test_the_software_release_of_the_request_is_sent_only_when_every_log_states_the_same(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(work / "g16_ch4" / "ch4_opt_freq.log", "Gaussian 16, Revision C.01", "Gaussian 16, Revision B.01")
    payload = build_barrierless_request(load_deposit(run / "deposit.yml")).payload
    assert "software_release" not in payload
    well = next(s for s in payload["species"] if s["key"] == "W1")
    assert well["conformers"][0]["calculation"]["software_release"]["revision"] == "B.01"


def test_the_analysis_software_release_is_the_maps_mess_version(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "method: vrc_tst\n", 'method: vrc_tst\nmess_version: "2026.11.0"\n')
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    assert built.payload["analysis_software_release"] == {"name": "mess", "version": "2026.11.0"}
    assert W.ANALYSIS_RELEASE_NOT_STATED not in codes(built)


# --------------------------------------------------------------------------------------------- the artifacts


def test_the_freq_log_is_inline_and_every_other_calculation_log_is_planned(fx):
    built = build(fx, "vrctst_ch3_h/rerun_sigma")
    inline = {c["key"]: c["artifacts"] for s in built.payload["species"] for c in s["calculations"] if "artifacts" in c}
    assert sorted(inline) == ["CH3_freq", "W1_freq"]  # the atom has no freq calculation
    for key, artifacts in inline.items():
        [artifact] = artifacts
        assert artifact["kind"] == "output_log" and artifact["content_encoding"] == "zstd"
    assert [(i.calculation_key, i.label, i.kind, i.path.name) for i in built.artifact_plan] == [
        ("CH3_opt", "CH3", "output_log", "ch3_opt_freq.log"), ("CH3_sp", "CH3", "output_log", "ch3_opt_freq.log"),
        ("H_sp", "H", "output_log", "h_atom.log"),
        ("W1_opt", "W1", "output_log", "ch4_opt_freq.log"), ("W1_sp", "W1", "output_log", "ch4_opt_freq.log")]
    # every energy-role calculation has an output log (inline or planned), or TCKDB files the record as reference tier
    logged = {i.calculation_key for i in built.artifact_plan} | set(inline)
    assert {link["calculation_key"] for link in built.payload["kinetics"][0]["source_calculations"]} <= logged


def test_a_log_tckdb_does_not_recognise_is_sent_as_ancillary_not_as_an_output_log(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    log = work / "g16_ch4" / "ch3_opt_freq.log"
    text = log.read_text(encoding="utf-8")
    # an unrecognised banner in the first bytes: Gaussian's own lines are kept below it (the reader still reads it)
    log.write_text(" " * 20000 + text, encoding="utf-8")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    ch3 = next(s for s in built.payload["species"] if s["key"] == "CH3")
    assert all("artifacts" not in c for c in ch3["calculations"])
    assert {i.kind for i in built.artifact_plan if i.label == "CH3"} == {"ancillary"}
    assert CoreWarning.OUTPUT_LOG_SIGNATURE_UNRECOGNIZED in codes(built)


def test_every_attached_file_is_sent_verbatim_and_each_has_a_reader(fx):
    built = build(fx, "vrctst_ch3_h")
    base = fx / "vrctst_ch3_h"
    sources = {"mess_input": base / "mess_rotd.inp", "mess_output": base / "mess_rotd.out",
               "vrc_flux": base / "ch3_h_rotd.flux", "vrc_tst_input": base / "tst.inp",
               "vrc_dividing_surfaces": base / "divsur.inp", "vrc_structure_input": base / "structure.inp"}
    for entry in built.payload["kinetics"][0]["barrierless"]["files"]:
        source = sources[entry["kind"]]
        raw = source.read_bytes()
        assert entry["filename"] == source.name
        assert (entry["sha256"], entry["bytes"]) == (hashlib.sha256(raw).hexdigest(), len(raw))
        assert entry["content_encoding"] == "zstd"
        if entry["kind"] == "vrc_flux":
            assert entry["mess_barrier_label"] == "B1"
        else:
            assert "mess_barrier_label" not in entry


def test_the_identity_encoding_is_the_file_as_base64(fx):
    import base64

    built = build_barrierless_request(load_deposit(fx / "vrctst_ch3_h/rerun_sigma" / "deposit.yml"),
                                      content_encoding="identity")
    entry = built.payload["kinetics"][0]["barrierless"]["files"][0]
    assert entry.get("content_encoding", "identity") == "identity"
    assert base64.b64decode(entry["content_base64"]) == (fx / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.inp").read_bytes()


def test_a_file_without_a_reader_is_named_and_not_sent(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "  correction_level: none\n",
         "  correction_level: none\n  raw_flux: [../mc_flux.inp]\n  sampling_template: ../tst.inp\n")
    edit(run / "deposit.yml", "species:\n", "inputs: {CH3: ../../g16_ch4/ch3_opt_freq.log}\nspecies:\n")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    files = [w["context"] for w in built.warnings if w["code"] == W.FILE_NOT_ATTACHED]
    assert [(c["file"], c["reason"], c["kind"]) for c in files] == [
        ("mc_flux.inp", "no_kind", None), ("mc_flux.inp", "no_reader", "vrc_raw_flux"),
        ("tst.inp", "no_reader", "vrc_sampling_template"), ("ch3_opt_freq.log", "no_reader", None)]
    sent = [f["kind"] for f in built.payload["kinetics"][0]["barrierless"]["files"]]
    assert sent == VRC_FILES  # neither kind of the two is attached


def test_a_flux_file_that_is_not_on_disk_is_not_sent_and_says_so(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    (work / "vrctst_ch3_h/rerun_sigma" / "ch3_h_rotd.flux").unlink()
    edit(run / "deposit.yml", "  flux_file: ch3_h_rotd.flux\n", "")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    [context] = [w["context"] for w in built.warnings if w["code"] == W.FILE_NOT_ATTACHED and w["context"]["reason"] == "not_on_disk"]
    assert context["file"] == "ch3_h_rotd.flux" and context["kind"] == "vrc_flux"
    assert "vrc_flux" not in [f["kind"] for f in built.payload["kinetics"][0]["barrierless"]["files"]]


def test_the_flux_file_of_the_map_must_be_the_one_mess_reads(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "flux_file: ch3_h_rotd.flux", "flux_file: ../mc_flux.inp")
    error = refused(work)
    assert error.code == E.MODEL_INCONSISTENT and "not the file MESS reads" in error.detail


def test_a_flux_file_the_reader_refuses_is_not_sent(work):
    (work / "vrctst_ch3_h/rerun_sigma" / "ch3_h_rotd.flux").write_text("1 2 3\n", encoding="utf-8")
    assert refused(work).code == E.FLUX_FILE_MALFORMED


def test_a_pst_run_attaches_only_the_mess_files(fx):
    block = build(fx, "pst_ch3_h/rerun_sigma").payload["kinetics"][0]["barrierless"]
    assert [f["kind"] for f in block["files"]] == ["mess_input", "mess_output"]
    assert block["tst_level"] == "ej" and block["potential_exponent"] == 6 and block["potential_prefactor_au"] > 0


# --------------------------------------------------------------------------------------------- the rate


def test_the_adapters_fit_is_marked_in_the_note_and_the_sidecar(fx):
    built = build(fx, "vrctst_ch3_h/rerun_sigma")
    kinetics = built.payload["kinetics"][0]
    [warning] = [w for w in built.warnings if w["code"] == W.KINETICS_FIT_BY_ADAPTER]
    assert kinetics["note"] == warning["message"] and warning["field"] == "kinetics[0].a"
    assert "made by the adapter, not stated by MESS or the depositor" in kinetics["note"]
    assert "least squares on ln k" in kinetics["note"] and "t0 = 1 K" in kinetics["note"]
    assert "300 to 2000 K" in kinetics["note"] and "5 temperatures" in kinetics["note"]
    context = warning["context"]
    assert context["temperatures_k"] == [300.0, 500.0, 1000.0, 1500.0, 2000.0] and context["temperatures_left_out_k"] == []
    assert 0 < context["max_relative_deviation"] <= 0.1 and context["t0_k"] == 1.0
    assert kinetics["a_units"] == "cm3_molecule_s" and kinetics["reported_ea_units"] == "kj_mol"
    assert (kinetics["tmin_k"], kinetics["tmax_k"]) == (300.0, 2000.0) and "t0_k" not in kinetics
    assert (kinetics["model_kind"], kinetics["pressure_context"], kinetics["scientific_origin"]) == (
        "modified_arrhenius", "high_p_limit", "computed")


def stated(fit):
    return ("rate:\n  fit: {a: %r, a_units: cm^3/sec, n: %r, ea: %r, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, tmax_k: 2000}\n"
            % (fit["a"], fit["n"], fit["reported_ea"]))


def test_a_stated_fit_is_sent_as_stated_and_not_marked(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    own = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write(stated(own))
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    kinetics = built.payload["kinetics"][0]
    assert (kinetics["a"], kinetics["n"], kinetics["reported_ea"]) == (own["a"], own["n"], own["reported_ea"])
    assert kinetics["a_units"] == "cm3_molecule_s" and kinetics["reported_ea_units"] == "kj_mol"
    assert "note" not in kinetics
    assert W.KINETICS_FIT_BY_ADAPTER not in codes(built) and W.RATE_FIT_DEVIATES not in codes(built)


def test_a_stated_fit_that_deviates_from_the_table_is_sent_and_reported(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    own = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]
    own = dict(own, a=own["a"] * 1.5)
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write(stated(own))
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    assert built.payload["kinetics"][0]["a"] == own["a"] and "note" not in built.payload["kinetics"][0]
    [warning] = [w for w in built.warnings if w["code"] == W.RATE_FIT_DEVIATES]
    assert warning["context"]["max_relative_deviation"] == pytest.approx(0.5, abs=0.02) and warning["context"]["compared"] == 5
    assert W.KINETICS_FIT_BY_ADAPTER not in codes(built)


@pytest.mark.parametrize("fit, reason", [
    ("{a: 1.0e-10, a_units: m, n: 0, ea: 0, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, tmax_k: 2000}", "unit"),
    ("{a: 1.0e-10, a_units: cm^3/sec, n: 0, ea: 0, ea_units: furlong, t0_k: 1, tmin_k: 300, tmax_k: 2000}", "unit"),
    ("{a: 1.0e-10, a_units: 1/sec, n: 0, ea: 0, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, tmax_k: 2000}", "molecularity"),
    ("{a: 1.0e-10, a_units: cm^6/(mol^2*s), n: 0, ea: 0, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, tmax_k: 2000}", "order"),
    ("{a: 1.0e-10, a_units: cm^3/sec, n: 0, ea: 0, ea_units: kJ/mol, t0_k: 20000, tmin_k: 300, tmax_k: 2000}", "t0"),
])
def test_a_stated_fit_that_cannot_be_sent_whole_or_compared_is_refused(work, fit, reason):
    run = work / "vrctst_ch3_h/rerun_sigma"
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write(f"rate:\n  fit: {fit}\n")
    assert refused(work).code == E.DEPOSIT_VALUE_INVALID


def test_an_adapter_fit_that_deviates_by_more_than_ten_percent_is_refused(work):
    out = work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.out"
    edit(out, "P1         2.9e-10       ***", "P1         2.9e-09       ***")  # the 500 K k-infinity, x10
    error = refused(work)
    assert error.code == E.NO_USABLE_RATE and "deviates" in error.detail and "state a fit" in error.detail


def test_a_deviating_table_is_sent_when_the_depositor_states_a_fit(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    own = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]
    edit(work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.out", "P1         2.9e-10       ***", "P1         2.9e-09       ***")
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write(stated(own))
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    [warning] = [w for w in built.warnings if w["code"] == W.RATE_FIT_DEVIATES]
    assert warning["context"]["temperature_k"] == 500.0 and warning["context"]["max_relative_deviation"] == pytest.approx(0.9, abs=0.01)


def test_a_temperature_mess_prints_stars_for_is_left_out_of_the_fit_and_named(work):
    edit(work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.out", "P1         2.9e-10       ***", "P1             ***       ***")
    built = build_barrierless_request(load_deposit(work / "vrctst_ch3_h/rerun_sigma" / "deposit.yml"))
    [warning] = [w for w in built.warnings if w["code"] == W.KINETICS_FIT_BY_ADAPTER]
    assert warning["context"]["temperatures_k"] == [300.0, 1000.0, 1500.0, 2000.0]
    assert warning["context"]["temperatures_left_out_k"] == [500.0]
    assert "4 temperatures" in built.payload["kinetics"][0]["note"]


# --------------------------------------------------------------------------------------------- left out because a part is missing


def test_a_stated_level_and_correction_are_sent_and_an_unstated_one_is_not(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "  correction_level: none\n", "  correction_level: {method: caspt2, basis: cc-pvtz}\n"
         "  dynamical_correction_factor: 0.85\n")
    block = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]["barrierless"]
    assert block["sampling_level_of_theory"] == {"method": "casscf", "basis": "cc-pvdz"}
    assert block["correction_level"] == {"method": "caspt2", "basis": "cc-pvtz"}
    assert block["dynamical_correction_factor"] == 0.85
    edit(run / "deposit.yml", "  sampling_level: {method: casscf, basis: cc-pvdz}\n", "")
    again = build_barrierless_request(load_deposit(run / "deposit.yml"))
    assert "sampling_level_of_theory" not in again.payload["kinetics"][0]["barrierless"]
    assert ("barrierless_field_not_stated", "sampling_level_of_theory") in reported(again)


def test_a_dynamical_correction_factor_the_contract_refuses_is_refused(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "  correction_level: none\n", "  correction_level: none\n  dynamical_correction_factor: 1.5\n")
    assert refused(work).code == E.DEPOSIT_VALUE_INVALID


def test_without_the_mc_flux_input_the_facets_and_the_factor_are_left_out_and_say_so(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "  mc_flux_input: ../mc_flux.inp\n", "")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    block = built.payload["kinetics"][0]["barrierless"]
    # facets_sampled is not known without the mc_flux.inp that made the flux file; the lone facets_total and the
    # factor that rests on it are left out, and what is stated alone (the numbers, identical_fragments) stays
    assert "facets_sampled" not in block and "facets_total" not in block and "master_equation_symmetry_factor" not in block
    assert block["fragment_symmetry_numbers"] == [6, 1] and block["identical_fragments"] is False
    [left_out] = [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_LEFT_OUT]
    assert left_out["context"]["kind"] == "symmetry_incomplete"
    assert left_out["context"]["fields"] == ["facets_total", "master_equation_symmetry_factor"]
    assert left_out["context"]["kept"] == ["fragment_symmetry_numbers", "identical_fragments"]
    assert ("barrierless_field_not_stated", "facets_sampled") in reported(built)
    assert W.SYMMETRY_FACTOR_MISMATCH not in codes(built)


def test_a_fragment_with_no_symmetry_number_leaves_out_the_factor_only(work):
    edit(work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.inp", "          SymmetryFactor              6\n", "")
    built = build_barrierless_request(load_deposit(work / "vrctst_ch3_h/rerun_sigma" / "deposit.yml"))
    block = built.payload["kinetics"][0]["barrierless"]
    assert "fragment_symmetry_numbers" not in block and "master_equation_symmetry_factor" not in block
    assert (block["identical_fragments"], block["facets_sampled"], block["facets_total"]) == (False, 1, 2)
    assert W.SYMMETRY_FACTOR_NOT_STATED in codes(built)
    [left_out] = [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_LEFT_OUT]
    assert left_out["context"]["fields"] == ["master_equation_symmetry_factor"]
    assert left_out["context"]["kept"] == ["identical_fragments", "facets_sampled", "facets_total"]


# --------------------------------------------------------------------------------------------- refusals


def test_a_variational_deposit_is_not_built_yet(fx):
    with pytest.raises(MessReadError) as raised:
        build_barrierless_bundle(load_deposit(fx / "variational_ch4" / "deposit.yml"))
    assert raised.value.code == E.METHOD_NOT_SUPPORTED
    assert "variational_tst_scan" in raised.value.detail and "not built yet" in raised.value.detail


def test_a_deposit_the_checks_refuse_is_not_built(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "  H:   {smiles: \"[H]\",   log: ../../g16_ch4/h_atom.log}\n", "")
    assert refused(work).code == E.SPECIES_NOT_MAPPED


def test_a_route_that_states_a_dispersion_correction_or_a_solvent_is_refused(work):
    log = work / "g16_ch4" / "ch3_opt_freq.log"
    edit(log, "#p ub3lyp/6-31g(d) opt freq", "#p ub3lyp/6-31g(d) opt freq empiricaldispersion=gd3bj")
    error = refused(work)
    assert error.code == E.LOG_NOT_USABLE and "dispersion" in error.detail


def test_a_restarted_steps_scrf_check_is_not_a_solvent(fx):
    """The second step of every opt+freq fixture log carries ``SCRF=Check``, which states no solvent."""
    log = read_gaussian_log(fx / "g16_ch4" / "ch3_opt_freq.log")
    assert "scrf=check" in log.job_steps[1].route.lower()
    build(fx, "vrctst_ch3_h/rerun_sigma")


def test_a_log_with_no_optimisation_step_cannot_state_an_opt_calculation(work):
    log = work / "g16_ch4" / "ch3_opt_freq.log"
    edit(log, "#p ub3lyp/6-31g(d) opt freq", "#p ub3lyp/6-31g(d) freq")
    error = refused(work)
    assert error.code == E.LOG_NOT_USABLE and "optimisation" in error.detail


def test_a_table_with_fewer_than_three_printed_rates_has_no_fit_to_make(work):
    out = work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.out"
    text = out.read_text(encoding="utf-8")
    pattern = re.compile(r"^P1\s+[0-9.e+-]+\s+\*\*\*$", re.MULTILINE)
    assert len(pattern.findall(text)) == 5
    out.write_text(pattern.sub("P1             ***       ***", text, count=3), encoding="utf-8")
    error = refused(work)
    assert error.code == E.NO_USABLE_RATE and "at least 3" in error.detail


# --------------------------------------------------------------------------------------------- review fixes


def ch3_ch3(work, rerun=True):
    return work / ("vrctst_ch3_ch3/rerun_sigma" if rerun else "vrctst_ch3_ch3")


def with_second_ch3_log(work, run):
    """The CH3 + CH3 map with CH3_2 given its own copy of the CH3 log, so the map's two fragments differ in log only."""
    shutil.copy(work / "g16_ch4" / "ch3_opt_freq.log", work / "g16_ch4" / "ch3_copy.log")
    edit(run / "deposit.yml", "  CH3_2: {same_as: CH3_1}\n",
         '  CH3_2: {smiles: "[CH3]", log: ../../g16_ch4/ch3_copy.log}\n' if "rerun" in run.name else
         '  CH3_2: {smiles: "[CH3]", log: ../g16_ch4/ch3_copy.log}\n')


def test_two_fragments_of_one_smiles_and_two_logs_state_no_identity_and_no_factor(work):
    run = ch3_ch3(work)
    with_second_ch3_log(work, run)
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    block = built.payload["kinetics"][0]["barrierless"]
    assert "identical_fragments" not in block and "master_equation_symmetry_factor" not in block
    assert block["fragment_symmetry_numbers"] == [6, 6] and block["facets_total"] > 0
    [finding] = [w for w in built.warnings if w["code"] == W.IDENTICAL_FRAGMENTS_UNDECIDED]
    context = finding["context"]
    assert (context["in_map"], context["in_mess"], context["same_smiles"]) == (False, True, True)
    assert "same SMILES" in finding["message"] or "different species or logs" in finding["message"]
    assert W.SYMMETRY_FACTOR_MISMATCH not in codes(built)  # no spurious mismatch
    [left_out] = [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_LEFT_OUT]
    assert left_out["context"]["fields"] == ["master_equation_symmetry_factor"]
    assert [s["key"] for s in built.payload["species"]] == ["CH3_1", "CH3_2", "W1"]  # two species blocks, both kept


def test_a_map_and_a_mess_input_that_disagree_state_no_identity(work):
    run = ch3_ch3(work)
    text = (run / "mess_rotd.inp").read_text(encoding="utf-8")
    index = text.index("Fragment CH3_2")
    (run / "mess_rotd.inp").write_text(
        text[:index] + text[index:].replace("SymmetryFactor              6", "SymmetryFactor              3", 1),
        encoding="utf-8")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))  # CH3_2 is `same_as` CH3_1 in the map
    [finding] = [w for w in built.warnings if w["code"] == W.IDENTICAL_FRAGMENTS_UNDECIDED]
    assert (finding["context"]["in_map"], finding["context"]["in_mess"]) == (True, False)
    assert "identical_fragments" not in built.payload["kinetics"][0]["barrierless"]


def test_identity_is_sent_when_map_and_mess_agree_either_way(fx):
    for run, identical in (("vrctst_ch3_ch3/rerun_sigma", True), ("vrctst_ch3_h/rerun_sigma", False)):
        built = build(fx, run)
        assert built.payload["kinetics"][0]["barrierless"]["identical_fragments"] is identical
        assert W.IDENTICAL_FRAGMENTS_UNDECIDED not in codes(built)


def test_the_flux_file_is_compared_by_path_not_by_name(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    other = work / "other"
    other.mkdir()
    shutil.copy(run / "ch3_h_rotd.flux", other / "ch3_h_rotd.flux")  # the same name, another file
    edit(run / "deposit.yml", "flux_file: ch3_h_rotd.flux", "flux_file: ../../other/ch3_h_rotd.flux")
    error = refused(work)
    assert error.code == E.MODEL_INCONSISTENT and "not the file MESS reads" in error.detail


def test_the_flux_file_that_is_sent_is_the_one_mess_reads(work, fx):
    run = work / "vrctst_ch3_h/rerun_sigma"
    edit(run / "deposit.yml", "flux_file: ch3_h_rotd.flux", "flux_file: ../rerun_sigma/./ch3_h_rotd.flux")  # same file
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    [entry] = [f for f in built.payload["kinetics"][0]["barrierless"]["files"] if f["kind"] == "vrc_flux"]
    assert entry["sha256"] == hashlib.sha256((run / "ch3_h_rotd.flux").read_bytes()).hexdigest()


@pytest.mark.parametrize("unit, scale", [("cm3_molecule_s", 1.0), ("cm^3/(molecule*s)", 1.0),
                                         ("cm3_mol_s", 6.02214179e23), ("cm^3/(mol*s)", 6.02214179e23),
                                         ("m3_mol_s", 6.02214179e17)])
def test_a_stated_fit_in_a_per_molecule_or_per_mole_unit_is_sent_as_stated(work, unit, scale):
    run = work / "vrctst_ch3_h/rerun_sigma"
    own = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]
    stated_a = own["a"] * scale
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write("rate:\n  fit: {a: %r, a_units: \"%s\", n: %r, ea: %r, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, "
                     "tmax_k: 2000}\n" % (stated_a, unit, own["n"], own["reported_ea"]))
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    kinetics = built.payload["kinetics"][0]
    assert kinetics["a"] == stated_a and "note" not in kinetics  # as stated, not converted
    assert kinetics["a_units"] in {"cm3_molecule_s", "cm3_mol_s", "m3_mol_s"}
    assert W.RATE_FIT_DEVIATES not in codes(built)  # compared in the table's unit: no deviation


def test_a_per_mole_fit_of_the_wrong_size_is_reported_as_deviating(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    own = build_barrierless_request(load_deposit(run / "deposit.yml")).payload["kinetics"][0]
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write("rate:\n  fit: {a: %r, a_units: cm3_mol_s, n: %r, ea: %r, ea_units: kJ/mol, t0_k: 1, tmin_k: 300, "
                     "tmax_k: 2000}\n" % (own["a"], own["n"], own["reported_ea"]))  # the molecule number, per mole
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    [warning] = [w for w in built.warnings if w["code"] == W.RATE_FIT_DEVIATES]
    assert warning["context"]["max_relative_deviation"] == pytest.approx(1.0, abs=1e-9)  # k is ~0 by 6e23: converted


def test_a_stated_fit_whose_range_covers_no_table_temperature_is_sent_and_reported(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write("rate:\n  fit: {a: 1.0e-10, a_units: cm^3/sec, n: 0.1, ea: 1.5, ea_units: kJ/mol, t0_k: 1, "
                     "tmin_k: 3000, tmax_k: 4000}\n")
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    kinetics = built.payload["kinetics"][0]
    assert (kinetics["a"], kinetics["tmin_k"], kinetics["tmax_k"]) == (1.0e-10, 3000.0, 4000.0) and "note" not in kinetics
    [warning] = [w for w in built.warnings if w["code"] == W.RATE_FIT_NOT_COMPARED]
    assert warning["context"]["table_temperatures_k"] == [300.0, 500.0, 1000.0, 1500.0, 2000.0]
    assert (warning["context"]["tmin_k"], warning["context"]["tmax_k"]) == (3000.0, 4000.0)
    assert W.RATE_FIT_DEVIATES not in codes(built) and W.KINETICS_FIT_BY_ADAPTER not in codes(built)


def test_a_stated_fit_with_exponent_numbers_and_no_dot_is_read(work):
    run = work / "vrctst_ch3_h/rerun_sigma"
    with (run / "deposit.yml").open("a", encoding="utf-8") as handle:
        handle.write("rate:\n  fit: {a: 1e-10, a_units: cm^3/sec, n: 0, ea: 0, ea_units: kJ/mol, t0_k: 1, tmin_k: 3e2, "
                     "tmax_k: 2e+3}\n")
    fit = load_deposit(run / "deposit.yml").rate_fit
    assert (fit.a, fit.tmin_k, fit.tmax_k) == (1e-10, 300.0, 2000.0)
    assert load_deposit(run / "deposit.yml").mess_version is None


def test_the_missing_mess_version_has_its_own_code(fx):
    built = build(fx, "vrctst_ch3_h/rerun_sigma")
    [warning] = [w for w in built.warnings if w["code"] == W.ANALYSIS_RELEASE_NOT_STATED]
    assert warning["field"] == "analysis_software_release"
    assert not [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_NOT_STATED
                and w["context"].get("field") == "analysis_software_release"]


@pytest.mark.parametrize("route", [
    "#p ub3lyp/6-31g(d) opt freq scrf", "#p ub3lyp/6-31g(d) opt freq SCRF", "#p ub3lyp/6-31g(d) opt freq scrf=check",
    "#p ub3lyp/6-31g(d) opt freq scrf(solvent=water)", "#p ub3lyp/6-31g(d) opt freq scrf=(pcm,solvent=water)"])
def test_a_solvent_keyword_in_the_first_step_refuses_the_log(work, route):
    edit(work / "g16_ch4" / "ch3_opt_freq.log", "#p ub3lyp/6-31g(d) opt freq", route)
    error = refused(work)
    assert error.code == E.LOG_NOT_USABLE and "solvent" in error.detail


def test_a_scrf_other_than_check_in_a_generated_step_refuses_and_check_does_not(work, fx):
    log = fx / "g16_ch4" / "ch3_opt_freq.log"
    assert "scrf=check" in read_gaussian_log(log).job_steps[1].route.lower()
    text = (work / "g16_ch4" / "ch3_opt_freq.log").read_text(encoding="utf-8")
    second = [line for line in text.splitlines() if "scrf=check" in line.lower()]
    assert second
    edit(work / "g16_ch4" / "ch3_opt_freq.log", second[0], second[0].lower().replace("scrf=check", "scrf=(check,solvent=water)"))
    assert refused(work).code == E.LOG_NOT_USABLE


def test_the_fit_note_names_the_temperatures_left_out(work):
    edit(work / "vrctst_ch3_h/rerun_sigma" / "mess_rotd.out", "P1         2.9e-10       ***", "P1             ***       ***")
    note = build_barrierless_request(load_deposit(work / "vrctst_ch3_h/rerun_sigma" / "deposit.yml")).payload["kinetics"][0]["note"]
    assert "4 temperatures" in note and "leaving out 500 K where MESS printed no rate" in note


def test_a_note_without_a_gap_names_none(fx):
    assert "leaving out" not in build(fx, "vrctst_ch3_h/rerun_sigma").payload["kinetics"][0]["note"]


@pytest.mark.parametrize("line", ["# run in /home/someone/work/ch3h/", "! C:\\runs\\ch3h", "# see /scratch/jobs/run1/x",
                                  "# \\\\server\\share\\runs", "# log /opt/g16/bin/l1.exe"])
def test_an_attached_file_with_an_absolute_path_is_named_not_changed(work, line):
    run = work / "vrctst_ch3_h/rerun_sigma"
    inp = run / "mess_rotd.inp"
    original = inp.read_text(encoding="utf-8")
    inp.write_text(original + "\n" + line + "\n", encoding="utf-8")
    sent = inp.read_bytes()
    built = build_barrierless_request(load_deposit(run / "deposit.yml"))
    [finding] = [w for w in built.warnings if w["code"] == W.FILE_CONTAINS_ABSOLUTE_PATH]
    assert finding["context"]["file"] == "mess_rotd.inp" and finding["context"]["kind"] == "mess_input"
    assert finding["context"]["lines"] == [len(original.splitlines()) + 2]
    assert line.strip("#! ").split()[-1] not in json.dumps(finding)  # the matched text is not repeated
    entry = next(f for f in built.payload["kinetics"][0]["barrierless"]["files"] if f["kind"] == "mess_input")
    assert entry["sha256"] == hashlib.sha256(sent).hexdigest()  # sent as it is


def test_the_fixtures_attach_no_file_with_an_absolute_path(fx):
    for run in RUNS:
        assert W.FILE_CONTAINS_ABSOLUTE_PATH not in codes(build(fx, run))
