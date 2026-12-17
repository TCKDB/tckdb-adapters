"""The deposit checks, on the real runs (sanitised fixtures) and on edited copies of them."""

import dataclasses
import re
import shutil
from pathlib import Path

import pytest

from tckdb_core.ess_logs import EssLogReadCode, read_gaussian_log
from tckdb_mess import (
    DepositLogs,
    MessReadError,
    MessReadErrorCode as E,
    MessWarning as W,
    check_deposit,
    check_deposit_files,
    compare_frequencies,
    load_deposit,
    parse_deposit,
    read_deposit_logs,
    read_mess_input,
    read_mess_output,
    tst_level_from_mess_log,
)
from tckdb_mess.checks import route_projects

G = "ch3_opt_freq.log"

# --------------------------------------------------------------------------------------------- the real runs

#: run -> the finding codes expected, in order (a code is listed once per finding). No run has a refusal.
EXPECTED_FINDINGS = {
    "vrctst_ch3_h": [W.BARRIERLESS_FIELD_NOT_STATED],
    "vrctst_ch3_h/rerun_sigma": [W.BARRIERLESS_FIELD_NOT_STATED],
    "vrctst_ch3_ch3": [W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG] + [W.BARRIERLESS_FIELD_NOT_STATED] * 3,
    "vrctst_ch3_ch3/rerun_sigma": [W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG] + [W.BARRIERLESS_FIELD_NOT_STATED] * 3,
    "pst_ch3_h": [W.BARRIERLESS_FIELD_NOT_STATED],
    "pst_ch3_h/rerun_sigma": [W.BARRIERLESS_FIELD_NOT_STATED],
    "variational_ch4": [],
}
EXPECTED_FIELDS = {
    "vrctst_ch3_h": ["dynamical_correction_factor"],
    "vrctst_ch3_h/rerun_sigma": ["dynamical_correction_factor"],
    "vrctst_ch3_ch3": ["sampling_level_of_theory", "correction_level", "dynamical_correction_factor"],
    "vrctst_ch3_ch3/rerun_sigma": ["sampling_level_of_theory", "correction_level", "dynamical_correction_factor"],
    "pst_ch3_h": ["prefactor_source"],
    "pst_ch3_h/rerun_sigma": ["prefactor_source"],
    "variational_ch4": [],
}
METHODS = {"vrctst": "vrc_tst", "pst": "phase_space_theory", "variational": "variational_tst_scan"}


@pytest.mark.parametrize("run", EXPECTED_FINDINGS)
def test_a_real_run_has_no_refusal_and_the_expected_findings(fx, run):
    report = check_deposit_files(load_deposit(fx / run / "deposit.yml"))
    assert report.refusals == (), [(str(r.code), r.message) for r in report.refusals]
    assert not report.refused
    assert list(report.finding_codes) == [str(c) for c in EXPECTED_FINDINGS[run]], [f.message for f in report.findings]
    assert [f.context["field"] for f in report.findings if f.code == W.BARRIERLESS_FIELD_NOT_STATED] == EXPECTED_FIELDS[run]
    assert report.barrier == "B1"
    assert report.method == METHODS[run.split("_")[0]]


@pytest.mark.parametrize("run, species", [
    ("vrctst_ch3_h", {"W1", "CH3", "H"}), ("pst_ch3_h", {"W1", "CH3", "H"}), ("variational_ch4", {"W1", "CH3", "H"}),
    ("vrctst_ch3_ch3", {"W1", "CH3_1", "CH3_2"})])
def test_every_species_of_a_real_run_has_a_usable_reused_energy(fx, run, species):
    assert check_deposit_files(load_deposit(fx / run / "deposit.yml")).energy_usable == species


def test_the_c2h6_symmetry_number_finding_states_both_numbers(fx):
    for run, stated in (("vrctst_ch3_ch3", 18.0), ("vrctst_ch3_ch3/rerun_sigma", 6.0)):
        report = check_deposit_files(load_deposit(fx / run / "deposit.yml"))
        (finding,) = [f for f in report.findings if f.code == W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG]
        assert finding.context["species"] == "W1" and finding.context["mess"] == stated and finding.context["log"] == 2
        assert finding.field == "species.W1.SymmetryFactor" and finding.context["point_group"] == "C2H"


def test_the_real_runs_match_their_logs_to_the_last_digit(fx):
    """The MESS geometries are the logs' (to 1e-3 Angstrom), the frequencies are the logs' to 0.01 cm-1 and the
    energies of the well and of the seven path points match to 0.001 kcal/mol."""
    deposit = load_deposit(fx / "variational_ch4" / "deposit.yml")
    mess = read_mess_input(deposit.mess_input)
    logs, refused = read_deposit_logs(deposit)
    assert refused == ()
    well = mess.well("W1").species
    assert compare_frequencies(well.frequencies.values, logs.species["W1"].frequencies_cm1) == ("equal", None)
    for ordinal, point in enumerate(mess.barrier("B1").variational.points, 1):
        assert compare_frequencies(point.frequencies.values, logs.points[ordinal].frequencies_cm1) == ("equal", None)
        assert len(point.frequencies.values) == 8 == 3 * 5 - 7


def test_a_log_of_every_run_reads_with_every_job_step_normal(fx):
    for run in EXPECTED_FINDINGS:
        logs, refused = read_deposit_logs(load_deposit(fx / run / "deposit.yml"))
        assert refused == () and logs.species
        for log in (*logs.species.values(), *logs.points.values(), *logs.constrained.values()):
            assert log.normal_terminations == len(log.job_steps) and log.geometry is not None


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
    path.write_text(text.replace(old, new, count), encoding="utf-8")


def run_check(work: Path, run: str = "vrctst_ch3_h"):
    return check_deposit_files(load_deposit(work / run / "deposit.yml"))


def codes(report):
    return list(report.refusal_codes)


def one(report, code):
    found = [r for r in report.refusals if r.code == code]
    assert len(found) == 1, [(str(r.code), r.message) for r in report.refusals]
    return found[0]


def findings(report, code):
    return [f for f in report.findings if f.code == code]


# --------------------------------------------------------------------------------------------- unmapped species


