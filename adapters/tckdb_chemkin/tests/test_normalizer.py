"""M1: normalizer unit resolution + kinetics-form tagging."""

from pathlib import Path

import pytest

from tckdb_chemkin.normalizer import normalize_mechanism
from tckdb_chemkin.parser import parse_mechanism

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


@pytest.fixture
def norm():
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    return normalize_mechanism(mech)


def by_index(norm, i):
    return norm.reactions[i]


def test_arrhenius_form_and_units(norm):
    r1 = by_index(norm, 0)
    # n != 0 -> modified_arrhenius
    assert r1.model_kind == "modified_arrhenius" if r1.n != 0 else "arrhenius"
    # H + O2 is bimolecular, MOLES basis -> cm3_mol_s
    assert r1.a_units == "cm3_mol_s"
    # Ea passes through natively (cal_mol has an enum home)
    assert r1.reported_ea == pytest.approx(16800.0)
    assert r1.reported_ea_units == "cal_mol"


def test_arrhenius_vs_modified(norm):
    r1 = by_index(norm, 0)  # n = 0.0
    assert r1.model_kind == "arrhenius"


def test_troe_falloff_form_and_low_units(norm):
    r2 = by_index(norm, 1)
    assert r2.model_kind == "troe"
    assert r2.is_falloff
    # k-inf is bimolecular (CH3 + H) -> cm3_mol_s
    assert r2.a_units == "cm3_mol_s"
    # k0 is one order higher -> cm6_mol2_s
    assert r2.falloff.low_a_units == "cm6_mol2_s"
    assert r2.falloff.troe_alpha == pytest.approx(0.783)
    assert r2.falloff.troe_t3 == pytest.approx(74.0)
    assert r2.falloff.troe_t1 == pytest.approx(2941.0)
    assert r2.falloff.troe_t2 == pytest.approx(6964.0)
    # low Ea converted cal -> kJ/mol
    assert r2.falloff.low_ea_kj_mol == pytest.approx(2440.0 * 4.184e-3)


def test_plog_form_and_pressure_conversion(norm):
    r3 = by_index(norm, 2)
    assert r3.model_kind == "plog"
    assert len(r3.plog) == 3
    p0 = r3.plog[0]
    assert p0.entry_index == 1
    assert p0.pressure_bar == pytest.approx(0.1 * 1.01325)
    assert p0.a_units == "cm3_mol_s"
    assert p0.ea_kj_mol == pytest.approx(3200.0 * 4.184e-3)


def test_chebyshev_form_and_pressure_domain(norm):
    r4 = by_index(norm, 3)
    assert r4.model_kind == "chebyshev"
    c = r4.chebyshev
    assert (c.n_temperature, c.n_pressure) == (3, 3)
    assert c.tmin_k == pytest.approx(300.0)
    assert c.pmin_bar == pytest.approx(0.01 * 1.01325)
    assert c.pmax_bar == pytest.approx(100.0 * 1.01325)


def test_simple_third_body_form(norm):
    r5 = by_index(norm, 4)
    # n = -1 -> modified_arrhenius, third body but not falloff
    assert r5.model_kind == "modified_arrhenius"
    assert r5.is_third_body and not r5.is_falloff
    # termolecular (O + O + M): the [M] term raises the order to 3 -> cm6_mol2_s
    assert r5.a_units == "cm6_mol2_s"


def test_duplicate_collapses_to_multi_arrhenius(norm):
    # The R6 DUPLICATE pair (two identical-equation Arrhenius lines) collapses
    # into a single multi_arrhenius reaction carrying both terms.
    r6 = by_index(norm, 5)
    assert r6.model_kind == "multi_arrhenius"
    assert r6.duplicate
    # Scalar main-line rate is unset; the coefficients live in the terms.
    assert r6.a is None and r6.n is None and r6.reported_ea is None
    entries = r6.arrhenius_entries
    assert [e.entry_index for e in entries] == [1, 2]
    # O + H2O is bimolecular -> each summed term keeps cm3_mol_s.
    assert all(e.a_units == "cm3_mol_s" for e in entries)
    assert sorted(e.a for e in entries) == pytest.approx([3.0e12, 1.0e13])
    assert all(e.reported_ea_units == "cal_mol" for e in entries)
    assert sorted(e.reported_ea for e in entries) == pytest.approx([500.0, 700.0])


def test_mismatched_efficiencies_do_not_collapse():
    """Two ``+M`` DUPLICATE lines with DIFFERENT per-line efficiency lists must
    NOT be summed into a multi_arrhenius (that would silently discard the
    second line's efficiencies and store a scientifically wrong rate), and
    neither is sent alone (TCKDB never sums separate records, so one member
    would read as the whole rate). The group is skipped whole and reported."""
    text = """ELEMENTS
H O AR
END
SPECIES
O O2 H2O AR
END
REACTIONS  CAL/MOLE  MOLES
O + O + M <=> O2 + M      1.000E+17   0.000   0.0
    H2O/6.0/
    DUP
O + O + M <=> O2 + M      2.000E+13   0.000   0.0
    H2O/3.0/  AR/2.0/
    DUP
END
"""
    norm = normalize_mechanism(parse_mechanism(text))
    assert norm.reactions == []
    (group,) = norm.skipped_duplicate_groups
    assert group.kind == "arrhenius" and group.line_numbers == [8, 11]
    assert "disagree on the third-body context" in group.reason
    assert norm.warnings == [group.message]
    assert group.message.startswith("[duplicate_group_not_sent] ")


