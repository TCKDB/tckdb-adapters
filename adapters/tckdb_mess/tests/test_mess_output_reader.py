"""``read_mess_output`` on every fixture: tables, labels, units, ``***`` and the rates quoted in file_formats.md."""

import dataclasses

import pytest

from tckdb_mess import MessOutput, MessReadError, parse_mess_output, read_mess_output
from tckdb_mess.mess_output import (
    CAPTURE_ESCAPE,
    HIGH_PRESSURE_BY_REACTANT,
    PRESSURE_SPECIES,
    SPECIES_SPECIES,
    TEMPERATURE_PRESSURE,
    TEMPERATURE_SPECIES,
)
from tckdb_mess.warning_codes import MessReadErrorCode

OUTPUTS = [
    "mess_examples/mess.out",
    "pst_ch3_h/mess_pst.out",
    "pst_ch3_h/rerun_sigma/mess_pst.out",
    "variational_ch4/mess_var.out",
    "vrctst_ch3_h/mess_rotd.out",
    "vrctst_ch3_h/rerun_sigma/mess_rotd.out",
    "vrctst_ch3_ch3/mess_rotd.out",
    "vrctst_ch3_ch3/rerun_sigma/mess_rotd.out",
]


@pytest.mark.parametrize("name", OUTPUTS)
def test_every_fixture_reads_without_a_finding(fx, name):
    out = read_mess_output(fx / name)
    assert isinstance(out, MessOutput)
    assert out.warnings == ()
    assert (out.unimolecular_rate_unit, out.bimolecular_rate_unit) == ("1/sec", "cm^3/sec")
    assert out.energy_unit == "kcal/mol"
    kinds = {t.kind for t in out.tables}
    assert kinds == {SPECIES_SPECIES, HIGH_PRESSURE_BY_REACTANT, CAPTURE_ESCAPE, PRESSURE_SPECIES,
                     TEMPERATURE_SPECIES, TEMPERATURE_PRESSURE}
    with pytest.raises(dataclasses.FrozenInstanceError):
        out.source = "other"


def test_header_tables_of_the_ch3_ch3_run(fx):
    out = read_mess_output(fx / "vrctst_ch3_ch3/rerun_sigma/mess_rotd.out")
    assert [(w.name, w.ground_energy, w.dissociation_limit) for w in out.wells] == [("W1", -86.8, 0.0)]
    assert [(b.name, b.ground_energy) for b in out.bimolecular] == [("P1", 0.0)]
    [barrier] = out.barriers
    assert (barrier.name, barrier.height, barrier.well, barrier.bimolecular) == ("B1", 0.0, "W1", "P1")
    assert out.bound_groups and out.bound_groups[0].startswith("B1/0:")


def test_table_counts_for_five_temperatures_and_three_pressures(fx):
    out = read_mess_output(fx / "vrctst_ch3_h/mess_rotd.out")
    assert len(out.tables_of(SPECIES_SPECIES)) == 20            # per temperature: high pressure + 3 pressures
    assert sum(t.high_pressure for t in out.tables_of(SPECIES_SPECIES)) == 5
    assert len(out.tables_of(PRESSURE_SPECIES)) == 10           # two reactants x five temperatures
    assert len(out.tables_of(TEMPERATURE_SPECIES)) == 6         # two reactants x three pressures
    assert [t.channel for t in out.tables_of(TEMPERATURE_PRESSURE)] == ["W1->P1", "P1->W1", "W1->", "P1->"]
    assert len(out.tables_of(HIGH_PRESSURE_BY_REACTANT)) == 2
    assert len(out.tables_of(CAPTURE_ESCAPE)) == 1


@pytest.mark.parametrize("name, k_300", [
    ("vrctst_ch3_h/mess_rotd.out", 1.25e-10),                # barrier sigma 6, wrong: k is half what it should be
    ("vrctst_ch3_h/rerun_sigma/mess_rotd.out", 2.49e-10),
    ("pst_ch3_h/mess_pst.out", 4.27e-10),                    # barrier sigma 3, wrong: k is twice what it should be
    ("pst_ch3_h/rerun_sigma/mess_pst.out", 2.13e-10),
    ("variational_ch4/mess_var.out", 2.82e-10),
    ("vrctst_ch3_ch3/mess_rotd.out", 8.67e-11),
    ("vrctst_ch3_ch3/rerun_sigma/mess_rotd.out", 8.67e-11),  # recombination does not depend on the well's sigma
])
def test_high_pressure_recombination_rate_at_300_k(fx, name, k_300):
    out = read_mess_output(fx / name)
    assert out.high_pressure_rate("P1", "W1", 300.0) == k_300
    assert out.high_pressure_rate("W1", "W1", 300.0) is None      # ``***``: no value, not zero


