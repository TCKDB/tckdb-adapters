"""``tckdb_core.deck_spin``: the SCF reference an input deck states, as TCKDB's ``spin_treatment``.

Semantics per program (Q-Chem 6.1, Gaussian 16, ORCA 5 and 6, Molpro 2024 and later) are in the module docstring.
"""

from __future__ import annotations

import pytest

from tckdb_core.deck_qualifiers import COMPOUND_DECK, DECK_SHAPE_MISMATCH, ROUTE_COMMENT
from tckdb_core.deck_spin import (
    NOT_STATED,
    RESTRICTED,
    RESTRICTED_OPEN,
    SPIN_TREATMENTS,
    UNRESTRICTED,
    DeckSpin,
    spin_from_deck,
)


def _qchem(unrestricted=None):
    line = "" if unrestricted is None else f"UNRESTRICTED  {unrestricted}\n"
    return f"$rem\nJOBTYPE opt\nMETHOD wb97x-d3\n{line}BASIS def2-tzvp\n$end"


def _value(program, text, multiplicity, method=None):
    return spin_from_deck(program, text, multiplicity=multiplicity, method=method).value


def test_the_values_are_the_ones_tckdb_stores():
    assert SPIN_TREATMENTS == ("restricted", "unrestricted", "restricted_open")


# ---------------------------------------------------------------- Q-Chem

@pytest.mark.parametrize("flag", ["True", "true", "TRUE", "1"])
@pytest.mark.parametrize("multiplicity", [1, 2, 3])
def test_q_chem_unrestricted_true_is_unrestricted_at_any_multiplicity(flag, multiplicity):
    assert _value("qchem", _qchem(flag), multiplicity) == UNRESTRICTED


def test_q_chem_unrestricted_false_is_restricted_for_a_singlet_and_restricted_open_above():
    assert _value("qchem", _qchem("False"), 1) == RESTRICTED
    assert _value("qchem", _qchem("false"), 2) == RESTRICTED_OPEN
    assert _value("qchem", _qchem("0"), 3) == RESTRICTED_OPEN


def test_q_chem_with_no_keyword_takes_the_manuals_default_by_multiplicity():
    assert _value("qchem", _qchem(), 1) == RESTRICTED
    assert _value("qchem", _qchem(), 2) == UNRESTRICTED
    assert _value("qchem", _qchem(), None) is None


def test_q_chem_reads_the_keyword_of_every_rem_block_and_they_must_agree():
    deck = "$rem\nJOBTYPE opt\nUNRESTRICTED True\n$end\n@@@\n$rem\nJOBTYPE freq\nUNRESTRICTED True\n$end"
    assert _value("qchem", deck, 2) == UNRESTRICTED
    clash = deck.replace("UNRESTRICTED True\n$end\n@@@", "UNRESTRICTED False\n$end\n@@@")
    result = spin_from_deck("qchem", clash, multiplicity=2)
    assert result.value is None and "more than one SCF reference" in result.conflicting


def test_q_chem_ignores_comments_and_a_keyword_outside_rem():
    deck = "$rem\nJOBTYPE opt\n! UNRESTRICTED False\nUNRESTRICTED True ! the open shell\n$end\n$molecule\n0 2\nH 0 0 0\n$end"
    assert _value("qchem", deck, 2) == UNRESTRICTED


def test_q_chem_block_with_no_keyword_takes_the_default_and_must_agree_with_the_others():
    stated = "$rem\nJOBTYPE opt\nUNRESTRICTED True\n$end\n@@@\n$rem\nJOBTYPE freq\n$end"
    assert _value("qchem", stated, 2) == UNRESTRICTED                 # the doublet's default is unrestricted too
    clash = spin_from_deck("qchem", stated, multiplicity=1)           # a singlet's default is restricted
    assert clash.value is None and "more than one SCF reference" in clash.conflicting
    assert spin_from_deck("qchem", stated, multiplicity=None) == NOT_STATED


def test_q_chem_with_an_unreadable_value_states_nothing():
    assert spin_from_deck("qchem", _qchem("maybe"), multiplicity=2) == NOT_STATED


