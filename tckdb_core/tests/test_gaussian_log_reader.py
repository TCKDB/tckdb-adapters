"""The Gaussian log reader: the values the real logs hold, the steps of a multi-step log, and the refusals.

The fixtures are real Gaussian 16 logs (UB3LYP/6-31G(d)) with path, host, user and process strings replaced by
placeholders (``fixtures/gaussian/``; ``test_gaussian_fixtures_clean.py`` guards them). Every number the reader
parses is as Gaussian printed it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tckdb_core.ess_logs import (
    EssLogReadCode,
    EssLogReadError,
    GaussianLog,
    level_of_theory,
    read_gaussian_log,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gaussian"


def _log(name: str, **kwargs) -> GaussianLog:
    return read_gaussian_log(FIXTURES / name, **kwargs)


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------ real logs


def test_methane_opt_freq():
    log = _log("ch4_opt_freq.log")
    assert log.banner == "Gaussian 16, Revision C.01"
    assert (log.version, log.revision) == ("16", "C.01")
    assert log.route == "#p ub3lyp/6-31g(d) opt freq"
    assert (log.charge, log.multiplicity) == (0, 1)
    assert log.normal_terminations == 2
    assert log.scf_energy_hartree == pytest.approx(-40.5183833138, abs=1e-10)
    assert log.scf_method_label == "UB3LYP"
    assert len(log.frequencies_cm1) == 9
    assert log.frequencies_cm1[0] == pytest.approx(1373.2487)
    assert log.frequencies_cm1[-1] == pytest.approx(3162.3316)
    assert log.zero_point_correction_hartree == pytest.approx(0.045212)
    assert log.rotational_symmetry_number == 12
    assert log.point_group == "TD"
    assert log.s_squared_before_annihilation == pytest.approx(0.0, abs=1e-12)
    assert log.frozen_bonds == ()


def test_methane_geometry_is_the_last_standard_orientation():
    geometry = _log("ch4_opt_freq.log").geometry
    assert geometry.orientation == "standard"
    assert geometry.atomic_numbers == (6, 1, 1, 1, 1)
    assert geometry.symbols == ("C", "H", "H", "H", "H")
    assert geometry.coordinates_angstrom[0] == (0.0, 0.0, 0.0)
    assert geometry.coordinates_angstrom[1] == (0.631254, 0.631254, 0.631254)
    assert geometry.coordinates_angstrom[4] == (-0.631254, -0.631254, 0.631254)


def test_methyl_opt_freq():
    log = _log("ch3_opt_freq.log")
    assert (log.charge, log.multiplicity) == (0, 2)
    assert log.frequencies_cm1 == pytest.approx((448.7801, 1430.3274, 1430.3274, 3147.1497, 3322.0179, 3322.0184))
    assert log.zero_point_correction_hartree == pytest.approx(0.029845)
    assert log.scf_energy_hartree == pytest.approx(-39.8382915330, abs=1e-10)
    assert log.rotational_symmetry_number == 6
    assert log.point_group == "D3H"
    assert log.s_squared_before_annihilation == pytest.approx(0.7538)
    assert log.s_squared_after_annihilation == pytest.approx(0.75)
    assert log.geometry.symbols == ("C", "H", "H", "H")


def test_ethane_opt_freq_prints_symmetry_number_two():
    """The log prints 2 for the C2H6 staggered minimum (its point group is C2H); the reader reports what is printed."""
    log = _log("c2h6_opt_freq.log")
    assert log.rotational_symmetry_number == 2
    assert log.point_group == "C2H"
    assert len(log.frequencies_cm1) == 18
    assert log.frequencies_cm1[0] == pytest.approx(314.3834)
    assert log.zero_point_correction_hartree == pytest.approx(0.075240)
    assert log.geometry.symbols == ("C", "C", "H", "H", "H", "H", "H", "H")
    assert (log.charge, log.multiplicity) == (0, 1)


def test_hydrogen_atom_has_no_frequencies_zpe_or_symmetry_number():
    log = _log("h_atom.log")
    assert (log.charge, log.multiplicity) == (0, 2)
    assert log.route == "#p ub3lyp/6-31g(d)"
    assert log.normal_terminations == 1
    assert log.scf_energy_hartree == pytest.approx(-0.500272784186, abs=1e-12)
    assert log.frequencies_cm1 == ()
    assert log.zero_point_correction_hartree is None
    assert log.rotational_symmetry_number is None
    assert log.point_group == "OH"
    assert log.s_squared_before_annihilation == pytest.approx(0.75)
    assert log.geometry.symbols == ("H",)
    assert log.geometry.coordinates_angstrom == ((0.0, 0.0, 0.0),)


def test_constrained_path_point_reads_the_frozen_bond_and_the_input_orientation():
    """A ``nosymm`` job prints no Standard orientation: the geometry is the last Input orientation (the last step's)."""
    log = _log("ch4_path_R160.log")
    assert log.route == "#p ub3lyp/6-31g(d) opt=modredundant freq=projected guess=mix nosymm"
    assert log.frozen_bonds == ((1, 5),)
    assert log.normal_terminations == 2
    assert log.geometry.orientation == "input"
    x, y, z = (log.geometry.coordinates_angstrom[4][i] - log.geometry.coordinates_angstrom[0][i] for i in range(3))
    assert (x * x + y * y + z * z) ** 0.5 == pytest.approx(1.6, abs=1e-3)
    # The automatic freq step ran without projection: all 3N-6 values, the first imaginary.
    assert len(log.frequencies_cm1) == 9
    assert log.frequencies_cm1[0] == pytest.approx(-616.2297)
    assert log.zero_point_correction_hartree == pytest.approx(0.037159)
    assert log.point_group == "C1"
    assert log.rotational_symmetry_number == 1


def test_projected_frequency_job_has_eight_values_and_its_own_zpe():
    """``freq=projected`` on the path point: 3N-7 = 8 values; the ``Low frequencies ---`` line is not read."""
    log = _log("ch4_proj_R160.log")
    assert log.route == "#p ub3lyp/6-31g(d) freq=projected geom=allcheck guess=read nosymm"
    assert log.normal_terminations == 1
    assert len(log.frequencies_cm1) == 8
    assert log.frequencies_cm1[0] == pytest.approx(1201.6506)
    assert log.frequencies_cm1[-1] == pytest.approx(3258.9180)
    assert min(log.frequencies_cm1) > 0
    assert log.zero_point_correction_hartree == pytest.approx(0.037103)
    assert log.frozen_bonds == ()  # the job reads the structure from a checkpoint; it echoes no ModRedundant section
    assert (log.charge, log.multiplicity) == (0, 1)


def test_the_checkpoint_link_0_lines_of_the_first_step_are_read():
    """The projected job copies (``%oldchk=``) the checkpoint the constrained optimisation wrote (``%chk=``)."""
    path, proj = _log("ch4_path_R160.log"), _log("ch4_proj_R160.log")
    assert (path.checkpoint, path.old_checkpoint) == ("ch4_path_R160.chk", None)
    assert (proj.checkpoint, proj.old_checkpoint) == ("ch4_proj_R160.chk", "ch4_path_R160.chk")
    assert proj.old_checkpoint == path.checkpoint
    assert (_log("ch4_opt_freq.log").checkpoint, _log("ch4_opt_freq.log").old_checkpoint) == ("ch4_opt_freq.chk", None)


def test_a_log_with_no_checkpoint_lines_has_none():
    text = _text("ch4_proj_R160.log")
    text = "\n".join(line for line in text.splitlines() if not line.strip().lower().startswith(("%chk", "%oldchk")))
    log = read_gaussian_log(text)
    assert (log.checkpoint, log.old_checkpoint) == (None, None)


def test_the_proj_and_path_logs_end_at_the_same_geometry():
    path, proj = _log("ch4_path_R160.log").geometry, _log("ch4_proj_R160.log").geometry
    assert path.symbols == proj.symbols
    assert path.coordinates_angstrom == proj.coordinates_angstrom


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.log")))
def test_a_path_gives_the_same_log_as_its_text(name):
    assert read_gaussian_log(str(FIXTURES / name)) == read_gaussian_log(_text(name)) == _log(name)


# ------------------------------------------------------------------------------------------------ level of theory


def test_level_of_theory_on_the_opt_freq_route():
    level = level_of_theory(_log("ch4_opt_freq.log"))
    assert (level.method, level.basis, level.spin_treatment) == ("b3lyp", "6-31g(d)", "unrestricted")


def test_level_of_theory_of_every_fixture_is_unrestricted_b3lyp():
    for path in sorted(FIXTURES.glob("*.log")):
        level = level_of_theory(read_gaussian_log(path))
        assert (level.method, level.basis, level.spin_treatment) == ("b3lyp", "6-31g(d)", "unrestricted"), path.name


def _synthetic(route_lines: list[str], *, multiplicity: int = 1, scf_label: str | None = None) -> GaussianLog:
    dashes = " " + "-" * 40
    scf = [] if scf_label is None else [f" SCF Done:  E({scf_label}) =  -76.2000000000     A.U. after    9 cycles"]
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " Gaussian 16:  EM64L-G16RevC.01  3-Jul-2019",
        dashes, *route_lines, dashes,
        f" Charge =  0 Multiplicity = {multiplicity}",
        *scf,
        "",
    ])
    return read_gaussian_log(text)