def test_dissociation_rate_follows_the_well_sigma(fx):
    original = read_mess_output(fx / "vrctst_ch3_ch3/mess_rotd.out")
    rerun = read_mess_output(fx / "vrctst_ch3_ch3/rerun_sigma/mess_rotd.out")
    assert original.high_pressure_rate("W1", "P1", 300.0) == 2.7e-47
    assert rerun.high_pressure_rate("W1", "P1", 300.0) == 8.99e-48          # 2.7e-47 / 3
    assert original.rate("P1", "W1", 300.0, 0.01) == 4.52e-11
    assert rerun.rate("P1", "W1", 300.0, 0.01) == 5.88e-11


def test_falloff_rates_of_the_ch3_h_runs(fx):
    out = read_mess_output(fx / "vrctst_ch3_h/mess_rotd.out")
    assert out.rate("P1", "W1", 300.0, 0.01) == 2.01e-11
    assert out.rate("P1", "W1", 300.0, 1.0) == 1.02e-10
    assert out.rate("P1", "W1", 300.0, 100.0) == 1.24e-10
    with pytest.raises(KeyError):
        out.rate("P1", "W1", 300.0, 7.0)
    with pytest.raises(KeyError):
        out.high_pressure_rate("P1", "W1", 310.0)


def test_pressure_unit_is_read_from_the_title_whatever_it_is(fx):
    atm = read_mess_output(fx / "vrctst_ch3_h/mess_rotd.out")
    bar = read_mess_output(fx / "mess_examples/mess.out")
    assert {t.pressure_unit for t in atm.tables_of(SPECIES_SPECIES) if not t.high_pressure} == {"atm"}
    assert {t.pressure_unit for t in bar.tables_of(SPECIES_SPECIES) if not t.high_pressure} == {"bar"}
    assert {t.pressure_unit for t in bar.tables_of(PRESSURE_SPECIES)} == {"bar"}
    assert bar.tables_of(PRESSURE_SPECIES)[0].row_axis == "P(bar)"


def test_temperature_pressure_table_has_a_high_pressure_row_and_star_cells(fx):
    out = read_mess_output(fx / "vrctst_ch3_h/mess_rotd.out")
    table = out.temperature_pressure_table("W1->P1")
    assert table.row_axis == "P\\T"
    assert table.row_labels == ("0.01", "1", "100", "O-O")
    assert table.column_labels == ("300", "500", "1e+03", "1.5e+03", "2e+03")
    assert table.row_numbers == (0.01, 1.0, 100.0, None)
    assert table.column_numbers == (300.0, 500.0, 1000.0, 1500.0, 2000.0)
    assert table.cell("0.01", "300") is None
    assert table.cell("O-O", "300") == 3.88e-61
    assert table.cell("100", "2e+03") == 1.16e+04
    assert out.temperature_pressure_table("W1->").channel == "W1->"
    with pytest.raises(KeyError):
        out.temperature_pressure_table("W9->P1")


def test_species_labels_are_the_names_of_the_input(fx):
    out = read_mess_output(fx / "vrctst_ch3_ch3/mess_rotd.out")
    first = out.tables_of(SPECIES_SPECIES)[0]
    assert first.row_labels == ("W1", "P1") and first.column_labels == ("W1", "P1")
    loss = out.tables_of(PRESSURE_SPECIES)[0]
    assert (loss.reactant, loss.temperature_k, loss.column_labels) == ("W1", 300.0, ("P1", "Loss"))
    capture = out.tables_of(TEMPERATURE_SPECIES)[0]
    assert capture.column_labels == ("P1", "Loss", "Capture")


def test_a_line_that_is_no_table_is_skipped_with_a_finding():
    text = _tiny() + "\nSomething MESS never prints\n"
    out = parse_mess_output(text, source="x.out")
    assert [w.code for w in out.warnings] == ["mess_output_text_not_read"]
    assert out.warnings[0].context["line"] == len(text.splitlines())