def test_q_chem_deck_of_another_shape_is_not_read():
    assert spin_from_deck("qchem", "#P opt b3lyp/6-31g", multiplicity=1).not_read == DECK_SHAPE_MISMATCH


# ---------------------------------------------------------------- Gaussian

@pytest.mark.parametrize("route,multiplicity,expected", [
    ("#P opt=(calcfc) ub3lyp/def2tzvp scf=tight", 2, UNRESTRICTED),
    ("#P opt=(calcfc) ub3lyp/def2tzvp scf=tight", 1, UNRESTRICTED),
    ("#P opt rob3lyp/def2tzvp", 2, RESTRICTED_OPEN),
    ("#P opt b3lyp/def2tzvp", 1, RESTRICTED),
    ("#P opt rb3lyp/def2tzvp", 1, RESTRICTED),
    ("#P opt b3lyp/def2tzvp", 2, None),        # the method-dependent default of an open shell is not read
])
def test_gaussian_reads_the_method_prefix_of_the_route(route, multiplicity, expected):
    assert _value("gaussian", route, multiplicity, "b3lyp") == expected


def test_gaussian_restricted_prefix_on_an_open_shell_is_reported_not_sent():
    result = spin_from_deck("gaussian", "#P opt rb3lyp/def2tzvp", multiplicity=2, method="b3lyp")
    assert result.value is None and "restricted reference" in result.restricted_on_open_shell


def test_gaussian_bare_scf_methods_and_options_on_the_method():
    assert _value("gaussian", "#P uhf/6-31g", 2, "hf") == UNRESTRICTED
    assert _value("gaussian", "#P rohf/6-31g", 2, "hf") == RESTRICTED_OPEN
    assert _value("gaussian", "#P hf/6-31g", 1, "hf") == RESTRICTED
    assert _value("gaussian", "#P uccsd(t,full)/cc-pvtz", 2, "ccsd(t)") == UNRESTRICTED


def test_gaussian_needs_the_levels_method_to_find_the_prefix():
    assert _value("gaussian", "#P opt ub3lyp/def2tzvp", 2, None) is None
    assert _value("gaussian", "#P opt ub3lyp/def2tzvp", 2, "wb97xd") is None      # the route does not hold that method


