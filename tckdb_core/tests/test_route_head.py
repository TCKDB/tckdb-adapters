"""``tckdb_core.route_level.route_head``: the one reading of a Gaussian route's ``#`` head that ``deck_spin``,
``deck_qualifiers`` and the route/level comparison share (defects: ``#B3LYP`` named ``#B3LYP``, ``#PBE1PBE`` read as a
print level and ``BE1PBE``)."""

from __future__ import annotations

import pytest

from tckdb_core import route_level
from tckdb_core.deck_qualifiers import _gaussian_tokens
from tckdb_core.deck_spin import RESTRICTED, RESTRICTED_OPEN, UNRESTRICTED, spin_from_deck
from tckdb_core.route_level import RouteHead, route_head

LEVEL = {"method": "b3lyp", "basis": "6-31G(d)"}


@pytest.mark.parametrize("route,print_level,readings", [
    # A print level is a letter with a blank (or the end of the line) after it.
    ("#p b3lyp/6-31g(d) opt", "P", ("b3lyp/6-31g(d) opt",)),
    ("#P b3lyp/6-31g(d)", "P", ("b3lyp/6-31g(d)",)),
    ("#N b3lyp/6-31g(d)", "N", ("b3lyp/6-31g(d)",)),
    ("#t b3lyp/6-31g(d)", "T", ("b3lyp/6-31g(d)",)),
    ("#P", "P", ("",)),
    ("  #P\tb3lyp/6-31g(d)", "P", ("b3lyp/6-31g(d)",)),
    # No print level.
    ("# b3lyp/6-31g(d)", None, ("b3lyp/6-31g(d)",)),
    ("#B3LYP/6-31G(d) opt", None, ("B3LYP/6-31G(d) opt",)),
    ("#UB3LYP/6-31G(d) opt", None, ("UB3LYP/6-31G(d) opt",)),
    ("#ro b3lyp/6-31g(d)", None, ("ro b3lyp/6-31g(d)",)),
    ("b3lyp/6-31g(d)", None, ("b3lyp/6-31g(d)",)),
    # A letter against the first token is read both ways: it is a letter of the method, or it is a print level.
    ("#PBE1PBE/6-31G(d) opt", None, ("PBE1PBE/6-31G(d) opt", "BE1PBE/6-31G(d) opt")),
    ("#pbe1pbe/6-31g(d)", None, ("pbe1pbe/6-31g(d)", "be1pbe/6-31g(d)")),
    ("#TPSSTPSS/def2tzvp", None, ("TPSSTPSS/def2tzvp", "PSSTPSS/def2tzvp")),
    ("#NoSymm b3lyp/6-31g(d)", None, ("NoSymm b3lyp/6-31g(d)", "oSymm b3lyp/6-31g(d)")),
])
def test_route_head(route, print_level, readings):
    head = route_head(route)
    assert (head.print_level, head.readings) == (print_level, readings)
    assert head.ambiguous is (len(readings) > 1)
    assert head.text == readings[0]


def test_a_route_that_is_not_text_has_an_empty_head():
    assert route_head(None) == RouteHead(None, ("",))


@pytest.mark.parametrize("route,pair", [
    ("#B3LYP/6-31G(d) Opt=(CalcFC) NoSym", ("B3LYP", "6-31G(d)")),     # defect: was ("#B3LYP", ...)
    ("#b3lyp/6-31g(d)", ("b3lyp", "6-31g(d)")),
    ("#UB3LYP/6-31G(d) Opt", ("UB3LYP", "6-31G(d)")),
    ("#P B3LYP/6-31G(d) Opt", ("B3LYP", "6-31G(d)")),
    ("#p ub3lyp/6-31g(d) opt", ("ub3lyp", "6-31g(d)")),
    ("#n rb3lyp/6-31g(d)", ("rb3lyp", "6-31g(d)")),
    ("#t b3lyp/6-31g(d)", ("b3lyp", "6-31g(d)")),
    ("# b3lyp/6-31g(d)", ("b3lyp", "6-31g(d)")),
    ("#p ro b3lyp/6-31g(d)", ("b3lyp", "6-31g(d)")),
    ("#PBE1PBE/6-31G(d)", ("PBE1PBE", "6-31G(d)")),       # no level to compare with: the letter stays in the method
    ("#pbe1pbe/6-31g(d)", ("pbe1pbe", "6-31g(d)")),
    ("#p rpbe/6-31g(d)", ("rpbe", "6-31g(d)")),
    ("#p r2scan/def2tzvp", ("r2scan", "def2tzvp")),
    ("#p ro2scan/def2tzvp", ("ro2scan", "def2tzvp")),
    ("#p upw6b95d3/6-31g(d)", ("upw6b95d3", "6-31g(d)")),
])
def test_route_method_basis_names_the_method_without_the_head(route, pair):
    assert route_level.route_method_basis(route) == pair


@pytest.mark.parametrize("route", ["#p opt freq", "#p b3lyp/6-31g(d) def2/j opt", "#cbs-qb3 opt", "", None])
def test_route_method_basis_still_gives_nothing_for_an_unreadable_route(route):
    assert route_level.route_method_basis(route) is None


