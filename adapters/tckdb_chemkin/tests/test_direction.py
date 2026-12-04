"""Every kinetics payload states ``direction`` and, where its line does, the kinetics-level ``reversible``.

The reaction block carries no ``reversible``: TCKDB refuses it there, and a reaction is the same stored reaction
whichever way it is written.
"""

import copy
import json
import re
from pathlib import Path

import pytest

from tckdb_chemkin.identity import IdentityResolver, parse_species_dictionary
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_all_payloads

FIXTURES = Path(__file__).parent / "fixtures"

#: The two keys this change adds to a kinetics payload (``reversible`` only where the line states it).
ADDED_KEYS = ("direction", "reversible")


def _read(name):
    return (FIXTURES / name).read_text()


def _build(name_or_text, *, text=False):
    mech = parse_mechanism(name_or_text if text else _read(name_or_text))
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(_read("species_dictionary.txt")))
    return build_all_payloads(mech, resolver, ImportConfig(mechanism_name="Mech", mechanism_version="1"))


def _one(line):
    built = _build(f"SPECIES\nH H2 O O2 OH H2O\nEND\nREACTIONS\n{line}\nEND\n", text=True)
    (payload,) = built.kinetics
    return payload


@pytest.fixture(scope="module")
def directions():
    return _build("directions.inp")


# --- the arrow -------------------------------------------------------------


@pytest.mark.parametrize(
    ("arrow", "reversible"),
    [("<=>", True), ("=", True), ("=>", False)],
)
def test_the_arrow_gives_direction_and_reversible(arrow, reversible):
    payload = _one(f"H + O2 {arrow} O + OH  2.0E+14 0.0 16800.0")
    assert payload["direction"] == "forward"
    assert payload["reversible"] is reversible
    assert "reversible" not in payload["reaction"]


# --- every form -------------------------------------------------------------

#: ``directions.inp`` in file order: the model kind and the arrow of each record.
EXPECTED = [
    ("arrhenius", True),  # H + O2 = O + OH
    ("modified_arrhenius", True),  # O + H2 <=> H + OH
    ("modified_arrhenius", False),  # OH + OH => O + H2O
    ("arrhenius", True),  # CH3 + H <=> CH4
    ("troe", True),  # CH3 + H (+M) <=> CH4 (+M)
    ("multi_arrhenius", False),  # CH4 + OH => CH3 + H2O, DUPLICATE
    ("multi_arrhenius", True),  # OH + H2 = H + H2O, DUPLICATE
    ("plog", False),  # H + CH4 => CH3 + H2
    ("chebyshev", True),  # H2 + O2 = OH + OH
    ("modified_arrhenius", True),  # O + O + M = O2 + M
]


def test_each_form_carries_the_direction_and_reversibility_of_its_line(directions):
    kinetics = directions.kinetics[:10]
    assert [p["model_kind"] for p in kinetics] == [kind for kind, _ in EXPECTED]
    for payload, (kind, reversible) in zip(kinetics, EXPECTED):
        assert payload["direction"] == "forward", kind
        assert payload["reversible"] is reversible, kind
        assert "reversible" not in payload["reaction"], kind


def test_a_direct_line_and_a_fall_off_line_of_one_reaction_stay_two_records(directions):
    direct, falloff = directions.kinetics[3], directions.kinetics[4]
    assert direct["reaction"] == falloff["reaction"]
    assert (direct["model_kind"], falloff["model_kind"]) == ("arrhenius", "troe")
    assert direct["direction"] == falloff["direction"] == "forward"
    assert direct["reversible"] is falloff["reversible"] is True


def test_the_third_body_record_is_a_third_body_record_with_its_direction(directions):
    payload = directions.kinetics[9]
    assert payload["is_third_body"] is True
    assert (payload["direction"], payload["reversible"]) == ("forward", True)


def test_no_payload_sends_net_or_a_reverse_direction(directions):
    for built in (directions, _build("mini.inp"), _build("units_kcal.inp")):
        assert built.kinetics
        assert {p["direction"] for p in built.kinetics} == {"forward"}


# --- REV/ -------------------------------------------------------------------


