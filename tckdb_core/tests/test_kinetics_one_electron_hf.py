"""A one-electron participant's Hartree-Fock energy under a correlated kinetics level.

Mirror of TCKDB's one-electron HF exemption in ``kinetics_energy_level_violation``: a link (and its
participant's stated level) may differ from the others in ``method`` and the correlation-only qualifiers
when the participant has exactly one electron, its method identifies as Hartree-Fock
(``method_identity_key`` is ``hf``) and every other identity field except ``spin_treatment``,
``pno_truncation`` and ``core_treatment`` equals the declared level's. Shape:
``rotor_scan_rxn_210``, ``CC + [H] <=> C[CH2] + [H][H]``, ORCA DLPNO-CCSD(T)-F12 for all but the H atom,
which ORCA can only run at HF.
"""

import pytest

from tckdb_core import composition, rules

F12 = {"method": "dlpno-ccsd(t)-f12", "basis": "cc-pvtz-f12", "aux_basis": "aug-cc-pvtz/c",
       "cabs_basis": "cc-pvtz-f12-cabs"}
HF = {**F12, "method": "hf"}
U = {**F12, "spin_treatment": "unrestricted"}
R = {**F12, "spin_treatment": "restricted"}
H_U = {**HF, "spin_treatment": "unrestricted"}

LINKS = [{"calculation_key": k, "role": r} for k, r in (
    ("r0_sp", "reactant_energy"), ("r1_sp", "reactant_energy"),
    ("p0_sp", "product_energy"), ("p1_sp", "product_energy"), ("ts_sp", "ts_energy"))]
MULT = {"r0_sp": 1, "r1_sp": 2, "p0_sp": 2, "p1_sp": 1, "ts_sp": 2}
ELECTRONS = {"r0_sp": 18, "r1_sp": 1, "p0_sp": 17, "p1_sp": 2, "ts_sp": 19}   # CC, H, C2H5, H2, TS
STATED_ELECTRONS = [18, 1, 17, 2, 19]


def _levels(r1=H_U, **override):
    levels = {"r0_sp": R, "r1_sp": r1, "p0_sp": U, "p1_sp": R, "ts_sp": U}
    levels.update(override)
    return levels


def _calcs(levels):
    return {k: {"key": k, "level_of_theory": v} for k, v in levels.items()}


def _stated(r1=HF):
    return [F12, r1, F12, F12, F12]


def _assess(levels=None, *, stated=None, electrons=ELECTRONS, stated_electrons=STATED_ELECTRONS, mult=MULT):
    return rules.kinetics_energy_level_assessment(
        LINKS, calculations=_calcs(levels or _levels()), stated_levels=stated or _stated(),
        multiplicities=mult, electron_counts=electrons, stated_electron_counts=stated_electrons)


def test_rxn_210_declares_the_correlated_level_and_reports_the_substituted_link():
    assessment = _assess()
    assert assessment.level == U            # never HF; the shared open-shell reference
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.mixed_spin_calculations == ()
    assert rules.kinetics_energy_level_declaration(
        LINKS, calculations=_calcs(_levels()), stated_levels=_stated(), multiplicities=MULT,
        electron_counts=ELECTRONS, stated_electron_counts=STATED_ELECTRONS) == U


def test_the_h_atom_link_comes_first_and_the_others_still_set_the_declared_level():
    order = [LINKS[1], *LINKS[:1], *LINKS[2:]]
    assessment = rules.kinetics_energy_level_assessment(
        order, calculations=_calcs(_levels()), stated_levels=_stated(), multiplicities=MULT,
        electron_counts=ELECTRONS, stated_electron_counts=STATED_ELECTRONS)
    assert assessment.level == U and assessment.one_electron_hf_calculations == ("r1_sp",)


def test_a_hydride_two_electrons_at_hf_declares_nothing():
    assert _assess(electrons={**ELECTRONS, "r1_sp": 2}, stated_electrons=[18, 2, 17, 2, 19]).level is None


