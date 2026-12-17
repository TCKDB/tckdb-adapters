"""The ``variational_tst_scan`` bundle: the path points of ``variational_ch4`` as conformers, calculations and links.

Every payload built here also passes the contract hook of ``conftest.py`` (the route's published model and shipped JSON
Schema). The tests add what the contract cannot check: where each value comes from, what is not sent, and the refusals.
"""

import json
import math
import re
import shutil
from pathlib import Path

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

from tckdb_core.artifact_signature import inline_output_log_findings
from tckdb_core.ess_logs import read_gaussian_log
from tckdb_core.rules import geometry_anchor_refusals, undeclarable_input_geometries
from tckdb_core.testing.contract import contract_validate, installed_schemas_version
from tckdb_core.testing.contract_pin import release_line
from tckdb_core.warning_codes import CoreWarning
from tckdb_mess import (
    MessReadError,
    MessReadErrorCode as E,
    MessWarning as W,
    build_barrierless_request,
    load_deposit,
)

RUN = "variational_ch4"
ORDINALS = range(1, 8)
DISTANCES = [1.6, 2.0, 2.4, 2.8, 3.2, 3.6, 4.0]
#: First tckdb-schemas line whose model exempts a freq on a constrained conformer from the minimum rule.
EXEMPTS_CONSTRAINED_FREQ = (0, 231)
SUFFIX = {1: "R160", 2: "R200", 3: "R240", 4: "R280", 5: "R320", 6: "R360", 7: "R400"}


def build(fx):
    return build_barrierless_request(load_deposit(fx / RUN / "deposit.yml"))


def adduct(built):
    return next(s for s in built.payload["species"] if s["key"] == "W1")


def codes(built):
    return [w["code"] for w in built.warnings]


def xyz_atoms(text):
    return [tuple(float(x) for x in line.split()[1:]) for line in text.splitlines()[2:]]


def log_of(fx, name):
    return read_gaussian_log(fx / "g16_ch4" / name)


@pytest.fixture
def work(tmp_path, fx):
    target = tmp_path / "fx"
    shutil.copytree(fx, target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} is not in {path.name}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def refused(work) -> MessReadError:
    with pytest.raises(MessReadError) as raised:
        build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    return raised.value


# --------------------------------------------------------------------------------------------- the real run


def test_variational_ch4_builds_a_payload_the_contract_and_the_rules_accept(fx):
    built = build(fx)
    contract_validate(ComputedReactionUploadRequest, built.payload)
    assert geometry_anchor_refusals(built.payload, "computed_reaction") == []
    assert undeclarable_input_geometries(built.payload, "computed_reaction") == []
    assert inline_output_log_findings(built.payload) == []
    assert json.loads(json.dumps(built.payload)) == built.payload
    assert built.method == "variational_tst_scan"


def test_seven_reaction_path_point_links_run_from_1_60_to_4_00_angstrom(fx):
    built = build(fx)
    kinetics = built.payload["kinetics"][0]
    links = [link for link in kinetics["source_calculations"] if link["role"] == "reaction_path_point"]
    assert [link["path_ordinal"] for link in links] == list(ORDINALS)
    assert [link["calculation_key"] for link in links] == [f"W1_point_{k}_freq" for k in ORDINALS]
    for link, expected in zip(links, DISTANCES):
        assert link["path_coordinate_angstrom"] == pytest.approx(expected, abs=1e-6)
    assert set(links[0]) == {"calculation_key", "role", "path_ordinal", "path_coordinate_angstrom"}
    energies = [(link["calculation_key"], link["role"]) for link in kinetics["source_calculations"]
                if link["role"] != "reaction_path_point"]
    assert energies == [("CH3_sp", "reactant_energy"), ("H_sp", "reactant_energy"), ("W1_sp", "product_energy")]
    assert kinetics["barrierless"]["path_coordinate"] == {"atom_indices": [1, 5]}


