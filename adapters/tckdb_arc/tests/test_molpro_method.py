"""The method a Molpro single point is declared at: the one whose energy ARC's parser took.

ARC's Molpro parser (``parse_e_elect``) prefers the Davidson-corrected MRCI energy and, for a
``CCSD(T)-F12`` job, ends on the F12b energy whatever the basis: it scans the log from the end and reaches the
summary line ``CCSD(T)-F12/<basis> energy=`` first (through its ``vtz``/``vdz`` branch or its generic
``CCSD`` / ``energy=`` fallback), and Molpro fills that line with the F12b value. TCKDB checks a declared ``MRCI+Q`` against the Davidson line and ``CCSD(T)-F12b`` against the
F12b line. A Molpro ``mrci`` or ``mrci-f12`` single point is renamed ``+q`` where the single-point energy
output.yml records equals the Davidson (relaxed reference) line of the log ARC exports for it, and not the
plain MRCI line; where no log confirms either line the recorded method is kept and
``molpro_method_not_confirmed`` is reported. Every Molpro ``ccsd(t)-f12`` single point is renamed
``ccsd(t)-f12b``.
"""

import copy

import pytest

from _contract import contract_validate
from _backend_level_rules import calculations_by_key, energy_level_verdict
from _input_options import GAUSSIAN_FREQ, GAUSSIAN_OPT, overlay_decks
from test_arc_schema_1_3_levels import LVL, _adapter, _calcs, _codes, _doc13, _species_payload
from tckdb_arc.molpro_method import (
    ENERGY_TOLERANCE_HARTREE, STATED_ABSENT, STATED_UNAVAILABLE, molpro_method_taken)
from tckdb_core.level_rules import levels_agree


def _no_spin(level):
    """The level without ``spin_treatment``: these tests are about the typed qualifiers / the Molpro method, and the
    open-shell records they build also declare the spin treatment ARC's rule gives (``test_spin_treatment.py``)."""
    return {k: v for k, v in level.items() if k != "spin_treatment"}


MRCI_DECK = """***,X
{casscf;
 maxit,999;
 wf,spin=0,charge=0;
}

{mrci;
 maxit,999;
 wf,spin=0,charge=0;
}

E_mrci=energy;
E_mrci_Davidson=energd;

table,E_mrci,E_mrci_Davidson;
"""
MRCI_F12_DECK = MRCI_DECK.replace("{mrci;", "{mrci-f12;")
MRCI_WITHOUT_REQUEST = MRCI_DECK.replace("E_mrci_Davidson=energd;", "")
CCSD_DECK = "***,X\nbasis=cc-pVTZ-F12\n{ccsd(t)-f12;}\n"

# The MRCI energy lines of TCKDB's Molpro fixture ``backend/tests/fixtures/molpro/mrci/nh2_radical/input.out``
# (an MRCI single point of NH2 in cc-pVTZ), in the order the log has them, and nothing else of that file.
# The summary table's header names CASSCF: ARC's plain-energy branch needs the header ``MRCI MULTI HF-SCF``, so
# ARC reaches the Davidson line first and takes it.
NH2_MRCI_LOG = """\
 !MRCI STATE 1.2 Energy               -55.786531070962
 Cluster corrected energies           -55.79354020 (Davidson, fixed reference)
 Cluster corrected energies           -55.79346542 (Davidson, relaxed reference)
 Cluster corrected energies           -55.79127240 (Pople, fixed reference)
 Cluster corrected energies           -55.79122111 (Pople, relaxed reference)
 MRCI/cc-pVTZ energy=    -55.786531070962

            MRCI          CASSCF         RHF-SCF
    -55.78653107    -55.62989677    -55.58112855
"""
# The same log with the summary header Molpro prints for a MULTI reference (``MRCI MULTI HF-SCF``): ARC reaches
# that header before the Davidson line and takes the plain MRCI energy.
NH2_MRCI_MULTI_LOG = NH2_MRCI_LOG.replace("MRCI          CASSCF         RHF-SCF", "MRCI          MULTI          HF-SCF")
NH2_PLAIN, NH2_DAVIDSON = -55.78653107, -55.79346542

# The MRCI-F12 energy lines of the fixture ``mrci_f12/nh2/input.out`` (MRCI-F12 of NH2 in aug-cc-pVTZ-F12).
NH2_MRCI_F12_LOG = """\
 Cluster corrected energies           -55.81686023 (Davidson, fixed reference)
 Cluster corrected energies           -55.81675073 (Davidson, relaxed reference)
 Cluster corrected energies           -55.81421506 (Pople, fixed reference)
 Cluster corrected energies           -55.81413984 (Pople, relaxed reference)
 MRCI-F12/aug-cc-pVTZ-F12 energy=    -55.809235529505

        MRCI-F12          CASSCF          HF-SCF
    -55.80867173    -55.63498492    -55.58598661
"""
NH2_F12_PLAIN, NH2_F12_DAVIDSON = -55.809235529505, -55.81675073
# The same log with the summary header Molpro prints for a MULTI reference. ARC's plain branch then takes the first
# column of the summary table, the MRCI-F12 energy without the singles correction, not the ``MRCI-F12/<basis> energy=``
# line (which holds the corrected one).
NH2_MRCI_F12_MULTI_LOG = NH2_MRCI_F12_LOG.replace(
    "MRCI-F12          CASSCF          HF-SCF", "MRCI-F12          MULTI          HF-SCF")
NH2_F12_SUMMARY_TABLE = -55.80867173

# The fixture ``mrci/h_atom/input.out``: a one-electron atom, whose Davidson and plain energies coincide.
H_ATOM_MRCI_LOG = """\
 Cluster corrected energies            -0.49980981 (Davidson, fixed reference)
 Cluster corrected energies            -0.49980981 (Davidson, relaxed reference)
 Cluster corrected energies            -0.49980981 (Pople, fixed reference)
 Cluster corrected energies            -0.49980981 (Pople, relaxed reference)
 MRCI/cc-pVTZ energy=     -0.499809811302

            MRCI          CASSCF         RHF-SCF
     -0.49980981     -0.49980981     -0.49980981
"""


def _log(text):
    return lambda: text


def _taken(method, *, program="molpro", calc_type="sp", energy=None, log=None):
    return molpro_method_taken(
        method=method, program=program, calc_type=calc_type, energy_hartree=energy, read_log=log)


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,log,energy,declared", [
    ("mrci", NH2_MRCI_LOG, NH2_DAVIDSON, "mrci+q"),
    ("MRCI", NH2_MRCI_LOG, NH2_DAVIDSON, "mrci+q"),
    ("mrci-f12", NH2_MRCI_F12_LOG, NH2_F12_DAVIDSON, "mrci-f12+q"),
])
def test_an_energy_equal_to_the_davidson_line_declares_the_davidson_method(method, log, energy, declared):
    reading = _taken(method, energy=energy, log=_log(log))
    assert (reading.declared, reading.reason, reading.unconfirmed) == (
        declared, "davidson_energy_found_in_the_log", None)