@pytest.mark.parametrize(
    ("route", "multiplicity", "expected"),
    [
        ("#p b3lyp/6-31g(d) opt", 1, ("b3lyp", "6-31g(d)", "restricted")),
        # TCKDB's level reading strips the u/r/ro prefix when the rest is a known method; the reference is still read
        # from the route's prefix.
        ("#p rb3lyp/6-31g(d) opt", 1, ("b3lyp", "6-31g(d)", "restricted")),
        ("#p ub3lyp/6-31g(d) opt", 1, ("b3lyp", "6-31g(d)", "unrestricted")),
        ("#p uhf/cc-pvdz", 2, ("hf", "cc-pvdz", "unrestricted")),
        ("#p rohf/cc-pvdz", 2, ("hf", "cc-pvdz", "restricted_open")),
        ("#p ub2plypd3/def2tzvp", 1, ("b2plypd3", "def2tzvp", "unrestricted")),
        ("#p uwb97xd/6-31g(d)", 2, ("wb97xd", "6-31g(d)", "unrestricted")),
        # rpbe and r2scan are functionals that merely start with r: not read through.
        ("#p rpbe/6-31g(d)", 1, ("rpbe", "6-31g(d)", "restricted")),
        ("#p r2scan/def2tzvp", 1, ("r2scan", "def2tzvp", "restricted")),
        # tckdb-schemas 0.221: ROCBS-QB3 is a recipe of its own, so its method is not named CBS-QB3.
        ("#p rocbs-qb3/6-31g(d)", 1, ("rocbs-qb3", "6-31g(d)", "restricted")),
        # A name TCKDB does not classify and that carries no prefix is returned as written.
        ("#p Qwertyzz/6-31g(d) opt", 1, ("qwertyzz", "6-31g(d)", "restricted")),
        # An open shell with no prefix: the program's default is not stated, so nothing is sent.
        ("#p b3lyp/6-31g(d) opt", 2, ("b3lyp", "6-31g(d)", None)),
    ],
)
def test_level_of_theory_spin_follows_the_core_rule(route, multiplicity, expected):
    level = level_of_theory(_synthetic([" " + route], multiplicity=multiplicity))
    assert (level.method, level.basis, level.spin_treatment) == expected


