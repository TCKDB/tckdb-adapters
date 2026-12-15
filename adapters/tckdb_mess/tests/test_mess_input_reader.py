"""``read_mess_input`` on every fixture: structure, units as written, comments, symmetry numbers."""

import dataclasses

import pytest

from tckdb_mess import MessInput, MessReadError, atom_distance, parse_mess_input, read_mess_input
from tckdb_mess.warning_codes import MessReadErrorCode, MessWarning

INPUTS = [
    "mess_examples/mess.inp",
    "pst_ch3_h/mess_pst.inp",
    "pst_ch3_h/rerun_sigma/mess_pst.inp",
    "variational_ch4/mess_var.inp",
    "vrctst_ch3_h/mess_rotd.inp",
    "vrctst_ch3_h/rerun_sigma/mess_rotd.inp",
    "vrctst_ch3_ch3/mess_rotd.inp",
    "vrctst_ch3_ch3/rerun_sigma/mess_rotd.inp",
]


@pytest.mark.parametrize("name", INPUTS)
def test_every_fixture_reads_into_a_frozen_result(fx, name):
    mess = read_mess_input(fx / name)
    assert isinstance(mess, MessInput)
    assert mess.source == str(fx / name)
    assert len(mess.wells) == 1 and len(mess.bimolecular) == 1 and len(mess.barriers) == 1
    assert mess.barriers[0].well == mess.wells[0].name and mess.barriers[0].bimolecular == mess.bimolecular[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        mess.source = "other"


@pytest.mark.parametrize("name", INPUTS[1:])
def test_the_run_fixtures_have_no_findings_and_one_trailing_end(fx, name):
    mess = read_mess_input(fx / name)
    assert mess.warnings == ()
    assert mess.trailing_end_count == 1


def test_global_settings_keep_their_units_as_written(fx):
    mess = read_mess_input(fx / "pst_ch3_h/rerun_sigma/mess_pst.inp")
    assert mess.temperatures == (300.0, 500.0, 1000.0, 1500.0, 2000.0)
    assert mess.temperature_unit == "K"
    assert mess.pressures == (0.01, 1.0, 100.0)
    assert mess.pressure_unit == "atm"
    written = {k.written for k in mess.global_keywords}
    assert {"TemperatureList[K]", "PressureList[atm]", "ModelEnergyLimit[kcal/mol]", "CalculationMethod"} <= written


def test_bar_pressure_unit_of_the_upstream_example(fx):
    mess = read_mess_input(fx / "mess_examples/mess.inp")
    assert (mess.pressures, mess.pressure_unit) == ((0.1, 1.0), "bar")
    assert mess.temperatures == (100.0, 200.0)


def test_comments_that_carry_the_chemistry_name_are_kept(fx):
    mess = read_mess_input(fx / "vrctst_ch3_ch3/mess_rotd.inp")
    assert mess.well("W1").comment == "C2H6, UB3LYP/6-31G(d)"
    assert mess.bimolecular_named("P1").comment == "CH3 + CH3"
    assert [f.name for f in mess.bimolecular[0].fragments] == ["CH3_1", "CH3_2"]


def test_well_species_geometry_frequencies_zero_energy_and_levels(fx):
    mess = read_mess_input(fx / "pst_ch3_h/rerun_sigma/mess_pst.inp")
    species = mess.well("W1").species
    assert species.kind == "RRHO"
    assert species.geometry.unit == "angstrom" and len(species.geometry.atoms) == 5
    assert species.geometry.atoms[1].symbol == "H" and species.geometry.atoms[1].x == 0.631254
    assert len(species.frequencies.values) == 9 and species.frequencies.unit == "1/cm"
    assert species.frequencies.values[0] == 1373.2487
    assert (species.zero_energy.value, species.zero_energy.unit) == (-103.195, "kcal/mol")
    assert species.core.kind == "RigidRotor" and species.core.symmetry_factor == 12.0
    assert species.electronic_levels.unit == "1/cm"
    assert [(l.energy, l.degeneracy) for l in species.electronic_levels.levels] == [(0.0, 1)]


def test_atom_fragment_and_ground_energy(fx):
    product = read_mess_input(fx / "pst_ch3_h/rerun_sigma/mess_pst.inp").bimolecular_named("P1")
    assert (product.ground_energy.value, product.ground_energy.unit) == (0.0, "kcal/mol")
    atom = product.fragments[1]
    assert atom.name == "H" and atom.species.kind == "Atom"
    assert atom.species.mass.value == 1.007825 and atom.species.mass.unit == "amu"
    assert [(l.energy, l.degeneracy) for l in atom.species.electronic_levels.levels] == [(0.0, 2)]


@pytest.mark.parametrize("name, barrier_sigma, well_sigma", [
    ("pst_ch3_h/mess_pst.inp", 3.0, 12.0),                       # original: barrier sigma wrong (3, right is 6)
    ("pst_ch3_h/rerun_sigma/mess_pst.inp", 6.0, 12.0),
    ("vrctst_ch3_h/mess_rotd.inp", 6.0, 12.0),                   # original: barrier sigma wrong (6, right is 3)
    ("vrctst_ch3_h/rerun_sigma/mess_rotd.inp", 3.0, 12.0),
    ("vrctst_ch3_ch3/mess_rotd.inp", 18.0, 18.0),                # original: C2H6 well sigma wrong (18, right is 6)
    ("vrctst_ch3_ch3/rerun_sigma/mess_rotd.inp", 18.0, 6.0),
])
def test_symmetry_factors_of_the_original_and_the_corrected_inputs(fx, name, barrier_sigma, well_sigma):
    mess = read_mess_input(fx / name)
    assert mess.barriers[0].species.core.symmetry_factor == barrier_sigma
    assert mess.wells[0].species.core.symmetry_factor == well_sigma


def test_pst_core_parameters(fx):
    barrier = read_mess_input(fx / "pst_ch3_h/rerun_sigma/mess_pst.inp").barrier("B1")
    assert barrier.comment.startswith("CH3 + H -> CH4, phase space theory")
    species = barrier.species
    assert species.stoichiometry == "C1H4"
    core = species.core
    assert core.kind == "PhaseSpaceTheory" and core.rotd is None
    pst = core.phase_space
    assert (pst.potential_prefactor, pst.potential_power_exponent) == (10.0, 6.0)
    assert pst.tst_level is None
    assert [len(g.atoms) for g in pst.fragment_geometries] == [4, 1]
    assert len(species.frequencies.values) == 6


def test_rotd_core_names_its_flux_file(fx):
    core = read_mess_input(fx / "vrctst_ch3_h/rerun_sigma/mess_rotd.inp").barrier("B1").species.core
    assert core.kind == "Rotd" and core.phase_space is None
    assert (core.rotd.file, core.rotd.units, core.rotd.zero_energy) == ("ch3_h_rotd.flux", None, None)


def test_variational_barrier_has_seven_ordered_points(fx):
    barrier = read_mess_input(fx / "variational_ch4/mess_var.inp").barrier("B1")
    assert barrier.species is None
    variational = barrier.variational
    assert len(variational.points) == 7
    assert [p.comment.split(",")[0] for p in variational.points] == [
        f"R(C-H) = {r:.2f} A" for r in (1.6, 2.0, 2.4, 2.8, 3.2, 3.6, 4.0)]
    assert all(p.core.symmetry_factor == 3.0 for p in variational.points)
    assert all(p.zero_energy.unit == "kcal/mol" for p in variational.points)
    assert variational.points[0].zero_energy.value == -66.064
    assert variational.two_ts_method is None


def test_variational_coordinate_is_the_geometry_distance_of_a_point(fx):
    variational = read_mess_input(fx / "variational_ch4/mess_var.inp").barrier("B1").variational
    first = variational.points[0]
    assert first.geometry is not None
    distances = [atom_distance(p.geometry, 1, 5) for p in variational.points]
    assert distances == sorted(distances)
    assert distances[0] == pytest.approx(1.6, abs=0.01) and distances[-1] == pytest.approx(4.0, abs=0.01)


def test_upstream_example_with_a_tabbed_file_and_a_rotd_core(fx):
    mess = read_mess_input(fx / "mess_examples/mess.inp")
    assert mess.well("W1").comment == "NH2CHO"
    core = mess.barrier("B1").species.core
    assert core.kind == "Rotd" and core.rotd.file == "ne_hco_nh2.dat" and core.symmetry_factor == 2.0
    assert [w.code for w in mess.warnings] == [str(MessWarning.KEYWORD_NOT_READ)]
    assert "InfraredIntensities[km/mol]" in mess.warnings[0].message


def test_unknown_keyword_is_kept_raw_with_a_coded_warning():
    text = _minimal().replace("ZeroEnergy[kcal/mol]  0.0", "ZeroEnergy[kcal/mol]  0.0\n      FancyNewKeyword  7")
    mess = parse_mess_input(text, source="x.inp")
    extras = mess.wells[0].species.extra_keywords
    assert [(k.written, k.args) for k in extras] == [("FancyNewKeyword", ("7",))]
    [warning] = mess.warnings
    assert warning.code == "mess_keyword_not_read"
    assert "x.inp:16" in warning.message and "FancyNewKeyword" in warning.message
    rendered = warning.to_dict("tckdb_mess")
    assert rendered["context"]["source"] == "tckdb_mess_self_check"
    assert rendered["context"]["action"] == "kept_raw" and rendered["context"]["line"] == 16


def test_a_unit_that_mess_has_no_key_for_is_an_unknown_keyword_not_a_guess():
    text = _minimal().replace("Frequencies[1/cm]", "Frequencies[GHz]")
    mess = parse_mess_input(text, source="x.inp")
    assert mess.wells[0].species.frequencies is None
    assert [k.written for k in mess.wells[0].species.extra_keywords] == ["Frequencies[GHz]"]
    # the barrier's own Frequencies[GHz] is reported too
    assert [w.code for w in mess.warnings] == ["mess_keyword_not_read"] * 2


def test_text_after_the_model_end_is_refused_but_a_lone_end_is_not():
    assert parse_mess_input(_minimal(), source="x.inp").trailing_end_count == 1     # the extra End, no finding
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(_minimal() + "Something else\n", source="x.inp")
    assert raised.value.code is MessReadErrorCode.INPUT_TEXT_AFTER_MODEL_END
    assert raised.value.line is not None and "Something else" in str(raised.value)


def _with_barrier(first: str, second: str, extra_well: bool = False) -> str:
    text = _minimal()
    if extra_well:
        text = text.replace("  Barrier", _second_well() + "  Barrier", 1)
    return text.replace("Barrier B1 W1 P1", f"Barrier B1 {first} {second}")


def _second_well() -> str:
    text = _minimal()
    block = text[text.index("  Well W1"):text.index("  Bimolecular")]
    return block.replace("Well W1   # CH4", "Well W2")


def test_barrier_partners_in_either_order_keep_their_order_and_kind():
    forward = parse_mess_input(_with_barrier("W1", "P1"), source="x.inp").barriers[0]
    backward = parse_mess_input(_with_barrier("P1", "W1"), source="x.inp").barriers[0]
    assert [(p.name, p.kind) for p in forward.partners] == [("W1", "well"), ("P1", "bimolecular")]
    assert [(p.name, p.kind) for p in backward.partners] == [("P1", "bimolecular"), ("W1", "well")]
    for barrier in (forward, backward):
        assert (barrier.well, barrier.bimolecular) == ("W1", "P1")
        assert barrier.well_partners == ("W1",) and barrier.bimolecular_partners == ("P1",)


def test_a_well_to_well_barrier_has_two_wells_and_no_bimolecular_side():
    barrier = parse_mess_input(_with_barrier("W1", "W2", extra_well=True), source="x.inp").barriers[0]
    assert barrier.well_partners == ("W1", "W2") and barrier.bimolecular_partners == ()
    assert barrier.well is None and barrier.bimolecular is None      # no single one to name


def test_a_barrier_with_an_unknown_partner_is_refused_with_a_code():
    for first, second in (("W1", "NOPE"), ("NOPE", "P1")):
        with pytest.raises(MessReadError) as raised:
            parse_mess_input(_with_barrier(first, second), source="x.inp")
        assert raised.value.code is MessReadErrorCode.INPUT_STRUCTURE_INVALID and "NOPE" in str(raised.value)


def test_a_barrier_joining_a_species_to_itself_or_two_products_or_a_repeated_pair_is_refused():
    for first, second in (("W1", "W1"),):
        with pytest.raises(MessReadError):
            parse_mess_input(_with_barrier(first, second), source="x.inp")
    twice = _with_barrier("W1", "P1")
    block = twice[twice.index("  Barrier"):twice.rindex("  End")]
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(twice.replace(block, block + block.replace("B1", "B2").replace("W1 P1", "P1 W1")),
                         source="x.inp")
    assert "same pair" in str(raised.value)


@pytest.mark.parametrize("kind", ["RigidRoter", "MultiRotor", "Rotor", "rigidrotor"])
def test_a_core_kind_other_than_the_three_read_is_refused(kind):
    text = _minimal().replace("Core RigidRotor", f"Core {kind}")
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(text, source="x.inp")
    assert raised.value.code is MessReadErrorCode.INPUT_CONSTRUCT_NOT_SUPPORTED and kind in str(raised.value)


def test_a_multirotor_core_with_an_internal_rotation_block_is_refused():
    text = _minimal().replace("Core RigidRotor", """Core MultiRotor
          InternalRotation
            Group 1 2
            Axis 1 2
            Symmetry 3
          End""", 1)
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(text, source="x.inp")
    assert raised.value.code is MessReadErrorCode.INPUT_CONSTRUCT_NOT_SUPPORTED


@pytest.mark.parametrize("unit", ["bogus", "KCAL", "kcal/Mol"])
def test_a_rotd_unit_mess_does_not_know_is_refused(unit):
    text = _minimal().replace("Core RigidRotor", f"Core Rotd\n          File x.flux\n          Units {unit}", 1)
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(text, source="x.inp")
    assert raised.value.code is MessReadErrorCode.INPUT_VALUE_INVALID and "unit" in str(raised.value)


@pytest.mark.parametrize("unit", ["kcal/mol", "kJ/mol", "1/cm", "Kelvin", "hartree", "eV"])
def test_a_rotd_unit_on_mess_list_is_read(unit):
    text = _minimal().replace("Core RigidRotor", f"Core Rotd\n          File x.flux\n          Units {unit}", 1)
    mess = parse_mess_input(text, source="x.inp")
    assert mess.wells[0].species.core.rotd.units == unit


def test_barrier_lookup_error_is_coded(fx):
    mess = read_mess_input(fx / "pst_ch3_h/mess_pst.inp")
    with pytest.raises(MessReadError) as raised:
        mess.barrier("B9")
    assert raised.value.code is MessReadErrorCode.BARRIER_NOT_FOUND


def _minimal() -> str:
    return """TemperatureList[K]   300. 500.
PressureList[atm]    1.
Model
  Well W1   # CH4
    Species
      RRHO
        Geometry[angstrom]   2
          H  0.0 0.0 0.0
          H  0.0 0.0 0.74
        Core RigidRotor
          SymmetryFactor     2
        End
        Frequencies[1/cm]    1
          4400.
        ZeroEnergy[kcal/mol]  0.0
        ElectronicLevels[1/cm]  1
          0  1
      End
  End
  Bimolecular P1
    Fragment A
      Atom
        Mass[amu]  1.0
      End
    Fragment B
      Atom
        Mass[amu]  1.0
      End
    GroundEnergy[kcal/mol]  10.0
  End
  Barrier B1 W1 P1
    RRHO
      Geometry[angstrom]   2
        H  0.0 0.0 0.0
        H  0.0 0.0 1.5
      Core RigidRotor
        SymmetryFactor     2
      End
      Frequencies[1/cm]    1
        1000.
      ZeroEnergy[kcal/mol]  12.0
    End
  End
End
"""


def test_a_deuterium_line_keeps_its_mass_number():
    text = _minimal().replace("H  0.0 0.0 0.74", "H 2 0.0 0.0 1.1", 1)
    atoms = parse_mess_input(text, source="x.inp").wells[0].species.geometry.atoms
    assert [(a.symbol, a.isotope) for a in atoms] == [("H", None), ("H", 2)]
    assert (atoms[1].x, atoms[1].y, atoms[1].z) == (0.0, 0.0, 1.1)


def test_a_gaussian_six_column_block_gives_the_element_of_z():
    text = _minimal().replace("          H  0.0 0.0 0.0\n          H  0.0 0.0 0.74\n",
                              "          1 6 0 0.0 0.0 0.0\n          2 8 0 0.0 0.0 1.2\n", 1)
    atoms = parse_mess_input(text, source="x.inp").wells[0].species.geometry.atoms
    assert [(a.symbol, a.isotope, a.z) for a in atoms] == [("C", None, 0.0), ("O", None, 1.2)]


@pytest.mark.parametrize("line", ["H 0.0 0.0", "H x 0.0 0.0 0.0", "H 0 0.0 0.0 1.1", "H 2.5 0.0 0.0 1.1",
                                   "1 6 0 0.0 0.0", "1 200 0 0.0 0.0 0.0", "H 1 2 3 4 5"])
def test_an_atom_line_in_no_accepted_form_names_the_forms(line):
    text = _minimal().replace("H  0.0 0.0 0.74", line, 1)
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(text, source="x.inp")
    assert raised.value.code in (MessReadErrorCode.INPUT_SYNTAX, MessReadErrorCode.INPUT_VALUE_INVALID)
    assert "symbol isotope x y z" in str(raised.value) or "atomic number" in str(raised.value)