@pytest.mark.parametrize("method,log,energy", [
    ("mrci", NH2_MRCI_MULTI_LOG, NH2_PLAIN),
    ("mrci", NH2_MRCI_LOG, -55.786531070962),
])
def test_an_energy_equal_to_the_plain_line_keeps_the_recorded_method_without_a_warning(method, log, energy):
    assert _taken(method, energy=energy, log=_log(log)) is None


def test_a_plain_mrci_f12_energy_is_the_summary_table_value_and_is_always_reported_not_confirmed():
    """ARC's plain branch takes -55.80867173 (no singles correction), which no line the adapter compares holds."""
    assert NH2_F12_SUMMARY_TABLE not in (NH2_F12_PLAIN, NH2_F12_DAVIDSON)
    reading = _taken("mrci-f12", energy=NH2_F12_SUMMARY_TABLE, log=_log(NH2_MRCI_F12_MULTI_LOG))
    assert (reading.declared, reading.reason, reading.unconfirmed) == (
        None, None, "the recorded energy equals no MRCI energy line of the attached log")


def test_the_corrected_mrci_f12_line_is_not_what_arc_records_but_still_keeps_the_method():
    """An energy equal to the ``MRCI-F12/<basis> energy=`` line is the plain line: the method is kept, unreported."""
    assert _taken("mrci-f12", energy=NH2_F12_PLAIN, log=_log(NH2_MRCI_F12_MULTI_LOG)) is None


def test_coinciding_davidson_and_plain_energies_keep_the_recorded_method():
    """For a one-electron atom the two lines are one energy, so the recorded energy is the plain one too."""
    assert _taken("mrci", energy=-0.499809811302, log=_log(H_ATOM_MRCI_LOG)) is None


def test_the_tolerance_separates_the_two_energies_of_a_real_log():
    assert abs(NH2_DAVIDSON - NH2_PLAIN) > 1000 * ENERGY_TOLERANCE_HARTREE
    assert _taken("mrci", energy=NH2_DAVIDSON + 0.5 * ENERGY_TOLERANCE_HARTREE, log=_log(NH2_MRCI_LOG)).declared == "mrci+q"
    assert _taken("mrci", energy=NH2_DAVIDSON + 2 * ENERGY_TOLERANCE_HARTREE, log=_log(NH2_MRCI_LOG)).unconfirmed


@pytest.mark.parametrize("energy,log,reason", [
    (NH2_DAVIDSON, None, "no log is attached to the calculation"),
    (NH2_DAVIDSON, _log(""), "the recorded energy equals no MRCI energy line of the attached log"),
    (-55.5, _log(NH2_MRCI_LOG), "the recorded energy equals no MRCI energy line of the attached log"),
    (None, _log(NH2_MRCI_LOG), "output.yml records no single-point energy for the calculation"),
    (float("nan"), _log(NH2_MRCI_LOG), "output.yml records no single-point energy for the calculation"),
    (True, _log(NH2_MRCI_LOG), "output.yml records no single-point energy for the calculation"),
    (NH2_DAVIDSON, _log(None), "no log is attached to the calculation"),
], ids=["no_log", "empty_log", "no_line_matches", "no_energy", "nan_energy", "bool_energy", "log_reader_says_none"])
def test_an_unconfirmable_mrci_keeps_the_recorded_method_and_says_why(energy, log, reason):
    reading = _taken("mrci", energy=energy, log=log)
    assert (reading.declared, reading.reason, reading.unconfirmed) == (None, None, reason)


def test_an_unreadable_log_is_reported_not_raised():
    def unreadable():
        raise FileNotFoundError("gone")
    reading = _taken("mrci", energy=NH2_DAVIDSON, log=unreadable)
    assert reading.declared is None and reading.unconfirmed == "the attached log cannot be read"


def test_the_deck_plays_no_part():
    """The deck's request for ``energd`` neither renames nor confirms: the plain energy ARC took stays ``mrci``."""
    assert MRCI_DECK.count("E_mrci_Davidson=energd") == 1
    assert _taken("mrci", energy=NH2_PLAIN, log=_log(NH2_MRCI_MULTI_LOG)) is None
    assert "decks" not in molpro_method_taken.__code__.co_varnames


def test_the_log_is_read_only_for_an_mrci_single_point():
    def explode():
        raise AssertionError("the log must not be read")
    assert _taken("ccsd(t)-f12", log=explode).declared == "ccsd(t)-f12b"
    assert _taken("mrci+q", log=explode) is None
    assert _taken("mrci", program="orca", log=explode) is None
    assert _taken("mrci", calc_type="opt", log=explode) is None


@pytest.mark.parametrize("log", [None, _log(CCSD_DECK)], ids=["no_log", "any_log"])
def test_every_molpro_f12_single_point_is_declared_f12b(log):
    """ARC's parser ends on the F12b energy whatever the basis, so neither the basis nor a log plays a part."""
    reading = _taken("ccsd(t)-f12", log=log)
    assert (reading.declared, reading.reason) == ("ccsd(t)-f12b", "f12b_energy_taken_by_the_parser")
    assert _taken("CCSD(T)-F12", log=log).declared == "ccsd(t)-f12b"


@pytest.mark.parametrize("kwargs", [
    dict(program="orca"), dict(program=None), dict(calc_type="opt"), dict(calc_type="freq"),
    dict(method="ccsd(t)-f12a"), dict(method="ccsd(t)-f12b"), dict(method="mrci+q"), dict(method="ccsd(t)"),
    dict(method="casscf_mrci"), dict(method="mrci-f12+q"), dict(method="dlpno-ccsd(t)-f12"),
])
def test_nothing_else_is_renamed(kwargs):
    call = dict(method="ccsd(t)-f12", program="molpro", calc_type="sp", energy_hartree=NH2_DAVIDSON,
                read_log=_log(NH2_MRCI_LOG))
    call.update(kwargs)
    assert molpro_method_taken(**call) is None


# Two states of one log: ARC scans from the end, so the energy it takes is the last matching line.
TWO_STATE_LOG = """\
 !MRCI STATE 1.2 Energy               -55.700000000000
 Cluster corrected energies           -55.70900000 (Davidson, fixed reference)
 Cluster corrected energies           -55.70800000 (Davidson, relaxed reference)
 !MRCI STATE 2.2 Energy               -55.786531070962
 Cluster corrected energies           -55.79354020 (Davidson, fixed reference)
 Cluster corrected energies           -55.79346542 (Davidson, relaxed reference)
"""


def test_the_last_davidson_line_of_the_log_is_the_one_compared():
    assert _taken("mrci", energy=NH2_DAVIDSON, log=_log(TWO_STATE_LOG)).declared == "mrci+q"
    assert _taken("mrci", energy=-55.708, log=_log(TWO_STATE_LOG)).unconfirmed == (
        "the recorded energy equals no MRCI energy line of the attached log")


def test_the_last_plain_state_line_of_the_log_is_the_one_compared():
    assert _taken("mrci", energy=-55.786531070962, log=_log(TWO_STATE_LOG)) is None
    assert _taken("mrci", energy=-55.7, log=_log(TWO_STATE_LOG)).unconfirmed


