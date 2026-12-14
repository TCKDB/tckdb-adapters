"""The typed level-of-theory qualifiers of a calculation, read from the deck ARC recorded for its job.

A calculation's ``level_of_theory`` states ``pno_truncation``, ``ri_approximation``, ``relativistic_hamiltonian``
or ``core_treatment`` when, and only when, the input deck ARC recorded for that calculation's job
(output.yml 1.3: ``ess_input_options``, ``irc_log_input_options``, ``conformer_input_options``,
``conformer_energy_input_options``) carries the token. A calculation ARC records no deck for, or a level that
is no job's, states none, and nothing is copied onto it. ``adapters/tckdb_arc/tests/_input_options.py`` holds the deck strings and where they come from.
"""

import copy

import pytest

from _contract import contract_validate
from _input_options import (
    GAUSSIAN_COMPOSITE_DKH2, GAUSSIAN_FREQ, GAUSSIAN_FREQ_DKH2, GAUSSIAN_IRC_FORWARD, GAUSSIAN_IRC_FORWARD_DKH2,
    GAUSSIAN_IRC_REVERSE, GAUSSIAN_IRC_REVERSE_DKH2, GAUSSIAN_OPT, GAUSSIAN_OPT_DKH2, GAUSSIAN_SP,
    GAUSSIAN_SP_DKH2, ORCA_BLOCK_FC_EWIN, ORCA_SP_DFT_TIGHTPNO_RIJCOSX, ORCA_SP_DLPNO_TIGHTPNO, ORCA_SP_HF_NO_PNO,
    ORCA_SP_HF_TIGHTPNO, ORCA_SP_HF_TIGHTPNO_RIJCOSX,
    ORCA_SP_NORMALPNO, ORCA_SP_TIGHTPNO, ORCA_SP_TIGHTPNO_RIJCOSX, overlay_decks, without_decks)
from _backend_level_rules import calculations_by_key, energy_level_verdict
from test_arc_schema_1_3_levels import (
    CONF_LEVEL, LVL, SP_LVL, _adapter, _calcs, _codes, _doc13, _project, _record, _sample,
    _species_payload, _ts_calcs)
from test_kinetics_one_electron_hf_adapter import DLPNO, _doc as _h_atom_doc
from tckdb_arc.adapter import _arc_level_to_tckdb_lot
from tckdb_core.level_rules import level_hash
from tckdb_core.testing.backend_import import backend_level_hash
from tckdb_schemas.fragments.refs import LevelOfTheoryRef
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

QUALIFIERS = ("pno_truncation", "ri_approximation", "relativistic_hamiltonian", "core_treatment")


def _no_spin(level):
    """The level without ``spin_treatment``: these tests are about the typed qualifiers / the Molpro method, and the
    open-shell records they build also declare the spin treatment ARC's rule gives (``test_spin_treatment.py``)."""
    return {k: v for k, v in level.items() if k != "spin_treatment"}


def _qualifiers(level):
    return {k: v for k, v in level.items() if k in QUALIFIERS}


def _build_species(tmp_path, doc, label):
    """``(payload, warnings)`` of a computed-species build, with the findings recorded during it reported."""
    adapter = _adapter(tmp_path)
    marked = adapter._with_adaptive_levels(doc, [])
    warnings = []
    payload = adapter._build_computed_species_payload(
        output_doc=marked, species_record=_record(marked, label), conformer_key="c0", warnings=warnings)
    adapter._report_adaptive_omissions(marked, warnings)
    return payload, warnings


def _build_reaction(tmp_path, doc):
    adapter = _adapter(tmp_path)
    marked = adapter._with_adaptive_levels(doc, [])
    warnings = []
    payload = adapter._build_computed_reaction_payload(
        output_doc=marked, reaction_record=marked["reactions"][0], warnings=warnings)
    adapter._report_adaptive_omissions(marked, warnings)
    return payload, warnings


def _finding(warnings, code):
    return [w for w in warnings if w["code"] == code]


def _doc_with_decks(**decks):
    doc = _doc13()
    record = doc["species"][0]
    overlay_decks(record, **decks)
    return doc, record["label"]


# ---------------------------------------------------------------- the primary calculations

def test_each_calculation_states_the_qualifiers_its_own_jobs_deck_states(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO_RIJCOSX)
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _no_spin(calcs["opt"]["level_of_theory"]) == {**LVL, "relativistic_hamiltonian": "dkh2"}
    assert _no_spin(calcs["freq"]["level_of_theory"]) == LVL
    assert _no_spin(calcs["sp"]["level_of_theory"]) == {**SP_LVL, "pno_truncation": "tight", "ri_approximation": "rijcosx"}
    assert not {"level_qualifiers_conflicting", "level_qualifiers_deck_not_read"} & set(_codes(warnings))


def test_a_default_token_ARC_wrote_is_read_like_any_other(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=ORCA_SP_NORMALPNO)
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _qualifiers(calcs["sp"]["level_of_theory"]) == {"pno_truncation": "normal"}


def test_a_deck_that_states_nothing_adds_nothing(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=ORCA_SP_NORMALPNO.replace("normalpno", ""))
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _no_spin(calcs["opt"]["level_of_theory"]) == LVL and _no_spin(calcs["freq"]["level_of_theory"]) == LVL
    assert _no_spin(calcs["sp"]["level_of_theory"]) == SP_LVL


