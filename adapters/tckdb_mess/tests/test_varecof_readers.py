"""``read_tst_input`` and ``read_divsur_input``: facets sampled and total, keywords multi ignores, strictness."""

import pytest

from tckdb_mess import (
    MessReadError,
    facets_covered,
    parse_divsur_input,
    parse_mc_flux_input,
    parse_tst_input,
    read_divsur_input,
    read_mc_flux_input,
    read_tst_input,
)
from tckdb_mess.varecof import DIVSUR_LENGTH_UNIT
from tckdb_mess.warning_codes import MessReadErrorCode

SYSTEMS = ["vrctst_ch3_h", "vrctst_ch3_ch3"]


@pytest.mark.parametrize("system", SYSTEMS)
def test_tst_input_states_one_sampled_face_of_weight_one(fx, system):
    tst = read_tst_input(fx / system / "tst.inp")
    assert tst.faces == (0,) and tst.face_symm == (1,) and tst.face_weights == (1,)
    assert tst.facets_sampled == 1
    assert tst.sampling == "multifacet" and tst.ds_inp_file == "divsur.inp"
    assert tst.mol_spec_file == "structure.inp" and tst.flux_file == "flux.dat"


def test_tst_input_grids_in_the_old_style(fx):
    tst = read_tst_input(fx / "vrctst_ch3_h/tst.inp")
    assert (tst.tmpr_grid.minimum, tst.tmpr_grid.first_step, tst.tmpr_grid.step_factor, tst.tmpr_grid.count,
            tst.tmpr_grid.unit) == (50.0, 10.0, 1.05, 61, "Kelvin")
    assert (tst.ener_grid.count, tst.ener_grid.unit) == (179, "Kelvin")
    assert (tst.amom_grid.count, tst.amom_grid.step_factor, tst.amom_grid.unit) == (40, 1.1, "au")
    assert (tst.flux_rel_err.value, tst.flux_rel_err.unit) == (20.0, "nu")
    assert (tst.min_atom_dist.value, tst.min_atom_dist.unit) == (1.5, "Bohr")
    assert tst.integers["pot_smp_max"] == 60 and tst.integers["tot_smp_max"] == 20000


def test_tst_keywords_multi_skips_are_reported_with_where_the_source_reads_them(fx):
    tst = read_tst_input(fx / "vrctst_ch3_h/tst.inp")
    unread = {k.key for k in tst.keywords if not k.read_by_multi}
    assert unread == {"flux_out_mode", "priority_exp", "pot_file", "ds_out_file", "is_smp_out"}
    assert [w.code for w in tst.warnings] == ["varecof_keyword_not_read_by_multi"] * 5
    by_field = {w.field: w for w in tst.warnings}
    assert by_field["tst.pot_file"].context["read_elsewhere"] == ["src/sampling.cc", "src/rfactor.cc"]
    assert by_field["tst.flux_out_mode"].context["read_elsewhere"] == []
    assert tst.keyword("pot_file").tokens == ("molpro.inp",)         # kept raw
    assert tst.keyword("nothing") is None


@pytest.mark.parametrize("system, total", [("vrctst_ch3_h", 2), ("vrctst_ch3_ch3", 4)])
def test_divsur_facets_total_is_the_product_of_the_pivot_point_counts(fx, system, total):
    divsur = read_divsur_input(fx / system / "divsur.inp")
    assert divsur.facets_total == total
    [group] = divsur.groups
    assert group.facets_total == total
    assert group.fragment_1.count * group.fragment_2.count == total
    assert divsur.length_unit == DIVSUR_LENGTH_UNIT == "bohr"
    assert divsur.warnings == ()


def test_facets_one_of_two_and_one_of_four(fx):
    pairs = {}
    for system in SYSTEMS:
        tst = read_tst_input(fx / system / "tst.inp")
        divsur = read_divsur_input(fx / system / "divsur.inp")
        pairs[system] = (tst.facets_sampled, divsur.facets_total)
    assert pairs == {"vrctst_ch3_h": (1, 2), "vrctst_ch3_ch3": (1, 4)}


