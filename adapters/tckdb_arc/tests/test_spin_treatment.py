"""The ``spin_treatment`` of every calculation's level of theory (the ARC adapter's fifth documented exception).

TCKDB stores ``level_of_theory.spin_treatment`` as declared and a missing value is another level row, so the
adapter states it on every calculation, in this order: the job's own recorded deck (Q-Chem, Gaussian, ORCA, Molpro),
ARC's ``scf_reference`` for the record's own freq and sp, then ARC's rule for a multiplicity above 1
(``spin_treatment_from_arc_rule``). ``restricted`` is never sent for an open shell. The deck reader is tested in
``tckdb_core/tests/test_deck_spin.py``; this file tests what reaches the payload.

``fixtures/arc_1_4_qchem_spin`` is a real Q-Chem run (CH3OH + H <=> CH2OH + H2): CH2OH, H and the transition state are
doublets whose decks state ``UNRESTRICTED True``.
"""

import copy

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest
from tckdb_schemas.workflows.computed_species_upload import ComputedSpeciesUploadRequest

from _contract import contract_validate
from _input_options import (
    GAUSSIAN_FREQ, GAUSSIAN_IRC_FORWARD, GAUSSIAN_IRC_REVERSE, GAUSSIAN_OPT, GAUSSIAN_SP, ORCA_SP_NORMALPNO,
    overlay_decks)
from test_arc_schema_1_3_levels import (
    LVL, _adapter, _calcs, _doc13, _project, _record, _species_payload, _standalone, _ts_calcs)
from test_level_qualifiers import _build_reaction, _build_species, _finding, _irc_doc
from tckdb_arc.spin_treatment import decide_spin_treatment, method_type_of, multiplicity_of, program_key, spin_program, header_software

RULE = "spin_treatment_from_arc_rule"
CONFLICTING = "spin_treatment_conflicting"
RESTRICTED_OPEN_SHELL = "spin_treatment_restricted_on_open_shell"
NOT_STATED = "spin_treatment_not_stated"
SPIN_CODES = (RULE, CONFLICTING, RESTRICTED_OPEN_SHELL, NOT_STATED)


def _spin(calc):
    return calc["level_of_theory"].get("spin_treatment")


def _spins(calcs, *keys):
    return {key: _spin(calcs[key]) for key in keys}


def _spin_findings(warnings, code=None):
    return [w for w in warnings if w["code"] in ((code,) if code else SPIN_CODES)]


# ---------------------------------------------------------------- the four programs, from the job's deck

#: ``(software, recorded banner, level, how a reference is spelled in the deck of job ``job``)``.
_BANNERS = {
    "qchem": "Q-Chem 6.1", "gaussian": "Gaussian 16, Revision A.03", "orca": "ORCA 6.0.0", "molpro": "Molpro 2022.3",
    "cfour": "CFOUR 2.1", "terachem": "TeraChem 1.9", "pyscf": "PySCF 2.6",
}
_LEVELS = {
    "qchem": {"method": "wb97x-d3", "basis": "def2-tzvp"},
    "gaussian": {"method": "b3lyp", "basis": "def2tzvp"},
    "orca": {"method": "b3lyp", "basis": "def2-svp"},
    "molpro": {"method": "ccsd(t)", "basis": "cc-pvtz"},
    "cfour": {"method": "ccsd(t)", "basis": "cc-pvtz"},
    "terachem": {"method": "b3lyp", "basis": "6-31g"},
    "pyscf": {"method": "b3lyp", "basis": "def2-svp"},
}


def _deck(program, job, ref, multiplicity):
    """The input options ARC records for ``job`` (``opt`` / ``freq`` / ``sp``) with reference ``ref`` (``u`` / ``r`` / ``ro``)."""
    method = _LEVELS[program]["method"]
    if program == "qchem":
        rem_job = {"opt": "opt", "freq": "freq", "sp": "sp"}[job]
        return (f"$rem\nJOBTYPE       {rem_job}\nMETHOD        {method}\n"
                f"UNRESTRICTED  {'True' if ref == 'u' else 'False'}\nBASIS         def2-tzvp\nXC_GRID 3\n$end")
    if program == "gaussian":
        prefix = {"u": "u", "r": "r", "ro": "ro", "": ""}[ref]
        route = {"opt": "opt=(calcfc,maxStep=5)", "freq": "freq IOp(7/33=1)", "sp": ""}[job]
        return f"#P {route} {prefix}{method}/def2tzvp scf=(direct,tight)".replace("#P  ", "#P ")
    if program == "orca":
        keyword = {"u": "uks", "r": "rks", "ro": "roks"}[ref]
        return (f"!{keyword} {method} def2-svp tightscf\n!{ {'opt': 'Opt', 'freq': 'Freq', 'sp': 'SP'}[job] }\n"
                "%scf\nMaxIter 999\nend")
    # What ARC writes for Molpro: the {hf} card with the spin for every species, then the method (u<method> on the
    # ROHF reference of an open shell). A {uhf} card is not ARC's, but is a statement the reader has to understand.
    command = "uhf" if ref == "u" else "hf"
    method = "{uccsd(t)}" if multiplicity > 1 else "{ccsd(t)}"
    return (f"basis=cc-pvtz\nint;\n{{{command};\nmaxit,999;\nwf,spin={multiplicity - 1},charge=0;\n}}\n"
            f"{method}\n" + {"opt": "optg", "freq": "{frequencies;thermo}", "sp": ""}[job])