@pytest.mark.parametrize(
    "route",
    [
        "#p opt freq",                                # no method/basis token
        "#p b3lyp/6-31g(d) def2/j opt",               # two slash tokens: ambiguous
        "#p uqwerty/6-31g(d) opt",                    # a prefix in doubt: unknown name that starts with u
        "#p oniom(b3lyp/6-31g(d):pm6) opt",           # a layer list, not a method
    ],
)
def test_level_of_theory_is_none_where_the_route_cannot_say(route):
    assert level_of_theory(_synthetic([" " + route])) is None


def test_level_of_theory_is_none_without_a_route():
    assert level_of_theory(read_gaussian_log("Entering Gaussian System, Link 0=<path>/g16\n")) is None


# ------------------------------------------------------------------------------------------------ steps and wrapping


def test_a_long_route_wrapped_inside_a_token_is_joined_as_printed():
    log = _synthetic([
        " #p B3LYP/6-311+G(d,p) opt=(calcfc,ts,noeigentest) freq scrf=(smd,solven",
        " t=water)",
    ])
    assert log.route == "#p B3LYP/6-311+G(d,p) opt=(calcfc,ts,noeigentest) freq scrf=(smd,solvent=water)"


def test_banner_falls_back_to_the_version_line_when_there_is_no_citation():
    log = read_gaussian_log(" Gaussian 16:  EM64L-G16RevC.01  3-Jul-2019\n")
    assert (log.banner, log.version, log.revision) == ("Gaussian 16, Revision C.01", "16", "C.01")


def test_a_log_with_no_banner_has_no_version():
    log = read_gaussian_log(" Entering Gaussian System, Link 0=<path>/g16\n")
    assert (log.banner, log.version, log.revision) == (None, None, None)


_BLOCK = """\
                          {kind} orientation:
 ---------------------------------------------------------------------
 Center     Atomic      Atomic             Coordinates (Angstroms)
 Number     Number       Type             X           Y           Z
 ---------------------------------------------------------------------
      1          1           0        {x:.6f}    0.000000    0.000000
      2          1           0        {y:.6f}    0.000000    0.000000
 ---------------------------------------------------------------------
"""


def _block(kind: str, x: float, y: float) -> str:
    return _BLOCK.format(kind=kind, x=x, y=y)


def test_geometry_comes_from_the_last_step_that_prints_one_not_an_earlier_standard_block():
    text = (
        " Entering Gaussian System\n"
        + _block("Input", 0.0, 1.0) + _block("Standard", -0.5, 0.5)
        + " Normal termination of Gaussian 16 at Tue Dec 15 14:28:29 2026.\n"
        " Link1:  Proceeding to internal job step number  2.\n"
        + _block("Input", 0.0, 2.0)
        + " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.\n"
    )
    geometry = read_gaussian_log(text).geometry
    assert geometry.orientation == "input"
    assert geometry.coordinates_angstrom == ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0))


def test_within_a_step_the_last_standard_block_wins_over_a_later_input_block():
    text = " Entering Gaussian System\n" + _block("Standard", -0.5, 0.5) + _block("Input", 0.0, 9.0)
    geometry = read_gaussian_log(text).geometry
    assert geometry.orientation == "standard"
    assert geometry.coordinates_angstrom == ((-0.5, 0.0, 0.0), (0.5, 0.0, 0.0))


def test_frequencies_come_from_the_last_step_that_prints_them():
    text = (
        " Entering Gaussian System\n"
        " Frequencies --   100.0000              200.0000              300.0000\n"
        " Link1:  Proceeding to internal job step number  2.\n"
        " Low frequencies ---  -1.0000    0.0000    2.0000\n"
        " Frequencies --  -50.0000              400.0000\n"
        " Frequencies --  500.0000\n"
        " Link1:  Proceeding to internal job step number  3.\n"
    )
    assert read_gaussian_log(text).frequencies_cm1 == (-50.0, 400.0, 500.0)


def test_a_high_precision_block_does_not_double_count_the_frequencies():
    """``Freq=HPModes`` prints each frequency line again as ``Frequencies ---``; each value is read once."""
    lines = _text("ch4_opt_freq.log").splitlines()
    doubled = []
    for line in lines:
        doubled.append(line)
        if line.lstrip().startswith("Frequencies --"):
            doubled.append(line.replace("Frequencies --", "Frequencies ---", 1))
    plain = read_gaussian_log("\n".join(lines) + "\n")
    both = read_gaussian_log("\n".join(doubled) + "\n")
    assert len(plain.frequencies_cm1) == 9
    assert both.frequencies_cm1 == plain.frequencies_cm1