def test_divsur_pivot_points_distances_and_cycles_of_the_ch3_h_run(fx):
    [group] = read_divsur_input(fx / "vrctst_ch3_h/divsur.inp").groups
    assert group.fragment_1.frame == (1, 2, 3, 1) and group.fragment_2.frame == (0, 0, 0, 0)
    first, second = group.fragment_1.points
    assert first.names == ("x1", "y1", "z1") and first.expressions == ("0.000", "0.000", "d1")
    assert second.expressions[2] == "-d1"
    assert group.fragment_2.points[0].expressions == ("0.000", "0.000", "0.000")
    assert group.distances == (("r11", "r1"), ("r21", "r1"))
    assert [(c.name, c.values) for c in group.cycles] == [("r1", (7.559, 6.425, 5.669)), ("d1", (1.0,))]
    assert group.surface_count == 3


def test_divsur_of_the_ch3_ch3_run_has_two_pivot_points_per_fragment(fx):
    [group] = read_divsur_input(fx / "vrctst_ch3_ch3/divsur.inp").groups
    assert (group.fragment_1.count, group.fragment_2.count) == (2, 2)
    assert [d[0] for d in group.distances] == ["r11", "r12", "r21", "r22"]
    assert [c.name for c in group.cycles] == ["r1", "d1", "d2"]
    assert group.cycles[0].values == (8.504, 7.559, 6.803)


# --- strictness -------------------------------------------------------------------------------------------------

def test_face_without_face_symm_weighs_one_and_no_face_leaves_facets_sampled_unset():
    one = parse_tst_input("face 3\n", source="t.inp")
    assert one.faces == (3,) and one.face_weights == (1,) and one.facets_sampled == 1
    none = parse_tst_input("sampling multifacet\n", source="t.inp")
    assert none.faces is None and none.facets_sampled is None
    assert [w.code for w in none.warnings] == ["varecof_face_not_stated"]


def test_several_faces_sum_their_weights():
    tst = parse_tst_input("face 0 1 2\nface_symm 1 2 1\n", source="t.inp")
    assert tst.facets_sampled == 4


@pytest.mark.parametrize("text, fragment, line", [
    ("face 0 1\nface_symm 1\n", "number of face_symm weights", 1),
    ("face_symm 1\n", "face_symm is given without face", 1),
    ("face 0\nface 1\n", "face is given twice (first on line 1)", 2),
    ("pot_smp_max many\n", "'many' is not an integer", 1),
    ("flux_rel_err 20 percent\n", "unknown unit 'percent'", 1),
    ("tmpr_grid 50 10 1.05\n", "takes 'min first_step step_factor count [unit]'", 1),
    ("tmpr_grid 50 10 x 61 Kelvin\n", "'x' is not a number", 1),
    ("sampling\n", "sampling has no value", 1),
])
def test_a_malformed_tst_input_raises_a_coded_error(text, fragment, line):
    with pytest.raises(MessReadError) as raised:
        parse_tst_input(text, source="t.inp")
    assert raised.value.code is MessReadErrorCode.TST_INPUT_MALFORMED
    assert fragment in str(raised.value) and raised.value.line == line
    assert str(raised.value).startswith("[varecof_tst_input_malformed] t.inp:")


def test_a_new_style_grid_is_kept_raw_with_a_finding():
    tst = parse_tst_input("tmpr_grid @ 50 100\nface 0\n", source="t.inp")
    assert tst.tmpr_grid is None
    assert [w.code for w in tst.warnings] == ["varecof_grid_style_not_read"]
    assert tst.keyword("tmpr_grid").tokens == ("@", "50", "100")


_DIVSUR = """PivotPoints 1
Frame 0 0 0 0
x1 = 0.0 y1 = 0.0 z1 = 0.0
PivotPoints 1
Frame 0 0 0 0
x2 = 0.0 y2 = 0.0 z2 = 0.0
Distances
r11 = r1
Conditions 0
Cycles 1
r1 = (5.0, 6.0)
EndSurface
"""


def test_the_minimal_divsur_reads():
    divsur = parse_divsur_input(_DIVSUR, source="d.inp")
    assert divsur.facets_total == 1 and divsur.groups[0].surface_count == 2


def test_groups_with_different_facet_totals_leave_the_file_total_unset():
    two = _DIVSUR.replace("PivotPoints 1\nFrame 0 0 0 0\nx2", "PivotPoints 2\nFrame 0 0 0 0\nx2 = 0 y2 = 0 z2 = 1\nx3").replace(
        "x3 = 0.0 y3 = 0.0 z3 = 0.0", "x3 = 0.0 y3 = 0.0 z3 = 0.0").replace("r11 = r1", "r11 = r1\nr12 = r1")
    divsur = parse_divsur_input(_DIVSUR + two, source="d.inp")
    assert [g.facets_total for g in divsur.groups] == [1, 2]
    assert divsur.facets_total is None
    assert [w.code for w in divsur.warnings] == ["varecof_facets_total_ambiguous"]