@pytest.mark.parametrize("route,multiplicity,method,expected", [
    # Defect: a level whose method is itself written with the prefix. The route states what its prefix says.
    ("#p ub3lyp/6-31g(d) opt", 1, "ub3lyp", UNRESTRICTED),          # was restricted: the u was not read
    ("#p ub3lyp/6-31g(d) opt", 2, "ub3lyp", UNRESTRICTED),          # was nothing
    ("#P UB3LYP/6-31G(d) opt", 2, "ub3lyp", UNRESTRICTED),
    ("#p rb3lyp/6-31g(d) opt", 1, "rb3lyp", RESTRICTED),
    ("#p rob3lyp/6-31g(d) opt", 2, "rob3lyp", RESTRICTED_OPEN),
    ("#p uhf/6-31g", 2, "uhf", UNRESTRICTED),
    ("#p rohf/6-31g", 2, "rohf", RESTRICTED_OPEN),
    ("#p uwb97xd/def2tzvp", 2, "uwb97xd", UNRESTRICTED),
    # ... and the level without it, as before.
    ("#p ub3lyp/6-31g(d) opt", 1, "b3lyp", UNRESTRICTED),
    ("#p ub3lyp/6-31g(d) opt", 2, "b3lyp", UNRESTRICTED),
    ("#P UB3LYP/6-31G(d) opt", 2, "b3lyp", UNRESTRICTED),
    ("#p b3lyp/6-31g(d) opt", 1, "ub3lyp", RESTRICTED),               # the route has no prefix: a singlet is restricted
    ("#p b3lyp/6-31g(d) opt", 2, "ub3lyp", None),                    # ... and an open shell with none states nothing
    # The print level and its absence: no space after the #, any letter, any case.
    ("# b3lyp/6-31g(d)", 1, "b3lyp", RESTRICTED),
    ("#b3lyp/6-31g(d)", 1, "b3lyp", RESTRICTED),
    ("#ub3lyp/6-31g(d)", 2, "ub3lyp", UNRESTRICTED),
    ("#n rb3lyp/6-31g(d)", 1, "b3lyp", RESTRICTED),
    ("#N RB3LYP/6-31G(d)", 1, "rb3lyp", RESTRICTED),
    ("#t b3lyp/6-31g(d)", 1, "b3lyp", RESTRICTED),
    ("#T ub3lyp/6-31g(d)", 2, "ub3lyp", UNRESTRICTED),
    ("#p rob3lyp/6-31g(d)", 2, "b3lyp", RESTRICTED_OPEN),
    # Defect: #PBE1PBE has no print level, and the letter is part of the method (the level's method shows it).
    ("#PBE1PBE/6-31G(d) opt", 1, "pbe1pbe", RESTRICTED),             # was nothing: #P was read off
    ("#pbe1pbe/6-31g(d) opt", 1, "pbe1pbe", RESTRICTED),
    ("#PBE1PBE/6-31G(d) opt", 2, "pbe1pbe", None),
    ("#UPBE1PBE/6-31G(d) opt", 2, "pbe1pbe", UNRESTRICTED),
    ("#P PBE1PBE/6-31G(d) opt", 1, "pbe1pbe", RESTRICTED),
    ("#p pbe1pbe/6-31g(d) opt", 1, "pbe1pbe", RESTRICTED),
    ("#PB3LYP/6-31G(d) opt", 1, "b3lyp", RESTRICTED),                # the other reading: #P, then B3LYP
    ("#TPSSTPSS/def2tzvp", 1, "tpsstpss", RESTRICTED),
    # Names TCKDB lists as not prefixed are methods of their own: their first letters are no reference.
    ("#p rpbe/6-31g(d)", 1, "rpbe", RESTRICTED),
    ("#p rpbe/6-31g(d)", 2, "rpbe", None),
    ("#p r2scan/def2tzvp", 1, "r2scan", RESTRICTED),
    ("#p r2scan/def2tzvp", 2, "r2scan", None),
    ("#p rscan/def2tzvp", 2, "rscan", None),
    ("#p rpbe/6-31g(d)", 1, "pbe", None),                            # was restricted: rpbe is not r + pbe
    ("#p r2scan/def2tzvp", 1, "2scan", None),
    ("#p rocbs-qb3/6-31g(d)", 2, "rocbs-qb3", None),
    ("#p rocbs-qb3/6-31g(d)", 2, "cbs-qb3", None),                   # was restricted_open: rocbs-qb3 is a recipe of its own
    # A prefix in doubt (TCKDB's table lacks the name): the level's own method decides.
    ("#p upw6b95d3/6-31g(d)", 2, "pw6b95d3", UNRESTRICTED),         # the level says what the u is in front of
    ("#p upw6b95d3/6-31g(d)", 2, "upw6b95d3", None),                # nothing says whether the u is a reference
    ("#p upw6b95d3/6-31g(d)", 1, "upw6b95d3", None),
    ("#p uqwerty/6-31g(d)", 2, "qwerty", UNRESTRICTED),
    ("#p uqwerty/6-31g(d)", 2, "uqwerty", None),
    ("#p ub3lyp-d3/6-31g(d)", 2, "ub3lyp-d3", None),
    # Options on a method with parentheses, with and without a prefix.
    ("#p uccsd(t,full)/cc-pvtz", 2, "ccsd(t)", UNRESTRICTED),
    ("#p roccsd(t)/cc-pvtz", 2, "ccsd(t)", RESTRICTED_OPEN),
    ("#p uccsd(t)/cc-pvtz", 2, "uccsd(t)", UNRESTRICTED),
    ("#p ccsd(t,full)/cc-pvtz", 1, "ccsd(t)", RESTRICTED),
    # A core option on the route's method or on the level's, dropped before the prefix and the stem are compared.
    ("#P uccsd(t,full)/cc-pvtz", 2, "uccsd(t)", UNRESTRICTED),
    ("#P uccsd(t,full)/cc-pvtz", 2, "ccsd(t)", UNRESTRICTED),
    ("#P ump2(full)/cc-pvtz", 2, "ump2", UNRESTRICTED),
    ("#P ump2(full)/cc-pvtz", 2, "mp2", UNRESTRICTED),
    ("#P ump2(fc)/cc-pvtz", 2, "mp2(full)", UNRESTRICTED),
    ("#P mp2(full)/cc-pvtz", 1, "mp2", RESTRICTED),
    ("#P mp2(full)/cc-pvtz", 2, "mp2", None),
    # The two stems are one method when TCKDB's comparison keys share a spelling (the route comparison's rule).
    ("#P ucam-b3lyp/6-31g(d)", 2, "camb3lyp", UNRESTRICTED),
    ("#P ucamb3lyp/6-31g(d)", 2, "cam-b3lyp", UNRESTRICTED),
    ("#P cam-b3lyp/6-31g(d)", 1, "camb3lyp", RESTRICTED),
    ("#P upbe1pbe/6-31g(d)", 2, "pbe0", UNRESTRICTED),
    ("#P pbe1pbe/6-31g(d)", 1, "pbe0", RESTRICTED),
    ("#P upbe0/6-31g(d)", 2, "pbe1pbe", UNRESTRICTED),
    ("#P rpbe/6-31g(d)", 1, "pbe0", None),
    # Stable=Opt lets a restricted wavefunction become unrestricted (G16 manual, Stable): no restricted reference is stated.
    ("#P b3lyp/6-31g(d) opt stable=opt", 1, "b3lyp", None),
    ("#P rb3lyp/6-31g(d) opt stable=opt", 1, "b3lyp", None),
    ("#P b3lyp/6-31g(d) opt Stable=Opt", 1, "b3lyp", None),
    ("#P b3lyp/6-31g(d) opt STABLE = OPT", 1, "b3lyp", None),
    ("#P b3lyp/6-31g(d) opt stable=(opt,rext)", 1, "b3lyp", None),
    ("#P b3lyp/6-31g(d) opt stable(opt)", 1, "b3lyp", None),
    ("#P b3lyp/6-31g(d) opt stable=repopt", 1, "b3lyp", None),
    ("#P rohf/6-31g(d) opt stable=opt", 2, "hf", None),
    ("#P ub3lyp/6-31g(d) opt stable=opt", 2, "b3lyp", UNRESTRICTED),
    ("#P ub3lyp/6-31g(d) opt stable=opt", 1, "b3lyp", UNRESTRICTED),
    # What ARC writes, an explicit NoOpt, and a bare Stable (which only tests, G16 manual) keep the reading.
    ("#P b3lyp/6-31g(d) opt stable=(rext,noopt)", 1, "b3lyp", RESTRICTED),
    ("#P b3lyp/6-31g(d) opt stable=(opt,noopt)", 1, "b3lyp", RESTRICTED),
    ("#P b3lyp/6-31g(d) opt stable=noopt", 1, "b3lyp", RESTRICTED),
    ("#P b3lyp/6-31g(d) opt stable", 1, "b3lyp", RESTRICTED),
    ("#P b3lyp/6-31g(d) opt stable=rext", 1, "b3lyp", RESTRICTED),
])
def test_gaussian_reads_the_reference_the_route_states(route, multiplicity, method, expected):
    assert _value("gaussian", route, multiplicity, method) == expected