# Molpro prints the fixed-reference Davidson line before the relaxed one; this log has them the other way round,
# so a pattern that also took the fixed line would end on it.
FIXED_AFTER_RELAXED_LOG = """\
 Cluster corrected energies           -55.79346542 (Davidson, relaxed reference)
 Cluster corrected energies           -55.79354020 (Davidson, fixed reference)
"""


def test_only_the_relaxed_reference_davidson_line_is_compared():
    assert _taken("mrci", energy=-55.79346542, log=_log(FIXED_AFTER_RELAXED_LOG)).declared == "mrci+q"
    assert _taken("mrci", energy=-55.79354020, log=_log(FIXED_AFTER_RELAXED_LOG)).unconfirmed


def test_a_plain_mrci_state_line_is_not_an_mrci_f12_plain_line():
    """For ``mrci-f12`` only the ``MRCI-F12/<basis> energy=`` line is plain; an ``!MRCI STATE`` energy is not."""
    log = " !MRCI STATE 1.2 Energy               -55.786531070962\n" + NH2_MRCI_F12_LOG
    assert _taken("mrci-f12", energy=-55.786531070962, log=_log(log)).unconfirmed
    assert _taken("mrci", energy=-55.786531070962, log=_log(log)) is None


def test_a_log_with_no_project_directory_to_resolve_against_says_so():
    from tckdb_arc.calculations import _attached_log_reader

    record = {"sp_log": "calcs/x/sp.log"}
    reader = _attached_log_reader({}, record, "sp")
    reading = _taken("mrci", energy=NH2_DAVIDSON, log=reader)
    assert reading.unconfirmed == "the project directory the attached log is resolved against is not known"
    assert _attached_log_reader({}, {"sp_log": None}, "sp") is None
    assert _attached_log_reader({"_tckdb_project_directory": "/nonexistent"}, record, "conf_sp") is None


# ---------------------------------------------------------------------------
# through the routes
# ---------------------------------------------------------------------------

def _molpro_doc(method, basis, deck=None):
    doc = _doc13()
    for record in doc["species"]:
        record["levels"]["sp"] = {"method": method, "basis": basis}
        record["ess_software"]["sp"] = "molpro"
        record["ess_versions"]["sp"] = "Molpro 2022.3"
        overlay_decks(record, opt=GAUSSIAN_OPT, freq=GAUSSIAN_FREQ, sp=deck)
        record["sp_route"] = None
    doc["sp_level"] = {"method": method, "basis": basis, "software": "molpro"}
    return doc


def _build(tmp_path, doc, label=None):
    label = label or doc["species"][0]["label"]
    adapter = _adapter(tmp_path)
    marked = adapter._with_adaptive_levels(doc, [])
    record = next(r for r in marked["species"] if r["label"] == label)
    warnings = []
    payload = adapter._build_computed_species_payload(
        output_doc=marked, species_record=record, conformer_key="c0", warnings=warnings)
    adapter._report_adaptive_omissions(marked, warnings)
    return payload, warnings


def _attach(tmp_path, doc, text, energy):
    """State ``energy`` as each species' single-point energy and write ``text`` as its sp log (None: no log)."""
    for record in doc["species"]:
        record["sp_energy_hartree"] = energy
        if text is None:
            record["sp_log"] = None
            continue
        path = tmp_path / record["sp_log"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return doc


def _notes(warnings, code):
    return [w for w in warnings if w["code"] == code]


def test_the_davidson_value_is_declared_mrci_plus_q_and_the_sidecar_says_so(tmp_path):
    # the deck states no request for the Davidson energy: the log, not the deck, decides
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_WITHOUT_REQUEST), NH2_MRCI_LOG, NH2_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    sp = _calcs(payload)["sp"]
    assert _no_spin(sp["level_of_theory"]) == {"method": "mrci+q", "basis": "cc-pvtz"}
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["field"] == "sp.level_of_theory"
    assert note["context"]["action"] == "method_declared_as_taken"
    assert note["context"]["detail"] == "mrci -> mrci+q; davidson_energy_found_in_the_log"
    assert note["message"].isascii()
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_the_plain_value_stays_mrci_although_the_deck_requests_the_davidson_energy(tmp_path):
    # ARC took the plain MRCI energy (its summary header reads ``MRCI MULTI HF-SCF``), the deck asks for energd
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK), NH2_MRCI_MULTI_LOG, NH2_PLAIN)
    payload, warnings = _build(tmp_path, doc)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "mrci", "basis": "cc-pvtz"}
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_the_f12_davidson_value_is_declared_mrci_f12_plus_q(tmp_path):
    doc = _attach(tmp_path, _molpro_doc("mrci-f12", "cc-pvtz-f12", MRCI_F12_DECK), NH2_MRCI_F12_LOG, NH2_F12_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci-f12+q"
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"] == "mrci-f12 -> mrci-f12+q; davidson_energy_found_in_the_log"


def test_mrci_with_no_attached_log_keeps_the_recorded_method_and_reports_it(tmp_path):
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK), None, NH2_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "mrci", "basis": "cc-pvtz"}
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["field"] == "sp.level_of_theory"
    assert {k: note["context"][k] for k in ("action", "label", "detail")} == {
        "action": "method_not_confirmed", "label": doc["species"][0]["label"],
        "detail": "mrci; no log is attached to the calculation"}
    assert note["message"].isascii() and repr(doc["species"][0]["label"]) in note["message"]
    assert "no log is attached to the calculation" in note["message"]


def test_mrci_whose_log_is_missing_on_disk_keeps_the_recorded_method_and_reports_it(tmp_path):
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK), NH2_MRCI_LOG, NH2_DAVIDSON)
    (tmp_path / doc["species"][0]["sp_log"]).unlink()
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci"
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == "mrci; the attached log cannot be read"


def test_mrci_whose_energy_equals_no_line_of_the_log_keeps_the_recorded_method_and_reports_it(tmp_path):
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK), NH2_MRCI_LOG, -55.5)
    payload, warnings = _build(tmp_path, doc)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "mrci", "basis": "cc-pvtz"}
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == "mrci; the recorded energy equals no MRCI energy line of the attached log"


def test_mrci_of_a_one_electron_atom_stays_mrci_without_a_warning(tmp_path):
    doc = _attach(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK), H_ATOM_MRCI_LOG, -0.499809811302)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci"
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    assert not _notes(warnings, "molpro_method_not_confirmed")


@pytest.mark.parametrize("basis", ["cc-pvtz-f12", "cc-pvqz-f12", "cc-pvdz-f12", "def2-qzvp"])
def test_f12b_is_declared_on_the_sp_calculation_whatever_the_basis(tmp_path, basis):
    payload, warnings = _build(tmp_path, _molpro_doc("ccsd(t)-f12", basis, CCSD_DECK))
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "ccsd(t)-f12b", "basis": basis}
    (note,) = [w for w in warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12b; f12b_energy_taken_by_the_parser"


def test_f12b_is_declared_with_no_recorded_deck_too(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12"))
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12b"
    assert "molpro_method_declared_as_taken" in _codes(warnings)


def test_only_the_sp_calculation_is_renamed(tmp_path):
    payload, _ = _build(tmp_path, _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK))
    calcs = _calcs(payload)
    assert _no_spin(calcs["opt"]["level_of_theory"]) == LVL and _no_spin(calcs["freq"]["level_of_theory"]) == LVL


def test_a_non_molpro_sp_is_not_renamed(tmp_path):
    doc = _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK)
    for record in doc["species"]:
        record["ess_software"]["sp"] = "orca"
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12"
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