def test_a_three_dash_line_alone_is_not_a_frequency_line():
    text = " Entering Gaussian System\n Frequencies ---  1201.6506  1232.4940\n"
    assert read_gaussian_log(text).frequencies_cm1 == ()


def test_only_bond_freezes_are_read_and_each_once():
    text = (
        " Entering Gaussian System\n"
        " The following ModRedundant input section has been read:\n"
        " B       1       5 F\n"
        " A       1       2       3 F\n"
        " B       2       3 S 14 -0.200000\n"
        " B       1       5 F\n"
        " B       3       4 F\n"
        "\n"
        " B       8       9 F\n"
    )
    assert read_gaussian_log(text).frozen_bonds == ((1, 5), (3, 4))


# ------------------------------------------------------------------------------------------------ refusals


@pytest.mark.parametrize("text", ["", "hello\nworld\n", " Q-Chem 6.1\n Total energy = -1.0\n", "#p b3lyp/6-31g(d) opt\n"])
def test_text_that_is_not_a_gaussian_log_is_refused(text):
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text if "\n" in text else text + "\n")
    assert err.value.code == EssLogReadCode.NOT_A_GAUSSIAN_LOG
    assert err.value.source == "<string>"
    assert "[not_a_gaussian_log]" in str(err.value)


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(tmp_path / "nope.log")
    assert err.value.code == EssLogReadCode.FILE_UNREADABLE


def test_a_truncated_log_reads_what_it_holds_and_refuses_what_the_caller_requires():
    text = _text("ch4_opt_freq.log")
    cut = "\n".join(text.splitlines()[:120]) + "\n"  # inside the first job step, before any orientation block
    log = read_gaussian_log(cut)
    assert log.geometry is None
    assert log.normal_terminations == 0
    assert (log.scf_energy_hartree, log.zero_point_correction_hartree, log.frequencies_cm1) == (None, None, ())
    assert log.route == "#p ub3lyp/6-31g(d) opt freq"
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(cut, require_normal_termination=True)
    assert err.value.code == EssLogReadCode.NO_NORMAL_TERMINATION
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(cut, require_geometry=True)
    assert err.value.code == EssLogReadCode.GEOMETRY_NOT_FOUND


def test_requirements_pass_on_a_complete_log():
    log = _log("ch4_opt_freq.log", require_normal_termination=True, require_geometry=True)
    assert log.normal_terminations == 2


def test_an_orientation_block_cut_short_is_refused():
    lines = _text("ch4_opt_freq.log").splitlines()
    last = max(i for i, line in enumerate(lines) if "Standard orientation:" in line)
    cut = "\n".join(lines[: last + 7]) + "\n"  # header and two atom rows, no closing rule
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(cut)
    assert err.value.code == EssLogReadCode.GEOMETRY_MALFORMED
    assert err.value.line == last + 1


def test_a_row_that_is_not_an_atom_line_is_refused():
    text = " Entering Gaussian System\n" + _block("Standard", 0.0, 1.0).replace(
        "      2          1           0        1.000000    0.000000    0.000000",
        "      2          1           0        one         0.000000    0.000000",
    )
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.GEOMETRY_MALFORMED


def test_an_atomic_number_that_is_not_an_element_is_refused():
    text = " Entering Gaussian System\n" + _block("Standard", 0.0, 1.0).replace("      2          1  ", "      2        999  ")
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.GEOMETRY_MALFORMED
    assert "999" in err.value.detail


def test_every_read_error_message_is_ascii():
    for code in EssLogReadCode:
        assert code.description.isascii(), code
        assert code.value.isascii(), code
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log("not a log\n")
    assert str(err.value).isascii()


def test_the_log_is_frozen():
    log = _log("h_atom.log")
    with pytest.raises(AttributeError):
        log.charge = 1  # type: ignore[misc]


# ------------------------------------------------------------------------------------------------ routes and steps


def test_a_route_in_a_short_box_is_read():
    text = " Entering Gaussian System\n ----------\n # hf/sto3g\n ----------\n Charge =  0 Multiplicity = 1\n"
    assert read_gaussian_log(text).route == "# hf/sto3g"
    text = " Entering Gaussian System\n ------\n #p hf\n ------\n"
    assert read_gaussian_log(text).route == "#p hf"


def test_the_route_is_the_first_steps_never_a_later_one():
    text = (
        " Entering Gaussian System\n"
        " Link1:  Proceeding to internal job step number  2.\n"
        " ----------\n #p hf/sto3g\n ----------\n"
    )
    log = read_gaussian_log(text)
    assert log.route is None
    assert [step.route for step in log.job_steps] == [None, "#p hf/sto3g"]