def _program_doc(program, ref, label_index):
    """A 1.3 document whose record ``label_index`` ran opt, freq and sp as ``program`` with a deck of reference ``ref``."""
    doc = _doc13()
    record = doc["species"][label_index]
    level = _LEVELS[program]
    record["levels"] = {"opt": level, "freq": level, "sp": level, "composite": None, "irc": None}
    record["ess_software"] = {"opt": program, "freq": program, "sp": program}
    record["ess_versions"] = {"opt": _BANNERS[program], "freq": _BANNERS[program], "sp": _BANNERS[program]}
    for header in ("opt_level", "freq_level", "sp_level"):
        doc[header] = {**level, "software": program}
    multiplicity = record["multiplicity"]
    overlay_decks(record, **{job: _deck(program, job, ref, multiplicity) for job in ("opt", "freq", "sp")})
    return doc, record["label"]


DOUBLET, SINGLET = 0, 1       # CHO and CH4 of the shared reaction document


@pytest.mark.parametrize("program", ["qchem", "gaussian", "orca", "molpro"])
@pytest.mark.parametrize("index,ref,expected", [
    (DOUBLET, "u", "unrestricted"),
    (DOUBLET, "ro", "restricted_open"),
    (SINGLET, "r", "restricted"),
    (SINGLET, "u", "unrestricted"),
])
def test_opt_freq_and_sp_state_the_reference_their_own_deck_states(tmp_path, program, index, ref, expected):
    if program == "gaussian" and ref == "r" and index == DOUBLET:
        pytest.skip("a restricted Gaussian method on a doublet is covered below")
    doc, label = _program_doc(program, ref if not (program == "qchem" and ref == "ro") else "ro", index)
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == {"opt": expected, "freq": expected, "sp": expected}
    assert not _spin_findings(warnings)
    contract_validate(ComputedSpeciesUploadRequest, payload)


def test_q_chem_unrestricted_false_on_a_doublet_is_restricted_open(tmp_path):
    """Q-Chem: UNRESTRICTED false constrains the alpha and beta spatial orbitals to be the same (the manual), which on
    a doublet is a restricted open-shell reference."""
    doc, label = _program_doc("qchem", "ro", DOUBLET)
    assert "UNRESTRICTED  False" in _record(doc, label)["ess_input_options"]["opt"]
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted_open")


@pytest.mark.parametrize("program", ["gaussian", "orca"])
def test_a_restricted_reference_on_a_doublet_is_not_sent(tmp_path, program):
    doc, label = _program_doc(program, "r", DOUBLET)
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), None)
    refused = _spin_findings(warnings, RESTRICTED_OPEN_SHELL)
    assert {w["field"] for w in refused} == {"opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}
    assert all(w["context"]["action"] == "spin_treatment_not_sent" for w in refused)
    assert not _spin_findings(warnings, RULE)         # a stated restricted reference is not overruled by the rule
    contract_validate(ComputedSpeciesUploadRequest, payload)


def test_a_gaussian_doublet_with_no_method_prefix_falls_to_the_rule(tmp_path):
    """No prefix on an open shell is the program's method-dependent default, which the adapter does not read."""
    doc, label = _program_doc("gaussian", "", DOUBLET)
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "unrestricted")
    assert {w["field"] for w in _spin_findings(warnings, RULE)} == {
        "opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}


def test_a_gaussian_singlet_with_no_method_prefix_is_restricted(tmp_path):
    doc, label = _program_doc("gaussian", "", SINGLET)
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted")


# ---------------------------------------------------------------- scf_reference, and its disagreement with a deck

def _with_scf_reference(record, **references):
    record["scf_reference"] = {"freq_reference": None, "sp_reference": None, **references}


def test_a_restricted_scf_reference_on_a_doublet_with_no_deck_is_not_sent(tmp_path):
    doc = _doc13()
    record = doc["species"][DOUBLET]
    _with_scf_reference(record, freq_reference="restricted", sp_reference="restricted")
    payload, warnings = _build_species(tmp_path, doc, record["label"])
    calcs = _calcs(payload)
    assert _spins(calcs, "freq", "sp") == {"freq": None, "sp": None}
    assert _spin(calcs["opt"]) == "unrestricted"                      # no statement for the opt: the rule
    refused = _spin_findings(warnings, RESTRICTED_OPEN_SHELL)
    assert {w["field"] for w in refused} == {"freq.level_of_theory", "sp.level_of_theory"}
    assert "scf_reference" in refused[0]["message"]


def test_scf_reference_is_read_for_freq_and_sp_only_and_by_the_rule_for_the_rest(tmp_path):
    doc = _doc13()
    record = doc["species"][SINGLET]
    _with_scf_reference(record, freq_reference="restricted", sp_reference="unrestricted")
    calcs = _calcs(_build_species(tmp_path, doc, record["label"])[0])
    assert _spins(calcs, "opt", "freq", "sp") == {"opt": None, "freq": "restricted", "sp": "unrestricted"}


def test_a_deck_and_scf_reference_that_disagree_state_nothing_and_say_so(tmp_path):
    doc, label = _program_doc("qchem", "u", DOUBLET)
    record = _record(doc, label)
    _with_scf_reference(record, freq_reference="restricted_open", sp_reference="unrestricted")
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == {"opt": "unrestricted", "freq": None, "sp": "unrestricted"}
    (finding,) = _spin_findings(warnings)
    assert finding["code"] == CONFLICTING and finding["field"] == "freq.level_of_theory"
    assert "restricted_open" in finding["message"] and "unrestricted" in finding["message"]


def test_a_deck_and_scf_reference_that_agree_state_it_once(tmp_path):
    doc, label = _program_doc("orca", "u", DOUBLET)
    _with_scf_reference(_record(doc, label), freq_reference="unrestricted", sp_reference="unrestricted")
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "unrestricted")
    assert not _spin_findings(warnings)