def test_a_one_electron_cation_such_as_he_plus_is_exempt():
    assert _assess(electrons={**ELECTRONS, "r1_sp": 1}).one_electron_hf_calculations == ("r1_sp",)


def test_the_h_atom_at_hf_in_another_basis_declares_nothing():
    other = {**H_U, "basis": "cc-pvdz-f12"}
    assert _assess(_levels(r1=other), stated=_stated({**HF, "basis": "cc-pvdz-f12"})).level is None
    # the stated level alone in another basis
    assert _assess(stated=_stated({**HF, "basis": "cc-pvdz-f12"})).level is None


@pytest.mark.parametrize("field,value", [("aux_basis", "def2/c"), ("cabs_basis", "other-cabs"),
                                         ("dispersion", "d3bj"), ("solvent", "water"),
                                         ("ri_approximation", "rijcosx"), ("relativistic_hamiltonian", "dkh2")])
def test_any_other_identity_field_differing_declares_nothing(field, value):
    assert _assess(_levels(r1={**H_U, field: value})).level is None


def test_a_two_electron_participant_at_hf_declares_nothing():
    levels = _levels(p1_sp={**HF, "spin_treatment": "restricted"})      # H2 at HF
    assert _assess(levels).level is None


def test_the_stated_level_of_a_non_one_electron_participant_at_hf_declares_nothing():
    assert _assess(stated=[F12, HF, F12, HF, F12]).level is None        # H2's stated level at HF


def test_every_link_a_one_electron_hf_link_has_nothing_to_exempt():
    links = LINKS[1:2]
    assessment = rules.kinetics_energy_level_assessment(
        links, calculations=_calcs({"r1_sp": H_U}), stated_levels=[HF], multiplicities={"r1_sp": 2},
        electron_counts={"r1_sp": 1}, stated_electron_counts=[1])
    assert assessment.one_electron_hf_calculations == ()
    assert assessment.level == H_U       # today's behaviour: the links agree, so that level is the declaration


@pytest.mark.parametrize("electrons,stated_electrons", [
    (None, STATED_ELECTRONS),
    ({k: v for k, v in ELECTRONS.items() if k != "r1_sp"}, STATED_ELECTRONS),
    ({**ELECTRONS, "r1_sp": None}, STATED_ELECTRONS),
    (ELECTRONS, None),
    (ELECTRONS, [18, None, 17, 2, 19]),
])
def test_an_unknown_electron_count_grants_no_exemption(electrons, stated_electrons):
    assert _assess(electrons=electrons, stated_electrons=stated_electrons).level is None


@pytest.mark.parametrize("method,exempt", [("hf", True), ("HF", True), ("uhf", False), ("rhf", False),
                                           ("rohf", False), ("hartree-fock", False)])
def test_only_what_the_level_identity_folds_to_hf_is_exempt(method, exempt):
    """``method_identity_key`` folds case only: ``uhf`` / ``rhf`` / ``rohf`` / ``hartree-fock`` are other keys.

    ARC states the spin form in ``spin_treatment`` (``method: hf``), so the exemption keys on ``hf`` alone
    and does not invent spellings."""
    spelled = {**H_U, "method": method}
    assessment = _assess(_levels(r1=spelled), stated=_stated({**HF, "method": method}))
    assert (assessment.level == U) is exempt
    assert (assessment.level is None) is (not exempt)


def test_a_correlated_one_electron_link_is_not_reported_as_a_substitution():
    levels = _levels(r1={**F12, "spin_treatment": "unrestricted"})
    assessment = _assess(levels, stated=_stated(F12))
    assert assessment.level == U and assessment.one_electron_hf_calculations == ()


def test_spin_is_still_judged_per_participant_for_the_h_atom():
    # H (doublet) restricted-open against the unrestricted radicals: open-shell references that differ.
    assessment = _assess(_levels(r1={**HF, "spin_treatment": "restricted_open"}))
    assert assessment.level is None and "r1_sp" in assessment.mixed_spin_calculations


