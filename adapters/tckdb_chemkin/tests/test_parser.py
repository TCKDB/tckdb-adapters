"""M1: parser + transport AST correctness (no DB, no network, no RDKit)."""

import re
from pathlib import Path

import pytest

from tckdb_chemkin.parser import parse_mechanism, parse_thermo_file
from tckdb_chemkin.transport import parse_transport_file

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


@pytest.fixture
def mech():
    return parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))


def test_elements_and_species(mech):
    assert mech.elements == ["H", "O", "C", "AR"]
    assert mech.species_names == ["H", "H2", "O", "O2", "OH", "H2O", "CH3", "CH4", "AR"]


def test_reactions_header_units(mech):
    assert mech.ea_units == "CAL/MOLE"
    assert mech.a_conc_basis == "MOLES"


def test_arrhenius_reaction(mech):
    r1 = mech.reactions[0]
    assert r1.reactant_names == ["H", "O2"]
    assert r1.product_names == ["O", "OH"]
    assert r1.reversible is True
    assert r1.a == pytest.approx(2.0e14)
    assert r1.n == pytest.approx(0.0)
    assert r1.ea == pytest.approx(16800.0)
    assert not r1.is_falloff and not r1.is_third_body


def test_troe_falloff_with_colliders(mech):
    r2 = mech.reactions[1]
    assert r2.is_falloff is True
    assert r2.reactant_names == ["CH3", "H"]
    assert r2.product_names == ["CH4"]
    assert r2.low == pytest.approx((2.477e33, -4.76, 2440.0))
    assert r2.troe == pytest.approx([0.7830, 74.0, 2941.0, 6964.0])
    assert r2.efficiencies == {"H2": 2.0, "H2O": 6.0, "AR": 0.7}
    # (+M) is not part of stoichiometry.
    assert "M" not in r2.reactant_names + r2.product_names


def test_plog_reaction(mech):
    r3 = mech.reactions[2]
    assert len(r3.plog) == 3
    assert r3.plog[0].pressure_atm == pytest.approx(0.1)
    assert r3.plog[1].a == pytest.approx(2.16e8)
    assert r3.plog[2].ea == pytest.approx(3700.0)


def test_chebyshev_reaction(mech):
    r4 = mech.reactions[3]
    assert r4.chebyshev is not None
    cheb = r4.chebyshev
    assert (cheb.n_temperature, cheb.n_pressure) == (3, 3)
    assert cheb.tmin == pytest.approx(300.0)
    assert cheb.tmax == pytest.approx(2500.0)
    assert cheb.pmin_atm == pytest.approx(0.01)
    assert cheb.pmax_atm == pytest.approx(100.0)
    assert cheb.coefficients[0] == pytest.approx([10.0, 0.2, 0.03])
    assert cheb.coefficients[2] == pytest.approx([0.07, 0.008, 0.0009])


def test_simple_third_body_irreversible(mech):
    r5 = mech.reactions[4]
    assert r5.is_third_body is True
    assert r5.is_falloff is False
    assert r5.reversible is False
    assert r5.reactant_names == ["O", "O"]
    assert r5.product_names == ["O2"]
    assert r5.molecularity == 2


def test_duplicate_pair(mech):
    r6a, r6b = mech.reactions[5], mech.reactions[6]
    assert r6a.duplicate and r6b.duplicate
    assert r6a.reactant_names == r6b.reactant_names == ["O", "OH"]
    assert r6a.a != r6b.a


def test_unsupported_lt_aux_captured(mech):
    r7 = mech.reactions[7]
    assert any("LT" in aux.upper() for aux in r7.unsupported_aux)


def test_thermo_nasa_parsing(mech):
    ch4 = mech.thermo["CH4"]
    assert ch4.composition == {"C": 1, "H": 4}
    assert ch4.t_low == pytest.approx(300.0)
    assert ch4.t_high == pytest.approx(5000.0)
    assert ch4.t_common == pytest.approx(1000.0)
    assert len(ch4.coeffs_high) == 7
    assert len(ch4.coeffs_low) == 7
    # generator seeded CH4 high=15.xx, low=16.xx
    assert ch4.coeffs_high[0] == pytest.approx(15.0)
    assert ch4.coeffs_high[6] == pytest.approx(15.06)
    assert ch4.coeffs_low[0] == pytest.approx(16.0)
    assert ch4.coeffs_low[6] == pytest.approx(16.06)


