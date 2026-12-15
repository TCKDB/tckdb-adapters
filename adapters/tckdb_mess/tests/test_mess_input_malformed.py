"""A malformed MESS input raises a coded error naming the file and the line; nothing is read in part."""

import pytest

from tckdb_mess import MessReadError, parse_mess_input, read_mess_input
from tckdb_mess.warning_codes import MessReadErrorCode as E

from test_mess_input_reader import _minimal


def _read(text):
    with pytest.raises(MessReadError) as raised:
        parse_mess_input(text, source="m.inp")
    return raised.value


CASES = [
    # (id, text, code, line or None, a fragment of the message)
    ("no_model", "TemperatureList[K] 300.\n", E.INPUT_STRUCTURE_INVALID, None, "no Model block"),
    ("truncated", _minimal().rsplit("  Barrier", 1)[0], E.INPUT_BLOCK_NOT_CLOSED, 3, "Model opened here has no End"),
    ("geometry_short", _minimal().replace("Geometry[angstrom]   2\n          H  0.0 0.0 0.0\n",
                                          "Geometry[angstrom]   3\n          H  0.0 0.0 0.0\n"),
     E.INPUT_SYNTAX, 10, "atom line must be"),
    ("text_after_count", _minimal().replace("Frequencies[1/cm]    1\n          4400.", "Frequencies[1/cm]    1 extra\n          4400."),
     E.INPUT_SYNTAX, 13, "nothing else on its line"),
    ("frequencies_short", _minimal().replace("Frequencies[1/cm]    1\n          4400.", "Frequencies[1/cm]    2\n          4400.")
     .replace("ZeroEnergy[kcal/mol]  0.0\n        Elec", "ZeroEnergy[kcal/mol]  0.0\n        Elec"),
     E.INPUT_SYNTAX, 13, "announces 2 numbers"),
    ("zero_symmetry", _minimal().replace("SymmetryFactor     2", "SymmetryFactor     0", 1), E.INPUT_VALUE_INVALID, 11,
     "must be positive"),
    ("not_a_number", _minimal().replace("4400.", "44x0."), E.INPUT_SYNTAX, 13, "announces 1 numbers"),
    ("bad_zero_energy", _minimal().replace("ZeroEnergy[kcal/mol]  0.0", "ZeroEnergy[kcal/mol]  zero"), E.INPUT_VALUE_INVALID,
     15, "'zero' is not a number"),
    ("infinite", _minimal().replace("ZeroEnergy[kcal/mol]  0.0", "ZeroEnergy[kcal/mol]  inf"), E.INPUT_VALUE_INVALID, 15,
     "is not finite"),
    ("stray_data_line", _minimal().replace("Model\n", "Model\n  300.\n"), E.INPUT_SYNTAX, 4, "not a keyword"),
    ("end_with_nothing_open", "End\n", E.INPUT_SYNTAX, 1, "End with no block open"),
    ("text_after_end", _minimal().replace("      End\n  End\n  Bimolecular", "      End junk\n  End\n  Bimolecular"), E.INPUT_SYNTAX, 18,
     "text after End"),
    ("rotor", _minimal().replace("        Core RigidRotor\n          SymmetryFactor     2\n        End\n",
                                 "        Rotor\n          Geometry[angstrom] 1\n            H 0 0 0\n        End\n", 1),
     E.INPUT_CONSTRUCT_NOT_SUPPORTED, 10, "Rotor is not read"),
    ("tunneling", _minimal().replace("      Core RigidRotor\n        SymmetryFactor     2\n      End\n      Frequencies[1/cm]    1\n        1000.",
                                     "      Tunneling Eckart\n        ImaginaryFrequency[1/cm] 100.\n      End\n      Frequencies[1/cm]    1\n        1000."),
     E.INPUT_CONSTRUCT_NOT_SUPPORTED, 36, "Tunneling is not read"),
    ("well_without_species", _minimal().replace("    Species\n      RRHO", "    Foo 1\n      RRHO", 1), E.INPUT_STRUCTURE_INVALID, 4,
     "exactly one Species"),
    ("one_fragment", _minimal().replace("    Fragment B\n      Atom\n        Mass[amu]  1.0\n      End\n", ""),
     E.INPUT_STRUCTURE_INVALID, 20, "exactly two Fragment blocks"),
    ("no_ground_energy", _minimal().replace("    GroundEnergy[kcal/mol]  10.0\n", ""), E.INPUT_STRUCTURE_INVALID, 20,
     "states no GroundEnergy"),
    ("barrier_unknown_well", _minimal().replace("Barrier B1 W1 P1", "Barrier B1 W9 P1"), E.INPUT_STRUCTURE_INVALID, 31,
     "not a well or bimolecular"),
    ("barrier_wrong_arity", _minimal().replace("Barrier B1 W1 P1", "Barrier B1 W1"), E.INPUT_STRUCTURE_INVALID, 31,
     "exactly three names"),
    ("duplicate_name", _minimal().replace("Bimolecular P1", "Bimolecular W1"), E.INPUT_STRUCTURE_INVALID, 20,
     "used twice"),
    ("well_name_missing", _minimal().replace("Well W1   # CH4", "Well   # CH4"), E.INPUT_STRUCTURE_INVALID, 4,
     "exactly one name"),
    ("duplicate_keyword", _minimal().replace("ZeroEnergy[kcal/mol]  0.0", "ZeroEnergy[kcal/mol]  0.0\n        ZeroEnergy[kcal/mol]  1.0"),
     E.INPUT_SYNTAX, 16, "given more than once"),
    ("text_after_rrho", _minimal().replace("      RRHO\n", "      RRHO extra\n", 1), E.INPUT_SYNTAX, 6, "text after RRHO"),
    ("degeneracy_zero", _minimal().replace("          0  1\n      End", "          0  0\n      End", 1),
     E.INPUT_VALUE_INVALID, 17, "at least 1"),
]