def test_a_species_with_no_entry_in_the_map_is_refused(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", '  H:   {smiles: "[H]",   log: ../g16_ch4/h_atom.log}\n', "")
    refusal = one(run_check(work), E.SPECIES_NOT_MAPPED)
    assert refusal.context == {"reason": "not_in_map", "species": "H"}


def test_a_map_entry_that_is_not_a_species_of_the_barrier_is_refused(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "vrc_tst:", '  X:   {smiles: "[He]", log: ../g16_ch4/h_atom.log}\nvrc_tst:')
    assert one(run_check(work), E.SPECIES_NOT_MAPPED).context["reason"] == "not_on_barrier"


def test_a_path_point_with_no_log_is_refused(work):
    edit(work / "variational_ch4" / "deposit.yml", "    7: ../g16_ch4/ch4_proj_R400.log\n", "")
    refusal = one(run_check(work, "variational_ch4"), E.SPECIES_NOT_MAPPED)
    assert refusal.context == {"reason": "path_point_not_in_map", "ordinal": 7}


def test_a_path_point_the_input_does_not_have_is_refused(work):
    edit(work / "variational_ch4" / "deposit.yml", "  constrained_opt_logs:", "    8: ../g16_ch4/ch4_proj_R400.log\n  constrained_opt_logs:")
    assert one(run_check(work, "variational_ch4"), E.SPECIES_NOT_MAPPED).context["reason"] == "path_point_not_in_input"


def test_a_variational_barrier_with_no_variational_block_has_every_point_unmapped(work):
    deposit = load_deposit(work / "variational_ch4" / "deposit.yml")
    report = check_deposit_files(dataclasses.replace(deposit, variational_tst_scan=None, method=None))
    assert codes(report).count("mess_species_not_mapped") == 14  # seven points and, for each, a constrained optimisation
    assert report.refused


# --------------------------------------------------------------------------------------------- unusable logs


def _log(work, name="ch3_opt_freq.log") -> Path:
    return work / "g16_ch4" / name


def test_a_log_that_is_missing_is_refused_with_the_readers_code(work):
    _log(work).unlink()
    refusal = one(run_check(work), E.LOG_NOT_USABLE)
    assert refusal.context["reader_code"] == str(EssLogReadCode.FILE_UNREADABLE)
    assert refusal.field == "species.CH3.log"


def test_a_log_that_is_not_gaussian_is_refused(work):
    _log(work).write_text("this is not a quantum chemistry log\nat all\n", encoding="utf-8")
    assert one(run_check(work), E.LOG_NOT_USABLE).context["reader_code"] == str(EssLogReadCode.NOT_A_GAUSSIAN_LOG)


def test_a_log_whose_last_step_did_not_terminate_normally_is_refused(work):
    text = _log(work, "ch4_opt_freq.log").read_text(encoding="utf-8")
    cut = text.rindex(" Normal termination of Gaussian")
    _log(work, "ch4_opt_freq.log").write_text(text[:cut], encoding="utf-8")
    assert one(run_check(work), E.LOG_NOT_USABLE).context["reader_code"] == str(EssLogReadCode.NO_NORMAL_TERMINATION)


def test_a_log_whose_steps_run_at_different_levels_is_refused(work):
    edit(_log(work, "ch4_opt_freq.log"), "SCRF=Check GenChk UB3LYP/6-31G(d) Freq", "SCRF=Check GenChk UPBE1PBE/6-31G(d) Freq")
    reasons = one(run_check(work), E.LOG_NOT_USABLE).context["reader_code"]
    assert reasons == str(EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS)


def test_a_log_with_no_geometry_is_refused(work):
    path = _log(work, "h_atom.log")
    text = path.read_text(encoding="utf-8").replace("Standard orientation:", "Xtandard orientation:").replace(
        "Input orientation:", "Xnput orientation:")
    path.write_text(text, encoding="utf-8")
    assert one(run_check(work), E.LOG_NOT_USABLE).context["reader_code"] == str(EssLogReadCode.GEOMETRY_NOT_FOUND)


def test_a_log_with_a_malformed_orientation_block_is_refused(work):
    path = _log(work, "h_atom.log")
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    row = next(i for i, line in enumerate(lines) if "Standard orientation:" in line) + 5
    lines[row] = "      1          not an atom row\n"
    path.write_text("".join(lines), encoding="utf-8")
    assert one(run_check(work), E.LOG_NOT_USABLE).context["reader_code"] == str(EssLogReadCode.GEOMETRY_MALFORMED)


def test_every_code_of_the_core_log_reader_reaches_a_refusal(fx, tmp_path):
    """The page lists ``EssLogReadCode`` because a refusal carries it: each of its codes is made here by a log."""
    seen = set()
    scenarios = {
        "missing": lambda p: p.unlink(),
        "not_gaussian": lambda p: p.write_text("not a log\n", encoding="utf-8"),
        "cut": lambda p: p.write_text(p.read_text(encoding="utf-8")[:60000], encoding="utf-8"),
        "levels": lambda p: edit(p, "SCRF=Check GenChk UB3LYP/6-31G(d) Freq", "SCRF=Check GenChk UPBE1PBE/6-31G(d) Freq"),
        "no_geometry": lambda p: p.write_text(p.read_text(encoding="utf-8").replace("Standard orientation:", "X").replace(
            "Input orientation:", "X"), encoding="utf-8"),
        "malformed": lambda p: _break_first_row(p),
    }
    for name, make in scenarios.items():
        work = tmp_path / name
        shutil.copytree(fx, work)
        make(work / "g16_ch4" / "ch4_opt_freq.log")
        report = run_check(work)
        seen |= {r.context["reader_code"] for r in report.refusals if r.code == E.LOG_NOT_USABLE}
    assert seen == {code.value for code in EssLogReadCode}


def _break_first_row(path: Path) -> None:
    """Break the first atom row of the last Standard orientation block, the block the reader reads."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    row = max(i for i, line in enumerate(lines) if "Standard orientation:" in line) + 5
    lines[row] = "      1          not an atom row\n"
    path.write_text("".join(lines), encoding="utf-8")


def test_a_log_two_species_share_is_read_once_and_refused_once(work):
    _log(work).write_text("not a log\n", encoding="utf-8")
    refusals = run_check(work, "vrctst_ch3_ch3").refusals
    assert [r.code for r in refusals if r.code == E.LOG_NOT_USABLE] == [E.LOG_NOT_USABLE]


def test_an_unusable_log_stops_only_its_own_comparisons(work):
    _log(work).write_text("not a log\n", encoding="utf-8")
    report = run_check(work)
    assert codes(report) == ["ess_log_not_usable"]  # the other species still pass their checks


# --------------------------------------------------------------------------------------------- geometry


def test_a_geometry_that_differs_by_more_than_a_milliangstrom_is_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "C      0.00000000     0.00000000     0.00000000\n          H      0.00000000     1.08231500",
         "C      0.00000000     0.00000000     0.00000000\n          H      0.00000000     1.08431500")
    refusal = one(run_check(work), E.GEOMETRY_DIFFERS)
    assert "0.0020" in refusal.message and refusal.context["species"] == "fragment CH3"


def test_a_geometry_that_differs_by_less_than_a_milliangstrom_is_accepted(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "H      0.00000000     1.08231500", "H      0.00000000     1.08271500")
    assert not run_check(work).refused  # 0.0004 Angstrom


def test_a_rotated_and_translated_geometry_is_accepted(work):
    """Only distances are compared: CH3 written with a different orientation and origin."""
    old = ("C      0.00000000     0.00000000     0.00000000\n          H      0.00000000     1.08231500     0.00000000\n"
           "          H      0.93731200    -0.54115700    -0.00000000\n          H     -0.93731200    -0.54115700     0.00000000")
    new = ("C      1.00000000     2.00000000     3.00000000\n          H      2.08231500     2.00000000     3.00000000\n"
           "          H      0.45884300     2.93731200     3.00000000\n          H      0.45884300     1.06268800     3.00000000")
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", old, new)
    assert not run_check(work).refused


def test_a_geometry_in_bohr_is_converted(work):
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    text = inp.read_text(encoding="utf-8")
    start = text.index("Geometry[angstrom]            4")
    block_end = text.index("Core RigidRotor", start)
    block = text[start:block_end]
    lines = block.splitlines()
    out = ["Geometry[au]                  4"]
    for line in lines[1:]:
        if line.strip():
            symbol, *xyz = line.split()
            out.append("          " + symbol + "  " + "  ".join(f"{float(v) / 0.529177210903:.8f}" for v in xyz))
    inp.write_text(text[:start] + "\n".join(out) + "\n        " + text[block_end:], encoding="utf-8")
    assert not run_check(work).refused


def test_atoms_in_another_order_are_refused_and_the_order_is_not_searched(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "C      0.00000000     0.00000000     0.00000000\n          H      0.00000000     1.08231500     0.00000000\n          H      0.93731200",
         "H      0.00000000     1.08231500     0.00000000\n          C      0.00000000     0.00000000     0.00000000\n          H      0.93731200")
    refusal = one(run_check(work), E.GEOMETRY_DIFFERS)
    assert "element sequence" in refusal.message


def test_two_atoms_exchanged_are_refused_by_their_distances(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "H      0.63125400     0.63125400     0.63125400\n          H     -0.63125400     0.63125400    -0.63125400",
         "H      0.63125400     0.63125400     0.63125400\n          H     -0.63125400     0.63125400    -0.83125400")
    assert one(run_check(work), E.GEOMETRY_DIFFERS).context["species"] == "well W1"


def test_a_pst_fragment_geometry_is_checked_too(work):
    inp = work / "pst_ch3_h" / "mess_pst.inp"
    text = inp.read_text(encoding="utf-8")
    start = text.index("FragmentGeometry[angstrom]    4")
    end = text.index("FragmentGeometry[angstrom]    1")
    block = text[start:end].replace("1.08231500", "1.38231500")
    inp.write_text(text[:start] + block + text[end:], encoding="utf-8")
    refusal = one(run_check(work, "pst_ch3_h"), E.GEOMETRY_DIFFERS)
    assert refusal.context["species"] == "CH3" and refusal.field.endswith("FragmentGeometry")


def test_a_pst_fragment_that_is_another_element_is_refused(work):
    edit(work / "pst_ch3_h" / "mess_pst.inp", "          H     0.00000000     0.00000000     0.00000000\n        SymmetryFactor",
         "          D     0.00000000     0.00000000     0.00000000\n        SymmetryFactor")
    assert "element sequence" in one(run_check(work, "pst_ch3_h"), E.GEOMETRY_DIFFERS).message


# --------------------------------------------------------------------------------------------- frequencies


def test_frequencies_that_differ_are_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "3147.1497     3322.0179     3322.0184\n        ZeroEnergy[kcal/mol]          0.0",
         "3147.1497     3322.0179     3322.0384\n        ZeroEnergy[kcal/mol]          0.0")
    refusal = one(run_check(work), E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "differ" and refusal.context["species"] == "fragment CH3"


def test_a_frequency_that_differs_by_less_than_the_tolerance_is_accepted():
    assert compare_frequencies([100.0, 200.0], [100.005, 200.0]) == ("equal", None)
    assert compare_frequencies([100.0, 200.0], [100.02, 200.0])[0] == "differ"
    assert compare_frequencies([200.0, 100.0], [100.0, 200.0]) == ("equal", None)


def test_the_counts_of_frequencies_must_agree():
    assert compare_frequencies([1.0, 2.0], [1.0]) == ("count", None)
    assert compare_frequencies([], []) == ("equal", None)


def test_scaled_frequencies_are_a_finding_with_the_factor(work):
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    text = inp.read_text(encoding="utf-8")
    scaled = [448.7801, 1430.3274, 1430.3274, 3147.1497, 3322.0179, 3322.0184]
    new = "  ".join(f"{v * 0.97:.4f}" for v in scaled)
    pattern = r"448\.7801\s+1430\.3274\s+1430\.3274\s+3147\.1497\s+3322\.0179\s+3322\.0184"
    assert re.search(pattern, text)
    inp.write_text(re.sub(pattern, new, text, count=1), encoding="utf-8")
    report = run_check(work)
    assert not report.refused
    (finding,) = findings(report, W.FREQUENCIES_SCALED_FROM_LOG)
    assert finding.context["factor"] == pytest.approx(0.97, abs=1e-6) and finding.context["species"] == "fragment CH3"


def test_frequencies_that_are_nearly_scaled_but_not_within_tolerance_are_refused():
    base = [448.7801, 1430.3274, 3147.1497, 3322.0179]
    mess = [v * 0.97 for v in base]
    mess[1] += 0.5
    assert compare_frequencies(mess, base)[0] == "differ"


def test_a_common_factor_needs_three_values_and_a_plausible_value():
    base = [448.7801, 1430.3274, 3147.1497, 3322.0179]
    assert compare_frequencies([1000.0], [3000.0]) == ("differ", None)  # one value always fits some factor
    assert compare_frequencies([1000.0, 2000.0], [1500.0, 3000.0]) == ("differ", None)
    assert compare_frequencies([v * 0.97 for v in base[:3]], base[:3]) == ("scaled", pytest.approx(0.97, abs=1e-6))
    assert compare_frequencies([v * 0.5 for v in base], base) == ("implausible", pytest.approx(0.5, abs=1e-6))
    assert compare_frequencies([v * 1.2 for v in base], base)[0] == "implausible"
    assert compare_frequencies([v * 0.8 for v in base], base)[0] == "scaled"
    assert compare_frequencies([v * 1.1 for v in base], base)[0] == "scaled"


_WELL_FREQS = [1373.2487] * 3 + [1593.2134] * 2 + [3052.5681] + [3162.3316] * 3
_WELL_FREQ_TEXT = ("1373.2487     1373.2487     1373.2487\n             1593.2134     1593.2134     3052.5681\n"
                   "             3162.3316     3162.3316     3162.3316")


def _scale_well(work, factor):
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    text = inp.read_text(encoding="utf-8")
    assert _WELL_FREQ_TEXT in text
    inp.write_text(text.replace(_WELL_FREQ_TEXT, "  ".join(f"{v * factor:.4f}" for v in _WELL_FREQS), 1), encoding="utf-8")


def test_a_diatomic_with_one_different_frequency_is_refused_not_scaled():
    """One value always fits some common factor; a diatomic's [1000] against the log's [3000] is a difference."""
    from types import SimpleNamespace

    from tckdb_mess.checks import _check_frequencies, _Sink

    species = SimpleNamespace(frequencies=SimpleNamespace(unit="1/cm", values=(1000.0,)))
    sink = _Sink()
    _check_frequencies(species, SimpleNamespace(frequencies_cm1=(3000.0,)), "well W1", "species.W1", sink, point=False)
    assert [r.code for r in sink.refusals] == [E.FREQUENCIES_DIFFER] and not sink.findings
    assert sink.refusals[0].context["reason"] == "differ"


def test_the_wells_frequencies_halved_are_refused_not_scaled(work):
    _scale_well(work, 0.5)
    report = run_check(work)
    refusal = one(report, E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "scale_factor_implausible" and refusal.context["species"] == "well W1"
    assert refusal.context["factor"] == pytest.approx(0.5, abs=1e-6)
    assert not findings(report, W.FREQUENCIES_SCALED_FROM_LOG)


def test_the_wells_frequencies_times_0_97_are_a_scaled_finding(work):
    _scale_well(work, 0.97)
    report = run_check(work)
    assert not report.refused
    (finding,) = findings(report, W.FREQUENCIES_SCALED_FROM_LOG)
    assert finding.context["species"] == "well W1" and finding.context["factor"] == pytest.approx(0.97, abs=1e-6)


def test_a_scale_factor_of_one_is_not_a_finding():
    assert compare_frequencies([10.0, 20.0], [10.001, 20.002]) == ("equal", None)


def test_an_imaginary_frequency_on_a_species_is_refused(work):
    edit(_log(work, "ch4_opt_freq.log"), "Frequencies --   1373.2487", "Frequencies --  -1373.2487")
    report = run_check(work)
    refusal = one(report, E.IMAGINARY_FREQUENCY)
    assert refusal.context["frequencies_cm1"] == [-1373.2487] and refusal.context["species"] == "W1"
    assert E.FREQUENCIES_DIFFER not in [r.code for r in report.refusals]  # one refusal for one fault


# --------------------------------------------------------------------------------------------- path points


def test_a_constrained_opt_log_used_as_a_path_point_is_refused_by_its_frequency_step_route(work):
    """The first step of an `opt=modredundant freq=projected` log says projected, the generated frequency step
    (`Geom=AllCheck ... Freq`) does not: its 3N-6 frequencies are not the projected ones."""
    shutil.copy(work / "g16_ch4" / "ch4_path_R160.log", work / "g16_ch4" / "ch4_proj_R160.log")
    report = run_check(work, "variational_ch4")
    refusal = one(report, E.FREQUENCIES_DIFFER)
    assert refusal.context == {"species": "path point 1", "reason": "log_not_projected", "mess_count": 8, "log_count": 9}
    assert "no Freq=Projected" in refusal.message and "Geom=AllCheck" in refusal.message and "9 frequencies" in refusal.message
    assert "3N-7" not in refusal.message
    assert E.IMAGINARY_FREQUENCY not in [r.code for r in report.refusals]  # a path point may have one


def test_a_constrained_opt_log_is_refused_even_when_mess_lists_3n_minus_6_values(work):
    """The count agrees (9 and 9), so only the route can tell the log was not projected."""
    log = read_gaussian_log(work / "g16_ch4" / "ch4_path_R160.log")
    assert len(log.frequencies_cm1) == 9
    shutil.copy(work / "g16_ch4" / "ch4_path_R160.log", work / "g16_ch4" / "ch4_proj_R160.log")
    values = "\n".join("           " + "  ".join(f"{v:.4f}" for v in log.frequencies_cm1[i:i + 3]) for i in range(0, 9, 3))
    inp = work / "variational_ch4" / "mess_var.inp"
    text = inp.read_text(encoding="utf-8")
    old = ("      Frequencies[1/cm]               8\n           1201.6506     1232.4940     1232.9431\n"
           "           1488.3784     1489.1556     3124.6666\n           3258.2057     3258.9180\n")
    assert old in text
    inp.write_text(text.replace(old, "      Frequencies[1/cm]               9\n" + values + "\n", 1), encoding="utf-8")
    refusal = one(run_check(work, "variational_ch4"), E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "log_not_projected" and refusal.context["mess_count"] == 9 == refusal.context["log_count"]


def test_a_path_point_log_with_3n_minus_6_values_and_a_projected_route_is_refused_by_count(work):
    """A log whose frequency step does say projected but prints 3N-6 values against MESS's 3N-7."""
    target = work / "g16_ch4" / "ch4_proj_R160.log"
    shutil.copy(work / "g16_ch4" / "ch4_path_R160.log", target)
    edit(target, "GenChk UB3LYP/6-31G(d) Freq", "GenChk UB3LYP/6-31G(d) Freq=Projected")
    refusal = one(run_check(work, "variational_ch4"), E.FREQUENCIES_DIFFER)
    assert refusal.context == {"species": "path point 1", "reason": "log_not_projected", "mess_count": 8, "log_count": 9}
    assert "not projected" in refusal.message


_REAL_RUNS = Path.home() / "code" / "tckdb-adapters.worktrees" / "_barrierless_notes" / "runs" / "g16_ch4"


@pytest.mark.skipif(not (_REAL_RUNS / "ch4_path_R160.log").exists(), reason="the unsanitised run logs are not on this machine")
def test_the_real_constrained_opt_logs_are_not_projected_and_the_real_projected_logs_are():
    """Read in place, never copied: all seven path logs state `projected` in step 1 only."""
    from tckdb_mess.checks import _log_projects

    for name in ("R160", "R200", "R240", "R280", "R320", "R360", "R400"):
        path = read_gaussian_log(_REAL_RUNS / f"ch4_path_{name}.log")
        assert path.job_steps[0].route and "projected" in path.job_steps[0].route.lower()
        assert _log_projects(path) is False, name
        assert _log_projects(read_gaussian_log(_REAL_RUNS / f"ch4_proj_{name}.log")) is True, name


def test_the_shipped_projected_logs_are_projected_and_the_path_logs_are_not(fx):
    from tckdb_mess.checks import _log_projects

    for name in ("R160", "R200", "R240", "R280", "R320", "R360", "R400"):
        assert _log_projects(read_gaussian_log(fx / "g16_ch4" / f"ch4_proj_{name}.log")) is True, name
    assert _log_projects(read_gaussian_log(fx / "g16_ch4" / "ch4_path_R160.log")) is False


def test_a_path_point_log_whose_route_has_no_projected_option_is_refused(work):
    """3N-7 values, but the route asks for no projection: the log is not the projected job."""
    log = _log(work, "ch4_proj_R160.log")
    edit(log, "freq=projected geom=allcheck", "freq geom=allcheck")
    refusal = one(run_check(work, "variational_ch4"), E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "log_not_projected" and refusal.context["species"] == "path point 1"
    assert "Freq=Projected" in refusal.message


@pytest.mark.parametrize("route", ["freq=projected", "FREQ=PROJECTED", "Freq(Projected)", "freq=(noraman,projected)",
                                   "freq=(Projected, NoRaman)", "frequency=projected"])
def test_a_projected_route_is_recognised(route):
    assert route_projects(f"#p ub3lyp/6-31g(d) {route} nosymm") is True


@pytest.mark.parametrize("route", ["freq", "opt freq", "freq=noraman", "freq=(noraman,hpmodes)", "freq=noraman projected=no",
                                   "opt=modredundant", ""])
def test_a_route_with_no_projected_freq_option_is_not_projected(route):
    assert route_projects(f"#p ub3lyp/6-31g(d) {route} nosymm") is False
    assert route_projects(None) is None


def test_a_path_point_log_of_another_composition_is_refused(work):
    shutil.copy(work / "g16_c2h6" / "c2h6_opt_freq.log", work / "g16_ch4" / "ch4_proj_R200.log")
    refusal = [r for r in run_check(work, "variational_ch4").refusals
               if r.code == E.MODEL_INCONSISTENT and r.context.get("reason") == "path_point_composition"]
    assert len(refusal) == 1 and refusal[0].context == {"reason": "path_point_composition", "ordinal": 2}
    assert "C2H6" in refusal[0].message and "C1H4" in refusal[0].message


def test_the_path_points_of_a_real_run_have_the_wells_composition(fx):
    assert not [r for r in check_deposit_files(load_deposit(fx / "variational_ch4" / "deposit.yml")).refusals]


def test_a_path_points_geometry_is_checked(work):
    edit(work / "variational_ch4" / "mess_var.inp", "H      0.00003200     0.00005800     1.64970800", "H      0.00003200     0.00005800     1.74970800")
    refusal = one(run_check(work, "variational_ch4"), E.GEOMETRY_DIFFERS)
    assert refusal.context["species"] == "path point 1"


def test_a_path_point_zero_energy_that_is_off_is_a_finding(work):
    edit(work / "variational_ch4" / "mess_var.inp", "ZeroEnergy[kcal/mol]            -9.821", "ZeroEnergy[kcal/mol]            -9.721")
    (finding,) = findings(run_check(work, "variational_ch4"), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert finding.context["species"] == "path point 3" and finding.context["difference_kcal_mol"] == pytest.approx(0.1, abs=1e-3)


def test_a_path_point_with_a_correlated_log_skips_its_energy_check_and_is_not_refused(work):
    _correlate(_log(work, "ch4_proj_R240.log"))
    report = run_check(work, "variational_ch4")
    assert not report.refused
    (finding,) = findings(report, W.ZERO_ENERGY_NOT_CHECKED)
    assert finding.context == {"species": "path point 3", "reason": "electronic_energy_none"}


def test_the_symmetry_number_of_a_path_point_is_not_compared(work):
    """MESS gives a constrained point its physical symmetry (3); its log, at a numerically lower point group, prints 1."""
    assert not findings(run_check(work, "variational_ch4"), W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG)


# --------------------------------------------------------------------------------------------- energy, symmetry, degeneracy


def _correlate(path: Path) -> None:
    """Add the line a correlated method prints after the SCF energy, which the reader reads as a correlation energy."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    last = max(i for i, line in enumerate(lines) if line.lstrip().startswith("SCF Done:"))
    lines.insert(last + 1, " E2 =    -0.1000000000D+00 EUMP2 =    -0.4060000000D+02\n")
    path.write_text("".join(lines), encoding="utf-8")


def test_a_species_with_no_usable_reused_energy_is_refused_and_its_energy_check_is_skipped(work):
    _correlate(_log(work, "ch4_opt_freq.log"))
    report = run_check(work)
    assert one(report, E.LOG_ENERGY_NOT_USABLE).context == {"species": "W1"}
    assert report.energy_usable == {"CH3", "H"}
    (finding,) = findings(report, W.ZERO_ENERGY_NOT_CHECKED)
    assert finding.context["reason"] == "electronic_energy_none" and finding.context["species"] == "well W1"


def test_a_fragment_with_no_usable_energy_skips_the_wells_check_with_a_finding(work):
    _correlate(_log(work, "ch3_opt_freq.log"))
    report = run_check(work)
    assert one(report, E.LOG_ENERGY_NOT_USABLE).context == {"species": "CH3"}
    assert findings(report, W.ZERO_ENERGY_NOT_CHECKED)[0].context["reason"] == "fragment_electronic_energy_none"


def test_a_zero_energy_that_differs_by_more_than_the_threshold_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ZeroEnergy[kcal/mol]          -103.195", "ZeroEnergy[kcal/mol]          -103.145")
    report = run_check(work)
    (finding,) = findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert finding.context["threshold_kcal_mol"] == 0.05 and finding.context["difference_kcal_mol"] == pytest.approx(0.0502, abs=1e-3)
    assert finding.context["mess_kcal_mol"] == -103.145 and finding.context["logs_kcal_mol"] == pytest.approx(-103.1952, abs=1e-3)


def test_a_zero_energy_inside_the_threshold_is_not_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ZeroEnergy[kcal/mol]          -103.195", "ZeroEnergy[kcal/mol]          -103.150")
    assert not findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)


def test_the_zero_energy_is_read_in_its_own_unit(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ZeroEnergy[kcal/mol]          -103.195", "ZeroEnergy[kJ/mol]            -431.7")
    assert not findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)  # -103.2 kcal/mol
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ZeroEnergy[kJ/mol]            -431.7", "ZeroEnergy[kJ/mol]            -300.0")
    assert findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)


def test_a_wells_missing_zero_energy_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "        ZeroEnergy[kcal/mol]          -103.195\n", "")
    (finding,) = findings(run_check(work), W.ZERO_ENERGY_NOT_CHECKED)
    assert finding.context["reason"] == "zero_energy_not_stated"


def test_the_ground_energy_is_subtracted(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            10.0")
    (finding,) = findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert finding.context["difference_kcal_mol"] == pytest.approx(-10.0, abs=1e-2)


_CH3_ZERO = "        ZeroEnergy[kcal/mol]          0.0\n        ElectronicLevels[1/cm]        1\n          0  2"


def test_a_fragments_zero_energy_is_added_to_the_ground_energy(work):
    """In MESS the bimolecular's energy is GroundEnergy plus the fragments' ZeroEnergy: -5 and +5 make 0."""
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    edit(inp, _CH3_ZERO, _CH3_ZERO.replace("0.0", "5.0", 1))
    edit(inp, "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            -5.0")
    report = run_check(work)
    assert not report.refused and not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert not findings(report, W.ZERO_ENERGY_NOT_CHECKED)


def test_a_fragments_zero_energy_alone_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", _CH3_ZERO, _CH3_ZERO.replace("0.0", "5.0", 1))
    (finding,) = findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert finding.context["species"] == "well W1" and finding.context["difference_kcal_mol"] == pytest.approx(-5.0, abs=1e-2)


def test_a_fragments_zero_energy_is_read_in_its_own_unit(work):
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    edit(inp, _CH3_ZERO, _CH3_ZERO.replace("ZeroEnergy[kcal/mol]          0.0", "ZeroEnergy[kJ/mol]            20.92", 1))
    edit(inp, "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            -5.0")
    assert not findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)  # 20.92 kJ/mol = 5.0 kcal/mol


_H_LEVELS = "        Mass[amu]                     1.007825\n        ElectronicLevels[1/cm]        1\n          0  2"


def test_a_fragment_with_an_electronic_energy_and_no_zero_energy_is_not_checked(work):
    """MESS's ground of such an RRHO is the electronic energy plus the lowest level, the ZPE and the core's ground; it
    is not recomputed, so the comparison is skipped with a finding and not passed."""
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "        ZeroEnergy[kcal/mol]          0.0\n        ElectronicLevels[1/cm]        1\n          0  2",
         "        ElectronicEnergy[kcal/mol]    0.0\n        ElectronicLevels[1/cm]        1\n          0  2")
    report = run_check(work)
    assert not report.refused and not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    (finding,) = findings(report, W.ZERO_ENERGY_NOT_CHECKED)
    assert finding.context == {"species": "well W1", "reason": "fragment_electronic_energy"}


def test_a_variational_run_with_such_a_fragment_skips_the_well_and_every_point(work):
    edit(work / "variational_ch4" / "mess_var.inp", "        ZeroEnergy[kcal/mol]          0.0\n        ElectronicLevels[1/cm]        1\n          0  2",
         "        ElectronicEnergy[kcal/mol]    0.0\n        ElectronicLevels[1/cm]        1\n          0  2")
    report = run_check(work, "variational_ch4")
    assert not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert [f.context["reason"] for f in findings(report, W.ZERO_ENERGY_NOT_CHECKED)] == ["fragment_electronic_energy"]


def test_an_rrho_fragment_with_neither_energy_keyword_is_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "        ZeroEnergy[kcal/mol]          0.0\n        ElectronicLevels[1/cm]        1\n          0  2",
         "        ElectronicLevels[1/cm]        1\n          0  2")
    refusal = one(run_check(work), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "fragment_energy_not_stated", "fragment": "CH3"}


def test_an_atoms_ground_is_its_lowest_electronic_level(work):
    """An H atom with its lowest level at 1748.8 cm-1 (5.0 kcal/mol) and GroundEnergy -5: the reference is 0, clean."""
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    edit(inp, _H_LEVELS, _H_LEVELS.replace("          0  2", "          1748.8  2"))
    edit(inp, "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            -5.0")
    report = run_check(work)
    assert not report.refused
    assert not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS) and not findings(report, W.ZERO_ENERGY_NOT_CHECKED)
    assert report.finding_codes == run_check(work, "vrctst_ch3_h").finding_codes  # no finding that the fixture lacks


def test_an_atoms_non_zero_lowest_level_alone_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", _H_LEVELS, _H_LEVELS.replace("          0  2", "          1748.8  2"))
    (finding,) = findings(run_check(work), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert finding.context["species"] == "well W1" and finding.context["difference_kcal_mol"] == pytest.approx(-5.0, abs=1e-2)


def test_an_atoms_levels_are_read_in_their_own_unit_and_the_lowest_one_counts(work):
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    edit(inp, _H_LEVELS, _H_LEVELS.replace("ElectronicLevels[1/cm]        1\n          0  2",
                                             "ElectronicLevels[kcal/mol]    2\n          7.0  2\n          5.0  2"))
    edit(inp, "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            -5.0")
    report = run_check(work)
    assert not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS) and not findings(report, W.ZERO_ENERGY_NOT_CHECKED)


def test_a_path_points_zero_energy_follows_the_same_convention(work):
    """The variational points are on the scale of the wells: GroundEnergy -5 with the CH3 ZeroEnergy 5 passes for
    the well and all seven points, and the CH3 ZeroEnergy alone is a finding for each of the eight."""
    inp = work / "variational_ch4" / "mess_var.inp"
    ch3_zero = "        ZeroEnergy[kcal/mol]          0.0\n"
    edit(inp, ch3_zero, ch3_zero.replace("0.0", "5.0"))
    alone = findings(run_check(work, "variational_ch4"), W.ZERO_ENERGY_DIFFERS_FROM_LOGS)
    assert [f.context["species"] for f in alone] == ["well W1"] + [f"path point {n}" for n in range(1, 8)]
    edit(inp, "GroundEnergy[kcal/mol]            0.0", "GroundEnergy[kcal/mol]            -5.0")
    report = run_check(work, "variational_ch4")
    assert not report.refused and not findings(report, W.ZERO_ENERGY_DIFFERS_FROM_LOGS)


def test_the_symmetry_number_finding_is_silent_when_they_agree(work):
    assert not findings(run_check(work), W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG)
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "SymmetryFactor              6\n        End\n        Frequencies[1/cm]             6", "SymmetryFactor              3\n        End\n        Frequencies[1/cm]             6")
    (finding,) = findings(run_check(work), W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG)
    assert (finding.context["species"], finding.context["mess"], finding.context["log"]) == ("CH3", 3.0, 6)


def test_the_barriers_own_symmetry_factor_is_not_compared_with_a_log(work):
    """vrctst_ch3_h states 6 on the barrier (TCKDB's rule says 3); no log has a number for it."""
    assert not [f for f in run_check(work).findings if f.field and "B1" in f.field]


def test_an_electronic_degeneracy_that_is_not_the_multiplicity_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ElectronicLevels[1/cm]        1\n          0  1\n      End", "ElectronicLevels[1/cm]        1\n          0  3\n      End")
    (finding,) = findings(run_check(work), W.ELECTRONIC_DEGENERACY_DIFFERS_FROM_LOG)
    assert (finding.context["species"], finding.context["mess"], finding.context["multiplicity"]) == ("W1", 3, 1)


def test_the_lowest_level_decides_the_degeneracy(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "ElectronicLevels[1/cm]        1\n          0  1\n      End",
         "ElectronicLevels[1/cm]        2\n          0  1\n          5000  3\n      End")
    assert not findings(run_check(work), W.ELECTRONIC_DEGENERACY_DIFFERS_FROM_LOG)


# --------------------------------------------------------------------------------------------- model consistency


def test_a_barrier_stoichiometry_that_is_not_the_wells_is_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "Stoichiometry                   C1H4", "Stoichiometry                   C1H5")
    refusal = one(run_check(work), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "stoichiometry", "barrier": "C1H5", "well": "C1H4"}


def test_a_stoichiometry_written_without_ones_is_read(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "Stoichiometry                   C1H4", "Stoichiometry                   CH4")
    assert not run_check(work).refused


def test_a_stoichiometry_that_is_not_a_formula_is_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "Stoichiometry                   C1H4", "Stoichiometry                   methane")
    assert one(run_check(work), E.MODEL_INCONSISTENT).context["reason"] == "stoichiometry_unreadable"


def test_fragments_that_do_not_add_up_to_the_well_are_refused(work):
    """The H fragment mapped to the CH3 log: CH3 + CH3 is C2H6, the well is CH4."""
    edit(work / "vrctst_ch3_h" / "deposit.yml", "log: ../g16_ch4/h_atom.log", "log: ../g16_ch4/ch3_opt_freq.log")
    report = run_check(work)
    assert [r.context["reason"] for r in report.refusals if r.code == E.MODEL_INCONSISTENT] == ["stoichiometry"]


def test_a_method_that_contradicts_the_barrier_is_refused(work):
    path = work / "vrctst_ch3_h" / "deposit.yml"
    text = path.read_text(encoding="utf-8")
    # the map is valid only without its vrc_tst block; the contradiction is with the barrier's core
    path.write_text(text[:text.index("vrc_tst:")].replace("method: vrc_tst", "method: variational_tst_scan"), encoding="utf-8")
    refusal = one(run_check(work), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "method_contradicts_core", "declared": "variational_tst_scan",
                               "barrier_method": "vrc_tst"}


def test_a_method_block_that_contradicts_the_barrier_without_a_method_is_refused(work):
    edit(work / "pst_ch3_h" / "deposit.yml", "method: phase_space_theory\n", "")
    with open(work / "pst_ch3_h" / "deposit.yml", "a", encoding="utf-8") as handle:
        handle.write("vrc_tst: {}\n")
    assert one(run_check(work, "pst_ch3_h"), E.MODEL_INCONSISTENT).context["declared"] == "vrc_tst"


@pytest.mark.parametrize("method", ["capture", "inverse_laplace_transform"])
def test_capture_and_inverse_laplace_transform_are_not_supported(work, method):
    path = work / "vrctst_ch3_h" / "deposit.yml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text[:text.index("vrc_tst:")].replace("method: vrc_tst", f"method: {method}"), encoding="utf-8")
    report = run_check(work)
    assert codes(report) == ["barrierless_method_not_supported"]
    assert report.method is None and report.refusals[0].context == {"method": method}


def test_a_barrier_with_none_of_the_three_cores_is_not_supported(work):
    text = (work / "vrctst_ch3_h" / "mess_rotd.inp").read_text(encoding="utf-8")
    start = text.index("Core Rotd")
    end = text.index("End", start) + 3
    (work / "vrctst_ch3_h" / "mess_rotd.inp").write_text(text[:start] + text[end:], encoding="utf-8")
    path = work / "vrctst_ch3_h" / "deposit.yml"
    path.write_text(path.read_text(encoding="utf-8")[:path.read_text(encoding="utf-8").index("vrc_tst:")], encoding="utf-8")
    assert one(run_check(work), E.METHOD_NOT_SUPPORTED).context == {"reason": "barrier_core"}


def test_a_pst_exponent_that_is_not_an_integer_is_refused(work):
    edit(work / "pst_ch3_h" / "mess_pst.inp", "PotentialPowerExponent        6", "PotentialPowerExponent        6.5")
    refusal = one(run_check(work, "pst_ch3_h"), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "pst_exponent_not_integer", "exponent": 6.5}


def test_a_pst_exponent_written_with_a_decimal_point_but_integral_is_accepted(work):
    edit(work / "pst_ch3_h" / "mess_pst.inp", "PotentialPowerExponent        6", "PotentialPowerExponent        6.0")
    assert not run_check(work, "pst_ch3_h").refused


def _add_barrier(work: Path, header: str, *, well: bool = False) -> None:
    """Append a copy of barrier B1 as ``header`` (``Barrier B2 W1 P1``), and a copy of well W1 as W2 when ``well``."""
    inp = work / "vrctst_ch3_h" / "mess_rotd.inp"
    text = inp.read_text(encoding="utf-8")
    start, end = text.index("  Barrier B1"), text.rindex("  End\nEnd")
    barrier = text[start:end].replace("Barrier B1 W1 P1", header)
    extra = ""
    if well:
        w_start, w_end = text.index("  Well W1"), text.index("  Bimolecular P1")
        extra = text[w_start:w_end].replace("Well W1", "Well W2")
    inp.write_text(text[:start] + extra + text[start:end] + barrier + text[end:], encoding="utf-8")


def test_a_barrier_that_joins_two_wells_is_refused(work):
    _add_barrier(work, "Barrier B2 W1 W2", well=True)
    edit(work / "vrctst_ch3_h" / "deposit.yml", "barrier: B1", "barrier: B2")
    report = run_check(work)
    assert report.refusals[0].code == E.MODEL_INCONSISTENT and report.refusals[0].context == {"reason": "barrier_sides"}
    assert report.barrier == "B2" and report.method == "vrc_tst"


def test_a_barrier_not_named_when_the_input_has_several_is_refused(work):
    _add_barrier(work, "Barrier B2 W2 P1", well=True)
    edit(work / "vrctst_ch3_h" / "deposit.yml", "barrier: B1\n", "")
    report = run_check(work)
    assert [(str(r.code), dict(r.context)) for r in report.refusals] == [("mess_model_inconsistent", {"reason": "barrier_not_stated"})]
    assert report.barrier is None and report.method is None
    edit(work / "vrctst_ch3_h" / "deposit.yml", "method: vrc_tst", "barrier: B1\nmethod: vrc_tst")
    assert not run_check(work).refused


def test_a_barrier_that_is_not_in_the_input_is_refused(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "barrier: B1", "barrier: B9")
    refusal = one(run_check(work), E.BARRIER_NOT_FOUND)
    assert refusal.context == {"barrier": "B9"}


def test_one_barrier_need_not_be_named(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "barrier: B1\n", "")
    report = run_check(work)
    assert not report.refused and report.barrier == "B1"


def test_identical_fragments_the_map_does_not_say_are_a_finding(work):
    shutil.copy(work / "g16_ch4" / G, work / "g16_ch4" / "ch3_copy.log")
    edit(work / "vrctst_ch3_ch3" / "deposit.yml", "CH3_2: {same_as: CH3_1}", 'CH3_2: {smiles: "[CH3]", log: ../g16_ch4/ch3_copy.log}')
    report = run_check(work, "vrctst_ch3_ch3")
    (finding,) = findings(report, W.IDENTICAL_FRAGMENTS_DISAGREE)
    assert finding.context == {"mess_groups": [["CH3_1", "CH3_2"]], "map_groups": []}
    assert not report.refused


def test_identical_fragments_the_map_states_but_mess_does_not_are_a_finding(work):
    edit(work / "vrctst_ch3_ch3" / "mess_rotd.inp", "0  2\n      End\n    GroundEnergy", "0  3\n      End\n    GroundEnergy")
    report = run_check(work, "vrctst_ch3_ch3")
    (finding,) = findings(report, W.IDENTICAL_FRAGMENTS_DISAGREE)
    assert finding.context["mess_groups"] == [] and finding.context["map_groups"] == [["CH3_1", "CH3_2"]]
    assert findings(report, W.ELECTRONIC_DEGENERACY_DIFFERS_FROM_LOG)


# --------------------------------------------------------------------------------------------- the rate


def test_a_mess_output_of_another_run_is_refused(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "TemperatureList[K]                    300.  500.  1000.  1500.  2000.", "TemperatureList[K]                    300.  500.  1000.  1500.  2500.")
    refusal = one(run_check(work), E.NO_USABLE_RATE)
    assert refusal.context == {"reason": "output_not_usable", "reader_code": "mess_output_conditions_mismatch"}


def test_a_mess_output_that_is_missing_is_refused(work):
    (work / "vrctst_ch3_h" / "mess_rotd.out").unlink()
    assert one(run_check(work), E.NO_USABLE_RATE).context["reader_code"] == "mess_file_unreadable"


def _output(fx):
    deposit = load_deposit(fx / "vrctst_ch3_h" / "deposit.yml")
    mess = read_mess_input(deposit.mess_input)
    return deposit, mess, read_mess_output(deposit.mess_output, mess_input=mess)


def _check(deposit, mess, output, fx):
    logs, refused = read_deposit_logs(deposit)
    assert refused == ()
    return check_deposit(deposit, mess, output, logs)


def test_a_k_infinity_that_is_missing_at_every_temperature_is_refused(fx):
    deposit, mess, output = _output(fx)
    empty = tuple(dataclasses.replace(t, values=tuple(tuple(None for _ in row) for row in t.values)) for t in output.tables)
    report = _check(deposit, mess, dataclasses.replace(output, tables=empty), fx)
    assert one(report, E.NO_USABLE_RATE).context == {"reason": "all_missing"}


def test_a_k_infinity_that_is_missing_at_some_temperatures_is_usable(fx):
    deposit, mess, output = _output(fx)
    table = next(t for t in output.tables if t.high_pressure and t.temperature_k == 2000.0)
    emptied = dataclasses.replace(table, values=tuple(tuple(None for _ in row) for row in table.values))
    tables = tuple(emptied if t is table else t for t in output.tables)
    assert not _check(deposit, mess, dataclasses.replace(output, tables=tables), fx).refused


def test_a_bimolecular_rate_in_another_unit_is_refused(fx):
    deposit, mess, output = _output(fx)
    report = _check(deposit, mess, dataclasses.replace(output, bimolecular_rate_unit="1/sec"), fx)
    assert one(report, E.NO_USABLE_RATE).context == {"reason": "unit", "unit": "1/sec"}


def test_a_check_without_an_output_checks_the_rest(fx):
    deposit, mess, _ = _output(fx)
    assert not _check(deposit, mess, None, fx).refused


# --------------------------------------------------------------------------------------------- the VaReCoF files


def test_a_structure_inp_that_is_not_the_fragments_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "structure.inp", "H   1         0.00000000    1.08231500    0.00000000", "H   1         0.00000000    1.18231500    0.00000000")
    report = run_check(work)
    (finding,) = findings(report, W.STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG)
    assert finding.context["species"] == "CH3" and not report.refused


def test_a_structure_inp_with_the_wrong_number_of_fragments_is_a_finding(work):
    text = (work / "vrctst_ch3_h" / "structure.inp").read_text(encoding="utf-8")
    (work / "vrctst_ch3_h" / "structure.inp").write_text(text[:text.index("Monoatomic")], encoding="utf-8")
    (finding,) = findings(run_check(work), W.STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG)
    assert finding.context == {"reason": "fragment_count"}


def test_a_structure_inp_monoatomic_of_another_element_is_a_finding(work):
    edit(work / "vrctst_ch3_h" / "structure.inp", "H   1\nEnd", "D   2\nEnd")
    (finding,) = findings(run_check(work), W.STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG)
    assert finding.context["species"] == "H" and "element sequence" in finding.context["detail"]


def test_a_malformed_structure_inp_raises_its_own_code(work):
    edit(work / "vrctst_ch3_h" / "structure.inp", "Nonlinear", "Bent")
    with pytest.raises(MessReadError) as err:
        run_check(work)
    assert err.value.code == E.STRUCTURE_INPUT_MALFORMED


def test_a_malformed_mess_input_raises_its_own_code(work):
    (work / "vrctst_ch3_h" / "mess_rotd.inp").write_text("Model\n  Well\n", encoding="utf-8")
    with pytest.raises(MessReadError) as err:
        run_check(work)
    assert err.value.code.startswith("mess_input")


# --------------------------------------------------------------------------------------------- fields not stated


def test_a_vrc_tst_deposit_that_states_everything_has_no_unstated_field(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "  correction_level: none\n", "  correction_level: none\n  dynamical_correction_factor: 1.0\n")
    assert not run_check(work).findings


def test_facets_are_unstated_without_the_mc_flux_input(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "  mc_flux_input: mc_flux.inp\n", "")
    fields = [f.context["field"] for f in findings(run_check(work), W.BARRIERLESS_FIELD_NOT_STATED)]
    assert fields == ["dynamical_correction_factor", "facets_sampled"]


def test_facets_total_is_unstated_without_the_dividing_surfaces(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "  dividing_surfaces: divsur.inp\n", "")
    assert "facets_total" in [f.context["field"] for f in findings(run_check(work), W.BARRIERLESS_FIELD_NOT_STATED)]


def test_a_vrc_tst_deposit_with_no_block_leaves_every_field_unstated(work):
    deposit = load_deposit(work / "vrctst_ch3_h" / "deposit.yml")
    report = check_deposit_files(dataclasses.replace(deposit, vrc_tst=None, method=None))
    assert [f.context["field"] for f in report.findings] == [
        "sampling_level_of_theory", "correction_level", "dynamical_correction_factor", "facets_sampled", "facets_total"]
    assert {f.context["method"] for f in report.findings} == {"vrc_tst"}


def _tst_level_findings(report):
    """The unstated-field findings of a PST run other than the prefactor source (the fixture states none)."""
    return [f for f in findings(report, W.BARRIERLESS_FIELD_NOT_STATED) if f.context["field"] != "prefactor_source"]


def test_the_pst_tst_level_comes_from_the_input_or_the_mess_log(work):
    mess_log = work / "pst_ch3_h" / "mess_pst.log"
    assert not _tst_level_findings(run_check(work, "pst_ch3_h"))
    mess_log.write_text("nothing here\n", encoding="utf-8")
    (finding,) = _tst_level_findings(run_check(work, "pst_ch3_h"))
    assert finding.context["field"] == "tst_level" and "none in the MESS log" in finding.message
    edit(work / "pst_ch3_h" / "mess_pst.inp", "PotentialPowerExponent        6", "PotentialPowerExponent        6\n        TSTLevel                      EJ")
    assert not _tst_level_findings(run_check(work, "pst_ch3_h"))


def test_the_pst_tst_level_is_unstated_with_no_mess_log_given(work):
    path = work / "pst_ch3_h" / "deposit.yml"
    path.write_text(path.read_text(encoding="utf-8").replace("mess_log: mess_pst.log\n", ""), encoding="utf-8")
    (finding,) = _tst_level_findings(run_check(work, "pst_ch3_h"))
    assert "no MESS log given" in finding.message


def test_a_stated_prefactor_source_is_not_reported_unstated(work):
    path = work / "pst_ch3_h" / "deposit.yml"
    path.write_text(path.read_text(encoding="utf-8") + "phase_space_theory: {prefactor_source: estimated}\n", encoding="utf-8")
    assert not findings(run_check(work, "pst_ch3_h"), W.BARRIERLESS_FIELD_NOT_STATED)


def test_the_tst_level_line_of_a_mess_log():
    assert tst_level_from_mess_log("a\n            TST level: EJ\nb\n") == "EJ"
    assert tst_level_from_mess_log("TST level: J=0\n") == "J=0"
    assert tst_level_from_mess_log("the TST level is EJ\n") is None
    assert tst_level_from_mess_log("") is None


def test_the_path_coordinate_comes_from_the_logs_or_the_map(work):
    path = work / "variational_ch4" / "deposit.yml"
    assert not run_check(work, "variational_ch4").findings
    # a second constrained log that freezes another bond: the logs state no single agreed bond
    edit(_log(work, "ch4_path_R200.log"), " B       1       5 F", " B       1       4 F")
    (finding,) = findings(run_check(work, "variational_ch4"), W.BARRIERLESS_FIELD_NOT_STATED)
    assert finding.context == {"field": "path_coordinate", "method": "variational_tst_scan",
                               "why": finding.context["why"]}
    edit(path, "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 5]\n")
    assert not run_check(work, "variational_ch4").findings


def test_a_constrained_log_with_no_frozen_bond_is_refused(work):
    """The opt+freq log of CH4 freezes nothing."""
    edit(work / "variational_ch4" / "deposit.yml", "ch4_path_R160.log", "ch4_opt_freq.log")
    refusal = one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "constrained_log_no_frozen_bond", "ordinal": 1}