def test_gaussian_a_route_prefix_in_doubt_is_neither_a_conflict_nor_a_statement():
    result = spin_from_deck("gaussian", "#p upw6b95d3/6-31g(d)", multiplicity=2, method="upw6b95d3")
    assert result == NOT_STATED


def test_gaussian_a_route_whose_head_is_ambiguous_states_only_the_reading_of_the_levels_method():
    # ``#PBE1PBE`` is a print level and ``BE1PBE``, or ``PBE1PBE``; the level's method names the second.
    assert _value("gaussian", "#PBE1PBE/6-31G(d)", 1, "pbe1pbe") == RESTRICTED
    # With another level method, neither reading holds it, so nothing is stated.
    assert _value("gaussian", "#PBE1PBE/6-31G(d)", 1, "b3lyp") is None
    assert _value("gaussian", "#PBE1PBE/6-31G(d)", 1, None) is None


def test_gaussian_comment_and_compound_decks_are_not_read():
    assert spin_from_deck("gaussian", "#P ub3lyp/6-31g ! note", multiplicity=2, method="b3lyp").not_read == ROUTE_COMMENT
    compound = "#P ub3lyp/6-31g\n\n--Link1--\n#P ub3lyp/6-31g freq"
    assert spin_from_deck("gaussian", compound, multiplicity=2, method="b3lyp").not_read == COMPOUND_DECK