def _sp_level_of(tmp_path, deck, level):
    """The sp calculation's level when the record's sp level is ``level`` and the sp deck is ``deck``."""
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
    record = doc["species"][0]
    record["levels"]["sp"] = dict(level)
    record["sp_route"] = None                      # the log echo is silent: the deck is the only source
    payload, warnings = _build_species(tmp_path, doc, label)
    return _calcs(payload)["sp"]["level_of_theory"], warnings


def test_a_hartree_fock_level_states_no_pno_truncation_whatever_the_deck_says(tmp_path):
    """ORCA ignores TightPNO for HF, so the HF level keeps RIJCOSX and the token read is reported, not sent."""
    level, warnings = _sp_level_of(tmp_path, ORCA_SP_HF_TIGHTPNO_RIJCOSX, {"method": "hf", "basis": "cc-pvtz-f12"})
    assert _qualifiers(level) == {"ri_approximation": "rijcosx"}
    (finding,) = _finding(warnings, "level_qualifiers_not_applicable")
    assert finding["field"] == "sp.level_of_theory"
    assert finding["context"]["action"] == "level_qualifier_not_sent"
    assert "pno_truncation" in finding["context"]["detail"] and "tight" in finding["context"]["detail"]
    assert "pno_truncation" in finding["message"]
    assert not _finding(warnings, "level_qualifiers_conflicting")


def test_a_density_functional_level_states_no_pno_truncation_either(tmp_path):
    level, warnings = _sp_level_of(
        tmp_path, ORCA_SP_DFT_TIGHTPNO_RIJCOSX, {"method": "wb97x-d3", "basis": "def2-tzvp"})
    assert _qualifiers(level) == {"ri_approximation": "rijcosx"}
    (finding,) = _finding(warnings, "level_qualifiers_not_applicable")
    assert "pno_truncation" in finding["context"]["detail"]


def test_a_dlpno_level_from_the_same_deck_still_states_its_pno_truncation(tmp_path):
    level, warnings = _sp_level_of(
        tmp_path, ORCA_SP_TIGHTPNO_RIJCOSX, {"method": "dlpno-ccsd(t)-f12", "basis": "cc-pvtz-f12"})
    assert _qualifiers(level) == {"pno_truncation": "tight", "ri_approximation": "rijcosx"}
    assert not _finding(warnings, "level_qualifiers_not_applicable")


def test_a_hartree_fock_deck_that_states_no_pno_reports_nothing(tmp_path):
    level, warnings = _sp_level_of(tmp_path, ORCA_SP_HF_NO_PNO, {"method": "hf", "basis": "cc-pvtz-f12"})
    assert _qualifiers(level) == {}
    assert not _finding(warnings, "level_qualifiers_not_applicable")


def test_a_missing_key_means_the_same_as_null(tmp_path):
    doc = _doc13()
    assert all("ess_input_options" not in r for r in (*doc["species"], *doc["transition_states"]))
    label = doc["species"][0]["label"]
    without_keys, _ = _build_species(tmp_path / "a", doc, label)
    nulls = copy.deepcopy(doc)
    for record in (*nulls["species"], *nulls["transition_states"]):
        overlay_decks(record, irc=[None, None] if record["is_ts"] else None,
                      conformers=None, conformer_energies=None)
    with_nulls, _ = _build_species(tmp_path / "b", nulls, label)
    assert without_keys == with_nulls
    for calc in _calcs(without_keys).values():
        assert not _qualifiers(calc["level_of_theory"])
    # a document whose decks were dropped is the all-null document
    decks, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ_DKH2, sp=ORCA_SP_TIGHTPNO)
    assert _build_species(tmp_path / "c", without_decks(decks), label)[0] == without_keys


def test_a_record_with_no_deck_of_its_job_states_none_beside_one_that_has(tmp_path):
    doc = _doc13()
    overlay_decks(doc["species"][0], opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ_DKH2, sp=ORCA_SP_TIGHTPNO)
    payload, _ = _build_reaction(tmp_path, doc)
    species = {s["conformers"][0]["calculation"]["level_of_theory"].get("relativistic_hamiltonian")
               for s in payload["species"]}
    assert species == {"dkh2", None}


def test_a_record_before_1_3_is_never_read(tmp_path):
    from test_monatomic_sp_primary import _atom_record, _fake_output_doc, _submit_species

    record = _atom_record()
    overlay_decks(record, sp=GAUSSIAN_SP_DKH2)
    payload, outcome = _submit_species(tmp_path, _fake_output_doc(), record)
    primary = payload["conformers"][0]["primary_calculation"]
    assert not _qualifiers(primary["level_of_theory"])
    assert not {"level_qualifiers_conflicting", "level_qualifiers_deck_not_read"} & set(_codes_of(outcome))


def _codes_of(outcome):
    return [w["code"] for w in outcome.warnings]


def test_a_monatomic_primary_sp_reads_the_sp_deck(tmp_path):
    from test_monatomic_sp_primary import _atom_record_1_3, _submit_species

    doc, record = _atom_record_1_3()
    overlay_decks(record, sp=GAUSSIAN_SP_DKH2)
    payload, _ = _submit_species(tmp_path, doc, record)
    primary = payload["conformers"][0]["primary_calculation"]
    assert primary["type"] == "sp"
    assert _qualifiers(primary["level_of_theory"]) == {"relativistic_hamiltonian": "dkh2"}