def test_standalone_thermo_file():
    thermo = parse_thermo_file(read("therm.dat"))
    assert set(["H", "H2", "O", "O2", "OH", "H2O", "CH3", "CH4", "AR"]).issubset(thermo)


def test_transport_parsing():
    tran = parse_transport_file(read("tran.dat"))
    h2o = tran["H2O"]
    assert h2o.geometry_index == 2
    assert h2o.eps_over_k == pytest.approx(572.4)
    assert h2o.sigma_angstrom == pytest.approx(2.605)
    assert h2o.dipole_debye == pytest.approx(1.844)
    ch4 = tran["CH4"]
    assert ch4.polarizability_angstrom3 == pytest.approx(2.6)
    assert ch4.rot_relaxation == pytest.approx(13.0)


def test_units_header_kcal_molecules():
    mech = parse_mechanism(read("units_kcal.inp"))
    assert mech.ea_units == "KCAL/MOLE"
    assert mech.a_conc_basis == "MOLECULES"


def test_a_keyword_line_with_too_few_values_is_a_parse_error_naming_the_line():
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\nH H2\nEND\nREACTIONS\nH + H <=> H2  1 0 0\n    LOW / 1 2 /\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 6.*'LOW / 1 2 /'"):
        parse_mechanism(text)


def test_a_short_keyword_line_message_is_ascii_whatever_the_line_holds():
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\nH H2\nEND\nREACTIONS\nH + H <=> H2  1 0 0\n    LOW / 1 2 / \u00e9\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 6.*too few values") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii() and "\\xe9" in str(exc.value)


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("SPECIES\nH H2\nEND\nREACTIONS\nKCAL/MOLE\n    \u00e9 / 1 /\nEND\n", "before any reaction"),
        ("SPECIES\nH H2\nEND\nREACTIONS\nH<=>\u00e9 1\nEND\n", "too few tokens"),
        ("SPECIES\nH H2\nEND\nREACTIONS\nH + H <=> H2  1 0 0\n    \u00e9 \u00e9\nEND\n", "Unrecognised reaction aux line"),
    ],
)
def test_other_parse_messages_echoing_input_are_ascii(text, fragment):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError, match=fragment) as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


# --- reaction terms that start with a digit ---------------------------------------------------

_ISSUE_SPECIES = "SPECIES\n1-C11H23(151)\nC11H22(7)\nH(3)\nEND\n"
_ISSUE_REACTIONS = "REACTIONS\n1-C11H23(151) <=> C11H22(7) + H(3)  1.0E10 0.0 0.0\nEND\n"


def _terms(species, equation):
    """The (reactants, products) pairs of the one reaction ``equation``, over the SPECIES list ``species``."""
    text = f"SPECIES\n{species}\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    rxn = parse_mechanism(text).reactions[0]
    return rxn.reactants, rxn.products


def test_a_declared_name_that_starts_with_a_digit_is_one_species():
    rxn = parse_mechanism(_ISSUE_SPECIES + _ISSUE_REACTIONS).reactions[0]
    assert rxn.reactants == [(1, "1-C11H23(151)")]
    assert rxn.products == [(1, "C11H22(7)"), (1, "H(3)")]
    assert rxn.molecularity == 1


def test_a_digit_prefix_before_a_declared_name_is_a_coefficient():
    for equation in ("2C2H4(9)+H(3)<=>X", "2 C2H4(9)+H(3)<=>X"):
        reactants, _ = _terms("C2H4(9) H(3) X", equation)
        assert reactants == [(2, "C2H4(9)"), (1, "H(3)")]


