"""The inputs of TCKDB's symmetry check are exposed; this package decides nothing about them."""

import dataclasses
import inspect

import pytest

from tckdb_mess import (
    identical_fragment_groups,
    parse_mess_input,
    read_divsur_input,
    read_mc_flux_input,
    read_mess_input,
    read_tst_input,
    symmetry,
    symmetry_inputs,
)


def _inputs(fx, system, name="mess_rotd.inp", barrier="B1", vrc=True):
    mess = read_mess_input(fx / system / name)
    run = fx / system.split("/")[0]                      # tst.inp and divsur.inp sit above a rerun_sigma directory
    tst = read_tst_input(run / "tst.inp") if vrc else None
    divsur = read_divsur_input(run / "divsur.inp") if vrc else None
    mc_flux = read_mc_flux_input(run / "mc_flux.inp") if vrc else None
    return symmetry_inputs(mess, barrier, tst=tst, divsur=divsur, mc_flux=mc_flux)


def test_ch3_ch3_exposes_the_inputs_of_18_equals_6_6_2_over_4(fx):
    found = _inputs(fx, "vrctst_ch3_ch3")
    assert found.core_kind == "Rotd" and found.master_equation_symmetry_factor == 18.0
    assert [(f.name, f.symmetry_factor, f.source) for f in found.fragments] == [("CH3_1", 6.0, "core"),
                                                                                  ("CH3_2", 6.0, "core")]
    assert found.identical_fragment_groups == (("CH3_1", "CH3_2"),)
    assert (found.facets_sampled, found.facets_total) == (1, 4)
    assert found.warnings == ()


def test_ch3_h_fragments_are_not_identical_and_facets_are_one_of_two(fx):
    found = _inputs(fx, "vrctst_ch3_h/rerun_sigma")
    assert found.master_equation_symmetry_factor == 3.0
    assert found.identical_fragment_groups == ()
    assert (found.facets_sampled, found.facets_total) == (1, 2)
    h = found.fragments[1]
    assert (h.name, h.kind, h.symmetry_factor, h.source) == ("H", "Atom", None, None)
    assert found.warnings == ()                    # an Atom has no SymmetryFactor to state


def test_the_original_and_the_corrected_input_differ_only_in_the_stated_factor(fx):
    original = _inputs(fx, "vrctst_ch3_h", vrc=False)
    corrected = _inputs(fx, "vrctst_ch3_h/rerun_sigma", vrc=False)
    assert (original.master_equation_symmetry_factor, corrected.master_equation_symmetry_factor) == (6.0, 3.0)
    assert dataclasses.replace(original, master_equation_symmetry_factor=3.0) == corrected
    assert original.facets_sampled is None and original.facets_total is None


def test_pst_has_no_facets(fx):
    found = _inputs(fx, "pst_ch3_h/rerun_sigma", name="mess_pst.inp", vrc=False)
    assert found.core_kind == "PhaseSpaceTheory" and found.master_equation_symmetry_factor == 6.0
    assert (found.facets_sampled, found.facets_total) == (None, None)


def test_a_variational_barrier_states_no_factor_of_its_own(fx):
    found = _inputs(fx, "variational_ch4", name="mess_var.inp", vrc=False)
    assert found.core_kind is None and found.master_equation_symmetry_factor is None
    assert [w.code for w in found.warnings] == ["mess_symmetry_factor_not_stated"]
    assert "points state theirs" in found.warnings[0].message and found.warnings[0].context["note"]
    mess = read_mess_input(fx / "variational_ch4" / "mess_var.inp")
    points = mess.barriers[0].variational.points
    assert len(found.point_symmetry_factors) == len(points) and len(points) > 1
    assert all(f is not None for f in found.point_symmetry_factors)