def test_a_composite_scheme_link_is_not_exempted():
    scheme = {"name": "x"}
    levels = _levels(r1={**H_U, "composite_scheme": scheme})
    assert _assess(levels).level is None


def test_electron_count_from_composition_and_charge():
    assert composition.electron_count(("H",), 0) == 1
    assert composition.electron_count(("H",), -1) == 2
    assert composition.electron_count(("He",), 1) == 1
    assert composition.electron_count(("H", "H"), 0) == 2
    assert composition.electron_count(("C", "H", "H", "H"), 0) == 9
    assert composition.electron_count(("H",), 0.0) == 1
    for charge in (None, True, "0", 0.5):
        assert composition.electron_count(("H",), charge) is None
    assert composition.electron_count(None, 0) is None
    assert composition.electron_count((), 0) is None
    assert composition.electron_count(("Xx",), 0) is None


def _at(method, **extra):
    """The declared (shared) level at ``method``, the H atom at HF in the same basis."""
    declared = {**F12, "method": method, **extra}
    levels = {"r0_sp": {**declared, "spin_treatment": "restricted"}, "r1_sp": {**H_U, **extra},
              "p0_sp": {**declared, "spin_treatment": "unrestricted"},
              "p1_sp": {**declared, "spin_treatment": "restricted"},
              "ts_sp": {**declared, "spin_treatment": "unrestricted"}}
    return _assess(levels, stated=[declared, {**HF, **extra}, declared, declared, declared]), declared


@pytest.mark.parametrize("method", ["dlpno-ccsd(t)-f12", "ccsd(t)-f12a", "mp2-f12", "caspt2", "mrci+q",
                                    "DLPNO-CCSD(T)-F12", "ccsd(t)"])
def test_a_wavefunction_or_multireference_declared_method_is_exempt(method):
    assessment, declared = _at(method)
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.level == {**declared, "spin_treatment": "unrestricted"}


@pytest.mark.parametrize("method", ["b3lyp", "b2plyp", "wb97x-d3", "g4", "cbs-qb3", "pm6", "ccsd(t)-f12/ri",
                                    "some-new-method"])
def test_any_other_declared_family_grants_no_exemption(method):
    """DFT, double hybrids, named composites, semiempirical and unclassified names: H at HF is a level mismatch."""
    assessment, _ = _at(method)
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


PNO = {"pno_truncation": "normal"}


def test_the_exemption_still_holds_when_every_link_states_the_same_qualifier():
    assessment = _assess({k: {**v, **PNO} for k, v in _levels().items()})
    assert assessment.level == {**U, **PNO}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.qualifier_differing_calculations == ()


CORE = {"core_treatment": "frozen_core"}


def _with(declared_extra, atom_extra=None, atom_stated_extra=None):
    """Every non-H link states ``declared_extra``; the H atom's link states ``atom_extra``."""
    levels = {k: {**v, **declared_extra} for k, v in _levels().items()}
    levels["r1_sp"] = {**H_U, **(atom_extra or {})}
    stated = [{**F12, **declared_extra}, {**HF, **(atom_stated_extra or {})}] + [{**F12, **declared_extra}] * 3
    return _assess(levels, stated=stated)


@pytest.mark.parametrize("declared_extra,atom_extra", [
    (PNO, {}), (CORE, {}), ({**PNO, **CORE}, {}),
    (PNO, {"pno_truncation": "tight"}), ({}, PNO),
    (CORE, {"core_treatment": "all_electron"}),
])
def test_a_one_electron_hf_link_ignores_correlation_only_qualifiers(declared_extra, atom_extra):
    assessment = _with(declared_extra, atom_extra)
    assert assessment.level == {**U, **declared_extra}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.qualifier_differing_calculations == ()