def test_a_whole_declared_name_wins_over_a_coefficient_reading():
    reactants, _ = _terms("2C2H4(9) C2H4(9) H(3) X", "2C2H4(9)+H(3)<=>X")
    assert reactants == [(1, "2C2H4(9)"), (1, "H(3)")]


def test_a_coefficient_directly_before_a_digit_leading_name():
    text = "SPECIES\n1-C4H9 X\nEND\nREACTIONS\n21-C4H9<=>X  1.0 0.0 0.0\nEND\n"
    rxn = parse_mechanism(text).reactions[0]
    assert rxn.reactants == [(2, "1-C4H9")]
    assert rxn.molecularity == 2


def test_a_spaced_coefficient_before_a_digit_leading_name():
    reactants, _ = _terms("1-C4H9 X", "2 1-C4H9<=>X")
    assert reactants == [(2, "1-C4H9")]


def test_the_shortest_coefficient_whose_remainder_is_declared_is_taken():
    reactants, _ = _terms("21-C4H9 1-C4H9 X", "121-C4H9<=>X")
    assert reactants == [(1, "21-C4H9")]


def test_a_longer_coefficient_is_taken_when_only_the_longer_split_is_declared():
    reactants, _ = _terms("C2H4 X", "12C2H4<=>X")
    assert reactants == [(12, "C2H4")]


def test_a_spaced_coefficient_that_also_spells_a_declared_species_is_refused():
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\n21-C4H9 1-C4H9 X\nEND\nREACTIONS\n2 1-C4H9<=>X  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 5.*'2 1-C4H9'.*'21-C4H9'") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


@pytest.mark.parametrize(
    "equation, term",
    [("H2+0.5 O2<=>H2O", "0.5 O2"), ("1.5H2+O2<=>H2O", "1.5H2")],
)
def test_a_non_integer_coefficient_is_refused(equation, term):
    from tckdb_chemkin.parser import ChemkinParseError

    text = f"SPECIES\nH2 O2 H2O\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=rf"line 5.*'{re.escape(term)}'") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


def test_an_undeclared_digit_leading_term_splits_as_before():
    reactants, _ = _terms("X", "2Y<=>X")
    assert reactants == [(2, "Y")]
    text = "REACTIONS\n2H2+O2<=>2H2O  1.0 0.0 0.0\nEND\n"
    rxn = parse_mechanism(text).reactions[0]
    assert rxn.reactants == [(2, "H2"), (1, "O2")]
    assert rxn.products == [(2, "H2O")]


def test_species_declared_after_the_reactions_block_are_used():
    rxn = parse_mechanism(_ISSUE_REACTIONS + _ISSUE_SPECIES).reactions[0]
    assert rxn.reactants == [(1, "1-C11H23(151)")]
    assert rxn.products == [(1, "C11H22(7)"), (1, "H(3)")]
    assert rxn.molecularity == 1


def test_digit_leading_names_in_a_falloff_collider_and_an_efficiency_list():
    text = (
        "SPECIES\nA B 1-C4H8(5)\nEND\nREACTIONS\n"
        "A(+1-C4H8(5)) <=> B(+1-C4H8(5))  1.0 0.0 0.0\n    LOW / 1.0 0.0 0.0 /\n"
        "A + M <=> B + M  1.0 0.0 0.0\n    1-C4H8(5)/1.5/ A/2.0/\n"
        "END\n"
    )
    falloff, third = parse_mechanism(text).reactions
    assert falloff.is_falloff and falloff.falloff_collider == "1-C4H8(5)"
    assert falloff.reactant_names == ["A"] and falloff.product_names == ["B"]
    assert third.is_third_body
    assert third.efficiencies == {"1-C4H8(5)": 1.5, "A": 2.0}


def test_declared_names_match_with_case():
    # A case-insensitive whole-term match would read 2c2h4 as the species 2C2H4 (rule A).
    reactants, _ = _terms("2C2H4 C2H4 X", "2c2h4<=>X")
    assert reactants == [(2, "c2h4")]
    # A case-insensitive remainder match would read 21-c4h9 as 2 x 1-c4h9 (rule C).
    reactants, _ = _terms("1-C4H9 X", "21-c4h9<=>X")
    assert reactants == [(21, "-c4h9")]