def test_each_links_distance_is_the_distance_in_that_points_own_geometry(fx):
    built = build(fx)
    block = adduct(built)
    links = {link["calculation_key"]: link for link in built.payload["kinetics"][0]["source_calculations"]
             if link["role"] == "reaction_path_point"}
    for k in ORDINALS:
        freq = next(c for c in block["calculations"] if c["key"] == f"W1_point_{k}_freq")
        conformer = next(c for c in block["conformers"] if c["geometry"]["key"] == freq["geometry_key"])
        atoms = xyz_atoms(conformer["geometry"]["xyz_text"])
        assert math.dist(atoms[0], atoms[4]) == pytest.approx(links[freq["key"]]["path_coordinate_angstrom"], abs=1e-6)
        for name in (f"ch4_proj_{SUFFIX[k]}.log", f"ch4_path_{SUFFIX[k]}.log"):
            geometry = log_of(fx, name).geometry.coordinates_angstrom
            assert math.dist(geometry[0], geometry[4]) == pytest.approx(links[freq["key"]]["path_coordinate_angstrom"], abs=1e-6)


def test_a_point_is_a_conformer_with_its_constrained_opt_and_a_freq_on_that_geometry(fx):
    built = build(fx)
    block = adduct(built)
    assert [c["key"] for c in block["conformers"]] == ["W1_conf0"] + [f"W1_point_{k}" for k in ORDINALS]
    assert [c["key"] for c in block["calculations"]] == ["W1_freq", "W1_sp"] + [f"W1_point_{k}_freq" for k in ORDINALS]
    for k in ORDINALS:
        conformer = block["conformers"][k]
        opt = conformer["calculation"]
        assert conformer["geometry"]["key"] == f"W1_point_{k}_geom" and opt["key"] == f"W1_point_{k}_opt"
        assert opt["type"] == "opt"
        # its final geometry is the constrained optimisation log's, and the frozen bond is its constraint
        final = log_of(fx, f"ch4_path_{SUFFIX[k]}.log").geometry
        sent = xyz_atoms(conformer["geometry"]["xyz_text"])
        assert [x for a in final.coordinates_angstrom for x in a] == pytest.approx([x for a in sent for x in a], abs=1e-6)
        assert opt["output_geometries"][0]["geometry"]["xyz_text"] == conformer["geometry"]["xyz_text"]
        assert opt["constraints"] == [{"constraint_index": 1, "constraint_kind": "bond", "atom1_index": 1, "atom2_index": 5}]
        # nothing the log does not state: no convergence flag, no energy, no target value
        assert set(opt) == {"key", "type", "software_release", "level_of_theory", "output_geometries", "constraints"}
        assert opt["level_of_theory"] == {"method": "b3lyp", "basis": "6-31g(d)", "spin_treatment": "unrestricted"}
        assert opt["software_release"] == {"name": "gaussian", "version": "16", "revision": "C.01"}


def test_a_points_freq_carries_the_projected_frequencies_as_the_log_prints_them(fx):
    built = build(fx)
    block = adduct(built)
    for k in ORDINALS:
        freq = next(c for c in block["calculations"] if c["key"] == f"W1_point_{k}_freq")
        log = log_of(fx, f"ch4_proj_{SUFFIX[k]}.log")
        assert freq["type"] == "freq" and freq["geometry_key"] == f"W1_point_{k}_geom"
        assert freq["freq_frequencies_cm1"] == list(log.frequencies_cm1) and len(log.frequencies_cm1) == 8
        assert freq["freq_n_imag"] == 0 and freq["freq_zpe_hartree"] == log.zero_point_correction_hartree
        assert "input_geometries" not in freq  # its geometry is its conformer's: TCKDB refuses a freq that names two
        assert [a["kind"] for a in freq["artifacts"]] == ["output_log"]
        assert "sp_electronic_energy_hartree" not in freq