@pytest.mark.parametrize("atom_stated_extra", [{"pno_truncation": "tight"}, {"core_treatment": "all_electron"}])
def test_the_h_atoms_stated_level_may_state_another_correlation_only_value(atom_stated_extra):
    assessment = _with({**PNO, **CORE}, atom_stated_extra=atom_stated_extra)
    assert assessment.level == {**U, **PNO, **CORE}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)


@pytest.mark.parametrize("atom_extra", [{"ri_approximation": "rijcosx"}, {"relativistic_hamiltonian": "dkh2"}])
def test_ri_or_relativistic_difference_on_the_hf_atom_still_declines(atom_extra):
    assessment = _with(PNO, atom_extra)
    assert assessment.level is None
    assert assessment.one_electron_hf_calculations == ()
    assert assessment.qualifier_differing_calculations == ("r1_sp",)


def test_two_different_ri_values_still_decline():
    levels = {k: {**v, "ri_approximation": "rij"} for k, v in _levels().items()}
    levels["r1_sp"] = {**H_U, "ri_approximation": "rijcosx"}
    assessment = _assess(levels)
    assert assessment.level is None and assessment.qualifier_differing_calculations == ()


PLAIN = {"method": "dlpno-ccsd(t)", "basis": "cc-pvtz", "aux_basis": "cc-pvtz/c"}


def _plain(atom_extra=None, **declared_extra):
    levels = {k: {**PLAIN, **declared_extra, "spin_treatment": v["spin_treatment"]} for k, v in _levels().items()}
    levels["r1_sp"] = {**PLAIN, "method": "hf", "spin_treatment": "unrestricted", **(atom_extra or {})}
    stated = [{**PLAIN, **declared_extra}, {**PLAIN, "method": "hf"}] + [{**PLAIN, **declared_extra}] * 3
    return _assess(levels, stated=stated)


@pytest.mark.parametrize("declared_extra", [PNO, {**PNO, **CORE}])
def test_a_plain_dlpno_level_with_pno_accepts_the_hf_atom(declared_extra):
    assessment = _plain(**declared_extra)
    assert assessment.level == {**PLAIN, **declared_extra, "spin_treatment": "unrestricted"}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.qualifier_differing_calculations == ()


def test_a_plain_dlpno_level_still_declines_an_ri_difference_on_the_hf_atom():
    assessment = _plain({"ri_approximation": "rijcosx"}, **PNO)
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


def test_a_two_electron_participant_differing_only_in_pno_still_declines():
    levels = {k: {**v, **PNO} for k, v in _levels().items() if k not in ("p1_sp", "r1_sp")}
    assessment = _assess({**levels, "p1_sp": R, "r1_sp": H_U})
    assert assessment.level is None
    assert assessment.qualifier_differing_calculations == ("p1_sp",)


def test_a_two_electron_participant_at_hf_without_pno_still_declines():
    levels = {k: {**v, **PNO} for k, v in _levels().items()}
    levels["p1_sp"] = {**HF, "spin_treatment": "restricted"}
    assessment = _assess(levels)
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


def test_a_composite_scheme_reference_level_without_a_method_grants_no_exemption():
    """The reference (first non-HF link) is a user-declared scheme with no method: unclassified, so H at HF is refused."""
    ref = {"composite_scheme": {"name": "x"}, "basis": F12["basis"]}
    declared = {**ref, "spin_treatment": "unrestricted"}
    h = {"method": "hf", "basis": F12["basis"], "spin_treatment": "unrestricted"}
    links = LINKS[:2]
    assessment = rules.kinetics_energy_level_assessment(
        links, calculations=_calcs({"r0_sp": declared, "r1_sp": h}), stated_levels=[ref, {"method": "hf", "basis": F12["basis"]}],
        multiplicities={"r0_sp": 2, "r1_sp": 2}, electron_counts={"r0_sp": 18, "r1_sp": 1}, stated_electron_counts=[18, 1])
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