def test_a_conflicting_deck_states_nothing(tmp_path):
    doc, label = _program_doc("qchem", "u", DOUBLET)
    record = _record(doc, label)
    record["ess_input_options"]["opt"] = (
        "$rem\nJOBTYPE opt\nUNRESTRICTED True\n$end\n@@@\n$rem\nJOBTYPE freq\nUNRESTRICTED False\n$end")
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spin(_calcs(payload)["opt"]) is None
    (finding,) = _spin_findings(warnings)
    assert finding["code"] == CONFLICTING and "more than one SCF reference" in finding["message"]


# ---------------------------------------------------------------- the rule, and what states none

def test_a_pre_1_3_record_has_no_deck_so_the_rule_gives_a_doublet_unrestricted_and_a_singlet_none(tmp_path):
    doc = _doc13()
    for record in (*doc["species"], *doc["transition_states"]):
        record.pop("levels")
    doc["schema_version"] = "1.2"
    for index, expected in ((DOUBLET, "unrestricted"), (SINGLET, None)):
        label = doc["species"][index]["label"]
        payload, warnings = _build_species(tmp_path / label, doc, label)
        assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), expected)
        assert bool(_spin_findings(warnings, RULE)) == (expected is not None)


def test_the_rule_message_names_the_calculation_and_the_sidecar_records_it(tmp_path):
    doc = _doc13()
    label = doc["species"][DOUBLET]["label"]
    _, warnings = _build_species(tmp_path, doc, label)
    finding = next(w for w in _spin_findings(warnings, RULE) if w["field"] == "opt.level_of_theory")
    assert finding["context"]["action"] == "spin_treatment_declared_by_rule"
    assert finding["context"]["label"] == label
    assert "multiplicity 2" in finding["message"] and "ARC's rule" in finding["message"]
    assert finding["message"].isascii()


def test_a_level_ARC_gives_no_reference_to_states_none(tmp_path):
    """Composite, semi-empirical and force-field levels have no SCF prefix to choose; the rule gives them none."""
    doc = _doc13()
    record = doc["species"][DOUBLET]
    record["levels"] = {"opt": {"method": "cbs-qb3"}, "freq": {"method": "cbs-qb3"}, "sp": {"method": "cbs-qb3"},
                        "composite": None, "irc": None}
    payload, warnings = _build_species(tmp_path, doc, record["label"])
    assert not [c for c in _calcs(payload).values() if _spin(c)]
    assert not _spin_findings(warnings)


# ---------------------------------------------------------------- the other jobs of a run

def _real_project(tmp_path):
    return _project(tmp_path, "arc_1_4_qchem_spin")


def test_every_calculation_of_a_q_chem_doublet_has_one_level_identity(tmp_path):
    doc = _real_project(tmp_path)
    payload, warnings = _build_species(tmp_path, doc, "CH2OH")
    calcs = {}
    for block in payload["conformers"]:
        calcs.update({c["key"]: c for c in [block["primary_calculation"], *block["additional_calculations"]]})
    # opt, freq, sp, and the two screened conformers' opts read their own decks (UNRESTRICTED True); the coarse
    # stage and the rotor scan record no deck, so ARC's rule gives the doublet the reference ARC ran them with.
    assert {key: _spin(calc) for key, calc in calcs.items()} == {
        "opt": "unrestricted", "opt_coarse": "unrestricted", "freq": "unrestricted", "sp": "unrestricted",
        "scan_rotor_0": "unrestricted", "alt0_opt": "unrestricted", "alt1_opt": "unrestricted"}
    ruled = _spin_findings(warnings, RULE)
    assert {(w["field"], w["message"].count("coarse optimisation")) for w in ruled} == {
        ("opt.level_of_theory", 1), ("scan.level_of_theory", 0)}
    # one level row per method and basis: the opt, the coarse opt, the freq and the scan share one identity
    shared = {tuple(sorted(calcs[k]["level_of_theory"].items())) for k in ("opt", "opt_coarse", "freq", "scan_rotor_0")}
    assert len(shared) == 1
    contract_validate(ComputedSpeciesUploadRequest, payload)


def test_a_q_chem_singlets_decks_state_restricted_and_its_deck_less_jobs_state_none(tmp_path):
    doc = _real_project(tmp_path)
    payload, warnings = _build_species(tmp_path, doc, "CH3OH")
    calcs = {}
    for block in payload["conformers"]:
        calcs.update({c["key"]: c for c in [block["primary_calculation"], *block["additional_calculations"]]})
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted")
    assert _spins(calcs, "opt_coarse", "scan_rotor_0") == {"opt_coarse": None, "scan_rotor_0": None}
    assert not _spin_findings(warnings)