def test_a_negative_projected_frequency_is_sent_as_the_log_prints_it_with_the_count_the_log_states(work):
    """A path point is not a minimum: an imaginary projected value no longer stops the deposit (TCKDB 0.231.0 and
    later take a freq on a constrained conformer as exempt from the minimum rule). MESS and the log state it alike."""
    edit(work / "g16_ch4" / "ch4_proj_R240.log", "Frequencies --    517.6100", "Frequencies --   -517.6100")
    edit(work / RUN / "mess_var.inp", "517.6100      517.8137      757.7992", "-517.6100      517.8137      757.7992")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    if release_line(installed_schemas_version()) >= EXEMPTS_CONSTRAINED_FREQ:
        contract_validate(ComputedReactionUploadRequest, built.payload)
    else:  # the shipped model of a tckdb-schemas below 0.231 is the older server's: its minimum rule refuses it
        with pytest.raises(ValueError, match="n_imag_contradicts_minimum"):
            ComputedReactionUploadRequest.model_validate(built.payload)
    freq = next(c for c in adduct(built)["calculations"] if c["key"] == "W1_point_3_freq")
    log = read_gaussian_log(work / "g16_ch4" / "ch4_proj_R240.log")
    assert freq["freq_frequencies_cm1"] == list(log.frequencies_cm1) and freq["freq_frequencies_cm1"][0] == -517.61
    assert freq["freq_n_imag"] == 1
    for k in ORDINALS:  # every other point is as before
        other = next(c for c in adduct(built)["calculations"] if c["key"] == f"W1_point_{k}_freq")
        assert (other["freq_n_imag"] == 1) == (k == 3)
    assert E.IMAGINARY_FREQUENCY not in [w["code"] for w in built.warnings]


def test_freq_on_is_declared_where_the_freq_log_copies_the_constrained_optimisations_checkpoint(fx):
    built = build(fx)
    for k in ORDINALS:
        freq = next(c for c in adduct(built)["calculations"] if c["key"] == f"W1_point_{k}_freq")
        assert freq["depends_on"] == [{"parent_calculation_key": f"W1_point_{k}_opt", "role": "freq_on"}]
        assert log_of(fx, f"ch4_proj_{SUFFIX[k]}.log").old_checkpoint == log_of(fx, f"ch4_path_{SUFFIX[k]}.log").checkpoint
    assert W.PATH_POINT_FREQ_NOT_LINKED not in codes(built)


def test_freq_on_is_left_out_where_the_logs_do_not_state_it(work):
    edit(work / "g16_ch4" / "ch4_proj_R280.log", "%oldchk=ch4_path_R280.chk", "%oldchk=ch4_other.chk")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    freqs = {c["key"]: c for c in adduct(built)["calculations"]}
    assert "depends_on" not in freqs["W1_point_4_freq"]
    assert all("depends_on" in freqs[f"W1_point_{k}_freq"] for k in ORDINALS if k != 4)
    (finding,) = [w for w in built.warnings if w["code"] == W.PATH_POINT_FREQ_NOT_LINKED]
    assert finding["context"]["ordinal"] == 4 and finding["context"]["old_checkpoint"] == "ch4_other.chk"
    assert finding["context"]["checkpoint"] == "ch4_path_R280.chk"


def test_freq_on_compares_basenames_and_a_missing_chk_extension_is_normalised(work):
    edit(work / "g16_ch4" / "ch4_path_R280.log", "%chk=ch4_path_R280.chk", "%chk=foo")
    edit(work / "g16_ch4" / "ch4_proj_R280.log", "%oldchk=ch4_path_R280.chk", "%oldchk=dir/foo.chk")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    freqs = {c["key"]: c for c in adduct(built)["calculations"]}
    assert freqs["W1_point_4_freq"]["depends_on"] == [{"parent_calculation_key": "W1_point_4_opt", "role": "freq_on"}]
    assert W.PATH_POINT_FREQ_NOT_LINKED not in codes(built)


def test_the_unlinked_finding_carries_only_ascii_basenames(work):
    edit(work / "g16_ch4" / "ch4_path_R280.log", "%chk=ch4_path_R280.chk", "%chk=/home/someone/run/caf\u00e9.chk")
    edit(work / "g16_ch4" / "ch4_proj_R280.log", "%oldchk=ch4_path_R280.chk", "%oldchk=C:\\Users\\someone\\na\u00efve.chk")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    (finding,) = [w for w in built.warnings if w["code"] == W.PATH_POINT_FREQ_NOT_LINKED]
    assert finding["context"]["checkpoint"] == "caf?.chk" and finding["context"]["old_checkpoint"] == "na?ve.chk"
    text = json.dumps(finding, ensure_ascii=False)
    assert text.isascii() and "someone" not in text and "/home" not in text