def test_agreeing_arrhenius_duplicates_collapse():
    """The positive control: two plain-Arrhenius DUPLICATE lines that AGREE (no
    third body, no efficiencies) still collapse into one multi_arrhenius."""
    text = """ELEMENTS
H O
END
SPECIES
H O2 O OH
END
REACTIONS  CAL/MOLE  MOLES
H + O2 <=> O + OH      1.000E+13   0.000   500.0
    DUP
H + O2 <=> O + OH      3.000E+12   0.000   700.0
    DUP
END
"""
    norm = normalize_mechanism(parse_mechanism(text))
    assert len(norm.reactions) == 1
    r = norm.reactions[0]
    assert r.model_kind == "multi_arrhenius"
    assert [e.entry_index for e in r.arrhenius_entries] == [1, 2]
    assert sorted(e.a for e in r.arrhenius_entries) == pytest.approx(
        [3.0e12, 1.0e13]
    )


def test_rev_and_lt_warnings(norm):
    # R7 (the LT-unsupported reaction) is now at index 6: the R6 DUPLICATE pair
    # collapsed two source lines into one multi_arrhenius reaction.
    r7 = by_index(norm, 6)
    assert any("Unsupported aux" in w for w in r7.warnings)


def test_units_kcal_molecules_conversion():
    mech = parse_mechanism(read("units_kcal.inp"))
    norm = normalize_mechanism(mech)
    r = norm.reactions[0]
    # bimolecular + MOLECULES basis
    assert r.a_units == "cm3_molecule_s"
    # KCAL/MOLE passes through natively as kcal_mol
    assert r.reported_ea == pytest.approx(12.0)
    assert r.reported_ea_units == "kcal_mol"


@pytest.mark.parametrize(
    ("token", "kj_mol"),
    [
        # 1 K of Ea/R is R in kJ/mol; 1 eV per particle is e * N_A in kJ/mol.
        ("KELVINS", 8.314462618e-3),
        ("KELVIN", 8.314462618e-3),
        ("EVOLTS", 1.602176634e-19 * 6.02214076e23 / 1000.0),
    ],
)
def test_ea_conversion_uses_exact_si_constants(token, kj_mol):
    from tckdb_chemkin.normalizer import _ea_to_kj

    assert _ea_to_kj(1.0, token) == pytest.approx(kj_mol, rel=1e-12)


# --- stoichiometric coefficients ---------------------------------------------------------------


def _norm_rxns(species, body):
    text = f"SPECIES\n{species}\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    return normalize_mechanism(parse_mechanism(text)).reactions


def test_a_normalized_reaction_lists_one_name_per_occurrence():
    (r,) = _norm_rxns("H2 O2 H2O", "2H2+O2=>2H2O  1.0E+10 0.0 0.0\n")
    assert r.reactant_occurrences == ["H2", "H2", "O2"]
    assert r.product_occurrences == ["H2O", "H2O"]
    assert r.a_units == "cm6_mol2_s"


def test_a_coefficient_and_a_repeat_are_one_duplicate_group():
    body = (
        "OH+OH<=>H2O2  1.0E+10 0.0 100.0\nDUP\n"
        "2OH<=>H2O2  3.0E+10 0.0 200.0\nDUP\n"
    )
    (r,) = _norm_rxns("OH H2O2", body)
    assert r.model_kind == "multi_arrhenius"
    assert [e.entry_index for e in r.arrhenius_entries] == [1, 2]
    assert all(e.a_units == "cm3_mol_s" for e in r.arrhenius_entries)
    assert r.reactant_occurrences == ["OH", "OH"]


def test_reactions_that_differ_only_in_a_coefficient_are_not_one_duplicate_group():
    """2A=>2B and A=>B are two reactions to TCKDB, each record the full mass-action rate of its own, so neither is
    part of the other's sum: two records, each a marker with no partner."""
    body = "2A=>2B  1.0E+10 0.0 0.0\nDUP\nA=>B  5.0 0.0 0.0\nDUP\n"
    reactions = _norm_rxns("A B", body)
    assert len(reactions) == 2
    assert all(r.model_kind != "multi_arrhenius" for r in reactions)
    assert [r.a_units for r in reactions] == ["cm3_mol_s", "per_s"]
    assert normalize_mechanism(parse_mechanism(
        f"SPECIES\nA B\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n")).skipped_duplicate_groups == []