def test_the_reaction_bundle_declares_the_transition_state_and_the_kinetics_from_the_decks(tmp_path):
    doc = _real_project(tmp_path)
    payload, warnings = _build_reaction(tmp_path, doc)
    ts = _ts_calcs(payload)
    assert _spins(ts, "ts_opt", "ts_freq", "ts_sp", "ts_irc") == dict.fromkeys(
        ("ts_opt", "ts_freq", "ts_sp", "ts_irc"), "unrestricted")
    by_label = {}
    for species in payload["species"]:
        by_label[species["key"]] = {
            c["key"]: _spin(c) for c in [species["conformers"][0]["calculation"], *species["calculations"]]}
    assert by_label["r0_CH3OH"]["r0_opt"] == by_label["r0_CH3OH"]["r0_freq"] == by_label["r0_CH3OH"]["r0_sp"] == "restricted"
    assert by_label["r1_H"] == {"r1_sp": "unrestricted"}            # the atom's primary is its sp
    assert set(by_label["p0_CH2OH"].values()) == {"unrestricted"}
    assert by_label["p1_H2"]["p1_sp"] == "restricted"
    # the open-shell links share one reference, so the kinetics block names it
    (block,) = payload["kinetics"]
    assert block["energy_level_of_theory"] == {"method": "wb97m-v", "basis": "def2-tzvpd", "spin_treatment": "unrestricted"}
    assert "kinetics_energy_level_spin_mixed" not in [w["code"] for w in warnings]
    contract_validate(ComputedReactionUploadRequest, payload)


def test_the_standalone_transition_state_route_declares_the_same(tmp_path):
    doc = _real_project(tmp_path)
    request = _standalone(_adapter(tmp_path), doc)
    calcs = [request["primary_opt"], *request["additional_calculations"]]
    assert {c["type"]: _spin(c) for c in calcs} == {
        "opt": "unrestricted", "freq": "unrestricted", "sp": "unrestricted", "irc": "unrestricted"}


def test_open_shell_links_whose_decks_state_different_references_decline_the_kinetics_level(tmp_path):
    """TCKDB refuses open-shell links with different known references (``open_shell_reference_mixed``): the atom's deck
    (UNRESTRICTED false, a restricted-open reference for a doublet) against the radical's and the saddle's."""
    doc = _real_project(tmp_path)
    atom = _record(doc, "H")
    atom["ess_input_options"]["sp"] = atom["ess_input_options"]["sp"].replace("UNRESTRICTED  True", "UNRESTRICTED  False")
    atom["scf_reference"] = {**atom["scf_reference"], "sp_reference": "restricted_open"}     # agrees with the deck
    payload, warnings = _build_reaction(tmp_path, doc)
    (block,) = payload["kinetics"]
    assert "energy_level_of_theory" not in block
    assert "kinetics_energy_level_spin_mixed" in [w["code"] for w in warnings]
    species = {s["key"]: s for s in payload["species"]}
    assert _spin(species["r1_H"]["conformers"][0]["calculation"]) == "restricted_open"


def test_a_screened_conformers_calculations_read_their_own_decks_or_fall_to_the_rule(tmp_path):
    doc = _project(tmp_path)
    record = _record(doc, "nC3H7")
    sp_level = {"method": "dlpno-ccsd(t)", "basis": "cc-pvtz"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "orca"}
    opt_deck = "#P opt=(calcfc) uwb97xd/def2svp scf=tight"
    sp_deck = "!uhf dlpno-ccsd(t) cc-pvtz cc-pvtz/c tightscf tightpno\n!sp\n%scf\nMaxIter 999\nend"
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[opt_deck, opt_deck, None], conformer_energies=[sp_deck, sp_deck, None])
    payload, warnings = _build_species(tmp_path, doc, "nC3H7")
    alt = payload["conformers"][1]
    assert _spin(alt["primary_calculation"]) == "unrestricted"
    (sp,) = alt["additional_calculations"]
    assert _spin(sp) == "unrestricted"
    # the one note per calculation kind is the rule's, for the opt and sp the primary calculations (no decks)
    assert all("screened conformer" not in w["message"] for w in _spin_findings(warnings, RULE))
    # a conformer whose deck entry is absent falls to the rule and is reported against that conformer
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP,
                  conformers=[None, None, None], conformer_energies=[None, None, None])
    payload, warnings = _build_species(tmp_path / "second", doc, "nC3H7")
    alt = payload["conformers"][1]
    assert _spin(alt["primary_calculation"]) == "unrestricted"
    assert any("screened conformer" in w["message"] for w in _spin_findings(warnings, RULE))


def test_a_screened_conformers_sp_does_not_borrow_the_species_scf_reference(tmp_path):
    """``scf_reference`` describes the record's own freq and sp jobs, not the conformer screening's."""
    doc = _project(tmp_path)
    record = _record(doc, "iC3H7")
    sp_level = {"method": "dlpno-ccsd(t)", "basis": "cc-pvtz"}
    record["conformer_energy_level"] = sp_level
    doc["conformer_sp_level"] = {**sp_level, "software": "orca"}
    _with_scf_reference(record, freq_reference="unrestricted", sp_reference="restricted_open")
    overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=GAUSSIAN_SP, conformers=[None] * 3,
                  conformer_energies=[None] * 3)
    payload, _ = _build_species(tmp_path, doc, "iC3H7")
    for block in payload["conformers"][1:]:
        for calc in block["additional_calculations"]:
            assert _spin(calc) == "unrestricted"        # the rule's, not the species' restricted_open


def _irc_with_references(first, second):
    def route(reference):
        return GAUSSIAN_IRC_FORWARD.replace("wb97xd/", f"{reference}wb97xd/")
    return _irc_doc([route(first), route(second).replace("forward", "reverse")])


def test_an_irc_calculation_states_a_reference_when_every_logs_deck_does(tmp_path):
    payload, warnings = _build_reaction(tmp_path, _irc_with_references("u", "u"))
    calcs = _ts_calcs(payload)
    assert _spin(calcs["ts_irc"]) == "unrestricted"
    assert not [w for w in _spin_findings(warnings, RULE) if w["field"] == "irc.level_of_theory"]