@pytest.mark.parametrize("text, code, line, fragment", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_a_malformed_input_is_refused_with_a_code_the_file_and_the_line(text, code, line, fragment):
    error = _read(text)
    assert error.code is code
    assert fragment in str(error)
    assert error.path == "m.inp" and error.line == line
    where = "m.inp" if line is None else f"m.inp:{line}"
    assert str(error).startswith(f"[{code}] {where}: ")


def test_rotd_without_a_file_and_pst_with_a_bad_level_are_refused():
    rotd = _minimal().replace("      Core RigidRotor\n        SymmetryFactor     2\n      End\n      Frequencies[1/cm]    1\n        1000.",
                              "      Core Rotd\n        SymmetryFactor     2\n      End\n      Frequencies[1/cm]    1\n        1000.")
    assert _read(rotd).code is E.INPUT_STRUCTURE_INVALID and "needs a File" in str(_read(rotd))
    pst = _minimal().replace("      Core RigidRotor\n        SymmetryFactor     2\n      End\n      Frequencies[1/cm]    1\n        1000.",
                             "      Core PhaseSpaceTheory\n        PotentialPrefactor[au] 10\n        PotentialPowerExponent 6\n"
                             "        TSTLevel Fancy\n      End\n      Frequencies[1/cm]    1\n        1000.")
    assert _read(pst).code is E.INPUT_VALUE_INVALID and "TSTLevel must be one of" in str(_read(pst))


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(MessReadError) as raised:
        read_mess_input(tmp_path / "gone.inp")
    assert raised.value.code is E.FILE_UNREADABLE and "gone.inp" in str(raised.value)


def test_a_file_that_is_not_text_is_refused(tmp_path):
    path = tmp_path / "binary.inp"
    path.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(MessReadError) as raised:
        read_mess_input(path)
    assert raised.value.code is E.FILE_UNREADABLE


def test_every_error_message_is_ascii():
    for case in CASES:
        error = _read(case[1])
        assert str(error).isascii()