@pytest.mark.parametrize("route", [
    "#B3LYP/6-31G(d) Opt", "#b3lyp/6-31g(d)", "#UB3LYP/6-31G(d) Opt", "#P B3LYP/6-31G(d)", "#p ub3lyp/6-31g(d)",
    "#n rb3lyp/6-31g(d) opt", "# b3lyp/6-31g(d)", "#p rob3lyp/6-31G(d)",
])
def test_a_route_with_or_without_a_head_letter_does_not_contradict_its_own_level(route):
    """Defect: ``#B3LYP/6-31G(d)`` named ``#B3LYP`` and was reported as contradicting a b3lyp/6-31G(d) level."""
    assert route_level.route_contradicts_level(route, LEVEL) is None


@pytest.mark.parametrize("route,level,contradicts", [
    # ``#PBE1PBE`` is read both ways, and it contradicts the level only when neither reading agrees with it.
    ("#PBE1PBE/6-31G(d)", {"method": "pbe1pbe", "basis": "6-31G(d)"}, False),
    ("#pbe1pbe/6-31g(d)", {"method": "pbe1pbe", "basis": "6-31G(d)"}, False),
    ("#PBE1PBE/6-31G(d)", {"method": "b3lyp", "basis": "6-31G(d)"}, True),
    ("#PBE1PBE/6-31G(d)", {"method": "pbe1pbe", "basis": "def2tzvp"}, True),
    ("#PB3LYP/6-31G(d)", {"method": "b3lyp", "basis": "6-31G(d)"}, False),      # the other reading: #P, then B3LYP
    ("#TPSSTPSS/def2tzvp", {"method": "tpsstpss", "basis": "def2tzvp"}, False),
    ("#P PBE1PBE/6-31G(d)", {"method": "pbe1pbe", "basis": "6-31G(d)"}, False),
    ("#P PBE1PBE/6-31G(d)", {"method": "b3lyp", "basis": "6-31G(d)"}, True),
    # Names TCKDB lists as not prefixed are still another method.
    ("#rpbe/6-31G(d)", {"method": "pbe", "basis": "6-31G(d)"}, True),
    ("#r2scan/6-31G(d)", {"method": "2scan", "basis": "6-31G(d)"}, True),
    ("#rpbe/6-31G(d)", {"method": "rpbe", "basis": "6-31G(d)"}, False),
])
def test_an_ambiguous_head_is_a_contradiction_only_when_neither_reading_agrees(route, level, contradicts):
    assert (route_level.route_contradicts_level(route, level) is not None) is contradicts


def test_the_message_of_a_contradiction_names_the_route_without_its_hash():
    assert route_level.route_contradicts_level("#B3LYP/def2tzvp", LEVEL) == "route B3LYP/def2tzvp vs level b3lyp/6-31G(d)"


# ---------------------------------------------------------------- one head for the spin reader and the comparison

@pytest.mark.parametrize("route,method,multiplicity,spin", [
    ("#PBE1PBE/6-31G(d) opt", "pbe1pbe", 1, RESTRICTED),
    ("#pbe1pbe/6-31g(d) opt", "pbe1pbe", 1, RESTRICTED),
    ("#PBE1PBE/6-31G(d) opt", "pbe1pbe", 2, None),
    ("#UPBE1PBE/6-31G(d) opt", "pbe1pbe", 2, UNRESTRICTED),
    ("#TPSSTPSS/def2tzvp", "tpsstpss", 1, RESTRICTED),
    ("#PB3LYP/6-31G(d)", "b3lyp", 1, RESTRICTED),
])
def test_the_spin_reader_and_the_comparison_read_a_route_head_alike(route, method, multiplicity, spin):
    level = {"method": method, "basis": "6-31G(d)" if "6-31" in route else "def2tzvp"}
    assert route_level.route_contradicts_level(route, level) is None
    assert spin_from_deck("gaussian", route, multiplicity=multiplicity, method=method).value == spin


def test_the_qualifier_reader_keeps_the_reading_it_always_had():
    # The tokens of a qualifier reader are TCKDB's own: a leading letter after the # is the print level.
    assert _gaussian_tokens("#PBE1PBE/6-31G(d) opt") == ["BE1PBE/6-31G(d)", "opt"]
    assert _gaussian_tokens("#PBE1PBE/6-31G(d) opt", reading=0) == ["PBE1PBE/6-31G(d)", "opt"]
    assert _gaussian_tokens("#P B3LYP/6-31G(d) opt") == ["B3LYP/6-31G(d)", "opt"]
    assert _gaussian_tokens("#B3LYP/6-31G(d) opt") == ["B3LYP/6-31G(d)", "opt"]
    assert _gaussian_tokens("# B3LYP/6-31G(d) opt") == ["B3LYP/6-31G(d)", "opt"]


def test_every_print_level_is_read_the_same_for_the_spin_reader():
    for head in ("#", "#p", "#P", "#n", "#N", "#t", "#T"):
        assert spin_from_deck("gaussian", f"{head} rb3lyp/6-31g(d) opt", multiplicity=1, method="b3lyp").value == RESTRICTED
        assert spin_from_deck("gaussian", f"{head} rob3lyp/6-31g(d) opt", multiplicity=2, method="b3lyp").value == RESTRICTED_OPEN