def test_a_duplicate_group_keeps_the_first_members_written_order():
    body = (
        "H+O2+H=>HO2+H  1.0E+10 0.0 0.0\nDUP\n"
        "2H+O2=>HO2+H  2.0E+10 0.0 0.0\nDUP\n"
    )
    (r,) = _norm_rxns("H O2 HO2", body)
    assert r.model_kind == "multi_arrhenius"
    assert r.reactant_occurrences == ["H", "O2", "H"]
    assert r.product_occurrences == ["HO2", "H"]


def test_terms_written_in_another_order_are_one_duplicate_group():
    body = (
        "H+O2<=>O+OH  1.0E+10 0.0 0.0\nDUP\n"
        "O2+H<=>O+OH  2.0E+10 0.0 0.0\nDUP\n"
    )
    (r,) = _norm_rxns("H O2 O OH", body)
    assert r.model_kind == "multi_arrhenius"
    assert [e.entry_index for e in r.arrhenius_entries] == [1, 2]


def test_swapped_sides_are_skipped_whole_not_sent_one_by_one():
    body = "A<=>B  1.0 0.0 0.0\nDUP\nB<=>A  2.0 0.0 0.0\nDUP\n"
    mech = normalize_mechanism(parse_mechanism(f"SPECIES\nA B\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"))
    assert mech.reactions == []
    (group,) = mech.skipped_duplicate_groups
    assert "write the reaction differently" in group.reason


@pytest.mark.parametrize(
    "coefficient_body, repeated_body",
    [
        ("2O+M<=>O2+M  1.0E+17 0.0 0.0\n", "O+O+M<=>O2+M  1.0E+17 0.0 0.0\n"),
        (
            "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 0.0 0.0 /\n",
            "CH3+CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 0.0 0.0 /\n",
        ),
        (
            "H2O2(+M)<=>2OH(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 0.0 0.0 /\n",
            "H2O2(+M)<=>OH+OH(+M)  1.0E+13 0.0 0.0\n    LOW / 1.0E+30 0.0 0.0 /\n",
        ),
    ],
)
def test_a_coefficient_does_not_change_any_a_units(coefficient_body, repeated_body):
    species = "O O2 CH3 C2H6 H2O2 OH"
    (with_coefficient,) = _norm_rxns(species, coefficient_body)
    (repeated,) = _norm_rxns(species, repeated_body)
    assert with_coefficient.a_units == repeated.a_units
    if with_coefficient.falloff is not None:
        assert with_coefficient.falloff.low_a_units == repeated.falloff.low_a_units


def test_a_coefficient_gives_the_expected_a_units_in_each_third_body_form():
    (o,) = _norm_rxns("O O2", "2O+M<=>O2+M  1.0E+17 0.0 0.0\n")
    assert o.a_units == "cm6_mol2_s"
    low = "    LOW / 1.0E+30 0.0 0.0 /\n"
    (ch3,) = _norm_rxns("CH3 C2H6", "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + low)
    assert ch3.a_units == "cm3_mol_s" and ch3.falloff.low_a_units == "cm6_mol2_s"
    (h2o2,) = _norm_rxns("H2O2 OH", "H2O2(+M)<=>2OH(+M)  1.0E+13 0.0 0.0\n" + low)
    assert h2o2.a_units == "per_s" and h2o2.falloff.low_a_units == "cm3_mol_s"


def test_a_large_reactant_coefficient_is_refused_before_it_is_expanded(monkeypatch):
    # The order check must come first: a name repeated 20000 times is never built.
    from tckdb_chemkin.ast import Reaction

    def expanded(self):
        raise AssertionError("the reactants were expanded before the rate order was checked")

    monkeypatch.setattr(Reaction, "reactant_occurrences", property(expanded))
    with pytest.raises(ValueError, match="Unsupported rate order 20000"):
        _norm_rxns("A B", "20000A=>B  1.0 0.0 0.0\n")


def test_a_reactant_coefficient_of_five_is_an_unsupported_rate_order():
    with pytest.raises(ValueError, match="Unsupported rate order 5"):
        _norm_rxns("A B", "5A=>B  1.0 0.0 0.0\n")


def test_duplicate_lines_that_differ_only_in_reversibility_are_skipped_whole():
    body = "A+B<=>C  1.0 0.0 0.0\nDUP\nA+B=>C  2.0 0.0 0.0\nDUP\n"
    mech = normalize_mechanism(parse_mechanism(f"SPECIES\nA B C\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"))
    assert mech.reactions == []
    (group,) = mech.skipped_duplicate_groups
    assert "write the reaction differently" in group.reason


def test_two_duplicate_lines_of_a_reaction_between_ions_are_one_group():
    body = "CH+ + O <=> HCO+ + E  1.0E+10 0.0 100.0\nDUP\nCH+ + O <=> HCO+ + E  2.0E+10 0.0 200.0\nDUP\n"
    (r,) = _norm_rxns("CH CH+ O HCO HCO+ E", body)
    assert r.model_kind == "multi_arrhenius"
    assert [e.entry_index for e in r.arrhenius_entries] == [1, 2]
    assert r.reactant_occurrences == ["CH+", "O"] and r.product_occurrences == ["HCO+", "E"]