def test_the_coarse_opt_does_not_read_the_fine_opts_deck(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO)
    record = doc["species"][0]
    record.update({"coarse_opt_log": "calcs/c.log", "coarse_opt_output_xyz": "C 0.0 0.0 0.0\nH 1.0 0.0 0.1",
                   "coarse_opt_n_steps": 3})
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _no_spin(calcs["opt"]["level_of_theory"]) == {**LVL, "relativistic_hamiltonian": "dkh2"}
    assert _no_spin(calcs["opt_coarse"]["level_of_theory"]) == LVL


def test_an_sp_taken_from_the_opt_log_reads_the_opt_jobs_deck(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "iC3H7")
    # ARC records the opt job's deck under ``sp`` too when the sp energy is read from the opt log.
    overlay_decks(record, opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_OPT_DKH2)
    calcs = _calcs(_species_payload(_adapter(tmp_path), doc, "iC3H7"))
    assert calcs["sp"]["parameters_json"]["tckdb_origin"]["reused_from"] == {"calculation_type": "opt"}
    assert _qualifiers(calcs["opt"]["level_of_theory"]) == _qualifiers(calcs["sp"]["level_of_theory"]) == {
        "relativistic_hamiltonian": "dkh2"}
    assert not _qualifiers(calcs["freq"]["level_of_theory"])


def test_a_composite_run_reads_the_composite_jobs_deck_for_its_calculations(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "SO2OO")
    overlay_decks(record, opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ_DKH2, sp=GAUSSIAN_SP_DKH2,
                  composite=GAUSSIAN_COMPOSITE_DKH2)
    record["opt_log"] = record["freq_log"] = record["sp_log"] = None
    payload = _species_payload(_adapter(tmp_path), doc, "SO2OO")
    calcs = _calcs(payload)
    assert _no_spin(calcs["opt"]["level_of_theory"]) == {"method": "cbs-qb3", "relativistic_hamiltonian": "dkh2"}
    assert _no_spin(calcs["sp"]["level_of_theory"]) == {"method": "cbs-qb3", "relativistic_hamiltonian": "dkh2"}
    # the composite log states a route and it says nothing about the Hamiltonian: the deck stands


def test_a_placeholder_opt_for_a_job_ARC_did_not_run_reads_no_deck(tmp_path):
    doc = _sample("species_thermo")               # CH3NH2: only a Molpro sp is exported, so no opt job
    record = _record(doc, "CH3NH2")
    # Even with a deck under the opt slot (ARC records none when no opt job ran), the placeholder reads none.
    overlay_decks(record, opt=GAUSSIAN_OPT_DKH2, freq=None, sp=GAUSSIAN_OPT_DKH2)
    payload, warnings = _build_species(tmp_path, doc, "CH3NH2")
    calcs = _calcs(payload)
    assert calcs["opt"]["parameters_json"]["tckdb_origin"]["origin_detail"].endswith("no_opt_job")
    assert not _qualifiers(calcs["opt"]["level_of_theory"])
    # the sp ran in Molpro, whose decks are not read, and nothing is reported about it
    assert calcs["sp"]["software_release"]["name"] == "molpro" and not _qualifiers(calcs["sp"]["level_of_theory"])
    assert not {"level_qualifiers_conflicting", "level_qualifiers_deck_not_read"} & set(_codes(warnings))


# ---------------------------------------------------------------- scans, path searches and header levels

def test_levels_no_job_stands_behind_state_none(tmp_path):
    assert _arc_level_to_tckdb_lot({"method": "dlpno-ccsd(t)", "basis": "def2-tzvp", "software": "orca",
                                    "args": {"keyword": {"general": "tightpno rijcosx zora"}}}) == {
        "method": "dlpno-ccsd(t)", "basis": "def2-tzvp"}
    doc = _doc13(adaptive=True)
    doc.update(freq_scale_factor=0.97, freq_scale_factor_key=None, freq_scale_factor_source="CCCBDB")
    record = doc["species"][0]
    overlay_decks(record, opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ_DKH2, sp=ORCA_SP_TIGHTPNO)
    payload, warnings = _build_species(tmp_path, doc, record["label"])
    calcs = _calcs(payload)
    assert _no_spin(calcs["freq"]["level_of_theory"]) == {**LVL, "relativistic_hamiltonian": "dkh2"}
    fsf = payload["statmech"]["freq_scale_factor"]
    assert _no_spin(fsf["level_of_theory"]) == LVL                               # a fitted level, no job's
    assert "freq_scale_factor_fitted_for_other_level" not in _codes(warnings)


def test_a_screened_conformer_is_still_filed_when_decks_state_qualifiers(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT_DKH2, GAUSSIAN_OPT_DKH2, None])
    warnings = []
    payload = _species_payload(_adapter(tmp_path), doc, "nC3H7", warnings)
    assert [c["key"] for c in payload["conformers"]] == ["c0", "alt0"]
    assert "conformer_program_not_stated" not in _codes(warnings)


# ---------------------------------------------------------------- screened conformers

