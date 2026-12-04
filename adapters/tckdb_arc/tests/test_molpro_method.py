"""The method a Molpro single point is declared at: the one whose energy ARC's parser took.

ARC's Molpro parser (``parse_e_elect``) prefers the Davidson-corrected MRCI energy and, for a
``CCSD(T)-F12`` job, ends on the F12b energy whatever the basis: it scans the log from the end and reaches the
summary line ``CCSD(T)-F12/<basis> energy=`` first (through its ``vtz``/``vdz`` branch or its generic
``CCSD`` / ``energy=`` fallback), and Molpro fills that line with the F12b value. TCKDB checks a declared ``MRCI+Q`` against the Davidson line and ``CCSD(T)-F12b`` against the
F12b line. A Molpro ``mrci`` or ``mrci-f12`` single point is renamed where the job's recorded deck
requests the Davidson energy; every Molpro ``ccsd(t)-f12`` single point is renamed ``ccsd(t)-f12b``.
"""

import copy

import pytest

from _contract import contract_validate
from _backend_level_rules import calculations_by_key, energy_level_verdict
from _input_options import GAUSSIAN_FREQ, GAUSSIAN_OPT, overlay_decks
from test_arc_schema_1_3_levels import LVL, _adapter, _calcs, _codes, _doc13, _species_payload
from tckdb_arc.molpro_method import molpro_method_taken
from tckdb_core.level_rules import levels_agree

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


def _taken(method, *, program="molpro", calc_type="sp", decks=()):
    return molpro_method_taken(method=method, program=program, calc_type=calc_type, decks=decks)


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,deck,declared", [
    ("mrci", MRCI_DECK, "mrci+q"),
    ("MRCI", MRCI_DECK, "mrci+q"),
    ("mrci-f12", MRCI_F12_DECK, "mrci-f12+q"),
])
def test_a_davidson_request_in_the_deck_declares_the_davidson_method(method, deck, declared):
    assert _taken(method, decks=[deck]) == (declared, "davidson_energy_requested_by_the_deck")


@pytest.mark.parametrize("decks", [
    [], [None], [""], [MRCI_WITHOUT_REQUEST], [MRCI_F12_DECK], [MRCI_DECK, MRCI_WITHOUT_REQUEST],
], ids=["no_deck", "null_deck", "empty_deck", "no_davidson_request", "f12_deck_for_plain_mrci", "one_of_two"])
def test_without_the_decks_statement_mrci_is_left_as_recorded(decks):
    assert _taken("mrci", decks=decks) is None


@pytest.mark.parametrize("decks", [(), [CCSD_DECK], [None], [MRCI_DECK]], ids=["no_deck", "ccsd_deck", "null_deck", "mrci_deck"])
def test_every_molpro_f12_single_point_is_declared_f12b(decks):
    """ARC's parser ends on the F12b energy whatever the basis, so the basis plays no part."""
    assert _taken("ccsd(t)-f12", decks=decks) == ("ccsd(t)-f12b", "f12b_energy_taken_by_the_parser")
    assert _taken("CCSD(T)-F12", decks=decks)[0] == "ccsd(t)-f12b"


@pytest.mark.parametrize("kwargs", [
    dict(program="orca"), dict(program=None), dict(calc_type="opt"), dict(calc_type="freq"),
    dict(method="ccsd(t)-f12a"), dict(method="ccsd(t)-f12b"), dict(method="mrci+q"), dict(method="ccsd(t)"),
    dict(method="casscf_mrci"), dict(method="mrci-f12+q"), dict(method="dlpno-ccsd(t)-f12"),
])
def test_nothing_else_is_renamed(kwargs):
    call = dict(method="ccsd(t)-f12", program="molpro", calc_type="sp", decks=[MRCI_DECK])
    call.update(kwargs)
    assert molpro_method_taken(**call) is None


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