def _thermo_doc(method, basis, deck):
    doc = _molpro_doc(method, basis, deck)
    doc["schema_version"] = "1.4"
    record = doc["species"][0]
    record["is_cyclic"] = False
    record["internal_rotors"] = {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}
    record["thermo"] = {"h298_kj_mol": -100.0, "s298_j_mol_k": 200.0, "standard_state_pressure_pa": 101325.0,
                        "atom_corrections_applied": True, "bond_corrections_applied": True,
                        "atom_corrections_level": {"method": method, "basis": basis}}
    return doc


@pytest.mark.parametrize("method,basis,deck,log,energy,declared", [
    ("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, None, -40.45, "ccsd(t)-f12b"),
    ("ccsd(t)-f12", "cc-pvqz-f12", CCSD_DECK, None, -40.45, "ccsd(t)-f12b"),
    ("mrci", "cc-pvtz", MRCI_DECK, NH2_MRCI_LOG, NH2_DAVIDSON, "mrci+q"),
    ("mrci-f12", "cc-pvtz-f12", MRCI_F12_DECK, NH2_MRCI_F12_LOG, NH2_F12_DAVIDSON, "mrci-f12+q"),
])
def test_the_thermo_energy_level_is_the_renamed_sp_level_and_the_enthalpy_is_kept(
        tmp_path, method, basis, deck, log, energy, declared):
    """ARC states the plain method; the sp calculation and the thermo's energy level carry the refined one."""
    doc = _attach(tmp_path, _thermo_doc(method, basis, deck), log, energy)
    if declared.startswith("ccsd(t)-f12"):
        for record in doc["species"]:
            record["sp_energy_method_taken"] = declared  # a 1.4 document: ARC states it
    payload, _ = _build(tmp_path, doc)
    sp = _calcs(payload)["sp"]
    assert sp["level_of_theory"]["method"] == declared
    thermo = payload["thermo"]
    assert thermo["energy_level_of_theory"] == sp["level_of_theory"]
    assert thermo["h298_kj_mol"] == -100.0
    assert energy_level_verdict(thermo, calculations_by_key(*_calcs(payload).values())) is None


# ---------------------------------------------------------------------------
# the core's comparison of a calculation's level with a stated one
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("refined,plain", [
    ("mrci+q", "mrci"), ("MRCI-F12+Q", "mrci-f12"), ("ccsd(t)-f12b", "CCSD(T)-F12"),
])
def test_a_refined_method_agrees_with_the_method_it_refines_and_not_the_other_way_round(refined, plain):
    a, b = {"method": refined, "basis": "cc-pvtz-f12"}, {"method": plain, "basis": "cc-pvtz-f12"}
    assert levels_agree(a, b)
    assert not levels_agree(b, a)


@pytest.mark.parametrize("a,b", [
    ({"method": "mrci+q", "basis": "x"}, {"method": "mrci-f12", "basis": "x"}),
    ({"method": "ccsd(t)-f12b", "basis": "x"}, {"method": "ccsd(t)-f12a", "basis": "x"}),
    ({"method": "ccsd(t)-f12b", "basis": "x"}, {"method": "ccsd(t)", "basis": "x"}),
    ({"method": "mrci+q", "basis": "x"}, {"method": "mrci", "basis": "y"}),
    ({"method": "mrci+q", "basis": "x", "dispersion": "d3"}, {"method": "mrci", "basis": "x"}),
])
def test_a_refinement_does_not_hide_another_difference(a, b):
    assert not levels_agree(a, b)


# ---------------------------------------------------------------------------
# ARC's rule, run on the energy lines of a real Molpro log
# ---------------------------------------------------------------------------

# The energy lines of TCKDB's Molpro fixture ``backend/tests/fixtures/molpro/ch4_closed_shell/input.out``
# (the pinned TCKDB revision; a CCSD(T)-F12 single point of CH4 in cc-pVTZ-F12), in the order the log has them, and
# nothing else of that file. Molpro prints the F12a and the F12b total energies, then a summary line it fills
# with the F12b one.
CH4_F12_LOG = """\
 basis=cc-pvtz-f12
 !CCSD(T)-F12a total energy           -40.457885930635
 F12b corrections for ansatz F12/3C(FIX) added to CCSD(T)-F12a energy
 !CCSD(T)-F12b total energy           -40.454357142403
 CCSD(T)-F12/cc-pVTZ-F12 energy=    -40.454357142403
"""
CH4_F12A, CH4_F12B = -40.457885930635, -40.454357142403


def _arc_takes(log):
    """ARC's ``parse_e_elect`` (``arc/parser/adapters/molpro.py`` at ARC main), transcribed, on the text of a log.

    The body is ARC's, statement for statement. What differs is the frame: ARC reads the lines from a file and
    returns the energy times ``E_h_kJmol`` (kJ/mol); this returns the energy in hartree.
    """
    lines = log.splitlines(keepends=True)
    f12, f12a, f12b, mrci = False, False, False, False
    for line in lines:
        if 'basis' in line.lower():
            if 'vtz' in line.lower() or 'vdz' in line.lower():
                f12a = True
            elif any(high_basis in line.lower() for high_basis in ['vqz', 'v5z', 'v6z', 'v7z', 'v8z']):
                f12b = True
        if 'ccsd' in line.lower() and 'f12' in line.lower():
            f12 = True
        if 'mrci' in line.lower():
            mrci = True
            f12a, f12b = False, False  # MRCI takes precedence

    energy = None
    for line in reversed(lines):  # Search from end to get final energy
        if f12 and f12a and ('CCSD(T)-F12a' in line or 'CCSD(T)-F12/' in line) and 'energy' in line:
            try:
                energy = float(line.split()[-1])
                break
            except (ValueError, IndexError):
                continue

        elif f12 and f12b and 'CCSD(T)-F12b' in line and 'energy' in line:
            try:
                energy = float(line.split()[-1])
                break
            except (ValueError, IndexError):
                continue

        elif mrci:
            if '(Davidson, relaxed reference)' in line:
                try:
                    energy = float(line.split()[3])
                    break
                except (ValueError, IndexError):
                    continue
            if 'MRCI' in line and 'MULTI' in line and 'HF-SCF' in line:
                try:
                    idx = lines.index(line)
                    if idx + 1 < len(lines):
                        energy_line = lines[idx + 1].split()
                        if energy_line:
                            energy = float(energy_line[0])
                            break
                except (ValueError, IndexError):
                    continue

        # Fallback to common energy patterns
        if '!RHF STATE  1.1 Energy' in line:
            try:
                energy = float(line.split()[-1])
                break
            except (ValueError, IndexError):
                continue

        if 'Total energy:' in line:
            try:
                energy = float(line.split()[-1])
                break
            except (ValueError, IndexError):
                continue

        if 'CCSD' in line and 'energy=' in line:
            try:
                energy = float(line.split()[-1])
                break
            except (ValueError, IndexError):
                continue
    return energy


@pytest.mark.parametrize("basis_line", [" basis=cc-pvtz-f12", " basis=cc-pvdz-f12", " basis=cc-pvqz-f12",
                                        " basis=cc-pv5z-f12", " basis=def2-qzvp"])
def test_arcs_rule_ends_on_the_f12b_energy_whatever_the_basis(basis_line):
    """Whatever the basis, ARC scans from the end and reaches the summary line first, which Molpro fills with F12b.

    The summary line ``CCSD(T)-F12/<basis> energy=`` is the first match for the ``vtz``/``vdz`` branch and, for a
    ``vqz`` or larger basis (or none), for the generic ``CCSD`` / ``energy=`` fallback: the ``CCSD(T)-F12b`` total
    line, further up the log, is never reached.
    """
    log = CH4_F12_LOG.replace(" basis=cc-pvtz-f12", basis_line)
    assert _arc_takes(log) == CH4_F12B != CH4_F12A
    assert _taken("ccsd(t)-f12").declared == "ccsd(t)-f12b"


@pytest.mark.parametrize("basis_line", [" basis=cc-pvtz-f12", " basis=cc-pvqz-f12"])
def test_arcs_rule_takes_the_summary_line_and_not_the_f12b_total_line(basis_line):
    """The F12b total line is further up the log than the summary line: with the summary line altered, it is what is taken."""
    log = CH4_F12_LOG.replace(" basis=cc-pvtz-f12", basis_line).replace("energy=    -40.454357142403", "energy=    -1.0")
    assert _arc_takes(log) == -1.0


def test_arcs_rule_reads_the_open_shell_summary_line_too():
    log = " basis=cc-pvtz-f12\n UCCSD(T)-F12/cc-pVTZ-F12 energy=    -39.775626640916\n"
    assert _arc_takes(log) == -39.775626640916


# ---------------------------------------------------------------------------
# the kinetics energy level follows the rename
# ---------------------------------------------------------------------------

def test_the_kinetics_energy_level_is_declared_at_the_renamed_f12b_level(tmp_path):
    """ARC states the plain ``ccsd(t)-f12``; the sp links are ``ccsd(t)-f12b`` and the kinetics level says so."""
    import test_level_attribution as attribution
    from test_adapter import _reaction_output_doc

    doc = _reaction_output_doc()
    doc["schema_version"] = "1.3"  # a document with no sp_energy_method_taken key: the F12b inference applies
    labels = [s["label"] for s in doc["species"]]
    for record in doc["species"]:
        record["xyz"] = "C 0.0 0.0 0.0\nH 1.0 0.0 0.0"
    doc["transition_states"][0]["label"] = "TS0"
    attribution._restart(
        tmp_path, [((1, 1), {"sp": attribution.SMALL}), ((2, "inf"), {"sp": attribution.LARGE})],
        species=[*labels, "TS0"])
    outcome, payload = attribution._reaction_payload(tmp_path, doc)
    sp_methods = {c["level_of_theory"]["method"] for s in payload["species"] for c in s["calculations"]
                  if c["type"] == "sp"}
    assert "ccsd(t)-f12b" in sp_methods
    declared = [k.get("energy_level_of_theory") for k in payload["kinetics"]]
    assert declared and all(level is not None and level["method"] == "ccsd(t)-f12b" for level in declared)
    assert "molpro_method_declared_as_taken" in {w["code"] for w in outcome.warnings}


# ---------------------------------------------------------------------------
# the rename is reported on every output version
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3"])
def test_the_inferred_rename_is_reported_on_every_output_version_that_has_no_key(tmp_path, version):
    import test_level_attribution as attribution

    attribution._restart(tmp_path, [((1, "inf"), {"sp": attribution.SMALL})])
    record = attribution._full_record()
    doc = attribution._fake_output_doc()
    doc["schema_version"] = version
    outcome, payload = attribution._submit_record(tmp_path, record, doc=doc)
    assert attribution._levels(payload)["sp"][0] == "ccsd(t)-f12b"
    notes = [w for w in outcome.warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert len(notes) == 1 and notes[0]["context"]["detail"].startswith("ccsd(t)-f12 -> ccsd(t)-f12b")


# ---------------------------------------------------------------------------
# links at a refined and a plain method
# ---------------------------------------------------------------------------

def test_a_kinetics_block_whose_links_are_mrci_and_mrci_plus_q_declares_no_level_and_says_why():
    """One sp whose log shows the Davidson energy and one whose log shows the plain energy are two levels."""
    from tckdb_arc.kinetics_payloads import _kinetics_energy_level

    doc = {"schema_version": "1.2", "sp_level": {"method": "mrci", "basis": "cc-pvtz", "software": "molpro"}}
    records = {"A": {"label": "A"}, "B": {"label": "B"}, "TS": {"label": "TS"}}
    refined = {"method": "mrci+q", "basis": "cc-pvtz"}
    plain = {"method": "mrci", "basis": "cc-pvtz"}
    block = {"source_calculations": [
        {"calculation_key": "a_sp", "role": "reactant_energy"},
        {"calculation_key": "b_sp", "role": "product_energy"},
        {"calculation_key": "ts_sp", "role": "ts_energy"}]}
    calculations = {"a_sp": {"key": "a_sp", "level_of_theory": refined},
                    "b_sp": {"key": "b_sp", "level_of_theory": plain},
                    "ts_sp": {"key": "ts_sp", "level_of_theory": refined}}
    warnings = []
    level = _kinetics_energy_level(
        output_doc=doc, kinetics_block=block, reactant_keys=["a"], product_keys=["b"],
        key_by_label={"A": "a", "B": "b"}, species_index=records, ts_record=records["TS"],
        calculations=calculations, multiplicities={"a_sp": 1, "b_sp": 1, "ts_sp": 1}, warnings=warnings)
    assert level is None
    (finding,) = warnings
    assert finding["code"] == "kinetics_energy_level_refinement_differs"
    assert finding["context"]["calculation_keys"] == ["b_sp"]
    assert finding["context"]["action"] == "energy_level_not_declared"
    assert finding["message"].isascii() and "b_sp" in finding["message"]


# ---------------------------------------------------------------------------
# the method output.yml states for the single-point energy (sp_energy_method_taken)
# ---------------------------------------------------------------------------

def explode():
    raise AssertionError("the log must not be read")


def _sp_methods(node):
    """The method of every ``sp`` calculation anywhere in a payload."""
    found = set()
    if isinstance(node, dict):
        if node.get("type") == "sp" and isinstance(node.get("level_of_theory"), dict):
            found.add(node["level_of_theory"]["method"])
        for value in node.values():
            found |= _sp_methods(value)
    elif isinstance(node, list):
        for value in node:
            found |= _sp_methods(value)
    return found


CH3_F12A_ENERGY = -39.778607257708
CH3_F12B_ENERGY = -39.77558466


def _taken_stated(method, stated, *, energy=None, log=None):
    return molpro_method_taken(
        method=method, program="molpro", calc_type="sp", energy_hartree=energy, read_log=log, stated=stated)


@pytest.mark.parametrize("recorded,stated", [
    ("ccsd(t)-f12", "ccsd(t)-f12a"), ("ccsd(t)-f12", "ccsd(t)-f12b"),
    ("mrci", "mrci+q"), ("MRCI", "MRCI+Q"),
])
def test_a_stated_method_is_declared_as_stated(recorded, stated):
    reading = _taken_stated(recorded, stated)
    assert (reading.declared, reading.reason, reading.unconfirmed) == (
        stated.lower(), "stated_by_output_yml", None)


def test_a_stated_method_is_declared_without_reading_the_log():
    assert _taken_stated("mrci", "mrci+q", log=explode).declared == "mrci+q"
    assert _taken_stated("ccsd(t)-f12", "ccsd(t)-f12a", log=explode).declared == "ccsd(t)-f12a"


def test_a_stated_plain_mrci_is_kept_although_the_log_shows_the_davidson_energy():
    """The deck and the log do not decide it when ARC states it: ``mrci`` stays, with no rename and no warning."""
    assert _taken_stated("mrci", "mrci", energy=NH2_DAVIDSON, log=_log(NH2_MRCI_LOG)) is None


@pytest.mark.parametrize("recorded,stated", [
    ("ccsd(t)-f12a", "ccsd(t)-f12a"), ("ccsd(t)-f12b", "ccsd(t)-f12b"), ("mrci+q", "mrci+q"),
])
def test_a_stated_method_equal_to_the_recorded_one_changes_nothing(recorded, stated):
    assert _taken_stated(recorded, stated) is None


@pytest.mark.parametrize("recorded,energy,log,expected", [
    ("ccsd(t)-f12", None, None, ("ccsd(t)-f12b", "f12b_energy_taken_by_the_parser")),
    ("mrci", NH2_DAVIDSON, _log(NH2_MRCI_LOG), ("mrci+q", "davidson_energy_found_in_the_log")),
])
def test_with_no_key_the_inference_applies(recorded, energy, log, expected):
    reading = _taken_stated(recorded, STATED_ABSENT, energy=energy, log=log)
    assert (reading.declared, reading.reason) == expected
    default = molpro_method_taken(
        method=recorded, program="molpro", calc_type="sp", energy_hartree=energy, read_log=log)
    assert default == reading


def test_nothing_stated_in_a_document_that_carries_the_key_keeps_a_recorded_f12_method_and_says_why():
    """No F12b is inferred where the writer may have taken F12a: the F12b rule is for documents with no such key."""
    reading = _taken_stated("ccsd(t)-f12", STATED_UNAVAILABLE, log=explode)
    assert reading.declared is None
    assert reading.unconfirmed == "output.yml states no method for this single-point energy"
    assert reading.unconfirmed.isascii()


@pytest.mark.parametrize("recorded,energy,log,expected", [
    ("mrci", NH2_DAVIDSON, _log(NH2_MRCI_LOG), ("mrci+q", "davidson_energy_found_in_the_log")),
    ("mrci-f12", NH2_F12_DAVIDSON, _log(NH2_MRCI_F12_LOG), ("mrci-f12+q", "davidson_energy_found_in_the_log")),
])
def test_nothing_stated_leaves_a_recorded_mrci_method_to_the_log(recorded, energy, log, expected):
    reading = _taken_stated(recorded, STATED_UNAVAILABLE, energy=energy, log=log)
    assert (reading.declared, reading.reason) == expected


def test_nothing_stated_leaves_any_other_method_as_recorded():
    for recorded in ("ccsd(t)", "uccsd(t)-f12", "casscf_mrci", "ccsd(t)-f12a"):
        assert _taken_stated(recorded, STATED_UNAVAILABLE, log=explode) is None


def test_a_null_key_keeps_a_recorded_f12_method_and_says_why():
    """A key that is present and null states no method; the F12b inference rests on the key being absent."""
    reading = _taken_stated("ccsd(t)-f12", None, log=explode)
    assert reading.declared is None
    assert reading.unconfirmed == (
        "output.yml states no method for the single-point energy (sp_energy_method_taken is null)")
    assert reading.unconfirmed.isascii()


@pytest.mark.parametrize("recorded,energy,log,expected", [
    ("mrci", NH2_DAVIDSON, _log(NH2_MRCI_LOG), ("mrci+q", "davidson_energy_found_in_the_log")),
    ("mrci-f12", NH2_F12_DAVIDSON, _log(NH2_MRCI_F12_LOG), ("mrci-f12+q", "davidson_energy_found_in_the_log")),
])
def test_a_null_key_leaves_a_recorded_mrci_method_to_the_log(recorded, energy, log, expected):
    reading = _taken_stated(recorded, None, energy=energy, log=log)
    assert (reading.declared, reading.reason) == expected


def test_a_null_key_leaves_any_other_method_as_recorded():
    for recorded in ("ccsd(t)", "uccsd(t)-f12", "casscf_mrci", "ccsd(t)-f12a"):
        assert _taken_stated(recorded, None, log=explode) is None


@pytest.mark.parametrize("recorded,stated", [
    ("ccsd(t)-f12", "mrci+q"), ("ccsd(t)-f12", "mrci"), ("mrci", "ccsd(t)-f12a"), ("mrci", "ccsd(t)-f12b"),
    ("ccsd(t)-f12a", "ccsd(t)-f12b"), ("ccsd(t)-f12b", "ccsd(t)-f12a"), ("mrci+q", "mrci"),
    ("mrci-f12", "mrci+q"), ("mrci-f12", "mrci"), ("mrci-f12+q", "mrci+q"),
])
def test_a_stated_method_that_contradicts_the_recorded_one_is_not_sent_and_says_so(recorded, stated):
    reading = _taken_stated(recorded, stated, log=explode)
    assert reading.declared is None
    assert reading.unconfirmed == (
        f"output.yml states the single-point method '{stated}', which does not fit the recorded method "
        f"'{recorded}'")


@pytest.mark.parametrize("recorded,stated", [
    ("ccsd(t)", "ccsd(t)-f12a"), ("casscf_mrci", "mrci+q"), ("uccsd(t)-f12", "ccsd(t)-f12a"),
    ("rccsd(t)-f12", "ccsd(t)-f12b"),
])
def test_a_recorded_method_with_no_refinement_is_kept_and_the_message_does_not_say_the_value_does_not_fit(
        recorded, stated):
    reading = _taken_stated(recorded, stated, log=explode)
    assert reading.declared is None
    assert reading.unconfirmed == (
        f"output.yml states the single-point method '{stated}'; the adapter declares no refinement of "
        f"'{recorded}' and keeps it as recorded")
    assert "does not fit" not in reading.unconfirmed


@pytest.mark.parametrize("stated", ["ccsd(t)-f12c", "mrci-f12+q", "", "  ", 3, True, ["mrci"], "méthode"])
def test_an_unknown_stated_value_is_not_sent_and_says_so(stated):
    reading = _taken_stated("ccsd(t)-f12", stated, log=explode)
    assert reading.declared is None
    assert reading.unconfirmed.startswith("output.yml states the single-point method ")
    assert reading.unconfirmed.endswith(", which the adapter does not know")
    assert reading.unconfirmed.isascii()


@pytest.mark.parametrize("kwargs", [dict(program="orca"), dict(program=None), dict(calc_type="opt"),
                                    dict(calc_type="freq")])
def test_a_stated_method_is_read_only_for_a_molpro_single_point(kwargs):
    call = dict(method="ccsd(t)-f12", program="molpro", calc_type="sp", stated="ccsd(t)-f12a")
    call.update(kwargs)
    assert molpro_method_taken(**call) is None


def _stated_doc(method, basis, deck, stated, energy, version="1.4"):
    doc = _molpro_doc(method, basis, deck)
    doc["schema_version"] = version
    for record in doc["species"]:
        record["sp_energy_hartree"] = energy
        record["sp_energy_method_taken"] = stated
    return doc


def test_the_ch3_f12a_energy_is_declared_f12a_and_the_sidecar_says_who_stated_it(tmp_path):
    """ARC took the F12a energy of a vtz run; the adapter had declared F12b and TCKDB refused the energy."""
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    sp = _calcs(payload)["sp"]
    assert _no_spin(sp["level_of_theory"]) == {"method": "ccsd(t)-f12a", "basis": "cc-pvtz-f12"}
    assert sp["sp_result"]["electronic_energy_hartree"] == CH3_F12A_ENERGY
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12a; stated_by_output_yml"
    assert note["message"].isascii()
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_a_stated_f12b_is_declared_f12b_whatever_the_basis(tmp_path):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12b", CH3_F12B_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12b"
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12b; stated_by_output_yml"


@pytest.mark.parametrize("version", ["1.0", "1.2", "1.3"])
def test_a_document_before_the_key_keeps_the_f12b_inference(tmp_path, version):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, None, CH3_F12A_ENERGY, version=version)
    for record in doc["species"]:
        del record["sp_energy_method_taken"]
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12b"
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12b; f12b_energy_taken_by_the_parser"


def test_a_1_4_record_without_the_key_keeps_the_recorded_f12_method_and_reports_it(tmp_path):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, None, CH3_F12A_ENERGY)
    for record in doc["species"]:
        del record["sp_energy_method_taken"]
    payload, warnings = _build(tmp_path, doc)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "ccsd(t)-f12", "basis": "cc-pvtz-f12"}
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == "ccsd(t)-f12; output.yml states no method for this single-point energy"
    assert note["message"].isascii()