# ---------------------------------------------------------------- ORCA

@pytest.mark.parametrize("keywords,multiplicity,expected", [
    ("uks", 2, UNRESTRICTED), ("UHF", 1, UNRESTRICTED), ("roks", 2, RESTRICTED_OPEN), ("ROHF", 3, RESTRICTED_OPEN),
    ("rks", 1, RESTRICTED), ("RHF", 1, RESTRICTED),
])
def test_orca_reads_the_reference_keyword(keywords, multiplicity, expected):
    deck = f"!{keywords} b3lyp def2-svp tightscf\n!Opt\n%scf\nMaxIter 999\nend"
    assert _value("orca", deck, multiplicity) == expected


def test_orca_with_no_keyword_takes_the_manuals_default_by_multiplicity():
    deck = "! b3lyp def2-svp\n!Opt"
    assert _value("orca", deck, 1) == RESTRICTED and _value("orca", deck, 2) == UNRESTRICTED


def test_orca_hftyp_of_the_scf_block_counts_and_must_agree_with_the_keywords():
    assert _value("orca", "! b3lyp def2-svp\n%scf\n  HFTyp UHF\nend", 2) == UNRESTRICTED
    clash = spin_from_deck("orca", "!uks b3lyp\n%scf\n  HFTyp ROHF\nend", multiplicity=2)
    assert clash.value is None and "more than one SCF reference" in clash.conflicting


def test_orca_restricted_keyword_on_an_open_shell_is_reported_not_sent():
    result = spin_from_deck("orca", "!rks b3lyp def2-svp", multiplicity=2)
    assert result.value is None and "rks" in result.restricted_on_open_shell


def test_orca_ignores_a_keyword_in_the_coordinates_and_rejects_new_job_and_other_shapes():
    deck = "! b3lyp def2-svp\n* xyz 0 2\nH 0 0 0\n*"
    assert _value("orca", deck, 2) == UNRESTRICTED
    assert spin_from_deck("orca", "!uks b3lyp\n$new_job\n!rks b3lyp", multiplicity=1).not_read == COMPOUND_DECK
    assert spin_from_deck("orca", "METHOD b3lyp", multiplicity=1).not_read == DECK_SHAPE_MISMATCH


# ---------------------------------------------------------------- Molpro

def _molpro(scf, method="{ccsd(t)}", spin=1):
    """The deck ARC records: an SCF card with the spin, then the method (``uccsd(t)`` for an open shell)."""
    return f"basis=cc-pvtz\nint;\n{{{scf};\nmaxit,999;\nwf,spin={spin},charge=0;\n}}\n{method}"