def test_a_screened_conformers_opt_reads_its_own_decks_entry_and_the_primary_its_own(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT_DKH2, GAUSSIAN_OPT_DKH2, None])
    payload = _species_payload(_adapter(tmp_path), doc, "nC3H7")
    primary, alt = payload["conformers"][0], payload["conformers"][1]
    assert not _qualifiers(primary["primary_calculation"]["level_of_theory"])
    assert _no_spin(alt["primary_calculation"]["level_of_theory"]) == {
        "method": "wb97xd", "basis": "def2svp", "relativistic_hamiltonian": "dkh2"}


def test_a_screened_conformer_without_a_deck_states_none(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    overlay_decks(record, opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP, conformers=[None, None, None])
    payload = _species_payload(_adapter(tmp_path), doc, "nC3H7")
    assert _qualifiers(payload["conformers"][0]["primary_calculation"]["level_of_theory"]) == {
        "relativistic_hamiltonian": "dkh2"}
    assert not _qualifiers(payload["conformers"][1]["primary_calculation"]["level_of_theory"])


def _conformer_sp_doc(tmp_path, deck, program="orca"):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    sp_level = {"method": "dlpno-ccsd(t)", "basis": "cc-pvtz"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": program}
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT, GAUSSIAN_OPT, None], conformer_energies=[deck, deck, None])
    return doc


def test_a_screened_conformers_single_point_reads_the_energys_deck(tmp_path):
    doc = _conformer_sp_doc(tmp_path, ORCA_SP_DLPNO_TIGHTPNO)
    alt = _species_payload(_adapter(tmp_path), doc, "nC3H7")["conformers"][1]
    assert not _qualifiers(alt["primary_calculation"]["level_of_theory"])
    (sp,) = alt["additional_calculations"]
    assert _no_spin(sp["level_of_theory"]) == {"method": "dlpno-ccsd(t)", "basis": "cc-pvtz", "pno_truncation": "tight"}


def test_a_conformer_single_point_deck_of_another_programs_shape_is_not_read_and_is_reported(tmp_path):
    doc = _conformer_sp_doc(tmp_path, GAUSSIAN_SP_DKH2)           # the header says ORCA; the deck is Gaussian's
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    alt = payload["conformers"][1]
    (sp,) = alt["additional_calculations"]
    assert not _qualifiers(sp["level_of_theory"])
    (finding,) = _finding(warnings, "level_qualifiers_deck_not_read")
    assert finding["field"] == "sp.level_of_theory" and "shape" in finding["message"]


# ---------------------------------------------------------------- IRC

def _irc_doc(irc):
    doc = _doc13()
    ts = doc["transition_states"][0]
    overlay_decks(ts, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=ORCA_SP_NORMALPNO, irc=irc)
    return doc


def test_an_irc_calculation_states_a_qualifier_when_every_logs_deck_does(tmp_path):
    payload, warnings = _build_reaction(
        tmp_path, _irc_doc([GAUSSIAN_IRC_FORWARD_DKH2, GAUSSIAN_IRC_REVERSE_DKH2]))
    calcs = _ts_calcs(payload)
    assert _no_spin(calcs["ts_irc"]["level_of_theory"]) == {**LVL, "relativistic_hamiltonian": "dkh2"}
    assert not _qualifiers(calcs["ts_opt"]["level_of_theory"])          # the TS's own opt reads its own deck
    assert "level_qualifiers_conflicting" not in _codes(warnings)


def test_decks_of_an_irc_pair_that_differ_state_none_and_are_reported(tmp_path):
    payload, warnings = _build_reaction(tmp_path, _irc_doc([GAUSSIAN_IRC_FORWARD_DKH2, GAUSSIAN_IRC_REVERSE]))
    assert not _qualifiers(_ts_calcs(payload)["ts_irc"]["level_of_theory"])
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    assert finding["field"] == "irc.level_of_theory"
    assert "relativistic_hamiltonian" in finding["context"]["detail"]


@pytest.mark.parametrize("irc", [[GAUSSIAN_IRC_FORWARD_DKH2, None], [None, None], None])
def test_an_irc_log_without_a_recorded_deck_states_none_and_nothing_is_reported(tmp_path, irc):
    payload, warnings = _build_reaction(tmp_path, _irc_doc(irc))
    assert not _qualifiers(_ts_calcs(payload)["ts_irc"]["level_of_theory"])
    assert not {"level_qualifiers_conflicting", "level_qualifiers_deck_not_read"} & set(_codes(warnings))


def test_an_irc_pair_without_qualifiers_states_none(tmp_path):
    payload, _ = _build_reaction(tmp_path, _irc_doc([GAUSSIAN_IRC_FORWARD, GAUSSIAN_IRC_REVERSE]))
    assert _no_spin(_ts_calcs(payload)["ts_irc"]["level_of_theory"]) == LVL


# ---------------------------------------------------------------- the log echo only vetoes

def test_a_log_echo_that_states_another_value_removes_the_field_and_is_reported(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO)
    doc["species"][0]["opt_route"] = "#P opt=(calcfc) wb97xd/def2tzvp integral=(grid=ultrafine, dkh0)"
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _no_spin(_calcs(payload)["opt"]["level_of_theory"]) == LVL
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    assert finding["field"] == "opt.level_of_theory" and "echo" in finding["context"]["detail"]