def test_a_1_4_monoatomic_sp_taking_its_energy_from_the_opt_energy_keeps_the_recorded_f12_method(tmp_path):
    """The key describes ``sp_energy_hartree``; a single point carrying ``opt_final_energy_hartree`` has no statement."""
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY)
    record = doc["species"][0]
    record.update(label="H", smiles="[H]", multiplicity=2, xyz="H 0.0 0.0 0.0", sp_energy_hartree=None,
                  opt_final_energy_hartree=CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc, label="H")
    primary = payload["conformers"][0]["primary_calculation"]
    assert primary["type"] == "sp" and primary["sp_result"] == {"electronic_energy_hartree": CH3_F12A_ENERGY}
    assert primary["level_of_theory"]["method"] == "ccsd(t)-f12"
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == "ccsd(t)-f12; output.yml states no method for this single-point energy"


def test_a_1_3_monoatomic_sp_taking_its_energy_from_the_opt_energy_keeps_the_f12b_inference(tmp_path):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, None, CH3_F12A_ENERGY, version="1.3")
    record = doc["species"][0]
    record.update(label="H", smiles="[H]", multiplicity=2, xyz="H 0.0 0.0 0.0", sp_energy_hartree=None,
                  opt_final_energy_hartree=CH3_F12A_ENERGY)
    del record["sp_energy_method_taken"]
    payload, _ = _build(tmp_path, doc, label="H")
    assert payload["conformers"][0]["primary_calculation"]["level_of_theory"]["method"] == "ccsd(t)-f12b"