def test_the_davidson_value_is_declared_mrci_plus_q_and_the_sidecar_says_so(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_DECK))
    sp = _calcs(payload)["sp"]
    assert sp["level_of_theory"] == {"method": "mrci+q", "basis": "cc-pvtz"}
    (note,) = [w for w in warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert note["field"] == "sp.level_of_theory"
    assert note["context"]["action"] == "method_declared_as_taken"
    assert note["context"]["detail"] == "mrci -> mrci+q; davidson_energy_requested_by_the_deck"
    assert note["message"].isascii()


def test_an_mrci_deck_without_the_davidson_request_keeps_the_recorded_method(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz", MRCI_WITHOUT_REQUEST))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": "mrci", "basis": "cc-pvtz"}
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


def test_mrci_without_a_recorded_deck_keeps_the_recorded_method(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("mrci", "cc-pvtz"))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": "mrci", "basis": "cc-pvtz"}
    assert "molpro_method_declared_as_taken" not in _codes(warnings)


@pytest.mark.parametrize("basis", ["cc-pvtz-f12", "cc-pvqz-f12", "cc-pvdz-f12", "def2-qzvp"])
def test_f12b_is_declared_on_the_sp_calculation_whatever_the_basis(tmp_path, basis):
    payload, warnings = _build(tmp_path, _molpro_doc("ccsd(t)-f12", basis, CCSD_DECK))
    assert _calcs(payload)["sp"]["level_of_theory"] == {"method": "ccsd(t)-f12b", "basis": basis}
    (note,) = [w for w in warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert note["context"]["detail"] == "ccsd(t)-f12 -> ccsd(t)-f12b; f12b_energy_taken_by_the_parser"


def test_f12b_is_declared_with_no_recorded_deck_too(tmp_path):
    payload, warnings = _build(tmp_path, _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12"))
    assert _calcs(payload)["sp"]["level_of_theory"]["method"] == "ccsd(t)-f12b"
    assert "molpro_method_declared_as_taken" in _codes(warnings)


def test_only_the_sp_calculation_is_renamed(tmp_path):
    payload, _ = _build(tmp_path, _molpro_doc("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK))
    calcs = _calcs(payload)
    assert calcs["opt"]["level_of_theory"] == LVL and calcs["freq"]["level_of_theory"] == LVL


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


@pytest.mark.parametrize("method,basis,deck,declared", [
    ("ccsd(t)-f12", "cc-pvtz-f12", CCSD_DECK, "ccsd(t)-f12b"),
    ("ccsd(t)-f12", "cc-pvqz-f12", CCSD_DECK, "ccsd(t)-f12b"),
    ("mrci", "cc-pvtz", MRCI_DECK, "mrci+q"),
    ("mrci-f12", "cc-pvtz-f12", MRCI_F12_DECK, "mrci-f12+q"),
])
def test_the_thermo_energy_level_is_the_renamed_sp_level_and_the_enthalpy_is_kept(tmp_path, method, basis, deck, declared):
    """ARC states the plain method; the sp calculation and the thermo's energy level carry the refined one."""
    payload, _ = _build(tmp_path, _thermo_doc(method, basis, deck))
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
# (TCKDB 8d36d91; a CCSD(T)-F12 single point of CH4 in cc-pVTZ-F12), in the order the log has them, and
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
    assert _taken("ccsd(t)-f12", decks=[CCSD_DECK])[0] == "ccsd(t)-f12b"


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

def test_the_kinetics_energy_level_is_declared_at_the_renamed_f12b_level(tmp_path, pre_1_4_thermo_target):
    """ARC states the plain ``ccsd(t)-f12``; the sp links are ``ccsd(t)-f12b`` and the kinetics level says so."""
    import test_level_attribution as attribution
    from test_adapter import _reaction_output_doc

    doc = _reaction_output_doc()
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

@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3", "1.4"])
def test_the_rename_is_reported_whatever_the_output_version(tmp_path, version, pre_1_4_thermo_target):
    import test_level_attribution as attribution

    attribution._restart(tmp_path, [((1, "inf"), {"sp": attribution.SMALL})])
    record = attribution._full_record()
    doc = attribution._fake_output_doc()
    doc["schema_version"] = version
    outcome, payload = attribution._submit_record(tmp_path, record, doc=doc)
    assert attribution._levels(payload)["sp"][0] == "ccsd(t)-f12b"
    notes = [w for w in outcome.warnings if w["code"] == "molpro_method_declared_as_taken"]
    assert len(notes) == 1 and notes[0]["context"]["detail"].startswith("ccsd(t)-f12 -> ccsd(t)-f12b")