def test_the_steps_of_an_opt_freq_log():
    log = _log("ch4_opt_freq.log")
    first, second = log.job_steps
    assert first.route == "#p ub3lyp/6-31g(d) opt freq"
    assert second.route == "#P Geom=AllCheck Guess=TCheck SCRF=Check GenChk UB3LYP/6-31G(d) Freq"
    assert (first.normal_termination, second.normal_termination) == (True, True)
    assert (first.printed_frequencies, second.printed_frequencies) == (False, True)
    assert first.scf_energy_hartree == pytest.approx(-40.5183833138, abs=1e-10)
    assert second.scf_energy_hartree == pytest.approx(-40.5183833138, abs=1e-10)
    assert (first.scf_method_label, second.scf_method_label) == ("UB3LYP", "UB3LYP")
    assert not first.printed_correlation_energy and not second.printed_correlation_energy


def test_a_single_step_log_has_one_step():
    (step,) = _log("h_atom.log").job_steps
    assert step.route == "#p ub3lyp/6-31g(d)"
    assert step.normal_termination and not step.printed_frequencies


_THIRD_STEP = (
    " Link1:  Proceeding to internal job step number  3.\n"
    " ---------------\n #p uhf/cc-pvtz\n ---------------\n"
)


def test_a_step_at_another_level_is_refused():
    """The reviewer's probe: the methane opt+freq with a third step at UHF/cc-pVTZ."""
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(_text("ch4_opt_freq.log") + _THIRD_STEP)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS
    assert "step 1" in err.value.detail and "step 3" in err.value.detail


def test_a_step_at_another_basis_is_refused():
    text = _text("ch4_opt_freq.log") + _THIRD_STEP.replace("uhf/cc-pvtz", "ub3lyp/cc-pvtz")
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS


def test_a_composite_whose_steps_state_different_levels_is_refused():
    text = (
        " Entering Gaussian System\n ----------\n #CBS-QB3\n ----------\n"
        " Link1:  Proceeding to internal job step number  2.\n ---------------\n #P Geom=AllCheck RB3LYP/CBSB7 Freq\n ---------------\n"
        " Link1:  Proceeding to internal job step number  3.\n ---------------\n #P Geom=AllCheck CCSD(T)/6-31+G(d') SP\n ---------------\n"
    )
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS


def test_a_user_link1_job_at_one_level_is_read():
    text = (
        " Entering Gaussian System\n ----------\n #p ub3lyp/6-31g(d) opt\n ----------\n"
        " Link1:  Proceeding to internal job step number  2.\n ----------\n #p rb3lyp/6-31G(D) freq geom=check\n ----------\n"
        " Link1:  Proceeding to internal job step number  3.\n ----------\n #p geom=allcheck guess=read freq\n ----------\n"
    )
    assert len(read_gaussian_log(text).job_steps) == 3


def test_require_normal_termination_means_every_step_terminated():
    lines = _text("ch4_opt_freq.log").splitlines()
    second = [i for i, line in enumerate(lines) if line.lstrip().startswith("Link1:")][0]
    cut = "\n".join(lines[: second + 150]) + "\n Error termination via Lnk1e in <path>/l502.exe at Tue Dec 15 14:28:30 2026.\n"
    log = read_gaussian_log(cut)
    assert [step.normal_termination for step in log.job_steps] == [True, False]
    assert log.normal_terminations == 1
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(cut, require_normal_termination=True)
    assert err.value.code == EssLogReadCode.NO_NORMAL_TERMINATION
    assert "job step 2 of 2" in err.value.detail


# ------------------------------------------------------------------------------------------------ electronic energy


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.log")))
def test_a_plain_scf_log_states_its_electronic_energy(name):
    log = _log(name)
    assert log.electronic_energy_hartree == log.job_steps[-1].scf_energy_hartree
    assert log.electronic_energy_hartree is not None


def _with_energy_lines(route: str, *extra: str) -> GaussianLog:
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " ----------", f" {route}", " ----------",
        " Charge =  0 Multiplicity = 1",
        " SCF Done:  E(RB2PLYPD3) =  -76.2000000000     A.U. after   10 cycles",
        *extra,
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.",
        "",
    ])
    return read_gaussian_log(text)


@pytest.mark.parametrize(
    "line",
    [
        " E2(B2PLYPD3) =    -0.1234567890D+00 E(B2PLYPD3) =    -0.7632345679D+02",
        " E2 =    -0.2000000000D+00 EUMP2 =   -0.7640000000D+02",
        " E3=       -0.1D-01        EUMP3=      -0.7641D+02",
        " DE(Corr)= -0.2 E(CORR)=     -76.4 Delta=-1.0D-09",
        " CCSD(T)= -0.76400000D+02",
    ],
)
def test_a_correlated_or_double_hybrid_log_states_no_electronic_energy(line):
    log = _with_energy_lines("#p b2plypd3/def2tzvp", line)
    assert log.scf_energy_hartree == pytest.approx(-76.2)
    assert log.electronic_energy_hartree is None
    assert log.job_steps[-1].printed_correlation_energy


def test_a_plain_scf_step_states_its_electronic_energy():
    log = _with_energy_lines("#p hf/sto3g")
    assert log.electronic_energy_hartree == pytest.approx(-76.2)


# ------------------------------------------------------------------------------------------------ the codes