@pytest.mark.parametrize("scf,method,multiplicity,expected", [
    # what ARC writes: {hf} for every species, then u<method> / the r form for an open shell
    ("hf", "{uccsd(t)-f12}", 2, RESTRICTED_OPEN),
    ("hf", "{uccsd(t)}", 2, RESTRICTED_OPEN),
    ("hf", "{rccsd(t)}", 2, RESTRICTED_OPEN),
    ("hf", "{rmp2}", 2, RESTRICTED_OPEN),
    ("hf", "{uccsd(t)-f12a}", 3, RESTRICTED_OPEN),
    ("hf", "{ccsd(t)-f12}", 1, RESTRICTED),
    ("hf", "{ccsd(t)}", 1, RESTRICTED),
    # the SCF commands themselves
    ("rhf", "{ccsd(t)}", 1, RESTRICTED), ("rhf", "{uccsd(t)}", 2, RESTRICTED_OPEN),
    ("ks", "{ccsd(t)}", 1, RESTRICTED), ("rohf", "{uccsd(t)}", 3, RESTRICTED_OPEN),
    ("uhf", "{uccsd(t)}", 2, UNRESTRICTED), ("uks", "{ccsd(t)}", 2, UNRESTRICTED), ("uhf", "{ccsd(t)}", 1, UNRESTRICTED),
    # ump3 / ump4 / ucisd / ci run the restricted open-shell variant after an RHF SCF (the manual's CC section)
    ("hf", "{ump3}", 2, RESTRICTED_OPEN), ("hf", "{ump4}", 2, RESTRICTED_OPEN), ("hf", "{ucisd}", 2, RESTRICTED_OPEN),
    ("hf", "{ci}", 2, RESTRICTED_OPEN), ("hf", "{ci}", 1, RESTRICTED), ("uhf", "{ump3}", 2, UNRESTRICTED),
    # a singlet's ump2 follows its card; an unrestricted card decides ump2 on an open shell
    ("hf", "{ump2}", 1, RESTRICTED), ("uhf", "{ump2}", 2, UNRESTRICTED),
    # the density-fitted forms read as the plain commands
    ("df-hf", "{df-ccsd(t)}", 1, RESTRICTED), ("df-hf", "{uccsd(t)}", 2, RESTRICTED_OPEN),
    ("df-uhf", "{uccsd(t)}", 2, UNRESTRICTED), ("ldf-hf", "{ccsd(t)}", 1, RESTRICTED), ("df-ks", "{ccsd(t)}", 1, RESTRICTED),
])
def test_molpro_is_read_as_the_scf_reference_the_method_is_built_on(scf, method, multiplicity, expected):
    assert _value("molpro", _molpro(scf, method, multiplicity - 1), multiplicity) == expected


def test_a_later_unrestricted_card_decides_over_an_earlier_restricted_one():
    """ARC writes {hf} and then ``uhf;`` / ``uks;`` for an open-shell Hartree-Fock or density-functional level."""
    deck = "basis=cc-pvtz\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n\nuhf;\n"
    assert _value("molpro", deck, 2) == UNRESTRICTED
    assert _value("molpro", deck.replace("{hf;", "{ks;").replace("uhf;", "uks;"), 2) == UNRESTRICTED
    assert _value("molpro", deck.replace("uhf;", "df-uhf;"), 2) == UNRESTRICTED


def test_an_unrestricted_card_before_a_restricted_one_is_a_clash():
    clash = spin_from_deck("molpro", "{uhf}\n{rhf}", multiplicity=2)
    assert clash.value is None and clash.conflicting


def test_molpro_ump2_after_a_restricted_card_on_an_open_shell_is_not_stated_because_the_manual_is_ambiguous():
    for multiplicity in (2, None):
        result = spin_from_deck("molpro", _molpro("hf", "{ump2}"), multiplicity=multiplicity)
        assert result.value is None and "ump2" in result.not_stated and "manual does not say" in result.not_stated
    assert result.not_stated.isascii()


MULTIREFERENCE = ["{casscf}", "{mrci}", "{mrci-f12}", "{rs2}", "{rs2c}", "{rs3}", "{caspt2}", "{nevpt2}",
                  "{casscf;\nocc,4;}\n{mrci}", "{casscf}\n{rs2c}", "{df-casscf}\n{df-rs2}", "{ldf-casscf}\n{ldf-mrci}"]


@pytest.mark.parametrize("method", MULTIREFERENCE)
@pytest.mark.parametrize("multiplicity", [1, 2])
def test_a_molpro_multireference_deck_states_nothing_and_says_why(method, multiplicity):
    """The reference of a CASSCF-based method is CASSCF, not a restricted, restricted-open or unrestricted one."""
    result = spin_from_deck("molpro", _molpro("hf", method, multiplicity - 1), multiplicity=multiplicity)
    assert result.value is None and result.not_stated and "CASSCF" in result.not_stated
    assert result.conflicting is None and result.restricted_on_open_shell is None and result.not_stated.isascii()