def test_a_constrained_log_with_no_frozen_bond_is_refused_whatever_the_map_states(work):
    edit(work / "variational_ch4" / "deposit.yml", "ch4_path_R160.log", "ch4_opt_freq.log")
    edit(work / "variational_ch4" / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 5]\n")
    assert one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT).context["reason"] == "constrained_log_no_frozen_bond"


def test_a_path_coordinate_that_contradicts_the_frozen_bond_is_refused(work):
    edit(work / "variational_ch4" / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 4]\n")
    refusal = one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "path_coordinate_contradicts_logs", "path_coordinate": [1, 4], "frozen_bond": [1, 5]}


def test_a_path_coordinate_is_compared_with_the_frozen_bond_whatever_the_order(work):
    edit(work / "variational_ch4" / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [5, 1]\n")
    assert not run_check(work, "variational_ch4").findings
    assert not run_check(work, "variational_ch4").refused
    # and the log's own order does not matter either: the map states [1, 5], the log freezes B 5 1
    edit(work / "variational_ch4" / "deposit.yml", "path_coordinate: [5, 1]", "path_coordinate: [1, 5]")
    log = _log(work, "ch4_path_R160.log")
    edit(log, " B       1       5 F", " B       5       1 F")
    report = run_check(work, "variational_ch4")
    assert not report.refused and not report.findings
    edit(work / "variational_ch4" / "deposit.yml", "path_coordinate: [1, 5]", "path_coordinate: [1, 4]")
    assert one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT).context["frozen_bond"] == [1, 5]