def _refusals():
    probe = _text("ch4_opt_freq.log")
    cut = "\n".join(probe.splitlines()[:120]) + "\n"
    lines = probe.splitlines()
    last = max(i for i, line in enumerate(lines) if "Standard orientation:" in line)
    return {
        EssLogReadCode.FILE_UNREADABLE: lambda: read_gaussian_log(FIXTURES / "no_such_file.log"),
        EssLogReadCode.NOT_A_GAUSSIAN_LOG: lambda: read_gaussian_log("not a log\n"),
        EssLogReadCode.NO_NORMAL_TERMINATION: lambda: read_gaussian_log(cut, require_normal_termination=True),
        EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS: lambda: read_gaussian_log(probe + _THIRD_STEP),
        EssLogReadCode.GEOMETRY_NOT_FOUND: lambda: read_gaussian_log(cut, require_geometry=True),
        EssLogReadCode.GEOMETRY_MALFORMED: lambda: read_gaussian_log("\n".join(lines[: last + 7]) + "\n"),
    }


def test_every_code_has_a_case_that_raises_it():
    cases = _refusals()
    assert set(cases) == set(EssLogReadCode)
    for code, run in cases.items():
        with pytest.raises(EssLogReadError) as err:
            run()
        assert err.value.code == code


def test_the_codes_are_unique():
    values = [code.value for code in EssLogReadCode]
    assert len(values) == len(set(values))
    assert len({code.description for code in EssLogReadCode}) == len(values)


# ------------------------------------------------------------------------------------------------ round two


@pytest.mark.parametrize("labels", ["E2 E2 A1", "E2' E2' A1'", 'E2" E2" A1"', "E3 E3 E4", "E1 E2G E3U"])
def test_symmetry_labels_of_a_frequency_row_are_not_a_correlation_energy(labels):
    """The row above each ``Frequencies --`` line holds the modes' irreps; in C5v, D5h, D6d ... they read ``E2``."""
    lines = _text("ch4_opt_freq.log").splitlines()
    rows = [i for i, line in enumerate(lines) if line.lstrip().startswith("Frequencies --")]
    for i in rows:
        lines[i - 1] = "                     " + labels
    log = read_gaussian_log("\n".join(lines) + "\n")
    assert not log.job_steps[-1].printed_correlation_energy
    assert log.electronic_energy_hartree == pytest.approx(-40.5183833138, abs=1e-10)


@pytest.mark.parametrize(
    "line",
    [
        " E2 =    -0.2000000000D+00 EUMP2 =   -0.7640000000D+02",
        " E2=      -0.2000000000D+00 EUMP2=     -0.7640000000D+02",
        " E2(CBS)=       -0.1D+00",
        " E2(B2PLYPD3) =    -0.1234567890D+00 E(B2PLYPD3) =    -0.7632345679D+02",
        " E3=       -0.1D-01        EUMP3=      -0.7641D+02",
        " E4(DQ)=       -0.1D-02        UMP4(DQ)=   -0.7641D+02",
        " E4(SDTQ)=     -0.1D-02        UMP4(SDTQ)= -0.7641D+02",
        " DE(Corr)= -0.2 E(CORR)=     -76.4 Delta=-1.0D-09",
        " E(CORR)=     -76.4",
        " CCSD(T)= -0.76400000D+02",
        " QCISD(T)= -0.76400000D+02",
        " Total Energy, E(TD-HF/TD-DFT) =  -76.3000000",
    ],
)
def test_every_real_correlation_statement_is_seen(line):
    log = _with_energy_lines("#p b2plypd3/def2tzvp", line)
    assert log.electronic_energy_hartree is None


def test_a_correlation_word_in_the_route_or_title_before_the_charge_line_is_not_read():
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " ----------", " #p b3lyp/6-31g(d)", " ----------",
        " E2 = a title that starts like a correlation line", " CCSD(T)= still the title",
        " Charge =  0 Multiplicity = 1",
        " SCF Done:  E(RB3LYP) =  -76.2000000000     A.U. after   10 cycles",
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.", "",
    ])
    assert read_gaussian_log(text).electronic_energy_hartree == pytest.approx(-76.2)


def _two_steps(first_route, second_route, first_basis, second_basis, *, method_label="UB3LYP") -> str:
    def step(route, basis):
        rule = " " + "-" * max(len(route) - 1, 2)
        return [rule, f" {route}", rule, " Charge =  0 Multiplicity = 1"] + (
            [f" Standard basis: {basis}"] if basis else [])
    lines = [" Entering Gaussian System, Link 0=<path>/g16"] + step(first_route, first_basis)
    lines += [f" SCF Done:  E({method_label}) =  -76.2000000000     A.U. after   10 cycles",
              " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.",
              " Link1:  Proceeding to internal job step number  2."] + step(second_route, second_basis)
    lines += [f" SCF Done:  E({method_label}) =  -76.2000000000     A.U. after    1 cycles",
              " Normal termination of Gaussian 16 at Tue Dec 15 14:28:40 2026.", ""]
    return "\n".join(lines)


def test_a_route_basis_alias_expanded_in_the_generated_step_is_one_level():
    """An ``opt freq`` at ``CBSB7``: the generated freq step names the basis Gaussian expanded it to."""
    text = _two_steps(
        "#p opt freq uB3LYP/CBSB7",
        "#P Geom=AllCheck Guess=TCheck SCRF=Check GenChk UB3LYP/6-311G(2d,d,p) Freq",
        "6-311G(2d,d,p) (5D, 7F)", "6-311G(2d,d,p) (5D, 7F)",
    )
    log = read_gaussian_log(text)
    assert [step.standard_basis for step in log.job_steps] == ["6-311G(2d,d,p) (5D, 7F)"] * 2