def test_a_term_of_only_digits_is_split_when_the_remainder_is_declared():
    reactants, _ = _terms("22 X", "222<=>X")
    assert reactants == [(2, "22")]


def test_a_term_of_only_digits_that_is_declared_is_that_species():
    reactants, _ = _terms("222 22 X", "222<=>X")
    assert reactants == [(1, "222")]


def test_a_term_of_only_digits_takes_the_shortest_prefix():
    reactants, _ = _terms("2 22 X", "222<=>X")
    assert reactants == [(2, "22")]


def test_a_term_of_only_digits_with_nothing_declared_is_one_species_as_before():
    reactants, _ = _terms("X", "222<=>X")
    assert reactants == [(1, "222")]


def test_a_leading_zero_is_not_a_coefficient_of_zero():
    reactants, _ = _terms("2H2 H2 X", "02H2<=>X")
    assert reactants == [(2, "H2")]
    # Every prefix that could split 001A is zero or leaves an undeclared remainder:
    # the split is the greedy one.
    reactants, _ = _terms("1A 01A X", "001A<=>X")
    assert reactants == [(1, "A")]


@pytest.mark.parametrize("term", ["0H2", "0 H2"])
def test_a_literal_zero_coefficient_is_read_as_it_always_was(term):
    reactants, _ = _terms("H2 X", f"{term}<=>X")
    assert reactants == [(0, "H2")]


@pytest.mark.parametrize(
    "line, fragment",
    [
        ("H + H <=> H2  1 0 abc\n", r"line 5.*'abc'"),
        ("H + H <=> H2  1 0 0\n    LOW / 1 x 3 /\n", r"line 6.*'x'"),
        ("H + H <=> H2  1 0 0\n    AR/xyz/\n", r"line 6.*'xyz'"),
        ("H + H <=> H2  1 0 \u00e9\n", r"line 5.*'\\xe9'"),
        ("H + H <=> H2  1 0 0\n    LOW / 1 \u00e9 3 /\n", r"line 6.*'\\xe9'"),
        ("H + H <=> H2  1 0 0\n    AR/\u00e9/\n", r"line 6.*'\\xe9'"),
    ],
)
def test_a_number_that_is_not_one_is_a_parse_error_naming_the_line_and_the_token(line, fragment):
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\nH H2\nEND\nREACTIONS\n" + line + "END\n"
    with pytest.raises(ChemkinParseError, match=fragment) as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()
    assert "could not convert" not in str(exc.value)


def test_a_thermo_card_with_too_few_coefficients_names_the_species_in_ascii():
    from tckdb_chemkin.parser import ChemkinParseError

    head = "caf\u00e9".ljust(24) + "H   2".ljust(20) + "G" + "   300.000  3000.000  1000.00"
    card = "\n".join([head.ljust(79) + "1", "1.0 2.0".ljust(79) + "2", "1.0 2.0 3.0 4.0 5.0".ljust(79) + "3", "1.0 2.0 3.0 4.0".ljust(79) + "4"])
    with pytest.raises(ChemkinParseError, match=r"NASA thermo card for 'caf\\xe9' \(line \d+\) has \d+ coefficients") as exc:
        parse_thermo_file("THERMO ALL\n   300.000  1000.000  3000.000\n" + card + "\nEND\n")
    assert str(exc.value).isascii()


def test_a_coefficient_on_a_third_body_reaction_and_a_ford_line():
    text = (
        "SPECIES\nO O2 1-C4H9\nEND\nREACTIONS\n"
        "2O+M<=>O2+M  1.0 0.0 0.0\n    FORD /1-C4H9 1.0/\nEND\n"
    )
    rxn = parse_mechanism(text).reactions[0]
    assert rxn.reactants == [(2, "O")]
    assert rxn.is_third_body
    assert rxn.unsupported_aux == ["FORD /1-C4H9 1.0/"]