# ---- the exact-integral exemption (TCKDB 0.204): the HF link may leave out what the declared level states ----
#
# One way only: ``ri_approximation`` (or ``none``), ``aux_basis`` and ``cabs_basis`` may be unstated on the
# Hartree-Fock side where the declared level states them; a value the HF side states must equal the declared one.

RI = {"ri_approximation": "rijcosx"}


def _exact(declared_extra=None, atom_extra=None, *, drop=(), stated_drop=()):
    """Every non-H link states ``declared_extra``; the H atom's HF link states F12's fields less ``drop``.

    ``atom_extra`` is added to the H atom's link; ``stated_drop`` leaves fields out of its stated level too.
    """
    declared_extra = declared_extra or {}
    levels = {k: {**v, **declared_extra} for k, v in _levels().items()}
    atom = {k: v for k, v in H_U.items() if k not in drop}
    levels["r1_sp"] = {**atom, **(atom_extra or {})}
    stated = {k: v for k, v in HF.items() if k not in stated_drop}
    return _assess(levels, stated=[{**F12, **declared_extra}, stated] + [{**F12, **declared_extra}] * 3)


@pytest.mark.parametrize("ri", ["rij", "rijonx", "rijcosx", "rijk"])
def test_an_hf_atom_that_states_no_ri_under_an_ri_level_is_accepted(ri):
    """Kills: the omission not applied (the declared RI stays a difference of the link)."""
    assessment = _exact({"ri_approximation": ri})
    assert assessment.level == {**U, "ri_approximation": ri}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)
    assert assessment.qualifier_differing_calculations == ()


def test_an_hf_atom_stating_ri_none_is_exact_integrals():
    """Kills: ``none`` read as a stated value that must equal the declared RI."""
    assessment = _exact(RI, {"ri_approximation": "none"})
    assert assessment.level == {**U, **RI}
    assert assessment.one_electron_hf_calculations == ("r1_sp",)


def test_the_same_ri_on_the_hf_atom_is_accepted():
    assessment = _exact(RI, RI)
    assert assessment.level == {**U, **RI} and assessment.one_electron_hf_calculations == ("r1_sp",)


@pytest.mark.parametrize("declared_ri,atom_ri", [("rij", "rijcosx"), ("rijcosx", "rij"), ("rijk", "rijcosx")])
def test_a_different_ri_on_the_hf_atom_declares_nothing(declared_ri, atom_ri):
    """Kills: a stated value dropped from the comparison along with the unstated ones."""
    assessment = _exact({"ri_approximation": declared_ri}, {"ri_approximation": atom_ri})
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


@pytest.mark.parametrize("declared_extra", [{}, {"ri_approximation": "none"}])
def test_an_hf_atom_stating_ri_that_the_declared_level_does_not_declares_nothing(declared_extra):
    """Kills: the omission made two-way (HF may state what the declared level leaves out)."""
    assessment = _exact(declared_extra, RI)
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


@pytest.mark.parametrize("field", ["aux_basis", "cabs_basis"])
def test_an_hf_atom_may_leave_out_the_aux_and_cabs_basis(field):
    """Kills: aux_basis or cabs_basis missing from the omissible fields."""
    assessment = _exact(drop=(field,), stated_drop=(field,))
    assert assessment.level == U and assessment.one_electron_hf_calculations == ("r1_sp",)


def test_an_hf_atom_may_leave_out_ri_aux_and_cabs_together():
    assessment = _exact(RI, drop=("aux_basis", "cabs_basis"), stated_drop=("aux_basis", "cabs_basis"))
    assert assessment.level == {**U, **RI} and assessment.one_electron_hf_calculations == ("r1_sp",)


@pytest.mark.parametrize("field,other", [("aux_basis", "def2/c"), ("cabs_basis", "other-cabs")])
def test_a_stated_aux_or_cabs_basis_must_equal_the_declared_one(field, other):
    assessment = _exact(atom_extra={field: other})
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