def test_irc_logs_whose_decks_disagree_state_none(tmp_path):
    payload, warnings = _build_reaction(tmp_path, _irc_with_references("u", "ro"))
    assert _spin(_ts_calcs(payload)["ts_irc"]) is None
    (finding,) = _spin_findings(warnings, CONFLICTING)
    assert finding["field"] == "irc.level_of_theory" and "decks of the job's logs" in finding["message"]


def test_an_irc_log_with_no_deck_does_not_borrow_the_others_and_falls_to_the_rule(tmp_path):
    doc = _irc_doc([GAUSSIAN_IRC_FORWARD.replace("wb97xd/", "rowb97xd/"), None])
    payload, warnings = _build_reaction(tmp_path, doc)
    assert _spin(_ts_calcs(payload)["ts_irc"]) == "unrestricted"      # the rule, not the one deck's restricted_open
    assert [w for w in _spin_findings(warnings, RULE) if w["field"] == "irc.level_of_theory"]


def test_a_transition_state_takes_its_multiplicity_from_the_reaction_when_its_record_states_none(tmp_path):
    doc = _doc13()
    del doc["transition_states"][0]["multiplicity"]
    payload, _ = _build_reaction(tmp_path, doc)
    assert _spin(_ts_calcs(payload)["ts_opt"]) == "unrestricted"


def test_the_placeholder_opt_of_a_job_ARC_did_not_run_states_none_from_the_rule(tmp_path):
    doc = _doc13()
    record = doc["species"][DOUBLET]
    record.update({"opt_log": None, "composite_log": None})
    record["levels"]["opt"] = None
    payload, warnings = _build_species(tmp_path, doc, record["label"])
    calcs = _calcs(payload)
    assert calcs["opt"]["parameters_json"]["tckdb_origin"]["origin_detail"] == "placeholder_primary_opt_no_opt_job"
    assert _spin(calcs["opt"]) is None
    assert _spin(calcs["freq"]) == "unrestricted"


# ---------------------------------------------------------------- the decision function

def _decide(**kw):
    defaults = dict(
        record={}, program="orca", calc_type="opt", ess_job_key="opt", level={"method": "b3lyp", "method_type": "dft"},
        method="b3lyp", multiplicity=2)
    return decide_spin_treatment(**{**defaults, **kw})


@pytest.mark.parametrize("method_type", ["force_field", "composite", "semiempirical"])
def test_the_rule_gives_no_reference_to_a_reference_agnostic_level(method_type):
    assert _decide(level={"method": "x", "method_type": method_type}).value is None


def test_the_rule_gives_none_when_the_method_type_is_not_known():
    assert _decide(level={"method": "no-such-method"}, method="no-such-method").value is None


def test_the_method_type_ARC_states_wins_and_TCKDBs_table_is_the_fallback():
    assert method_type_of({"method": "b3lyp", "method_type": "Composite"}, "b3lyp") == "composite"
    assert method_type_of({"method": "b3lyp"}, "b3lyp") == "dft"
    assert method_type_of({"method": "cbs-qb3"}, "cbs-qb3") == "composite"
    assert method_type_of(None, None) is None


def test_the_rule_needs_a_multiplicity_above_1_and_says_why():
    ruled = _decide()
    assert ruled.value == "unrestricted" and ruled.source == "arc_rule"
    assert [note.code for note in ruled.notes] == [RULE]
    assert _decide(multiplicity=1).value is None
    assert _decide(multiplicity=None).value is None
    assert _decide(job_was_run=False).value is None


def test_multiplicity_is_the_stated_one_else_the_records_and_a_bool_is_not_one():
    assert multiplicity_of({"multiplicity": 3}, 2) == 2
    assert multiplicity_of({"multiplicity": 3}) == 3
    assert multiplicity_of({"multiplicity": True}) is None
    assert multiplicity_of({}) is None


def test_scf_reference_outranks_the_rule_and_the_source_is_reported():
    record = {"scf_reference": {"sp_reference": "unrestricted"}}
    decided = _decide(record=record, calc_type="sp", ess_job_key="sp")
    assert (decided.value, decided.source, decided.notes) == ("unrestricted", "scf_reference", ())
    # a freq reference is not an opt's, and a conformer sp (calc_type != ess_job_key) does not borrow the record's
    assert _decide(record=record, calc_type="opt", ess_job_key="opt", multiplicity=1).value is None
    assert _decide(record=record, calc_type="sp", ess_job_key="opt", multiplicity=1).value is None


def test_input_document_is_not_mutated_by_building(tmp_path):
    doc, label = _program_doc("qchem", "u", DOUBLET)
    before = copy.deepcopy(doc)
    _build_species(tmp_path, doc, label)
    assert doc == before


def test_the_conflict_and_refusal_messages_are_ascii(tmp_path):
    doc, label = _program_doc("orca", "r", DOUBLET)
    _, warnings = _build_species(tmp_path, doc, label)
    assert _spin_findings(warnings) and all(w["message"].isascii() for w in _spin_findings(warnings))


# ---------------------------------------------------------------- Molpro: the deck decides, nothing else does