def test_a_real_basis_change_is_still_refused_through_the_standard_basis_lines():
    text = _two_steps(
        "#p opt ub3lyp/6-31g(d)", "#P Geom=AllCheck Guess=TCheck ub3lyp/6-31g(d) Freq",
        "6-31G(d) (6D, 7F)", "6-311G(2d,d,p) (5D, 7F)",
    )
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS
    assert "standard basis" in err.value.detail


def test_without_standard_basis_lines_the_route_bases_are_compared():
    text = _two_steps("#p opt ub3lyp/6-31g(d)", "#P ub3lyp/6-311g(d,p) Freq", None, None)
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS
    same = _two_steps("#p opt ub3lyp/6-31g(d)", "#P rb3lyp/6-31G(D) Freq", None, None)
    assert len(read_gaussian_log(same).job_steps) == 2


def test_steps_at_rocbs_qb3_and_cbs_qb3_are_two_levels():
    """tckdb-schemas 0.221 no longer compares ROCBS-QB3 as CBS-QB3, so the reader does not read them as one level."""
    text = _two_steps("#p opt rocbs-qb3/6-31g(d)", "#P rocbs-qb3/6-31G(D) Freq", None, None)
    assert len(read_gaussian_log(text).job_steps) == 2
    text = _two_steps("#p opt rocbs-qb3/6-31g(d)", "#P cbs-qb3/6-31G(D) Freq", None, None)
    with pytest.raises(EssLogReadError) as err:
        read_gaussian_log(text)
    assert err.value.code == EssLogReadCode.LOG_STEPS_AT_DIFFERENT_LEVELS


def test_the_arc_dual_frequency_log_shape_is_read():
    """A real opt+freq whose route says CBSB7 and whose generated step says 6-311G(2d,d,p), when ARC's log is at hand."""
    path = Path.home() / "code" / "ARC" / "arc" / "testing" / "freq" / "dual_freq_output.out"
    if not path.is_file():
        pytest.skip("the ARC test log is not on this machine")
    log = read_gaussian_log(path)
    assert [step.standard_basis for step in log.job_steps] == ["6-311G(2d,d,p) (5D, 7F)"] * 2
    assert "CBSB7" in log.route


def test_an_oniom_log_has_no_level_and_no_electronic_energy():
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " ----------", " #p oniom(b3lyp/6-31g(d):pm6) opt", " ----------",
        " Charge =  0 Multiplicity = 1",
        " SCF Done:  E(RB3LYP) =  -76.2000000000     A.U. after   10 cycles",
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.", "",
    ])
    log = read_gaussian_log(text)
    assert log.electronic_energy_hartree is None
    assert log.scf_energy_hartree == pytest.approx(-76.2)
    assert level_of_theory(log) is None


# ------------------------------------------------------------------------------------------------ round three


@pytest.mark.parametrize(
    ("route", "multiplicity", "expected"),
    [
        ("#B3LYP/6-31G(D) Opt=(CalcFC,ModRedun,MaxCyc=16) NoSym", 1, ("b3lyp", "6-31G(D)", "restricted")),
        ("#UB3LYP/6-31G(D) Opt NoSym", 2, ("b3lyp", "6-31G(D)", "unrestricted")),
        ("#uhf/cc-pvdz", 2, ("hf", "cc-pvdz", "unrestricted")),
        # The usual form, with the space, is unchanged.
        ("#P B3LYP/6-31G(D) Opt", 1, ("b3lyp", "6-31G(D)", "restricted")),
    ],
)
def test_a_route_with_no_space_after_the_hash_names_the_method_without_it(route, multiplicity, expected):
    level = level_of_theory(_synthetic([" " + route], multiplicity=multiplicity))
    assert (level.method, level.basis, level.spin_treatment) == expected


# A head with no blank after the print-level letter reads two ways. The log's own SCF label names the method Gaussian ran
# (with its R, U or RO), and that settles the reading; nothing else does.

def _cut_to_the_opt_step(route: str) -> GaussianLog:
    """The first step of the real c2h6 log (UB3LYP) with the route line replaced."""
    lines = _text("c2h6_opt_freq.log").splitlines()
    end = next(i for i, line in enumerate(lines) if "Normal termination" in line)
    cut = lines[:end + 1]
    at = next(i for i, line in enumerate(cut) if line.startswith(" #"))
    cut[at] = " " + route
    return read_gaussian_log("\n".join(cut) + "\n")


@pytest.mark.parametrize(
    ("route", "expected"),
    [
        # The u is the reference: the reading that holds 'ub3lyp' is the one the label E(UB3LYP) names.
        ("#pub3lyp/6-31g(d) opt freq", ("b3lyp", "6-31g(d)", "unrestricted")),
        ("#PUB3LYP/6-31G(d) opt freq", ("b3lyp", "6-31G(d)", "unrestricted")),
        ("#P UB3LYP/6-31G(d) opt freq", ("b3lyp", "6-31G(d)", "unrestricted")),
    ],
)
def test_the_scf_label_of_a_real_log_settles_a_head_with_no_blank(route, expected):
    level = level_of_theory(_cut_to_the_opt_step(route))
    assert (level.method, level.basis, level.spin_treatment) == expected


def test_a_head_with_no_blank_and_no_label_states_no_level():
    assert level_of_theory(_synthetic([" #pub3lyp/6-31g(d) opt"])) is None
    assert level_of_theory(_synthetic([" #PBE1PBE/6-31G(d)"])) is None