def test_a_null_key_keeps_the_recorded_f12_method_and_reports_it(tmp_path):
    """No F12b is declared beside an energy ARC says it cannot name: TCKDB takes the convention from the basis."""
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, None, CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    assert _no_spin(_calcs(payload)["sp"]["level_of_theory"]) == {"method": "ccsd(t)-f12", "basis": "cc-pvtz-f12"}
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["field"] == "sp.level_of_theory"
    assert note["context"]["detail"] == (
        "ccsd(t)-f12; output.yml states no method for the single-point energy "
        "(sp_energy_method_taken is null)")
    assert note["message"].isascii()


def test_a_null_key_keeps_the_mrci_log_inference(tmp_path):
    doc = _stated_doc("mrci", "cc-pvtz", MRCI_WITHOUT_REQUEST, None, NH2_DAVIDSON)
    _attach(tmp_path, doc, NH2_MRCI_LOG, NH2_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci+q"
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_a_recorded_method_with_no_refinement_is_kept_through_the_route(tmp_path):
    doc = _stated_doc("uccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "uccsd(t)-f12"
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == (
        "uccsd(t)-f12; output.yml states the single-point method 'ccsd(t)-f12a'; the adapter declares no "
        "refinement of 'uccsd(t)-f12' and keeps it as recorded")


def test_a_stated_plain_mrci_stays_mrci_although_the_log_shows_the_davidson_energy(tmp_path):
    doc = _stated_doc("mrci", "cc-pvtz", MRCI_WITHOUT_REQUEST, "mrci", NH2_DAVIDSON)
    _attach(tmp_path, doc, NH2_MRCI_LOG, NH2_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci"
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_a_stated_davidson_mrci_is_declared_without_a_log(tmp_path):
    doc = _stated_doc("mrci", "cc-pvtz", MRCI_DECK, "mrci+q", NH2_DAVIDSON)
    _attach(tmp_path, doc, None, NH2_DAVIDSON)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "mrci+q"
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"] == "mrci -> mrci+q; stated_by_output_yml"
    assert not _notes(warnings, "molpro_method_not_confirmed")


def test_a_contradicting_stated_value_keeps_the_recorded_method_and_reports_it(tmp_path):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "mrci+q", CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12"
    assert not _notes(warnings, "molpro_method_declared_as_taken")
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"] == (
        "ccsd(t)-f12; output.yml states the single-point method 'mrci+q', which does not fit the recorded "
        "method 'ccsd(t)-f12'")
    assert note["message"].isascii()


def test_an_unknown_stated_value_keeps_the_recorded_method_and_reports_it(tmp_path):
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12c", CH3_F12A_ENERGY)
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12"
    (note,) = _notes(warnings, "molpro_method_not_confirmed")
    assert note["context"]["detail"].endswith(", which the adapter does not know")


def test_a_stated_method_of_another_energy_than_the_sent_one_is_not_used(tmp_path):
    """The key names the method of ``sp_energy_hartree``; a calculation carrying another energy is not that one."""
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY)
    for record in doc["species"]:
        record["sp_energy_hartree"] = None
        record["opt_final_energy_hartree"] = CH3_F12A_ENERGY
        record["sp_energy_method_taken"] = "ccsd(t)-f12a"
    from tckdb_arc.molpro_method import _stated_sp_energy_method

    record = doc["species"][0]
    assert _stated_sp_energy_method(doc, record, "sp", CH3_F12A_ENERGY) is STATED_UNAVAILABLE
    record["sp_energy_hartree"] = CH3_F12A_ENERGY
    assert _stated_sp_energy_method(doc, record, "sp", CH3_F12A_ENERGY) == "ccsd(t)-f12a"
    assert _stated_sp_energy_method(doc, record, "sp", CH3_F12B_ENERGY) is STATED_UNAVAILABLE
    assert _stated_sp_energy_method(doc, record, "conf_sp", CH3_F12A_ENERGY) is STATED_UNAVAILABLE
    for version in ("1.2", "1.3"):
        assert _stated_sp_energy_method(
            {**doc, "schema_version": version}, record, "sp", CH3_F12A_ENERGY) is STATED_ABSENT


def test_the_helper_tells_a_present_null_from_an_absent_key():
    from tckdb_arc.molpro_method import _stated_sp_energy_method

    doc = {"schema_version": "1.4"}
    assert _stated_sp_energy_method(doc, {"sp_energy_hartree": -1.0, "sp_energy_method_taken": None}, "sp", -1.0) is None
    assert _stated_sp_energy_method(doc, {"sp_energy_hartree": -1.0}, "sp", -1.0) is STATED_UNAVAILABLE
    assert _stated_sp_energy_method({"schema_version": "1.3"}, {"sp_energy_hartree": -1.0}, "sp", -1.0) is STATED_ABSENT


def test_a_1_3_document_carrying_the_key_is_not_read(tmp_path):
    """The key is ARC output 1.4's; a 1.3 document is read as one with no key, whatever it holds."""
    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY, version="1.3")
    payload, warnings = _build(tmp_path, doc)
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12b"
    (note,) = _notes(warnings, "molpro_method_declared_as_taken")
    assert note["context"]["detail"].endswith("f12b_energy_taken_by_the_parser")