def test_the_constrained_optimisation_logs_are_posted_after_the_bundle_and_the_freq_logs_travel_inline(fx):
    built = build(fx)
    plan = [(i.calculation_key, i.path.name, i.kind) for i in built.artifact_plan if "_point_" in i.calculation_key]
    assert plan == [(f"W1_point_{k}_opt", f"ch4_path_{SUFFIX[k]}.log", "output_log") for k in ORDINALS]
    inline = {c["key"]: c["artifacts"] for c in adduct(built)["calculations"] if "artifacts" in c}
    assert all(f"W1_point_{k}_freq" in inline for k in ORDINALS)
    assert not any(i.calculation_key.endswith("_freq") and "_point_" in i.calculation_key for i in built.artifact_plan)


def test_the_block_and_the_files_are_what_the_map_and_the_logs_state(fx):
    built = build(fx)
    block = built.payload["kinetics"][0]["barrierless"]
    assert set(block) == {"method", "path_coordinate", "files"}  # no symmetry group, no VRC-TST or PST field
    assert [f["kind"] for f in block["files"]] == ["mess_input", "mess_output"]
    assert built.payload["kinetics"][0]["pressure_context"] == "high_p_limit"
    assert {c for c in codes(built)} == {W.KINETICS_FIT_BY_ADAPTER, W.ANALYSIS_RELEASE_NOT_STATED}


def test_the_adapters_fit_of_the_k_infinity_table_is_marked_as_an_interpretation(fx):
    kinetics = build(fx).payload["kinetics"][0]
    assert kinetics["model_kind"] == "modified_arrhenius" and "fit made by the adapter" in kinetics["note"]
    assert "reported_ea" in kinetics and "t0_k" not in kinetics


# --------------------------------------------------------------------------------------------- the path coordinate


def test_a_map_that_states_the_coordinate_beside_logs_that_disagree_sends_the_points(work):
    edit(work / "g16_ch4" / "ch4_path_R200.log", " B       1       5 F", " B       1       4 F")
    edit(work / RUN / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 5]\n")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    assert built.payload["kinetics"][0]["barrierless"]["path_coordinate"] == {"atom_indices": [1, 5]}
    assert len([c for c in adduct(built)["calculations"] if "_point_" in c["key"]]) == 7
    # the constraint of that point is what its own log froze, not the map's coordinate
    opt = adduct(built)["conformers"][2]["calculation"]
    assert opt["constraints"][0]["atom2_index"] == 4


def test_with_no_coordinate_stated_nothing_is_inferred_and_no_point_is_sent(work):
    """The logs freeze different bonds and the map states none: the distance of a point has no atoms to be taken
    between, and the adapter does not choose them from the geometry."""
    edit(work / "g16_ch4" / "ch4_path_R200.log", " B       1       5 F", " B       1       4 F")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    kinetics = built.payload["kinetics"][0]
    assert "path_coordinate" not in kinetics["barrierless"]
    assert not [link for link in kinetics["source_calculations"] if link["role"] == "reaction_path_point"]
    block = adduct(built)
    assert [c["key"] for c in block["conformers"]] == ["W1_conf0"]
    assert not [c for c in block["calculations"] if "_point_" in c["key"]]
    assert not [i for i in built.artifact_plan if "_point_" in i.calculation_key]
    stated = [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_NOT_STATED and w["context"]["field"] == "path_coordinate"]
    left_out = [w for w in built.warnings if w["code"] == W.BARRIERLESS_FIELD_LEFT_OUT]
    assert len(stated) == 1 and [w["context"]["kind"] for w in left_out] == ["path_points_need_coordinate"]
    assert left_out[0]["context"]["fields"] == ["path_coordinate", "source_calculations"]