def _molpro_doc(index=DOUBLET, *, method="ccsd(t)-f12", sp_deck=None, decks=True, scf_reference=None):
    """A document whose record's opt, freq and sp are Molpro jobs at ``method`` (``sp_deck`` overrides the sp deck)."""
    doc, label = _program_doc("molpro", "ro" if index == DOUBLET else "r", index)
    record = _record(doc, label)
    level = {"method": method, "basis": "cc-pvtz-f12"}
    record["levels"] = {"opt": level, "freq": level, "sp": level, "composite": None, "irc": None}
    for header in ("opt_level", "freq_level", "sp_level"):
        doc[header] = {**level, "software": "molpro"}
    if not decks:
        record.pop("ess_input_options", None)
        record.pop("levels", None)
    elif sp_deck is not None:
        record["ess_input_options"]["sp"] = sp_deck
    if scf_reference is not None:
        _with_scf_reference(record, **scf_reference)
    return doc, label


def test_a_realistic_molpro_open_shell_deck_is_restricted_open_whatever_scf_reference_says(tmp_path):
    """ARC writes {hf} (ROHF) then uccsd(t)-f12; its scf_reference 'unrestricted' only says it chose the open-shell
    command, so it is not read for Molpro and cannot conflict with the deck."""
    deck = "basis=cc-pvtz-f12\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n{uccsd(t)-f12}"
    doc, label = _molpro_doc(sp_deck=deck, scf_reference={"freq_reference": "unrestricted", "sp_reference": "unrestricted"})
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted_open")
    assert not _spin_findings(warnings)
    contract_validate(ComputedSpeciesUploadRequest, payload)


def test_a_molpro_singlet_with_hf_and_a_plain_method_is_restricted(tmp_path):
    doc, label = _molpro_doc(SINGLET, scf_reference={"freq_reference": "restricted", "sp_reference": "restricted"})
    calcs = _calcs(_build_species(tmp_path, doc, label)[0])
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted")


def _molpro_sp_spin(tmp_path, deck, *, method, index=DOUBLET):
    doc, label = _molpro_doc(index, method=method, sp_deck=deck)
    payload, warnings = _build_species(tmp_path, doc, label)
    return _spin(_calcs(payload)["sp"]), warnings


def test_molpro_open_shell_hf_then_uhf_is_unrestricted_and_not_a_clash(tmp_path):
    """ARC writes {hf} and then ``uhf;`` (``get_open_shell_method``) for an open-shell Hartree-Fock level."""
    deck = "basis=cc-pvtz-f12\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n\nuhf;\n"
    spin, warnings = _molpro_sp_spin(tmp_path, deck, method="hf")
    assert spin == "unrestricted" and not _spin_findings(warnings)
    spin, warnings = _molpro_sp_spin(tmp_path / "ks", deck.replace("{hf;", "{ks;").replace("uhf;", "uks;"), method="ks")
    assert spin == "unrestricted" and not _spin_findings(warnings)


def test_molpro_ARC_written_open_shell_mp2_mp3_and_mp4_are_restricted_open(tmp_path):
    """ARC writes ``rmp2`` for an open-shell mp2 and ``ump3`` / ``ump4`` for mp3 / mp4, all after {hf}: the manual runs
    the restricted open-shell variant after an RHF SCF."""
    for command, method in (("rmp2", "mp2"), ("ump3", "mp3"), ("ump4", "mp4"), ("uccsd(t)-f12a", "ccsd(t)-f12a")):
        deck = f"basis=cc-pvtz-f12\nint;\n{{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}}\n\n{command};\n"
        spin, warnings = _molpro_sp_spin(tmp_path / command, deck, method=method)
        assert spin == "restricted_open" and not _spin_findings(warnings), command


def test_molpro_ump2_after_hf_is_not_stated_because_the_manual_is_ambiguous_and_ARC_never_writes_it(tmp_path):
    deck = "basis=cc-pvtz-f12\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n{ump2}"
    spin, warnings = _molpro_sp_spin(tmp_path, deck, method="mp2")
    assert spin is None
    (finding,) = [w for w in _spin_findings(warnings, NOT_STATED) if w["field"] == "sp.level_of_theory"]
    assert "manual does not say" in finding["message"] and finding["message"].isascii()
    deck = "basis=cc-pvtz-f12\nint;\n{uhf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n{ump2}"
    assert _molpro_sp_spin(tmp_path / "uhf", deck, method="mp2")[0] == "unrestricted"


def test_molpro_ci_follows_the_scf_card(tmp_path):
    deck = "basis=cc-pvtz-f12\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n{ci}"
    assert _molpro_sp_spin(tmp_path, deck, method="cisd")[0] == "restricted_open"


def test_a_density_fitted_multireference_open_shell_deck_states_nothing(tmp_path):
    """``df-casscf_df-rs2``: ARC splits the method on ``_`` into one card each, after the {hf} card."""
    deck = ("gprint,orbitals;\nbasis=cc-pvtz-f12\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n\n"
            "{df-casscf;\n maxit,999;\n wf,spin=1,charge=0;\n occ,6,2;\n state,1;\n}\n"
            "{df-rs2;\n maxit,999;\n wf,spin=1,charge=0;\n}")
    spin, warnings = _molpro_sp_spin(tmp_path, deck, method="df-casscf_df-rs2")
    assert spin is None
    assert [w for w in _spin_findings(warnings, NOT_STATED) if w["field"] == "sp.level_of_theory"]