@pytest.mark.parametrize("text, fragment", [
    (_DIVSUR.replace("EndSurface\n", ""), "no EndSurface"),
    (_DIVSUR.replace("Frame 0 0 0 0\nx1", "x1"), "PivotPoints takes its count and nothing else before Frame"),
    (_DIVSUR.replace("r11 = r1\n", "r11 = r1\nr12 = r1\n"), "Distances needs 1 entries"),
    (_DIVSUR.replace("x1 = 0.0 y1 = 0.0 z1 = 0.0", "x1 = 0.0 y1 = 0.0"), "needs 3 coordinates"),
    (_DIVSUR.replace("Conditions 0", "Conditions 2"), "only 'Conditions 0'"),
    (_DIVSUR.replace("(5.0, 6.0)", "5.0, 6.0"), "must be 'name = (v1, v2, ...)'"),
    (_DIVSUR.replace("Cycles 1", "Cycles 2"), "announces 2 cycles, found 1"),
    (_DIVSUR + "stray\n", "text after EndSurface"),
    ("Distances\nr11 = r1\n", "Distances should come after the PivotPoints of BOTH fragments"),
    ("nothing useful\n", "no divsur keyword"),
])
def test_a_malformed_divsur_raises_a_coded_error(text, fragment):
    with pytest.raises(MessReadError) as raised:
        parse_divsur_input(text, source="d.inp")
    assert raised.value.code is MessReadErrorCode.DIVSUR_INPUT_MALFORMED
    assert fragment in str(raised.value)
    assert str(raised.value).startswith("[varecof_divsur_input_malformed] d.inp")


# --- mc_flux.inp and the faces a flux file covers ---------------------------------------------------------------

@pytest.mark.parametrize("system", SYSTEMS)
def test_mc_flux_input_of_the_fixtures_selects_face_zero(fx, system):
    mc = read_mc_flux_input(fx / system / "mc_flux.inp")
    assert (mc.multi_input_file, mc.output_file, mc.faces, mc.electronic_surface) == ("tst.inp", "mc_flux.out", (0,), 0)
    assert facets_covered(read_tst_input(fx / system / "tst.inp"), mc) == 1


def test_mc_flux_face_selects_among_the_sampled_faces_and_no_face_selects_all():
    tst = parse_tst_input("face 0 1\nface_symm 1 1\n", source="t.inp")
    assert tst.facets_sampled == 2                                       # tst.inp alone
    assert facets_covered(tst, parse_mc_flux_input("MultiInputFile tst.inp\nFace 0\n")) == 1
    assert facets_covered(tst, parse_mc_flux_input("MultiInputFile tst.inp\nFace 0 1\n")) == 2
    assert facets_covered(tst, parse_mc_flux_input("MultiInputFile tst.inp\n")) == 2
    weighted = parse_tst_input("face 0 1 2\nface_symm 1 2 4\n", source="t.inp")
    assert facets_covered(weighted, parse_mc_flux_input("Face 2 0\n")) == 5
    assert facets_covered(parse_tst_input("sampling multifacet\n", source="t.inp"), parse_mc_flux_input("Face 0\n")) is None


def test_a_face_the_flux_file_has_no_block_for_is_refused():
    tst = parse_tst_input("face 0\nface_symm 1\n", source="t.inp")
    with pytest.raises(MessReadError) as raised:
        facets_covered(tst, parse_mc_flux_input("Face 3\n"))
    assert raised.value.code is MessReadErrorCode.FACE_SELECTION_INCONSISTENT


@pytest.mark.parametrize("text, fragment, line", [
    ("Face\n", "lists no face", 1),
    ("Face 0\nFace 1\n", "given twice (first on line 1)", 2),
    ("Face x\n", "'x' is not an integer", 1),
    ("Face -1\n", "cannot be negative", 1),
    ("Frobnicate 1\n", "not a keyword mc_flux reads", 1),
    ("OutputFile a b\n", "exactly one value", 1),
])
def test_a_malformed_mc_flux_input_is_refused_with_a_code(text, fragment, line):
    with pytest.raises(MessReadError) as raised:
        parse_mc_flux_input(text, source="m.inp")
    assert raised.value.code is MessReadErrorCode.MC_FLUX_INPUT_MALFORMED
    assert fragment in str(raised.value) and raised.value.line == line