def test_a_missing_symmetry_factor_is_left_unset_with_a_finding():
    text = """Model
  Well W1
    Species
      RRHO
        Geometry[angstrom] 2
          H 0 0 0
          H 0 0 0.74
        Core RigidRotor
          SymmetryFactor 2
        End
        Frequencies[1/cm] 1
          4400.
        ZeroEnergy[kcal/mol] 0.
      End
  End
  Bimolecular P1
    Fragment A
      RRHO
        Geometry[angstrom] 2
          H 0 0 0
          H 0 0 0.74
        Frequencies[1/cm] 1
          4400.
        ZeroEnergy[kcal/mol] 0.
      End
    Fragment B
      Atom
        Mass[amu] 1.0
      End
    GroundEnergy[kcal/mol] 5.
  End
  Barrier B1 W1 P1
    RRHO
      Geometry[angstrom] 2
        H 0 0 0
        H 0 0 1.5
      Frequencies[1/cm] 1
        1000.
      ZeroEnergy[kcal/mol] 6.
    End
  End
End
"""
    found = symmetry_inputs(parse_mess_input(text, source="s.inp"), "B1")
    assert found.master_equation_symmetry_factor is None
    assert found.fragments[0].symmetry_factor is None
    assert [w.code for w in found.warnings] == ["mess_symmetry_factor_not_stated"] * 2
    assert {w.field for w in found.warnings} == {"barrier.B1.SymmetryFactor", "bimolecular.P1.A.SymmetryFactor"}


def test_identical_fragments_are_reported_by_content_not_name_or_comment(fx):
    mess = read_mess_input(fx / "vrctst_ch3_ch3/mess_rotd.inp")
    assert identical_fragment_groups(mess.bimolecular[0]) == (("CH3_1", "CH3_2"),)
    different = read_mess_input(fx / "vrctst_ch3_h/mess_rotd.inp")
    assert identical_fragment_groups(different.bimolecular[0]) == ()


def test_the_module_checks_nothing_and_names_where_tckdbs_check_is_called():
    """The rule is TCKDB's; the bundle builder (not this module) feeds these inputs to it."""
    source = inspect.getsource(symmetry)
    assert "TODO" not in source and "barrierless_symmetry_warnings" in source and "tckdb_mess.bundle" in source
    assert "import barrierless_symmetry" not in source and "from tckdb_schemas" not in source
    public = {name for name, obj in vars(symmetry).items() if inspect.isfunction(obj) and obj.__module__ == symmetry.__name__
              and not name.startswith("_")}
    assert public == {"identical_fragment_groups", "symmetry_inputs"}


def test_facets_sampled_follow_mc_flux_and_say_where_they_came_from(fx):
    from tckdb_mess import parse_mc_flux_input, parse_tst_input
    mess = read_mess_input(fx / "vrctst_ch3_h/rerun_sigma/mess_rotd.inp")
    divsur = read_divsur_input(fx / "vrctst_ch3_h/divsur.inp")
    tst = parse_tst_input("face 0 1\nface_symm 1 1\n", source="tst.inp")
    both = symmetry_inputs(mess, "B1", tst=tst, divsur=divsur, mc_flux=parse_mc_flux_input("Face 0\n"))
    assert both.facets_sampled == 1 and both.facets_sampled_source == "tst.inp and mc_flux.inp"
    assert both.warnings == ()
    alone = symmetry_inputs(mess, "B1", tst=tst, divsur=divsur)
    assert alone.facets_sampled == 2 and alone.facets_sampled_source == "tst.inp alone"
    assert [w.code for w in alone.warnings] == ["varecof_facets_sampled_from_tst_only"]


def test_a_well_to_well_barrier_has_no_symmetry_inputs_and_says_so_with_a_code():
    from tckdb_mess import MessReadError
    from tckdb_mess.warning_codes import MessReadErrorCode
    import tests.test_mess_input_reader as reader_tests
    mess = parse_mess_input(reader_tests._with_barrier("W1", "W2", extra_well=True), source="x.inp")
    with pytest.raises(MessReadError) as raised:
        symmetry_inputs(mess, "B1")
    assert raised.value.code is MessReadErrorCode.SYMMETRY_NO_BIMOLECULAR_SIDE


def test_the_partner_order_does_not_change_the_symmetry_inputs():
    import tests.test_mess_input_reader as reader_tests
    forward = symmetry_inputs(parse_mess_input(reader_tests._with_barrier("W1", "P1"), source="x.inp"), "B1")
    backward = symmetry_inputs(parse_mess_input(reader_tests._with_barrier("P1", "W1"), source="x.inp"), "B1")
    assert forward == backward