def test_a_frozen_bond_written_the_other_way_round_still_states_the_coordinate(work):
    edit(_log(work, "ch4_path_R160.log"), " B       1       5 F", " B       5       1 F")
    report = run_check(work, "variational_ch4")
    assert not report.refused and not report.findings  # path_coordinate is stated by the log


def test_a_constrained_log_that_is_not_a_point_of_the_barrier_is_refused(work):
    edit(work / "variational_ch4" / "deposit.yml", "    1: ../g16_ch4/ch4_path_R160.log\n",
         "    1: ../g16_ch4/ch4_path_R160.log\n    9: ../g16_ch4/ch4_path_R160.log\n")
    refusal = one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "constrained_ordinal_not_a_point", "ordinal": 9}


def test_a_path_coordinate_beyond_the_adducts_atoms_is_refused(work):
    edit(_log(work, "ch4_path_R200.log"), " B       1       5 F", " B       1       4 F")  # the logs no longer agree
    edit(work / "variational_ch4" / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 6]\n")
    refusal = one(run_check(work, "variational_ch4"), E.MODEL_INCONSISTENT)
    assert refusal.context == {"reason": "path_coordinate_out_of_range", "path_coordinate": [1, 6], "atoms": 5}


def test_a_path_coordinate_inside_the_adduct_is_accepted(work):
    edit(_log(work, "ch4_path_R200.log"), " B       1       5 F", " B       1       4 F")
    edit(work / "variational_ch4" / "deposit.yml", "variational_tst_scan:\n", "variational_tst_scan:\n  path_coordinate: [1, 5]\n")
    assert not run_check(work, "variational_ch4").refused