@pytest.mark.parametrize("field", ["aux_basis", "cabs_basis"])
def test_an_hf_atom_stating_a_basis_the_declared_level_lacks_declares_nothing(field):
    """Kills: the aux and cabs omission made two-way."""
    declared = {k: v for k, v in F12.items() if k != field}
    levels = {k: {**{kk: vv for kk, vv in v.items() if kk != field}} for k, v in _levels().items()}
    levels["r1_sp"] = dict(H_U)                  # the HF atom still states the field
    stated = [declared, HF, declared, declared, declared]
    assert _assess(levels, stated=stated).level is None


def test_a_stated_hf_level_may_leave_out_ri_aux_and_cabs_too():
    """The stated (requested) level of the H atom is held against the declared one by the same rule."""
    assessment = _exact(RI, stated_drop=("aux_basis", "cabs_basis"))
    assert assessment.level == {**U, **RI}


def test_a_stated_hf_level_stating_another_basis_than_the_declared_one_declares_nothing():
    assert _exact(stated_drop=("aux_basis",)).level == U     # control: omitted is fine
    stated_other = _stated({**HF, "aux_basis": "def2/c"})
    assert _assess(stated=stated_other).level is None


def test_a_two_electron_participant_at_exact_integral_hf_under_an_ri_level_declares_nothing():
    """Kills: the one-electron condition dropped from the omission."""
    levels = {k: {**v, **RI} for k, v in _levels().items()}
    levels["p1_sp"] = {**HF, "spin_treatment": "restricted"}      # H2 at HF, no RI
    assessment = _assess(levels)
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


def test_an_hf_stated_level_of_a_two_electron_participant_declares_nothing():
    levels = {k: {**v, **RI} for k, v in _levels().items()}
    stated = [{**F12, **RI}, {**HF}, {**F12, **RI}, {**HF}, {**F12, **RI}]       # H2's stated level at HF, no RI
    assert _assess(levels, stated=stated).level is None


@pytest.mark.parametrize("method", ["b3lyp", "g4", "some-new-method"])
def test_the_omission_does_not_widen_the_declared_family_gate(method):
    """Kills: the omission applied outside the wavefunction / multireference exemption."""
    declared = {**F12, "method": method, **RI}
    levels = {"r0_sp": {**declared, "spin_treatment": "restricted"}, "r1_sp": dict(H_U),
              "p0_sp": {**declared, "spin_treatment": "unrestricted"},
              "p1_sp": {**declared, "spin_treatment": "restricted"},
              "ts_sp": {**declared, "spin_treatment": "unrestricted"}}
    assessment = _assess(levels, stated=[declared, HF, declared, declared, declared])
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()


@pytest.mark.parametrize("field,value", [("dispersion", "d3bj"), ("solvent", "water"), ("basis", "cc-pvdz-f12")])
def test_the_omission_covers_only_ri_aux_and_cabs(field, value):
    """Kills: every field the HF link leaves out treated as omissible."""
    declared = {**RI, field: value}
    levels = {k: {**v, **declared} for k, v in _levels().items()}
    stated = [{**F12, **declared}, HF] + [{**F12, **declared}] * 3
    assert _assess(levels, stated=stated).level is None


def test_a_correlated_one_electron_link_may_not_leave_out_the_aux_basis():
    """Kills: the omission applied to a link that is not Hartree-Fock."""
    levels = _levels(r1={**F12, "spin_treatment": "unrestricted"})
    levels["r1_sp"].pop("aux_basis")
    assert _assess(levels, stated=_stated(F12)).level is None


def test_an_hf_atom_leaving_out_the_aux_basis_and_stating_a_one_sided_ri_is_reported_as_the_qualifier_it_differs_in():
    """Kills: the omission not applied where a one-sided qualifier is only reported (the declaration is declined either way)."""
    assessment = _exact(atom_extra=RI, drop=("aux_basis",), stated_drop=("aux_basis",))
    assert assessment.level is None and assessment.one_electron_hf_calculations == ()
    assert assessment.qualifier_differing_calculations == ("r1_sp",)