def test_a_silent_log_echo_leaves_the_decks_field_and_a_value_only_the_echo_states_is_not_added(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO)
    doc["species"][0]["opt_route"] = "#P opt=(calcfc) wb97xd/def2tzvp"
    doc["species"][0]["freq_route"] = "#P wb97xd/def2tzvp freq integral=(grid=ultrafine, dkh2)"
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _qualifiers(calcs["opt"]["level_of_theory"]) == {"relativistic_hamiltonian": "dkh2"}
    assert not _qualifiers(calcs["freq"]["level_of_theory"])


def test_an_orca_echo_is_the_keyword_lines_and_the_blocks(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ,
                                 sp=ORCA_SP_TIGHTPNO + "\n" + ORCA_BLOCK_FC_EWIN)
    record = doc["species"][0]
    record["sp_route"] = "uhf dlpno-ccsd(t)-f12 cc-pvtz-f12 aug-cc-pvtz/c cc-pvtz-f12-cabs loosepno"
    record["sp_blocks"] = "%method\nFrozenCore FC_NONE\nend"
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == SP_LVL               # both fields vetoed by the echo
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    assert "pno_truncation" in finding["context"]["detail"] and "core_treatment" in finding["context"]["detail"]


def test_an_orca_echo_that_agrees_changes_nothing(tmp_path):
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ,
                                 sp=ORCA_SP_TIGHTPNO + "\n" + ORCA_BLOCK_FC_EWIN)
    record = doc["species"][0]
    record["sp_route"] = "uhf dlpno-ccsd(t)-f12 cc-pvtz-f12 aug-cc-pvtz/c cc-pvtz-f12-cabs tightpno"
    record["sp_blocks"] = ORCA_BLOCK_FC_EWIN
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _qualifiers(_calcs(payload)["sp"]["level_of_theory"]) == {
        "pno_truncation": "tight", "core_treatment": "window"}
    assert "level_qualifiers_conflicting" not in _codes(warnings)


# ---------------------------------------------------------------- what cannot be read is reported

def test_a_field_the_deck_states_twice_is_left_out_and_reported(tmp_path):
    deck = ORCA_SP_TIGHTPNO_RIJCOSX.replace("tightpno", "tightpno loosepno")
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _qualifiers(_calcs(payload)["sp"]["level_of_theory"]) == {"ri_approximation": "rijcosx"}
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    assert finding["context"]["label"] == label and "pno_truncation" in finding["context"]["detail"]


def test_a_deck_of_the_wrong_shape_for_its_program_is_not_read_and_is_reported(tmp_path):
    doc, label = _doc_with_decks(opt=ORCA_SP_TIGHTPNO, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _no_spin(_calcs(payload)["opt"]["level_of_theory"]) == LVL                  # the opt ran in Gaussian
    (finding,) = _finding(warnings, "level_qualifiers_deck_not_read")
    assert finding["field"] == "opt.level_of_theory"


def test_findings_are_reported_once_per_calculation(tmp_path):
    doc, label = _doc_with_decks(opt=ORCA_SP_TIGHTPNO, freq=GAUSSIAN_FREQ, sp=ORCA_SP_TIGHTPNO)
    adapter = _adapter(tmp_path)
    marked = adapter._with_adaptive_levels(doc, [])
    for _ in range(2):
        adapter._build_computed_species_payload(
            output_doc=marked, species_record=_record(marked, label), conformer_key="c0", warnings=[])
    warnings = []
    adapter._report_adaptive_omissions(marked, warnings)
    assert len(_finding(warnings, "level_qualifiers_deck_not_read")) == 1


# ---------------------------------------------------------------- declared energy levels

def _thermo_doc():
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT_DKH2, freq=GAUSSIAN_FREQ_DKH2, sp=ORCA_SP_TIGHTPNO)
    record = doc["species"][0]
    record["thermo"] = {"h298_kj_mol": -100.0, "s298_j_mol_k": 200.0, "standard_state_pressure_pa": 101325.0,
                        "atom_corrections_applied": True, "bond_corrections_applied": True,
                        "atom_corrections_level": SP_LVL}
    return doc, label


def test_the_declared_energy_level_is_the_sp_calculations_level_with_its_qualifiers(tmp_path):
    doc, label = _thermo_doc()
    payload, _ = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    expected = calcs["sp"]["level_of_theory"]
    assert _qualifiers(expected) == {"pno_truncation": "tight"}
    assert payload["thermo"]["energy_level_of_theory"] == expected
    by_key = calculations_by_key(*calcs.values())
    assert energy_level_verdict(payload["thermo"], by_key) is None
    assert payload["thermo"]["h298_kj_mol"] == -100.0                      # the atom-corrections level still matched


def test_the_energy_level_is_still_declared_when_the_sp_deck_states_no_qualifier(tmp_path):
    doc, label = _thermo_doc()
    overlay_decks(doc["species"][0], opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ,
                  sp=ORCA_SP_NORMALPNO.replace("normalpno", ""))
    payload, _ = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert not _qualifiers(calcs["sp"]["level_of_theory"])
    assert payload["thermo"]["energy_level_of_theory"] == calcs["sp"]["level_of_theory"]
    assert energy_level_verdict(payload["thermo"], calculations_by_key(*calcs.values())) is None


# ---------------------------------------------------------------- kinetics