def _tiny() -> str:
    return """Unimolecular Rate Units: 1/sec;  Bimolecular Rate Units: cm^3/sec

Species-Species Rate Tables:

Temperature = 300 K

High Pressure Rate Coefficients:

From\\To         W1        P1
W1             ***  1.33e-60
P1        4.27e-10       ***
"""


def test_the_tiny_output_parses():
    out = parse_mess_output(_tiny(), source="x.out")
    assert out.high_pressure_rate("P1", "W1", 300.0) == 4.27e-10


@pytest.mark.parametrize("text, fragment, line", [
    (_tiny().replace("4.27e-10", "four"), "neither a number nor ***", 11),
    (_tiny().replace("P1        4.27e-10       ***", "P1        4.27e-10"), "header has 2 columns but this row has 1", 11),
    (_tiny().replace("Unimolecular Rate Units: 1/sec;  Bimolecular Rate Units: cm^3/sec", "units"), "no 'Unimolecular", None),
    ("Unimolecular Rate Units: 1/sec;  Bimolecular Rate Units: cm^3/sec\n", "no rate table", None),
    (_tiny().replace("High Pressure Rate Coefficients:", "Pressure-ish:"), "must be followed by", 7),
])
def test_a_malformed_output_raises_a_coded_error_naming_file_and_line(text, fragment, line):
    with pytest.raises(MessReadError) as raised:
        parse_mess_output(text, source="x.out")
    error = raised.value
    assert error.code is MessReadErrorCode.OUTPUT_MALFORMED
    assert fragment in str(error) and str(error).startswith("[mess_output_malformed] x.out")
    assert error.path == "x.out" and error.line == line
    if line is not None:
        assert f"x.out:{line}" in str(error)


def test_a_missing_file_is_a_coded_error(tmp_path):
    with pytest.raises(MessReadError) as raised:
        read_mess_output(tmp_path / "nothing.out")
    assert raised.value.code is MessReadErrorCode.FILE_UNREADABLE


def _rounded_run(printed_temperatures, pressures=("1", "10")) -> str:
    """A Species-Species section with one high-pressure table and one table per pressure at each temperature."""
    lines = ["Unimolecular Rate Units: 1/sec;  Bimolecular Rate Units: cm^3/sec", "", "Species-Species Rate Tables:", ""]
    for number, temperature in enumerate(printed_temperatures, 1):
        lines += [f"Temperature = {temperature} K", "", "High Pressure Rate Coefficients:", "",
                  "From\\To         W1        P1", f"W1             ***  {number}.00e-60", "P1        4.27e-10       ***", ""]
        for pressure in pressures:
            lines += [f"Temperature = {temperature} K    Pressure = {pressure} atm", "",
                      "From\\To         W1        P1", f"W1             ***  {number}.00e-61", "P1        4.27e-11       ***", ""]
    return "\n".join(lines)


def _input_with(temperatures: str, pressures: str = "1. 10."):
    from tckdb_mess import parse_mess_input
    from tckdb_mess.mess_input import MessInput  # noqa: F401  (the type the reader takes)
    text = (f"TemperatureList[K] {temperatures}\nPressureList[atm] {pressures}\nModel\n  Well W1\n    Species\n"
            "      RRHO\n        Geometry[angstrom] 2\n          H 0 0 0\n          H 0 0 0.74\n"
            "        Core RigidRotor\n          SymmetryFactor 2\n        End\n        Frequencies[1/cm] 1\n          4400.\n"
            "        ZeroEnergy[kcal/mol] 0.0\n        ElectronicLevels[1/cm] 1\n          0 1\n      End\n  End\n"
            "  Bimolecular P1\n    Fragment A\n      Atom\n        Mass[amu] 1.0\n      End\n    Fragment B\n"
            "      Atom\n        Mass[amu] 1.0\n      End\n    GroundEnergy[kcal/mol] 10.0\n  End\n"
            "  Barrier B1 W1 P1\n    RRHO\n      Geometry[angstrom] 2\n        H 0 0 0\n        H 0 0 1.5\n"
            "      Core RigidRotor\n        SymmetryFactor 2\n      End\n      Frequencies[1/cm] 1\n        1000.\n"
            "      ZeroEnergy[kcal/mol] 12.0\n    End\n  End\nEnd\n")
    return parse_mess_input(text, source="m.inp")


def test_the_printed_conditions_are_the_rounded_numbers_without_an_input():
    out = parse_mess_output(_rounded_run(["298", "500"]), source="x.out")
    assert out.condition_source == "printed"
    assert [t.temperature_k for t in out.tables_of(SPECIES_SPECIES) if t.high_pressure] == [298.0, 500.0]