@pytest.mark.parametrize("index", [DOUBLET, SINGLET])
def test_a_molpro_multireference_deck_states_nothing_and_says_why(tmp_path, index):
    multiplicity = 2 if index == DOUBLET else 1
    deck = (f"basis=cc-pvtz-f12\nint;\n{{hf;\nmaxit,999;\nwf,spin={multiplicity - 1},charge=0;\n}}\n"
            f"{{casscf;\nmaxit,999;\nwf,spin={multiplicity - 1},charge=0;\n}}\n\n{{mrci;\nmaxit,999;\n}}")
    doc, label = _molpro_doc(index, method="mrci", sp_deck=deck)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spin(_calcs(payload)["sp"]) is None
    (finding,) = [w for w in _spin_findings(warnings, NOT_STATED) if w["field"] == "sp.level_of_theory"]
    assert "multireference" in finding["message"] and "CASSCF" in finding["message"]
    assert finding["context"]["action"] == "spin_treatment_not_sent" and finding["message"].isascii()


def test_a_pre_1_3_molpro_record_with_no_deck_states_nothing_and_says_why(tmp_path):
    doc, label = _molpro_doc(decks=False, scf_reference={"freq_reference": "unrestricted", "sp_reference": "unrestricted"})
    payload, warnings = _build_species(tmp_path, doc, label)
    calcs = _calcs(payload)
    assert _spins(calcs, "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), None)
    assert not _spin_findings(warnings, RULE)
    assert {w["field"] for w in _spin_findings(warnings, NOT_STATED)} == {
        "opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}
    assert "molpro" in _spin_findings(warnings, NOT_STATED)[0]["message"]


@pytest.mark.parametrize("method", ["ccsd(t)", "ccsd(t)-f12"])
def test_a_molpro_cc_deck_with_no_scf_card_sends_no_spin_and_so_cannot_disagree_with_tckdb(tmp_path, method):
    """TCKDB (0.214.1) compares a declared ``spin_treatment`` with the restricted reference it takes a coupled-cluster
    Molpro deck with no SCF card to run on. The adapter declares none for such a deck, on either multiplicity: a
    singlet is silent, an open shell is reported as not stated (``spin_treatment_not_stated``)."""
    deck = "basis=cc-pvtz-f12\nint;\n{%s}" % ("uccsd(t)-f12" if method.endswith("f12") else "uccsd(t)")
    singlet, label = _molpro_doc(SINGLET, method=method, sp_deck=deck)
    payload, warnings = _build_species(tmp_path / "singlet", singlet, label)
    assert _spin(_calcs(payload)["sp"]) is None
    assert not [w for w in _spin_findings(warnings) if w["field"] == "sp.level_of_theory"]
    doublet, label = _molpro_doc(DOUBLET, method=method, sp_deck=deck)
    payload, warnings = _build_species(tmp_path / "doublet", doublet, label)
    assert _spin(_calcs(payload)["sp"]) is None
    assert [w["field"] for w in _spin_findings(warnings, NOT_STATED)].count("sp.level_of_theory") == 1


def test_a_molpro_singlet_with_no_deck_is_not_reported(tmp_path):
    doc, label = _molpro_doc(SINGLET, decks=False)
    _, warnings = _build_species(tmp_path, doc, label)
    assert not _spin_findings(warnings)


def test_a_molpro_sp_with_no_deck_gives_the_kinetics_level_no_spin(tmp_path):
    """The open-shell links' energies are Molpro single points with no deck: no spin of theirs is known, so the
    kinetics block names none (a closed-shell link never constrains)."""
    from test_kinetics_energy_level_spin import CODE, LEVEL, _kinetics, _reaction_payload_with_findings
    from test_arc_1_3_reactions import _fixture
    doc = _fixture()
    for record in (*doc["species"], *doc["transition_states"]):
        record["scf_reference"] = {**(record.get("scf_reference") or {}), "sp_reference": "unrestricted"}
        record["ess_software"] = {**record["ess_software"], "sp": "molpro"}
    payload, warnings = _reaction_payload_with_findings(doc)
    sp_spins = {calc["key"]: _spin(calc) for species in payload["species"]
                for calc in [species["conformers"][0]["calculation"], *species.get("calculations", ())]
                if calc["type"] == "sp"}
    assert set(sp_spins.values()) == {None}
    declared = _kinetics(payload)["energy_level_of_theory"]
    assert "spin_treatment" not in declared and declared["basis"] == LEVEL["basis"]
    assert CODE not in [w["code"] for w in warnings]


# ---------------------------------------------------------------- ARC's rule is gated by program

#: The programs whose ARC writer composes an unrestricted reference above multiplicity 1 (checked against
#: ``arc/job/adapters/{gaussian,qchem,orca,terachem,pyscf_adapter}.py`` and ``ts/orca_neb.py``): the rule applies.
RULE_PROGRAMS = ("gaussian", "qchem", "orca", "terachem", "pyscf")
#: The programs it does not describe: CFOUR (no reference keyword written, default RHF), Molpro, Psi4, any other.
NO_RULE_PROGRAMS = ("cfour", "molpro", "psi4", "somethingelse")


def _no_deck_doc(program, index):
    doc, label = _program_doc("gaussian", "u", index)
    record = _record(doc, label)
    level = {"method": "b3lyp", "basis": "def2-svp"}
    record["levels"] = {"opt": level, "freq": level, "sp": level, "composite": None, "irc": None}
    # ARC records ``yaml`` as the program of a PySCF job (its output file is an output.yml); the level names pyscf.
    observed = "yaml" if program == "pyscf" else program
    record["ess_software"] = {"opt": observed, "freq": observed, "sp": observed}
    record.pop("ess_input_options", None)
    record["scf_reference"] = None
    for header in ("opt_level", "freq_level", "sp_level"):
        doc[header] = {**level, "software": program}
    return doc, label


@pytest.mark.parametrize("program", RULE_PROGRAMS)
def test_the_rule_applies_to_the_programs_whose_writer_runs_an_open_shell_unrestricted(tmp_path, program):
    doc, label = _no_deck_doc(program, DOUBLET)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "unrestricted")
    assert {w["field"] for w in _spin_findings(warnings, RULE)} == {
        "opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}
    assert not _spin_findings(warnings, NOT_STATED)


@pytest.mark.parametrize("program", NO_RULE_PROGRAMS)
def test_the_rule_does_not_apply_to_any_other_program(tmp_path, program):
    doc, label = _no_deck_doc(program, DOUBLET)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), None)
    assert not _spin_findings(warnings, RULE)
    assert {w["field"] for w in _spin_findings(warnings, NOT_STATED)} == {
        "opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}


def test_a_cfour_doublet_with_a_rohf_deck_is_restricted_open_never_unrestricted(tmp_path):
    doc, label = _no_deck_doc("cfour", DOUBLET)
    deck = "*CFOUR(CALC=CCSD(T),BASIS=CC-PVTZ,CHARGE=0,MULTIPLICITY=2,REF=ROHF\nMEMORY_SIZE=1000)\n"
    overlay_decks(_record(doc, label), opt=deck, freq=deck, sp=deck)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "restricted_open")
    assert not _spin_findings(warnings)