def _h_doc(h_deck, others=ORCA_SP_NORMALPNO):
    doc = _h_atom_doc()
    for record in (*doc["species"], *doc["transition_states"]):
        deck = h_deck if record["label"] == "H" else others
        overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
        record["sp_route"] = None                      # the log echo is silent: the decks are the only source
    return doc


def test_the_realistic_h_atom_hf_deck_has_no_pno_keyword_beside_participants_with_normalpno(tmp_path):
    """What ARC writes: ``normalpno`` is added only for a DLPNO method, so the H atom's HF deck has none.

    A Hartree-Fock energy has no correlation step, so the PNO preset is ignored on the H atom: the level
    is declared with the others' qualifier and the substitution is reported.
    """
    payload, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_NO_PNO))
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"] == {**DLPNO, "spin_treatment": "unrestricted", "pno_truncation": "normal"}
    assert len(_finding(warnings, "one_electron_hf_substitution")) == 1
    assert not _finding(warnings, "kinetics_energy_level_qualifiers_differ")
    contract_validate(ComputedReactionUploadRequest, payload)


def test_hypothetical_h_atom_hf_deck_with_the_same_pno_as_the_others_declares_the_level_with_it(tmp_path):
    """Hypothetical: ARC never writes a PNO keyword into an HF deck unless the user's args carry one.

    The H atom's HF level states no ``pno_truncation`` whatever its deck says (a level at HF has no
    PNO-truncated step), and the others state ``tight``: a qualifier stated on one side only agrees, the
    one-electron exemption applies and the declared level carries ``tight``.
    """
    payload, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_TIGHTPNO, others=ORCA_SP_TIGHTPNO))
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"] == {**DLPNO, "spin_treatment": "unrestricted", "pno_truncation": "tight"}
    assert len(_finding(warnings, "one_electron_hf_substitution")) == 1
    assert not _finding(warnings, "kinetics_energy_level_qualifiers_differ")


def test_a_stated_ri_approximation_on_the_hf_level_adds_the_self_interaction_sentence(tmp_path):
    """The H atom's HF job states RIJCOSX: its two-electron energy is not exactly zero, and the message says so."""
    payload, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_TIGHTPNO_RIJCOSX, others=ORCA_SP_TIGHTPNO_RIJCOSX))
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"]["ri_approximation"] == "rijcosx"
    (finding,) = _finding(warnings, "one_electron_hf_substitution")
    message = finding["message"]
    assert "states ri_approximation rijcosx" in message
    assert "nonzero two-electron (self-interaction) energy for one electron" in message
    assert "not the exact one-electron energy (about 0.7 mEh for H with RIJCOSX in cc-pVTZ-F12)" in message
    assert "0.76" not in message


def test_an_exact_integral_h_atom_beside_rijcosx_participants_declares_the_level_with_the_ri(tmp_path):
    """The H atom's HF deck states no RI token, the others RIJCOSX: TCKDB accepts the exact-integral energy.

    The declared level is the correlated one with its ``ri_approximation``; the H atom's own level states none
    (it is not copied onto it), and the message says what the HF level left out.
    """
    payload, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_NO_PNO, others=ORCA_SP_TIGHTPNO_RIJCOSX))
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"] == {
        **DLPNO, "spin_treatment": "unrestricted", "pno_truncation": "tight", "ri_approximation": "rijcosx"}
    assert not _finding(warnings, "kinetics_energy_level_qualifiers_differ")
    (finding,) = _finding(warnings, "one_electron_hf_substitution")
    assert "states no ri_approximation where the declared level does" in finding["message"]
    assert "self-interaction" not in finding["message"]
    h_levels = [c["level_of_theory"] for s in payload["species"]
                for c in [s["conformers"][0]["calculation"], *s.get("calculations", ())]
                if c["type"] == "sp" and c["level_of_theory"]["method"] == "hf"]
    assert len(h_levels) == 1 and "ri_approximation" not in h_levels[0]
    contract_validate(ComputedReactionUploadRequest, payload)


def test_an_h_atom_with_rijcosx_beside_participants_without_ri_still_declares_nothing(tmp_path):
    """One way only: the HF deck states an RI approximation the others' decks do not."""
    payload, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_TIGHTPNO_RIJCOSX, others=ORCA_SP_TIGHTPNO))
    (block,) = payload["kinetics"]
    assert "energy_level_of_theory" not in block
    assert len(_finding(warnings, "kinetics_energy_level_qualifiers_differ")) == 1
    assert not _finding(warnings, "one_electron_hf_substitution")


def test_no_ri_sentence_when_the_hf_level_states_no_ri_approximation(tmp_path):
    _, warnings = _build_reaction(tmp_path, _h_doc(ORCA_SP_HF_NO_PNO))
    (finding,) = _finding(warnings, "one_electron_hf_substitution")
    assert "ri_approximation" not in finding["message"] and "self-interaction" not in finding["message"]


def test_a_kinetics_level_is_declared_when_no_calculation_states_a_qualifier(tmp_path):
    doc = _h_atom_doc()
    payload, warnings = _build_reaction(tmp_path, doc)
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"] == {**DLPNO, "spin_treatment": "unrestricted"}
    assert not _finding(warnings, "kinetics_energy_level_qualifiers_differ")


# ---------------------------------------------------------------- hashes and the contract