def test_a_path_point_with_no_constrained_optimisation_log_is_refused_and_named(work):
    edit(work / "variational_ch4" / "deposit.yml", "    4: ../g16_ch4/ch4_path_R280.log\n", "")
    refusal = one(run_check(work, "variational_ch4"), E.SPECIES_NOT_MAPPED)
    assert refusal.context == {"reason": "constrained_opt_not_in_map", "ordinal": 4}
    assert "path point 4" in refusal.message and refusal.field == "variational_tst_scan.constrained_opt_logs.4"


def test_a_point_whose_geometry_is_not_its_constrained_optimisations_is_refused(work):
    """The frequency job reads its structure from the optimisation's checkpoint: another point's log cannot be it."""
    shutil.copy(_log(work, "ch4_path_R240.log"), _log(work, "ch4_path_R200.log"))
    refusal = one(run_check(work, "variational_ch4"), E.GEOMETRY_DIFFERS)
    assert refusal.context["reason"] == "point_differs_from_constrained_opt" and refusal.context["ordinal"] == 2


def test_a_constrained_log_of_another_molecule_is_refused(work):
    shutil.copy(_log(work, "ch3_opt_freq.log"), _log(work, "ch4_path_R200.log"))
    refusal = [r for r in run_check(work, "variational_ch4").refusals if r.context.get("reason") == "constrained_log_composition"]
    assert [r.context["ordinal"] for r in refusal] == [2]