def test_an_explicit_reverse_rate_is_dropped_with_a_warning_as_before(directions):
    """``REV/`` is a warning, not a refusal: the forward record is sent and the reverse rate is not."""
    rev_warnings = [w for w in directions.warnings if "REV/" in w]
    assert rev_warnings == [
        "[explicit_reverse_rate_dropped] Explicit REV/ reverse-rate on reaction (line 51) dropped; TCKDB has no reverse-linkage field "
        "yet (spec section 6.7)."
    ]
    payload = directions.kinetics[10]
    assert payload["a"] == pytest.approx(2.2e22)
    assert "reversible" not in payload["reaction"]
    assert len(directions.kinetics) == 11


def test_the_kinetics_level_reversible_is_not_stated_for_a_line_with_its_own_reverse_rate(directions):
    """The reverse rate does not follow from equilibrium there, so ``true`` would misstate the line."""
    payload = directions.kinetics[10]
    assert payload["direction"] == "forward"
    assert "reversible" not in payload


def test_a_rev_line_with_zero_parameters_states_no_reversible_either():
    """Any ``REV/`` line is a stated reverse rate, whatever its values: the importer does not read them."""
    payload = _one("H + O2 <=> O + OH  2.0E+14 0.0 16800.0\n    REV / 0.0 0.0 0.0 /")
    assert payload["direction"] == "forward"
    assert "reversible" not in payload


def test_a_duplicate_group_with_a_reverse_rate_on_one_member_states_no_kinetics_level_reversible():
    built = _build(
        "SPECIES\nH O2 O OH\nEND\nREACTIONS\n"
        "H + O2 <=> O + OH  2.0E+14 0.0 16800.0\n    DUP\n    REV / 1.0E+10 0.0 0.0 /\n"
        "H + O2 <=> O + OH  3.0E+13 0.0 10000.0\n    DUP\n"
        "END\n",
        text=True,
    )
    (payload,) = built.kinetics
    assert payload["model_kind"] == "multi_arrhenius"
    assert payload["direction"] == "forward"
    assert "reversible" not in payload
    assert "reversible" not in payload["reaction"]
    assert len([w for w in built.warnings if "REV/" in w]) == 1


# --- nothing else changed ---------------------------------------------------


@pytest.mark.parametrize("name", ["directions.inp", "mini.inp", "units_kcal.inp"])
def test_payloads_differ_from_the_0_7_22_ones_only_by_the_intended_keys(name):
    """``kinetics_payloads_golden.json`` holds the payloads tckdb-chemkin 0.7.22 built from these files.

    A payload differs from its 0.7.22 one in exactly four ways, and in nothing else (a warning differs only by
    the ``[<code>] `` it now starts with):

    * ``direction: "forward"`` is added to every record;
    * the kinetics-level ``reversible`` is added, except to a line with its own ``REV/`` rate;
    * ``reaction.reversible`` is removed (TCKDB refuses it);
    * ``a_units`` is added to a Chebyshev record, and to no other record.
    """
    golden = json.loads(_read("kinetics_payloads_golden.json"))[name]
    built = _build(name)
    assert built.kinetics
    assert built.kinetics_where == golden["kinetics_where"]
    assert [re.sub(r"^\[[a-z_]+\] ", "", w) for w in built.warnings] == golden["warnings"]
    assert all(re.match(r"\[[a-z_]+\] ", w) for w in built.warnings)
    assert len(built.kinetics) == len(golden["kinetics"])
    without_reversible = [p for p in built.kinetics if "reversible" not in p]
    assert len(without_reversible) == len([w for w in built.warnings if "REV/" in w])
    for payload, before in zip(built.kinetics, golden["kinetics"]):
        assert {"direction", "reversible"}.isdisjoint(before)
        assert "reversible" in before["reaction"]
        expected_added = {"direction"}
        assert payload["direction"] == "forward"
        if "reversible" in payload:
            expected_added.add("reversible")
            assert payload["reversible"] is before["reaction"]["reversible"]
        if payload["model_kind"] == "chebyshev":
            expected_added.add("a_units")
            assert "a_units" not in before
            assert payload["a_units"] == "cm3_mol_s"
        assert set(payload) - set(before) == expected_added
        assert set(before) - set(payload) == set()
        assert payload["reaction"] == {k: v for k, v in before["reaction"].items() if k != "reversible"}
        rest = copy.deepcopy(payload)
        for key in expected_added:
            rest.pop(key)
        rest["reaction"] = before["reaction"]
        assert rest == before