_LEVELS_BY_TOKEN = [
    (GAUSSIAN_OPT_DKH2, {"relativistic_hamiltonian": "dkh2"}),
    (ORCA_SP_TIGHTPNO_RIJCOSX, {"pno_truncation": "tight", "ri_approximation": "rijcosx"}),
    (ORCA_SP_TIGHTPNO + "\n" + ORCA_BLOCK_FC_EWIN, {"pno_truncation": "tight", "core_treatment": "window"}),
]


@pytest.mark.parametrize("deck, expected", _LEVELS_BY_TOKEN)
def test_a_level_with_qualifiers_is_the_contract_shape_and_hashes_as_the_backend_does(tmp_path, deck, expected):
    program_key = "opt" if deck.startswith("#") else "sp"
    doc, label = _doc_with_decks(**{program_key: deck})
    calc = _calcs(_build_species(tmp_path, doc, label)[0])[program_key]
    level = calc["level_of_theory"]
    assert _qualifiers(level) == expected
    contract_validate(LevelOfTheoryRef, level)
    assert level_hash(level) != level_hash({k: v for k, v in level.items() if k not in QUALIFIERS})
    assert level_hash(level) == backend_level_hash(level)


def test_the_four_deck_keys_are_the_only_source(tmp_path):
    """Levels' ``args`` and the route are not read for a qualifier: a record with args and no decks states none."""
    doc = _doc13()
    record = doc["species"][0]
    record["levels"]["sp"] = {**SP_LVL, "args": {"keyword": {"general": "tightpno rijcosx"}}}
    record["sp_route"] = "uhf dlpno-ccsd(t)-f12 cc-pvtz-f12 aug-cc-pvtz/c cc-pvtz-f12-cabs tightpno"
    calcs = _calcs(_build_species(tmp_path, doc, record["label"])[0])
    assert _no_spin(calcs["sp"]["level_of_theory"]) == SP_LVL


# ---------------------------------------------------------------- IRC decks align with the IRC logs

def test_an_irc_deck_list_shorter_than_the_logs_states_none(tmp_path):
    doc = _irc_doc([GAUSSIAN_IRC_FORWARD_DKH2])
    assert len(doc["transition_states"][0]["irc_logs"]) == 2
    payload, warnings = _build_reaction(tmp_path, doc)
    assert not _qualifiers(_ts_calcs(payload)["ts_irc"]["level_of_theory"])
    assert not {"level_qualifiers_conflicting", "level_qualifiers_deck_not_read"} & set(_codes(warnings))


def test_an_irc_deck_list_longer_than_the_logs_is_cut_at_the_logs(tmp_path):
    doc = _irc_doc([GAUSSIAN_IRC_FORWARD_DKH2, GAUSSIAN_IRC_REVERSE_DKH2, GAUSSIAN_IRC_REVERSE])
    payload, _ = _build_reaction(tmp_path, doc)
    assert _qualifiers(_ts_calcs(payload)["ts_irc"]["level_of_theory"]) == {"relativistic_hamiltonian": "dkh2"}


def test_the_irc_note_says_the_decks_disagree_and_no_qualifier_is_stated_for_the_irc_level(tmp_path):
    _, warnings = _build_reaction(tmp_path, _irc_doc([GAUSSIAN_IRC_FORWARD_DKH2, GAUSSIAN_IRC_REVERSE]))
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    detail = finding["context"]["detail"]
    assert "IRC decks disagree on relativistic_hamiltonian" in detail
    assert "no qualifier is stated for the IRC level" in detail
    assert "left out of the level of theory of the irc calculation" in finding["message"]


# ---------------------------------------------------------------- reasons

def test_a_numeric_threshold_is_reported_as_an_override_not_as_two_values(tmp_path):
    deck = ORCA_SP_TIGHTPNO_RIJCOSX + "\n%mdci\nTCutPNOSingles 1e-9\nend"
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _qualifiers(_calcs(payload)["sp"]["level_of_theory"]) == {"ri_approximation": "rijcosx"}
    (finding,) = _finding(warnings, "level_qualifiers_conflicting")
    assert finding["context"]["detail"] == "pno_truncation: a numeric threshold overrides the preset"
    assert "two values" not in finding["message"]


def test_nocosx_against_rijcosx_states_nothing_and_a_bare_ri_beside_a_value_is_a_conflict(tmp_path):
    for deck in (ORCA_SP_TIGHTPNO_RIJCOSX.replace("rijcosx", "rijcosx nocosx"),
                 ORCA_SP_TIGHTPNO_RIJCOSX.replace("rijcosx", "ri rijcosx")):
        doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
        payload, warnings = _build_species(tmp_path, doc, label)
        assert _qualifiers(_calcs(payload)["sp"]["level_of_theory"]) == {"pno_truncation": "tight"}
        (finding,) = _finding(warnings, "level_qualifiers_conflicting")
        assert "ri_approximation" in finding["context"]["detail"]