def test_the_realistic_density_fitted_multireference_deck_of_a_split_method_states_nothing():
    """ARC splits ``df-casscf_df-rs2`` on ``_`` into one card each, after ``gprint,orbitals;`` and the {hf} card."""
    deck = ("gprint,orbitals;\nbasis=cc-pvtz\nint;\n{hf;\nmaxit,999;\nwf,spin=1,charge=0;\n}\n\n"
            "{df-casscf;\n maxit,999;\n wf,spin=1,charge=0;\n occ,6,2;\n closed,3,1;\n state,1;\n}\n"
            "{df-rs2;\n maxit,999;\n wf,spin=1,charge=0;\n}\n\nE_rs2=energy;\n---;")
    result = spin_from_deck("molpro", deck, multiplicity=2)
    assert result.value is None and "casscf" in result.not_stated and "rs2" in result.not_stated


def test_molpro_with_no_scf_command_states_nothing():
    assert spin_from_deck("molpro", "basis=cc-pvtz\nint;\n{ccsd(t)}", multiplicity=1) == NOT_STATED


#: The coupled-cluster commands of a Molpro deck TCKDB reads a reference from (its ``COMMAND_LEVELS`` entries with
#: ``ccsd`` in the name), and the cards that may stand before one in a deck TCKDB reads (``hf``, ``rhf``, ``mp2``).
_TCKDB_CC_COMMANDS = ["ccsd(t)", "uccsd(t)", "rccsd(t)", "ccsd(t)-f12", "ccsd(t)-f12a", "ccsd(t)-f12b", "uccsd(t)-f12",
                      "uccsd(t)-f12a", "uccsd(t)-f12b", "rccsd(t)-f12"]


def _tckdb_expected_molpro_reference(multiplicity):
    """What TCKDB's ``level_of_theory_disagrees_with_artifact`` (``component: spin_treatment``, TCKDB 0.214.1) takes a
    coupled-cluster Molpro deck whose SCF step is ``hf`` / ``rhf``, or has none, to run on: ``restricted`` for a
    closed shell, ``restricted_open`` for an open shell. A declared value other than it is reported."""
    return RESTRICTED if multiplicity == 1 else RESTRICTED_OPEN


@pytest.mark.parametrize("multiplicity", [1, 2, 3])
@pytest.mark.parametrize("command", _TCKDB_CC_COMMANDS)
@pytest.mark.parametrize("scf", ["{hf}", "{rhf}", "{hf;\nwf,spin=1,charge=0;\n}", "{hf}\n{mp2}", "{rhf}\n{mp2}"])
def test_a_molpro_cc_deck_with_a_restricted_scf_card_states_the_reference_tckdb_expects(scf, command, multiplicity):
    """The cases TCKDB compares with a declared ``spin_treatment``: the adapter's value is exactly TCKDB's, so a
    declared value can never be reported as disagreeing with the deck."""
    deck = f"basis=cc-pvtz\nint;\n{scf}\n{{{command}}}"
    assert _value("molpro", deck, multiplicity) == _tckdb_expected_molpro_reference(multiplicity)


@pytest.mark.parametrize("multiplicity", [1, 2, 3])
@pytest.mark.parametrize("command", _TCKDB_CC_COMMANDS)
def test_a_molpro_cc_deck_with_no_scf_card_states_nothing_whatever_the_multiplicity(command, multiplicity):
    """TCKDB takes a coupled-cluster deck with no SCF card to run on a restricted reference and compares a declared
    ``spin_treatment`` with it. This module reads only an SCF card. The Molpro manual (2024 and 2025) describes the
    ``ccsd`` programs as built on the RHF reference of the SCF step before them and says nothing found about a deck
    with no such step, so it states nothing: no value is sent, and a value that is not sent cannot disagree."""
    result = spin_from_deck("molpro", f"basis=cc-pvtz\nint;\n{{{command}}}", multiplicity=multiplicity)
    assert result == NOT_STATED