@pytest.mark.parametrize(
    ("route", "label", "multiplicity", "expected"),
    [
        ("#PBE1PBE/6-31G(d)", "RPBE1PBE", 1, ("pbe1pbe", "6-31G(d)", "restricted")),
        ("#PUPBE1PBE/6-31G(d)", "UPBE1PBE", 2, ("pbe1pbe", "6-31G(d)", "unrestricted")),
        ("#PBE1PBE/6-31G(d)", "UPBE1PBE", 2, ("pbe1pbe", "6-31G(d)", None)),
        # The same text with a label that names the other reading: P is a print level, BE1PBE is the method.
        ("#PBE1PBE/6-31G(d)", "RBE1PBE", 1, ("be1pbe", "6-31G(d)", "restricted")),
        # TCKDB lists THCTH as a functional of its own (tau-HCTH); the label says which of the two Gaussian ran.
        ("#THCTH/6-31G(d)", "RTHCTH", 1, ("thcth", "6-31G(d)", "restricted")),
        ("#THCTH/6-31G(d)", "RHCTH", 1, ("hcth", "6-31G(d)", "restricted")),
        # A singlet that runs unrestricted is not restricted because the route has no blank.
        ("#PUB3LYP/6-31G(d)", "UB3LYP", 1, ("b3lyp", "6-31G(d)", "unrestricted")),
        ("#PB3LYP/6-31G(d)", "UB3LYP", 2, ("b3lyp", "6-31G(d)", None)),
        ("#PB3LYP/6-31G(d)", "RB3LYP", 1, ("b3lyp", "6-31G(d)", "restricted")),
        ("#PROB3LYP/6-31G(d)", "ROB3LYP", 2, ("b3lyp", "6-31G(d)", "restricted_open")),
        # An MP2 job prints the Hartree-Fock label: neither reading holds it, so nothing settles the head.
        ("#NMP2/6-31G(d)", "RHF", 1, None),
        ("#NMP2/6-31G(d)", "RMP2", 1, ("mp2", "6-31G(d)", "restricted")),
        ("#NUMP2/6-31G(d)", "UMP2", 2, ("mp2", "6-31G(d)", "unrestricted")),
    ],
)
def test_the_scf_label_settles_a_head_with_no_blank(route, label, multiplicity, expected):
    level = level_of_theory(_synthetic([" " + route], multiplicity=multiplicity, scf_label=label))
    if expected is None:
        assert level is None
    else:
        assert (level.method, level.basis, level.spin_treatment) == expected


def test_a_head_with_a_blank_is_not_read_through_the_label():
    level = level_of_theory(_synthetic([" #P B3LYP/6-31G(D) Opt"], scf_label="UB3LYP"))
    assert (level.method, level.spin_treatment) == ("b3lyp", "restricted")


def test_the_hash_is_dropped_in_the_step_comparison_too():
    text = _two_steps("#UB3LYP/6-31G(D) Opt", "#P Geom=AllCheck UB3LYP/6-31G(D) Freq", None, None)
    assert len(read_gaussian_log(text).job_steps) == 2
    text = _two_steps("#B3LYP/6-31G(D) Opt", "#P Geom=AllCheck HF/6-31G(D) Freq", None, None)
    with pytest.raises(EssLogReadError):
        read_gaussian_log(text)


def test_the_arc_hashed_route_log_is_read_when_at_hand():
    path = Path.home() / "code" / "ARC" / "arc" / "testing" / "rotor_scans" / "scan_2D_relaxed_OCdOO.log"
    if not path.is_file():
        pytest.skip("the ARC test log is not on this machine")
    # A multi-job scan log: its steps are not asserted here, only that the route's method is not read as '#b3lyp'.
    text = "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[:600]) + "\n"
    level = level_of_theory(read_gaussian_log(text))
    assert level is not None and level.method == "b3lyp" and level.basis == "6-31G(D)"


def test_a_correlated_step_with_no_charge_line_states_no_electronic_energy():
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " ----------", " #p b2plypd3/def2tzvp", " ----------",
        " SCF Done:  E(RB2PLYPD3) =  -76.2000000000     A.U. after   10 cycles",
        " E2(B2PLYPD3) =    -0.1234567890D+00 E(B2PLYPD3) =    -0.7632345679D+02",
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.", "",
    ])
    log = read_gaussian_log(text)
    assert log.job_steps[-1].printed_correlation_energy
    assert log.electronic_energy_hartree is None


def test_a_plain_step_with_no_charge_line_keeps_its_energy_and_the_route_is_not_scanned():
    text = "\n".join([
        " Entering Gaussian System, Link 0=<path>/g16",
        " ----------", " #p b3lyp/6-31g(d) ccsd=(t)", " ----------",
        " CCSD(T)= a title that starts like an energy",
        " SCF Done:  E(RB3LYP) =  -76.2000000000     A.U. after   10 cycles",
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.", "",
    ])
    # The line right after the route box is read (nothing separates it from the output); only the box itself is skipped.
    log = read_gaussian_log(text)
    assert log.electronic_energy_hartree is None
    route_only = text.replace(" CCSD(T)= a title that starts like an energy\n", "")
    assert read_gaussian_log(route_only).electronic_energy_hartree == pytest.approx(-76.2)