def test_a_cfour_doublet_deck_with_no_reference_keyword_states_nothing(tmp_path):
    doc, label = _no_deck_doc("cfour", DOUBLET)
    deck = "*CFOUR(CALC=CCSD(T),BASIS=CC-PVTZ,CHARGE=0,MULTIPLICITY=2)\n"
    overlay_decks(_record(doc, label), opt=deck, freq=deck, sp=deck)
    assert _spins(_calcs(_build_species(tmp_path, doc, label)[0]), "opt", "freq", "sp") == dict.fromkeys(
        ("opt", "freq", "sp"), None)


def test_the_program_name_is_compared_without_case_hyphens_or_underscores():
    assert [program_key(name) for name in ("Q-Chem", "TeraChem", "PySCF", "q_chem", None)] == [
        "qchem", "terachem", "pyscf", "qchem", ""]
    assert _decide(program="Q-Chem").source == "arc_rule"
    assert _decide(program="molpro").value is None and _decide(program="cfour").value is None
    assert _decide(program=None).value is None


def test_a_pyscf_job_recorded_as_yaml_is_pyscf_for_the_spin_decision():
    assert spin_program("yaml", {"software": "PySCF"}) == "pyscf"
    assert spin_program("yaml", {"software": "orca"}) == "yaml" and spin_program("yaml", None) == "yaml"
    assert _decide(program="yaml", level={"method": "b3lyp", "method_type": "dft", "software": "pyscf"}).source == "arc_rule"
    assert _decide(program="yaml", level={"method": "b3lyp", "method_type": "dft"}).value is None
    # a 1.3 record's level names no software: the header level does
    assert _decide(program="yaml", level_software="pyscf").source == "arc_rule"
    doc = {"opt_level": {"software": "pyscf"}, "freq_level": None, "sp_level": {"software": "molpro"}}
    assert [header_software(doc, key) for key in ("opt", "freq", "sp", "scan", "irc")] == [
        "pyscf", "pyscf", "molpro", None, None]


# ---------------------------------------------------------------- a level whose method is written with a prefix

@pytest.fixture
def prefixed_gaussian_level(monkeypatch):
    def use(method):
        monkeypatch.setitem(_LEVELS, "gaussian", {"method": method, "basis": "def2tzvp"})
    return use


@pytest.mark.parametrize("index,method,expected", [
    # The route states the reference through the prefix of the level's own method, whatever the multiplicity.
    (SINGLET, "ub3lyp", "unrestricted"),       # was restricted: the u was read as part of the method
    (DOUBLET, "ub3lyp", "unrestricted"),       # was left to ARC's rule
    (DOUBLET, "rob3lyp", "restricted_open"),   # was left to ARC's rule, which would have sent unrestricted
    (SINGLET, "rb3lyp", "restricted"),
    (SINGLET, "b3lyp", "restricted"),
])
def test_a_level_method_written_with_its_prefix_gets_the_reference_the_route_states(
        tmp_path, prefixed_gaussian_level, index, method, expected):
    prefixed_gaussian_level(method)
    doc, label = _program_doc("gaussian", "", index)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), expected)
    assert not _spin_findings(warnings)        # stated by the deck, not ARC's rule
    contract_validate(ComputedSpeciesUploadRequest, payload)


@pytest.mark.parametrize("method", ["rpbe", "r2scan"])
def test_a_functional_that_merely_starts_with_r_states_no_reference_of_its_own(tmp_path, prefixed_gaussian_level, method):
    prefixed_gaussian_level(method)
    doc, label = _program_doc("gaussian", "", SINGLET)
    assert _spins(_calcs(_build_species(tmp_path, doc, label)[0]), "opt", "freq", "sp") == dict.fromkeys(
        ("opt", "freq", "sp"), "restricted")     # a singlet with no prefix: the program's restricted method
    doc, label = _program_doc("gaussian", "", DOUBLET)
    payload, warnings = _build_species(tmp_path, doc, label)
    assert _spins(_calcs(payload), "opt", "freq", "sp") == dict.fromkeys(("opt", "freq", "sp"), "unrestricted")
    assert {w["field"] for w in _spin_findings(warnings, RULE)} == {      # not the deck: an open shell with no prefix
        "opt.level_of_theory", "freq.level_of_theory", "sp.level_of_theory"}