@pytest.mark.parametrize("multiplicity", [1, 2, 3])
@pytest.mark.parametrize("scf", ["uhf", "uks", "df-uhf"])
def test_a_molpro_unrestricted_card_is_stated_and_is_not_a_deck_tckdb_compares(scf, multiplicity):
    """TCKDB cannot determine the level of a deck with a ``uhf`` card (the card is in neither of its command tables), so
    the ``unrestricted`` the adapter states is never compared with anything."""
    deck = f"basis=cc-pvtz\nint;\n{{{scf}}}\n{{uccsd(t)}}"
    assert _value("molpro", deck, multiplicity) == UNRESTRICTED


@pytest.mark.parametrize("deck", ["$rem\nUNRESTRICTED true\n$end", "!uks b3lyp def2-svp", "#P ub3lyp/6-31g",
                                  "%scf\nend", "*CFOUR(CALC=CCSD(T),REF=UHF)"])
def test_another_programs_deck_is_not_read_as_molpros(deck):
    assert spin_from_deck("molpro", deck, multiplicity=2).not_read == DECK_SHAPE_MISMATCH


# ---------------------------------------------------------------- CFOUR

CFOUR_DECK = "*CFOUR(CALC=CCSD(T),BASIS=CC-PVTZ,CHARGE=0,MULTIPLICITY={m},REF={ref}\nSCF_CONV=10)\n"


@pytest.mark.parametrize("ref,multiplicity,expected", [
    ("ROHF", 2, RESTRICTED_OPEN), ("UHF", 2, UNRESTRICTED), ("RHF", 1, RESTRICTED), ("UHF", 1, UNRESTRICTED),
    ("2", 2, RESTRICTED_OPEN), ("1", 2, UNRESTRICTED), ("0", 1, RESTRICTED),
])
def test_cfour_reads_the_reference_keyword(ref, multiplicity, expected):
    assert _value("cfour", CFOUR_DECK.format(m=multiplicity, ref=ref), multiplicity) == expected


def test_cfour_states_nothing_without_the_keyword_or_for_tcscf_and_reports_a_restricted_open_shell():
    assert spin_from_deck("cfour", "*CFOUR(CALC=CCSD(T),BASIS=CC-PVTZ,MULTIPLICITY=2)", multiplicity=2) == NOT_STATED
    assert spin_from_deck("cfour", CFOUR_DECK.format(m=1, ref="TCSCF"), multiplicity=1) == NOT_STATED
    result = spin_from_deck("cfour", CFOUR_DECK.format(m=2, ref="RHF"), multiplicity=2)
    assert result.value is None and "REF=RHF" in result.restricted_on_open_shell
    assert spin_from_deck("cfour", "$rem\n$end", multiplicity=2).not_read == DECK_SHAPE_MISMATCH


# ---------------------------------------------------------------- the entry point

def test_an_unknown_program_an_empty_deck_and_no_multiplicity():
    assert spin_from_deck("psi4", "uhf", multiplicity=2) == NOT_STATED
    assert spin_from_deck("qchem", "", multiplicity=2) == NOT_STATED
    assert spin_from_deck("qchem", None, multiplicity=2) == NOT_STATED
    assert spin_from_deck(None, "$rem\n$end", multiplicity=2) == NOT_STATED
    # with the multiplicity unknown only an unrestricted reference is stated
    assert _value("orca", "!uks b3lyp", None) == UNRESTRICTED
    assert _value("orca", "!rks b3lyp", None) is None


def test_the_program_name_is_normalised_like_the_adapters_program_key():
    assert _value("Q-Chem", _qchem("True"), 2) == UNRESTRICTED
    assert _value("q_chem", _qchem("True"), 2) == UNRESTRICTED and _value(" QCHEM ", _qchem("True"), 2) == UNRESTRICTED
    assert isinstance(spin_from_deck("Q-Chem", _qchem("True"), multiplicity=2), DeckSpin)


def test_restricted_is_never_a_value_for_an_open_shell():
    for program, deck in (("qchem", _qchem("False")), ("orca", "!rks b3lyp"), ("gaussian", "#P rb3lyp/6-31g"),
                          ("molpro", "{rhf}")):
        assert _value(program, deck, 2, "b3lyp") != RESTRICTED