def test_298_15_is_restored_from_the_input_by_order():
    out = parse_mess_output(_rounded_run(["298", "1e+03"]), source="x.out", mess_input=_input_with("298.15 1000."))
    assert out.condition_source == "input" and out.warnings == ()
    assert [t.temperature_k for t in out.tables_of(SPECIES_SPECIES) if t.high_pressure] == [298.15, 1000.0]
    assert out.high_pressure_rate("P1", "W1", 298.15) == 4.27e-10
    assert out.rate("P1", "W1", 298.15, 10.0) == 4.27e-11


def test_1000_and_1004_print_alike_and_are_told_apart_by_the_input():
    text = _rounded_run(["1e+03", "1e+03"])
    with pytest.raises(MessReadError) as raised:                      # no input: the two cannot be told apart
        parse_mess_output(text, source="x.out")
    assert raised.value.code is MessReadErrorCode.OUTPUT_DUPLICATE_CONDITIONS and "1000" in str(raised.value)
    out = parse_mess_output(text, source="x.out", mess_input=_input_with("1000. 1004."))
    assert [t.temperature_k for t in out.tables_of(SPECIES_SPECIES) if t.high_pressure] == [1000.0, 1004.0]
    assert out.high_pressure_rate("P1", "W1", 1004.0) == 4.27e-10
    assert out.high_pressure_rate("W1", "P1", 1004.0) is not None
    assert out.high_pressure_rate("W1", "P1", 1000.0) != out.high_pressure_rate("W1", "P1", 1004.0)


def test_an_input_that_does_not_line_up_keeps_the_printed_numbers_and_says_so():
    out = parse_mess_output(_rounded_run(["298", "500"]), source="x.out", mess_input=_input_with("298.15 500. 600."))
    assert out.condition_source == "printed"
    assert [w.code for w in out.warnings] == ["mess_output_conditions_printed"]


def test_an_input_of_another_run_is_refused():
    with pytest.raises(MessReadError) as raised:
        parse_mess_output(_rounded_run(["298", "500"]), source="x.out", mess_input=_input_with("350. 500."))
    assert raised.value.code is MessReadErrorCode.OUTPUT_CONDITIONS_MISMATCH


def test_every_fixture_output_maps_to_its_input_without_a_finding(fx):
    from tckdb_mess import read_mess_input
    for name in OUTPUTS:
        out = read_mess_output(fx / name, mess_input=read_mess_input(fx / name.replace(".out", ".inp")))
        assert out.condition_source == "input" and out.warnings == (), name


def test_an_input_list_written_out_of_order_maps_as_mess_ran_it(fx):
    from tckdb_mess import parse_mess_input
    text = (fx / "vrctst_ch3_h/mess_rotd.inp").read_text()
    assert "300.  500.  1000.  1500.  2000." in text
    shuffled = parse_mess_input(text.replace("300.  500.  1000.  1500.  2000.", "2000. 300. 500. 1000. 1500."),
                                source="m.inp")
    assert shuffled.temperatures[0] == 2000.0 and shuffled.temperatures_as_run == (300.0, 500.0, 1000.0, 1500.0, 2000.0)
    out = read_mess_output(fx / "vrctst_ch3_h/mess_rotd.out", mess_input=shuffled)
    assert out.condition_source == "input" and out.warnings == ()
    assert [t.temperature_k for t in out.tables_of(SPECIES_SPECIES) if t.high_pressure] == [
        300.0, 500.0, 1000.0, 1500.0, 2000.0]


def test_a_duplicate_in_an_input_list_maps_once():
    mess = _input_with("1000. 298.15 1000. 1004.", pressures="10. 1. 10.")
    assert (mess.temperatures_as_run, mess.pressures_as_run) == ((298.15, 1000.0, 1004.0), (1.0, 10.0))
    out = parse_mess_output(_rounded_run(["298", "1e+03", "1e+03"]), source="x.out", mess_input=mess)
    assert out.condition_source == "input" and out.warnings == ()
    assert [t.temperature_k for t in out.tables_of(SPECIES_SPECIES) if t.high_pressure] == [298.15, 1000.0, 1004.0]
    assert sorted({t.pressure for t in out.tables_of(SPECIES_SPECIES) if not t.high_pressure}) == [1.0, 10.0]