def test_dkh2_beside_a_non_second_order_is_not_sent(tmp_path):
    deck = ORCA_SP_TIGHTPNO.replace("tightpno", "tightpno dkh2") + "\n%rel\nOrder 3\nend"
    doc, label = _doc_with_decks(opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
    assert _qualifiers(_calcs(_build_species(tmp_path, doc, label)[0])["sp"]["level_of_theory"]) == {
        "pno_truncation": "tight"}


# ---------------------------------------------------------------- findings of one calculation stay its own

CONFLICTING_DECK = GAUSSIAN_OPT.replace("integral=(grid=ultrafine, Acc2E=12)", "integral=(dkh2, dkh0)")


def test_an_alternative_conformers_finding_is_not_folded_into_the_primary_opts(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    overlay_decks(record, opt=CONFLICTING_DECK, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[CONFLICTING_DECK, CONFLICTING_DECK, None])
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    assert [c["key"] for c in payload["conformers"]] == ["c0", "alt0"]
    findings = _finding(warnings, "level_qualifiers_conflicting")
    assert len(findings) == 2
    assert sorted(f["context"].get("calculation", "") for f in findings)[0] == ""
    assert any(f["context"].get("calculation", "").startswith("screened conformer") for f in findings)
    assert len({f["message"] for f in findings}) == 2


def test_a_finding_is_not_reported_for_a_conformer_that_is_not_kept(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "iC3H7_d")
    record["conformers"] = [record["xyz"].replace("0.0129", "0.0229")]
    record["conformer_energies"] = [-100.0]
    record["conformer_levels"] = [dict(CONF_LEVEL)]
    record["conformer_energy_kind"] = "electronic_kj_mol"
    record["conformer_energy_level"] = dict(CONF_LEVEL)
    record["conformers_isotopes"] = [None]                       # the conformer is dropped: no isotope list
    doc["conformer_opt_level"] = {**CONF_LEVEL, "software": "gaussian"}
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP, conformers=[CONFLICTING_DECK])
    payload, warnings = _build_species(tmp_path, doc, "iC3H7_d")
    assert [c["key"] for c in payload["conformers"]] == ["c0"]
    assert "geometry_isotopes_not_stated" in _codes(warnings)
    assert not _finding(warnings, "level_qualifiers_conflicting")


# ---------------------------------------------------------------- Molpro method rename of a screened conformer

def test_a_kept_molpro_conformer_single_point_is_renamed_and_reported_once_with_its_conformer(tmp_path):
    doc = _project(tmp_path)
    doc["schema_version"] = "1.3"  # before sp_energy_method_taken: the F12b inference applies
    record = _record(doc, "nC3H7")
    sp_level = {"method": "CCSD(T)-F12", "basis": "cc-pvtz-f12"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "molpro"}
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT, GAUSSIAN_OPT, None], conformer_energies=[None, None, None])
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    alt = payload["conformers"][1]
    (sp,) = alt["additional_calculations"]
    assert sp["level_of_theory"]["method"] == "ccsd(t)-f12b"
    (note,) = _finding(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["calculation"].startswith("screened conformer ")
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12b; f12b_energy_taken_by_the_parser"
    assert note["field"] == "sp.level_of_theory"


def test_a_kept_molpro_conformer_single_point_of_a_1_4_document_keeps_the_recorded_f12_method(tmp_path):
    """A 1.4 writer may take F12a; the conformer's own job has no ``sp_energy_method_taken``, so no F12b is inferred."""
    doc = _project(tmp_path)
    doc["schema_version"] = "1.4"
    record = _record(doc, "nC3H7")
    sp_level = {"method": "CCSD(T)-F12", "basis": "cc-pvtz-f12"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "molpro"}
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT, GAUSSIAN_OPT, None], conformer_energies=[None, None, None])
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    (sp,) = payload["conformers"][1]["additional_calculations"]
    assert sp["level_of_theory"]["method"] == "CCSD(T)-F12"
    assert not _finding(warnings, "molpro_method_declared_as_taken")
    (note,) = _finding(warnings, "molpro_method_not_confirmed")
    assert note["context"]["calculation"].startswith("screened conformer ")
    assert note["context"]["detail"] == "ccsd(t)-f12; output.yml states no method for this single-point energy"
    assert note["field"] == "sp.level_of_theory"


@pytest.mark.parametrize("method", ["mrci", "MRCI"])
def test_a_kept_molpro_mrci_conformer_single_point_is_reported_as_not_confirmed_with_its_conformer(tmp_path, method):
    """A screened conformer's single point has no log of its own, so its MRCI method cannot be confirmed."""
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    sp_level = {"method": method, "basis": "cc-pvtz"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "molpro"}
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[GAUSSIAN_OPT, GAUSSIAN_OPT, None], conformer_energies=[None, None, None])
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    (sp,) = payload["conformers"][1]["additional_calculations"]
    assert sp["level_of_theory"]["method"] == method
    assert not _finding(warnings, "molpro_method_declared_as_taken")
    (note,) = _finding(warnings, "molpro_method_not_confirmed")
    assert note["context"]["calculation"].startswith("screened conformer ")
    assert note["context"]["detail"] == "mrci; no log is attached to the calculation"
    assert note["field"] == "sp.level_of_theory"


def test_a_conformer_single_point_that_is_not_molpros_is_not_reported_as_renamed(tmp_path):
    doc = _conformer_sp_doc(tmp_path, ORCA_SP_DLPNO_TIGHTPNO)
    _, warnings = _build_species(tmp_path, doc, "nC3H7")
    assert not _finding(warnings, "molpro_method_declared_as_taken")
