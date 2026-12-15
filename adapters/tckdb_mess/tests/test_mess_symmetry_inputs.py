"""The inputs of TCKDB's symmetry check are exposed; this package decides nothing about them."""

import dataclasses
import inspect

import pytest

from tckdb_mess import (
    identical_fragment_groups,
    parse_mess_input,
    read_divsur_input,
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
    return symmetry_inputs(mess, barrier, tst=tst, divsur=divsur)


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
    assert found.warnings == ()          # its points state theirs; no finding about the barrier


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


def test_the_module_checks_nothing_and_names_the_import_it_waits_for():
    source = inspect.getsource(symmetry)
    assert "TODO" in source and "tckdb_schemas" in source
    public = {name for name, obj in vars(symmetry).items() if inspect.isfunction(obj) and obj.__module__ == symmetry.__name__
              and not name.startswith("_")}
    assert public == {"identical_fragment_groups", "symmetry_inputs"}