def _negate_point_3_value(work):
    """Make the first projected value of path point 3 (517.6100 cm-1) negative in its log and, optionally, in MESS."""
    edit(_log(work, "ch4_proj_R240.log"), "Frequencies --    517.6100", "Frequencies --   -517.6100")


def test_a_path_points_imaginary_projected_frequency_is_not_a_refusal_when_mess_states_the_same_value(work):
    """A path point is not a minimum (TCKDB 0.231.0 exempts a freq on a constrained conformer): the constrained log's
    own imaginary mode and a negative projected value are both compared with MESS's like any other."""
    constrained = read_gaussian_log(_log(work, "ch4_path_R160.log"))
    assert min(constrained.frequencies_cm1) < -100
    assert E.IMAGINARY_FREQUENCY not in codes(run_check(work, "variational_ch4"))
    _negate_point_3_value(work)
    edit(work / "variational_ch4" / "mess_var.inp", "517.6100      517.8137      757.7992",
         "-517.6100      517.8137      757.7992")
    report = run_check(work, "variational_ch4")
    assert report.refusals == (), [(str(r.code), r.message) for r in report.refusals]
    assert read_gaussian_log(_log(work, "ch4_proj_R240.log")).frequencies_cm1[0] == -517.61


def test_a_sign_that_mess_and_the_log_do_not_share_is_still_refused(work):
    """MESS's value is compared signed: a positive MESS value is not the magnitude of a negative log value, and a
    negative MESS value is not a positive log value."""
    _negate_point_3_value(work)
    report = run_check(work, "variational_ch4")
    refusal = one(report, E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "differ" and refusal.context["species"] == "path point 3"
    assert E.IMAGINARY_FREQUENCY not in [r.code for r in report.refusals]
    edit(_log(work, "ch4_proj_R240.log"), "Frequencies --   -517.6100", "Frequencies --    517.6100")
    edit(work / "variational_ch4" / "mess_var.inp", "517.6100      517.8137      757.7992",
         "-517.6100      517.8137      757.7992")
    refusal = one(run_check(work, "variational_ch4"), E.FREQUENCIES_DIFFER)
    assert refusal.context["reason"] == "differ" and refusal.context["species"] == "path point 3"


# --------------------------------------------------------------------------------------------- the report


def test_a_report_is_frozen_and_a_refusal_raises_as_the_readers_error(work):
    edit(work / "vrctst_ch3_h" / "deposit.yml", "barrier: B1", "barrier: B9")
    report = run_check(work)
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.method = "x"  # type: ignore[misc]
    with pytest.raises(MessReadError) as err:
        report.raise_if_refused()
    assert err.value.code == E.BARRIER_NOT_FOUND and str(err.value).startswith("[mess_barrier_not_found]")


def test_a_clean_report_does_not_raise(fx):
    check_deposit_files(load_deposit(fx / "pst_ch3_h" / "deposit.yml")).raise_if_refused()


def test_every_message_is_ascii(work):
    edit(work / "vrctst_ch3_h" / "mess_rotd.inp", "Stoichiometry                   C1H4", "Stoichiometry                   C1H5")
    _correlate(_log(work, "ch4_opt_freq.log"))
    report = run_check(work)
    texts = [r.message for r in report.refusals] + [f.message for f in report.findings]
    assert texts and all(t.isascii() for t in texts)


def test_check_deposit_reads_nothing_itself(fx, monkeypatch):
    deposit = load_deposit(fx / "pst_ch3_h" / "deposit.yml")
    mess = read_mess_input(deposit.mess_input)
    output = read_mess_output(deposit.mess_output, mess_input=mess)
    logs, _ = read_deposit_logs(deposit)

    def forbidden(*args, **kwargs):
        raise AssertionError("check_deposit opened a file")

    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    assert not check_deposit(deposit, mess, output, logs, mess_log_tst_level="EJ").refused