def test_a_screened_conformer_single_point_never_uses_the_stated_method(tmp_path):
    """The key describes ``sp_energy_hartree``, not the energy of a screened conformer's own job."""
    from tckdb_arc.molpro_method import _stated_sp_energy_method

    doc = _stated_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12a", CH3_F12A_ENERGY)
    assert _stated_sp_energy_method(doc, doc["species"][0], "conf_sp", CH3_F12A_ENERGY) is STATED_UNAVAILABLE


def test_the_kinetics_energy_level_follows_the_stated_f12a_method(tmp_path):
    """Every sp link of a reaction (species and TS) states F12a: the links and the kinetics level are F12a."""
    import test_level_attribution as attribution
    from test_adapter import _reaction_output_doc

    doc = _reaction_output_doc()
    doc["schema_version"] = "1.4"
    labels = [s["label"] for s in doc["species"]]
    for record in doc["species"]:
        record["xyz"] = "C 0.0 0.0 0.0\nH 1.0 0.0 0.0"
        record["sp_energy_method_taken"] = "ccsd(t)-f12a"
    doc["transition_states"][0]["label"] = "TS0"
    doc["transition_states"][0]["sp_energy_method_taken"] = "ccsd(t)-f12a"
    attribution._restart(
        tmp_path, [((1, 1), {"sp": attribution.SMALL}), ((2, "inf"), {"sp": attribution.LARGE})],
        species=[*labels, "TS0"])
    outcome, payload = attribution._reaction_payload(tmp_path, doc)
    sp_methods = {c["level_of_theory"]["method"] for s in payload["species"] for c in s["calculations"]
                  if c["type"] == "sp"}
    assert "ccsd(t)-f12a" in sp_methods and "ccsd(t)-f12b" not in sp_methods
    declared = [k.get("energy_level_of_theory") for k in payload["kinetics"]]
    assert declared and all(level is not None and level["method"] == "ccsd(t)-f12a" for level in declared)
    details = {w["context"]["detail"] for w in outcome.warnings if w["code"] == "molpro_method_declared_as_taken"}
    assert details == {"ccsd(t)-f12 -> ccsd(t)-f12a; stated_by_output_yml"}


