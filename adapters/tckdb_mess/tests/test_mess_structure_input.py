"""The VaReCoF ``structure.inp`` reader."""

import pytest

from tckdb_mess import MessReadError, MessReadErrorCode as E, parse_structure_input, read_structure_input

CH3_H = """Nonlinear
4
C   12        0.00000000    0.00000000    0.00000000
H   1         0.00000000    1.08231500    0.00000000
H   1         0.93731200   -0.54115700   -0.00000000
H   1        -0.93731200   -0.54115700    0.00000000
End

Monoatomic
H   1
End
"""


def test_the_two_runs_structure_files_read(fx):
    structure = read_structure_input(fx / "vrctst_ch3_h" / "structure.inp")
    assert [f.kind for f in structure.fragments] == ["Nonlinear", "Monoatomic"]
    methyl, atom = structure.fragments
    assert [(a.symbol, a.mass_number) for a in methyl.atoms] == [("C", 12), ("H", 1), ("H", 1), ("H", 1)]
    assert (methyl.atoms[2].x, methyl.atoms[2].y, methyl.atoms[2].z) == (0.937312, -0.541157, -0.0)
    assert [(a.symbol, a.mass_number, a.x) for a in atom.atoms] == [("H", 1, None)]
    assert [f.kind for f in read_structure_input(fx / "vrctst_ch3_ch3" / "structure.inp").fragments] == ["Nonlinear"] * 2


def test_a_linear_block_and_comments_read():
    structure = parse_structure_input("Linear  # CO2\n3\nO 16 0 0 -1.16\nC 12 0 0 0\nO 16 0 0 1.16\nEnd\n")
    assert structure.fragments[0].kind == "Linear" and len(structure.fragments[0].atoms) == 3
    assert structure.fragments[0].line == 1


@pytest.mark.parametrize("text, line", [
    ("", None),
    ("Bent\n3\nEnd\n", 1),
    ("Nonlinear\nthree\nEnd\n", 2),
    ("Nonlinear\n1\nC 12 0 0 0\nEnd\n", 2),
    ("Nonlinear\n3\nC 12 0 0 0\nH 1 0 0 1\nEnd\n", 5),
    ("Nonlinear\n2\nC 12 0 0\nH 1 0 0 1\nEnd\n", 3),
    ("Nonlinear\n2\nC 12 0 0 0\nH 1 0 0 x\nEnd\n", 4),
    ("Nonlinear\n2\nC twelve 0 0 0\nH 1 0 0 1\nEnd\n", 3),
    ("Nonlinear\n2\nC 12 0 0 0\nH 1 0 0 1\n", 1),
    ("Nonlinear\n2\nC 12 0 0 0\nH 1 0 0 1\nEnd extra\n", 1),
    ("Monoatomic\nH 1 0 0 0\nEnd\n", 2),
    ("Monoatomic\nEnd\n", 2),
    ("Nonlinear 4\n", 1),
])
def test_a_malformed_structure_file_is_refused_with_its_line(text, line):
    with pytest.raises(MessReadError) as err:
        parse_structure_input(text, source="structure.inp")
    assert err.value.code == E.STRUCTURE_INPUT_MALFORMED and err.value.line == line
    assert str(err.value).startswith("[varecof_structure_input_malformed] structure.inp")


def test_a_missing_structure_file_is_refused(tmp_path):
    with pytest.raises(MessReadError) as err:
        read_structure_input(tmp_path / "missing.inp")
    assert err.value.code == E.FILE_UNREADABLE


def test_the_structure_is_frozen():
    structure = parse_structure_input(CH3_H)
    with pytest.raises(AttributeError):
        structure.fragments = ()  # type: ignore[misc]