def test_a_logs_frozen_bond_written_the_other_way_round_is_the_same_coordinate(work):
    for name in ("ch4_path_R160.log", "ch4_path_R200.log"):
        edit(work / "g16_ch4" / name, " B       1       5 F", " B       5       1 F")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    assert built.payload["kinetics"][0]["barrierless"]["path_coordinate"] == {"atom_indices": [1, 5]}
    opt = adduct(built)["conformers"][1]["calculation"]
    assert (opt["constraints"][0]["atom1_index"], opt["constraints"][0]["atom2_index"]) == (5, 1)  # as that log prints it


# --------------------------------------------------------------------------------------------- refusals


def test_an_opt_and_freq_log_used_as_a_point_is_refused_as_not_projected(work):
    """The constrained optimisation's own log (an opt+freq job of the point's geometry, 3N-6 frequencies) is not the
    projected frequency job MESS used (3N-7)."""
    shutil.copy(work / "g16_ch4" / "ch4_path_R240.log", work / "g16_ch4" / "ch4_proj_R240.log")
    error = refused(work)
    assert error.code == E.FREQUENCIES_DIFFER and "path point 3" in error.detail
    assert "not projected" in error.detail or "Freq=Projected" in error.detail


def test_the_equilibrium_adducts_opt_and_freq_log_used_as_a_point_is_refused(work):
    shutil.copy(work / "g16_ch4" / "ch4_opt_freq.log", work / "g16_ch4" / "ch4_proj_R240.log")
    assert refused(work).code in (E.FREQUENCIES_DIFFER, E.GEOMETRY_DIFFERS)


def test_a_mess_point_with_no_mapped_log_is_refused(work):
    edit(work / RUN / "deposit.yml", "    5: ../g16_ch4/ch4_proj_R320.log\n", "")
    error = refused(work)
    assert error.code == E.SPECIES_NOT_MAPPED and "path point 5" in error.detail


def test_a_point_with_no_constrained_optimisation_log_is_refused_and_no_opt_is_declared_for_it(work):
    edit(work / RUN / "deposit.yml", "    6: ../g16_ch4/ch4_path_R360.log\n", "")
    error = refused(work)
    assert error.code == E.SPECIES_NOT_MAPPED and "path point 6" in error.detail and "constrained optimisation" in error.detail


def test_a_freq_log_whose_geometry_is_not_the_constrained_optimisations_is_refused(work):
    shutil.copy(work / "g16_ch4" / "ch4_path_R360.log", work / "g16_ch4" / "ch4_path_R320.log")
    error = refused(work)
    assert error.code == E.GEOMETRY_DIFFERS and "constrained optimisation" in error.detail


def test_a_constrained_log_that_is_not_an_optimisation_cannot_state_an_opt(work):
    edit(work / "g16_ch4" / "ch4_path_R200.log", "opt=modredundant freq=projected", "freq=projected")
    error = refused(work)
    assert error.code == E.LOG_NOT_USABLE and "optimisation" in error.detail and "path point 2" in error.detail


def test_a_route_that_states_a_dispersion_correction_is_refused_for_a_point_too(work):
    edit(work / "g16_ch4" / "ch4_path_R200.log", "opt=modredundant freq=projected", "opt=modredundant freq=projected empiricaldispersion=gd3bj")
    error = refused(work)
    assert error.code == E.LOG_NOT_USABLE and "dispersion" in error.detail


def test_a_projected_log_tckdb_does_not_recognise_travels_as_an_ancillary_after_the_bundle(work):
    log = work / "g16_ch4" / "ch4_proj_R240.log"
    log.write_text(" " * 20000 + log.read_text(encoding="utf-8"), encoding="utf-8")
    built = build_barrierless_request(load_deposit(work / RUN / "deposit.yml"))
    freq = next(c for c in adduct(built)["calculations"] if c["key"] == "W1_point_3_freq")
    assert "artifacts" not in freq
    assert [(i.kind, i.path.name) for i in built.artifact_plan if i.calculation_key == "W1_point_3_freq"] == [("ancillary", "ch4_proj_R240.log")]
    assert CoreWarning.OUTPUT_LOG_SIGNATURE_UNRECOGNIZED in codes(built)


def test_every_runtime_string_of_the_points_is_ascii(fx):
    built = build(fx)
    for w in built.warnings:
        assert re.fullmatch(r"[\x00-\x7f]*", w["message"])