def test_a_standalone_transition_state_declares_its_stated_method(tmp_path):
    import test_level_attribution as attribution
    from test_adapter import _reaction_output_doc

    doc = _reaction_output_doc()
    doc["schema_version"] = "1.4"
    for record in doc["species"]:
        record["xyz"] = "C 0.0 0.0 0.0\nH 1.0 0.0 0.0"
    doc["transition_states"][0]["label"] = "TS0"
    doc["transition_states"][0]["sp_energy_method_taken"] = "ccsd(t)-f12a"
    attribution._restart(tmp_path, [((1, "inf"), {"sp": attribution.SMALL})], species=["TS0"])
    outcome, payload = attribution._standalone_payload(tmp_path, doc)
    assert _sp_methods(payload) == {"ccsd(t)-f12a"}
    details = {w["context"]["detail"] for w in outcome.warnings if w["code"] == "molpro_method_declared_as_taken"}
    assert details == {"ccsd(t)-f12 -> ccsd(t)-f12a; stated_by_output_yml"}


def test_a_transition_state_with_a_null_key_beside_species_that_state_f12a(tmp_path):
    """The species sp links are F12a, the TS one keeps the recorded method: the kinetics block names no level."""
    import test_level_attribution as attribution
    from test_adapter import _reaction_output_doc

    doc = _reaction_output_doc()
    doc["schema_version"] = "1.4"
    labels = [s["label"] for s in doc["species"]]
    for record in doc["species"]:
        record["xyz"] = "C 0.0 0.0 0.0\nH 1.0 0.0 0.0"
        record["sp_energy_method_taken"] = "ccsd(t)-f12a"
    doc["transition_states"][0]["label"] = "TS0"
    doc["transition_states"][0]["sp_energy_method_taken"] = None
    attribution._restart(
        tmp_path, [((1, 1), {"sp": attribution.SMALL}), ((2, "inf"), {"sp": attribution.LARGE})],
        species=[*labels, "TS0"])
    outcome, payload = attribution._reaction_payload(tmp_path, doc)
    species_sp = {c["level_of_theory"]["method"] for s in payload["species"] for c in s["calculations"]
                  if c["type"] == "sp"}
    ts_sp = _sp_methods(payload["transition_state"])
    assert species_sp == {"ccsd(t)-f12a"} and ts_sp == {"ccsd(t)-f12"}
    not_confirmed = [w for w in outcome.warnings if w["code"] == "molpro_method_not_confirmed"]
    assert [w["context"]["detail"] for w in not_confirmed] == [
        "ccsd(t)-f12; output.yml states no method for the single-point energy (sp_energy_method_taken is null)"]
    assert [k.get("energy_level_of_theory") for k in payload["kinetics"]] == [None]
    (finding,) = [w for w in outcome.warnings if w["code"] == "kinetics_energy_level_refinement_differs"]
    assert finding["context"]["action"] == "energy_level_not_declared"
    assert finding["message"].isascii()
