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


def test_the_spaced_coefficient_refusal_matches_with_case():
    # 2 1-c4h9 joins to 21-c4h9, which is not the declared 21-C4H9, so nothing is refused.
    reactants, _ = _terms("21-C4H9 X", "2 1-c4h9<=>X")
    assert reactants == [(2, "1-c4h9")]


def test_a_spaced_coefficient_that_also_spells_a_declared_species_is_refused():
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\n21-C4H9 1-C4H9 X\nEND\nREACTIONS\n2 1-C4H9<=>X  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 5.*'2 1-C4H9'.*'21-C4H9'") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


@pytest.mark.parametrize(
    "equation, term",
    [
        ("H2+0.5 O2<=>H2O", "0.5 O2"),
        ("1.5H2+O2<=>H2O", "1.5H2"),
        ("H2+1.5<=>H2O", "1.5"),
        (".5<=>H2O", ".5"),
        ("1.<=>H2O", "1."),
        ("10.<=>H2O", "10."),
        (".5H2<=>H2O", ".5H2"),
        ("2.H2<=>H2O", "2.H2"),
        ("H2+10.O2<=>H2O", "10.O2"),
    ],
)
def test_a_term_that_starts_with_a_decimal_number_is_refused(equation, term):
    from tckdb_chemkin.parser import ChemkinParseError

    text = f"SPECIES\nH2 O2 H2O\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=rf"line 5.*'{re.escape(term)}'") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


def test_a_declared_name_with_a_point_wins_over_the_decimal_refusal():
    reactants, products = _terms("1.2-C4H6 X", "1.2-C4H6<=>X")
    assert reactants == [(1, "1.2-C4H6")]
    reactants, _ = _terms("1.2-C4H6 X", "2 1.2-C4H6<=>X")
    assert reactants == [(2, "1.2-C4H6")]


def test_a_coefficient_directly_before_a_declared_name_with_a_point():
    # The declared remainder 1.2-C4H6 decides the reading before the decimal check.
    reactants, _ = _terms("1.2-C4H6 X", "21.2-C4H6<=>X")
    assert reactants == [(2, "1.2-C4H6")]


def test_a_decimal_coefficient_before_a_declared_name_with_a_point_is_refused():
    from tckdb_chemkin.parser import ChemkinParseError

    text = "SPECIES\n1.2-C4H6 X\nEND\nREACTIONS\n2.5 1.2-C4H6<=>X  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 5.*'2.5 1.2-C4H6'") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


@pytest.mark.parametrize(
    "term",
    ["1.5H2", "0.5 O2", ".5H2", "2.H2", "10.O2", "1.5", ".5", "1.", "10.", "0.5H2", "21.5O2"],
)
def test_no_decimal_coefficient_gets_through_when_the_plain_names_are_declared(term):
    from tckdb_chemkin.parser import ChemkinParseError

    text = f"SPECIES\nH2 O2 X\nEND\nREACTIONS\n{term}<=>X  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 5"):
        parse_mechanism(text)


def test_a_declared_name_that_starts_with_a_point_makes_a_decimal_term_a_coefficient_and_name():
    # The rule, not an accident: 1.5H2 is 1 x .5H2 when a species is literally named .5H2.
    reactants, _ = _terms(".5H2 X", "1.5H2<=>X")
    assert reactants == [(1, ".5H2")]


@pytest.mark.parametrize("digit", ["\u0661", "\uff12"])
def test_a_non_ascii_digit_before_a_point_is_an_ordinary_name_not_a_decimal_refusal(digit):
    # Only ASCII digits make a decimal term, so this is one name with coefficient 1.
    reactants, _ = _terms("X", f"{digit}.5H2<=>X")
    assert reactants == [(1, f"{digit}.5H2")]
    reactants, _ = _terms("X", f"{digit}.<=>X")
    assert reactants == [(1, f"{digit}.")]


@pytest.mark.parametrize("digit", ["\u0661", "\uff12"])
def test_a_term_that_starts_with_a_non_ascii_digit_is_an_ordinary_name(digit):
    # Not split as a coefficient, even when the remainder is a declared name.
    reactants, _ = _terms("H2 X", f"{digit}H2<=>X")
    assert reactants == [(1, f"{digit}H2")]
    reactants, _ = _terms("H2 X", f"{digit} H2<=>X")
    assert reactants == [(1, f"{digit} H2")]
    reactants, _ = _terms("X", f"{digit}H2<=>X")
    assert reactants == [(1, f"{digit}H2")]


def test_a_non_ascii_digit_after_ascii_digits_is_part_of_the_name():
    reactants, _ = _terms("X", "2\u0661H2<=>X")
    assert reactants == [(2, "\u0661H2")]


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


def test_a_zero_prefix_is_skipped_but_a_longer_prefix_of_a_non_zero_value_is_taken():
    # 0 is not taken, 01 has the value 1 and leaves the declared A (not 0 x 1A).
    reactants, _ = _terms("1A A X", "01A<=>X")
    assert reactants == [(1, "A")]


def test_an_all_digit_term_with_no_declared_remainder_stays_one_species():
    # 00 is not split into a coefficient of 0 and an empty name: it is one species.
    reactants, _ = _terms("X", "00<=>X")
    assert reactants == [(1, "00")]


@pytest.mark.parametrize("position", ["reactant", "product"])
@pytest.mark.parametrize("term", ["0H2", "0 H2", "00H2", "0\u00e9"])
def test_a_zero_coefficient_is_refused_with_the_line(term, position):
    from tckdb_chemkin.parser import ChemkinParseError

    equation = f"{term}+O2<=>X" if position == "reactant" else f"X<=>O2+{term}"
    text = f"SPECIES\nH2 O2 X\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    with pytest.raises(ChemkinParseError, match=r"line 5.*" + re.escape(ascii(term)) + r".*coefficient of 0") as exc:
        parse_mechanism(text)
    assert str(exc.value).isascii()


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


_HEAD = "SPECIES\nH H2 AR\nEND\nREACTIONS\n"


def _arrhenius_a(token):
    rxn = parse_mechanism(_HEAD + f"H + H <=> H2  {token} 0.0 0.0\nEND\n").reactions[0]
    return rxn.a


@pytest.mark.parametrize(
    "token, value",
    [
        ("1", 1.0),
        ("1.", 1.0),
        (".5", 0.5),
        ("1.5", 1.5),
        ("+1.0", 1.0),
        ("-1.0", -1.0),
        ("+.5", 0.5),
        ("-.5e-2", -0.005),
        ("1.0E+13", 1.0e13),
        ("1.0e13", 1.0e13),
        ("1.E13", 1.0e13),
        ("1.0e013", 1.0e13),
        ("1E5", 1.0e5),
        ("1.0D13", 1.0e13),
        ("1.0d13", 1.0e13),
        ("1.d0", 1.0),
        ("1.0D-3", 1.0e-3),
        ("1.0D+03", 1.0e3),
        ("0", 0.0),
    ],
)
def test_a_plain_decimal_number_is_read_on_the_arrhenius_line(token, value):
    assert _arrhenius_a(token) == pytest.approx(value)


@pytest.mark.parametrize(
    "token",
    [
        "inf",
        "-inf",
        "Infinity",
        "nan",
        "NaN",
        "-nan",
        "1_000",
        "1_0.5",
        "\u0661\u0662",  # Arabic-indic digits
        "\uff11\uff12",  # fullwidth digits
        "1.0\u0665",
        "1e999",
        "-1e999",
        "1.0E",
        "1.0E+",
        "E5",
        ".",
        "+",
        "-",
        "--1",
        "1.2.3",
        "1e5.0",
        "0x10",
        "1.0f",
        "1,5",
    ],
)
def test_a_token_outside_the_number_grammar_is_refused_on_every_reaction_line(token):
    from tckdb_chemkin.parser import ChemkinParseError

    quoted = re.escape(ascii(token))
    for line, lineno in (
        (f"H + H <=> H2  {token} 0.0 0.0\n", 5),
        (f"H + H <=> H2  1 0 0\n    LOW / {token} 0 0 /\n", 6),
        (f"H + H <=> H2  1 0 0\n    AR/{token}/\n", 6),
    ):
        with pytest.raises(ChemkinParseError, match=rf"line {lineno}.*{quoted}") as exc:
            parse_mechanism(_HEAD + line + "END\n")
        assert str(exc.value).isascii()
        assert "could not convert" not in str(exc.value)


@pytest.mark.parametrize("token", ["nan", "NaN", "inf", "-inf", "Infinity", "-Infinity"])
def test_a_non_finite_word_is_not_a_number(token):
    from tckdb_chemkin.parser import _BadNumber, _number

    with pytest.raises(_BadNumber, match=r"is not a number") as exc:
        _number(token)
    assert "too large" not in str(exc.value)
    assert str(exc.value).isascii()


@pytest.mark.parametrize("token", ["1e999", "-1e999", "1.0D999"])
def test_a_finite_looking_number_beyond_float_range_is_too_large(token):
    from tckdb_chemkin.parser import _BadNumber, _number

    with pytest.raises(_BadNumber, match=r"is too large") as exc:
        _number(token)
    assert "not a number" not in str(exc.value)
    assert str(exc.value).isascii()


def test_a_fortran_exponent_is_read_in_an_efficiency():
    text = _HEAD + "H + H + M <=> H2 + M  1.0 0.0 0.0\n    AR/1.0D0/ H2/2.5d+1/\nEND\n"
    assert parse_mechanism(text).reactions[0].efficiencies == {"AR": 1.0, "H2": 25.0}


@pytest.mark.parametrize("exponent", ["E", "e", "D", "d"])
def test_every_exponent_letter_is_read_in_the_slash_lists(exponent):
    text = (
        _HEAD
        + "H + H (+M) <=> H2 (+M)  1.0 0.0 0.0\n"
        + f"    LOW / 1.0{exponent}+2 2.0{exponent}1 3 /\n"
        + f"    TROE / 0.5 1.0{exponent}3 1.0{exponent}-3 /\n"
        + "END\n"
    )
    rxn = parse_mechanism(text).reactions[0]
    assert rxn.low == (pytest.approx(100.0), pytest.approx(20.0), pytest.approx(3.0))
    assert rxn.troe == [pytest.approx(0.5), pytest.approx(1000.0), pytest.approx(0.001)]


def test_a_thermo_card_with_too_few_coefficients_names_the_species_in_ascii():
    from tckdb_chemkin.parser import ChemkinParseError

    head = "caf\u00e9".ljust(24) + "H   2".ljust(20) + "G" + "   300.000  3000.000 1000.00"
    card = "\n".join([head.ljust(79) + "1", "1.0 2.0".ljust(79) + "2", "1.0 2.0 3.0 4.0 5.0".ljust(79) + "3", "1.0 2.0 3.0 4.0".ljust(79) + "4"])
    with pytest.raises(ChemkinParseError, match=r"Thermo section line 4: .*'caf\\xe9'.*2 numbers, 5 expected") as exc:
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


def test_occurrences_repeat_each_name_by_its_coefficient():
    rxn = parse_mechanism("SPECIES\nH2 O2 H2O\nEND\nREACTIONS\n2H2+O2<=>2H2O  1.0 0.0 0.0\nEND\n").reactions[0]
    assert rxn.reactant_occurrences == ["H2", "H2", "O2"]
    assert rxn.product_occurrences == ["H2O", "H2O"]
    # The distinct names are unchanged.
    assert rxn.reactant_names == ["H2", "O2"]
    assert rxn.product_names == ["H2O"]
    assert rxn.molecularity == 3 == len(rxn.reactant_occurrences)


def test_occurrences_keep_the_written_order_and_do_not_regroup():
    rxn = parse_mechanism("SPECIES\nH O2 HO2\nEND\nREACTIONS\nH+O2+H<=>HO2  1.0 0.0 0.0\nEND\n").reactions[0]
    assert rxn.reactant_occurrences == ["H", "O2", "H"]


# --- the largest coefficient and a declared name that starts with 0 ------------------------------


def _one_reaction(species, equation):
    text = f"SPECIES\n{species}\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    return parse_mechanism(text).reactions[0]


@pytest.mark.parametrize("equation", ["A=>1000000000000B", "A=>32768B", "32768A=>B", "A=>32768 B"])
def test_a_coefficient_above_the_largest_one_tckdb_stores_is_refused_with_the_line(equation):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError, match=r"line 5.*coefficient above 32767, the largest TCKDB stores") as exc:
        _one_reaction("A B", equation)
    assert str(exc.value).isascii()


def test_the_largest_coefficient_is_read_and_not_expanded_by_the_parser():
    rxn = _one_reaction("A B", "A=>32767B")
    assert rxn.products == [(32767, "B")]


@pytest.mark.parametrize("separator", ["", " "])
@pytest.mark.parametrize("declared", ["A B", "A"])
def test_a_coefficient_of_thousands_of_digits_is_refused_cleanly(declared, separator):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError, match=r"line 5.*coefficient above 32767") as exc:
        _one_reaction(declared, "A=>" + "9" * 5000 + separator + "B")
    assert str(exc.value).isascii()


@pytest.mark.parametrize("declared", ["A B", "A"])
def test_a_coefficient_of_thousands_of_zeros_is_a_coefficient_of_zero(declared):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError, match=r"line 5.*coefficient of 0"):
        _one_reaction(declared, "A=>" + "0" * 5000 + "B")


def test_a_declared_name_that_starts_with_zero_wins_over_the_zero_refusal():
    from tckdb_chemkin.parser import ChemkinParseError

    assert _one_reaction("0H2 H2 X", "0H2<=>X").reactants == [(1, "0H2")]
    assert _one_reaction("0 X", "0<=>X").reactants == [(1, "0")]
    # With the name undeclared the term is split, and the zero is refused.
    with pytest.raises(ChemkinParseError, match=r"coefficient of 0"):
        _one_reaction("H2 X", "0H2<=>X")


# --- NASA-7 thermo cards ----------------------------------------------------------------------
#
# The card lines below are copied from real files: RMG's and Arkane's writer puts a species name
# of more than 16 characters in front of the other fields of the first line and so shifts all of
# them to the right; lines 2 to 4 of such a card keep the standard layout.

_NE_COEFFS = (
    " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2",
    "-7.45375000E+02 3.35532000E+00 2.50000000E+00 0.00000000E+00 0.00000000E+00    3",
    " 0.00000000E+00 0.00000000E+00-7.45375000E+02 3.35532000E+00                   4",
)
_NE_SHIFTED_6 = "PS_scission_tail_2_mu0        Ne  1               G   200.000  6000.000 1000.00      1"
_NE_STANDARD_22 = "PS_scission_tail_2_mu0  Ne  1               G   200.000  6000.000 1000.00      1"
_NE_STANDARD_20 = "PS_scission_tail_mu1    Ne  1               G   200.000  6000.000 1000.00      1"
_HE_CARD = (
    "He                      He  1               G   200.000  6000.000 1000.00      1",
    " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2",
    "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3",
    " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4",
)
_STRAY = "############################"
_THERMO_HEAD = "THERMO ALL\n   300.000  1000.000  5000.000\n"


def _thermo_text(*lines):
    """A THERMO section: the header takes lines 1 and 2, the first card line is line 3."""
    return _THERMO_HEAD + "\n".join(lines) + "\nEND\n"


def _ne_card(first):
    return (first, *_NE_COEFFS)


def _coefficient_lines(values=None):
    """Lines 2 to 4 of a card, each field written in E15.8 as CHEMKIN files do, index in column 80."""
    values = values if values is not None else [(i + 1) * 1.5 for i in range(14)]
    out = []
    for n, row in enumerate([values[0:5], values[5:10], values[10:14]], start=2):
        text = "".join(f"{v:15.8E}" if not isinstance(v, str) else v for v in row)
        out.append(text.ljust(79) + str(n))
    return out


def _first_line(name="X", comp="H   2", temps="   300.000  3000.000 1000.00", phase="G"):
    """A standard first line, 80 columns, index 1 in column 80."""
    return (name.ljust(24) + comp.ljust(20) + phase + temps).ljust(79) + "1"


_SHIFTED_CARDS = [
    pytest.param(
        (
            "1-propene-12-diol        C   3H   6O   2     G    10.000  3000.000  467.50      1",
            " 2.14230543E+00 4.03925374E-02-2.66526035E-05 8.30276862E-09-9.83022894E-13    2",
            "-4.27259654E+04 1.58044260E+01 3.89618033E+00 6.88922500E-03 1.40192340E-04    3",
            "-3.14252643E-07 2.16762887E-10-4.26878199E+04 1.08383991E+01                   4",
        ),
        "1-propene-12-diol",
        {"C": 3, "H": 6, "O": 2},
        467.50,
        (2.14230543, 10.8383991),
        id="17-characters",
    ),
    pytest.param(
        (
            "anchor_nitroethane        C   2H   5N   1O   2G    10.000  3000.000 1049.29      1",
            " 4.50361383E+00 2.67074738E-02-1.34974936E-05 3.30291133E-09-3.16781924E-13    2",
            "-1.54243744E+04 4.11157106E+00 3.96096575E+00 1.51295742E-02 2.25616522E-05    3",
            "-3.20016648E-08 1.10477786E-11-1.45592422E+04 1.03354472E+01                   4",
        ),
        "anchor_nitroethane",
        {"C": 2, "H": 5, "N": 1, "O": 2},
        1049.29,
        (4.50361383, 10.3354472),
        id="18-characters",
    ),
    pytest.param(
        (
            "bac_219_nitromethane        C   1H   3N   1O   2G    10.000  3000.000  656.95      1",
            " 6.30128654E-01 2.26058464E-02-1.32528463E-05 3.74985171E-09-4.11106855E-13    2",
            "-1.02083824E+04 2.20858473E+01 4.08945811E+00-6.79185285E-03 7.29010579E-05    3",
            "-1.02990808E-07 4.75580703E-11-1.04830495E+04 8.21887665E+00                   4",
        ),
        "bac_219_nitromethane",
        {"C": 1, "H": 3, "N": 1, "O": 2},
        656.95,
        (0.630128654, 8.21887665),
        id="20-characters",
    ),
    pytest.param(
        (
            "anchor_2_methyl_2_nitropropane        C   4H   9N   1O   2G    10.000  3000.000  360.31      1",
            " 1.11585115E+00 5.69175767E-02-3.26567668E-05 9.08423063E-09-9.82694079E-13    2",
            "-2.33203105E+04 2.13355767E+01 3.64945756E+00 2.87902233E-02 8.44413351E-05    3",
            "-2.07580551E-07 1.49351599E-10-2.35028847E+04 1.16987070E+01                   4",
        ),
        "anchor_2_methyl_2_nitropropane",
        {"C": 4, "H": 9, "N": 1, "O": 2},
        360.31,
        (1.11585115, 11.698707),
        id="30-characters",
    ),
]


def test_a_long_name_card_shifted_by_the_rmg_writer_is_read():
    entry = parse_thermo_file(_thermo_text(*_ne_card(_NE_SHIFTED_6)))["PS_scission_tail_2_mu0"]
    assert entry.composition == {"NE": 1}
    assert entry.phase == "G"
    assert (entry.t_low, entry.t_high, entry.t_common) == (200.0, 6000.0, 1000.0)
    assert entry.coeffs_high[5] == -745.375
    assert entry.coeffs_low[6] == 3.35532
    assert entry.line_no == 3


@pytest.mark.parametrize("card, name, composition, t_common, ends", _SHIFTED_CARDS)
def test_shifted_cards_for_long_names_are_read_whole(card, name, composition, t_common, ends):
    thermo = parse_thermo_file(_thermo_text(*card))
    assert list(thermo) == [name]
    entry = thermo[name]
    assert entry.composition == composition
    assert entry.phase == "G"
    assert (entry.t_low, entry.t_high, entry.t_common) == (10.0, 3000.0, t_common)
    assert entry.coeffs_high[0] == pytest.approx(ends[0])
    assert entry.coeffs_low[6] == pytest.approx(ends[1])


def test_a_shifted_card_in_a_mechanism_is_read_beside_standard_cards():
    text = "SPECIES\nPS_scission_tail_2_mu0 He\nEND\n" + _thermo_text(*_ne_card(_NE_SHIFTED_6), *_HE_CARD)
    parsed = parse_mechanism(text)
    assert list(parsed.thermo) == ["PS_scission_tail_2_mu0", "He"]
    assert parsed.thermo["PS_scission_tail_2_mu0"].composition == {"NE": 1}
    assert parsed.thermo["He"].composition == {"HE": 1}
    assert parsed.thermo["He"].coeffs_low[6] == pytest.approx(0.928724)


def test_parse_thermo_file_reads_a_shifted_card():
    # A therm.dat without a THERMO header: the card is the whole file.
    thermo = parse_thermo_file("\n".join(_ne_card(_NE_SHIFTED_6)) + "\n")
    assert thermo["PS_scission_tail_2_mu0"].t_high == 6000.0


def test_a_19_to_24_character_name_in_columns_1_to_24_is_read_whole():
    thermo = parse_thermo_file(_thermo_text(*_ne_card(_NE_STANDARD_22), *_ne_card(_NE_STANDARD_20)))
    assert list(thermo) == ["PS_scission_tail_2_mu0", "PS_scission_tail_mu1"]
    for entry in thermo.values():
        assert entry.composition == {"NE": 1}
        assert (entry.t_low, entry.t_high, entry.t_common) == (200.0, 6000.0, 1000.0)


@pytest.mark.parametrize("length", [17, 18, 19, 24])
def test_a_name_of_any_length_up_to_24_in_standard_columns_is_read_whole(length):
    name = "N" * length
    thermo = parse_thermo_file(_thermo_text(_first_line(name=name), *_coefficient_lines()))
    assert list(thermo) == [name]
    assert thermo[name].composition == {"H": 2}


def test_the_declared_species_with_long_names_get_their_thermo():
    # Names of 19 to 24 characters were cut to 18, so these two declared species had no thermo.
    text = "SPECIES\nPS_scission_tail_2_mu0\nPS_scission_tail_mu1\nEND\n" + _thermo_text(
        *_ne_card(_NE_STANDARD_22), *_ne_card(_NE_STANDARD_20)
    )
    parsed = parse_mechanism(text)
    assert set(parsed.thermo) == {"PS_scission_tail_2_mu0", "PS_scission_tail_mu1"}
    assert set(parsed.thermo) <= set(parsed.species_names)


def _unreadable(text, *fragments):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_thermo_file(text)
    message = str(exc.value)
    assert message.isascii()
    for fragment in fragments:
        assert fragment in message, (fragment, message)
    assert "could not convert" not in message
    return message


# A first line is a shifted one only when all of these hold: its name begins in column 1 and is
# longer than 16 characters; it is 80 + (name length - 16) characters long without trailing
# blanks and ends in the card index 1; exactly 8 blanks follow the name. Any other first line
# is read in the standard columns.


def test_a_first_line_shifted_by_more_than_its_name_demands_is_not_read_as_shifted():
    # Two blanks too many for the 20-character name: the shift is not the name length minus 16.
    first = "bac_219_nitromethane          C   1H   3N   1O   2G    10.000  3000.000  656.95      1"
    assert len(first) == 86
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'bac_219_nitromethane'")


def test_a_first_line_without_the_card_index_is_not_read_as_shifted():
    first = "bac_219_nitromethane        C   1H   3N   1O   2G    10.000  3000.000  656.95"
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'bac_219_nitromethane'")


def test_a_first_line_with_text_in_the_gap_after_the_name_is_not_read_as_shifted():
    first = "bac_219_nitromethane  x     C   1H   3N   1O   2G    10.000  3000.000  656.95      1"
    assert len(first) == 84
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'bac_219_nitromethane'")


# --- a line that is not part of a card, a card cut short, extended composition -----------------


def test_a_line_that_is_not_part_of_a_card_is_refused():
    text = _thermo_text(*_ne_card(_NE_SHIFTED_6), _STRAY, *_HE_CARD)
    # The stray line is line 7. It is refused as a first line and not taken for a card.
    message = _unreadable(
        text, "Thermo section line 7", "is not the first line of a NASA-7 card", "'############################'"
    )
    assert "no element composition" in message and "no low temperature in columns 46-55" in message
    assert "expected line" not in message


def test_a_blank_line_between_cards_does_not_move_a_card():
    text = _thermo_text(*_HE_CARD, "", _first_line(name="Ar"), *_coefficient_lines())
    assert list(parse_thermo_file(text)) == ["He", "Ar"]


def test_a_blank_line_between_a_shifted_card_and_the_next_does_not_move_a_card():
    text = _thermo_text(*_ne_card(_NE_SHIFTED_6), "", *_HE_CARD)
    assert list(parse_thermo_file(text)) == ["PS_scission_tail_2_mu0", "He"]


def test_a_stray_line_before_the_first_card_is_refused():
    _unreadable(_thermo_text(_STRAY, *_HE_CARD), "Thermo section line 3", "is not the first line of a NASA-7 card")


def test_a_card_that_lacks_a_line_is_refused_at_the_line_that_does_not_fit():
    card = list(_ne_card(_NE_SHIFTED_6))
    del card[2]  # line 3 of the card is missing: its line 4 is taken as line 3
    _unreadable(
        _thermo_text(*card, *_HE_CARD),
        "Thermo section line 5",
        "expected line 3 of the NASA-7 card that starts on line 3, found card index 4",
    )


def test_a_card_cut_short_at_the_end_of_the_section_is_refused():
    _unreadable(_thermo_text(*_HE_CARD[:3]), "Thermo section line 3", "'He'", "3 of its 4 lines")


def test_a_lone_first_line_at_the_end_of_the_section_is_refused():
    _unreadable(
        _thermo_text(*_HE_CARD, _NE_SHIFTED_6),
        "Thermo section line 7",
        "'PS_scission_tail_2_mu0'",
        "1 of its 4 lines",
    )


def test_an_ampersand_composition_card_is_refused():
    first = "CMPLXSPECIES            C   2H   6N   2O   1&"
    _unreadable(
        _thermo_text(first, "G   300.000  3000.000  1000.00      1", *_coefficient_lines()),
        "Thermo section line 3",
        "'CMPLXSPECIES'",
        "'&'",
    )


# --- messages that name the line and the species ----------------------------------------------


def test_unreadable_temperatures_name_the_line_and_species():
    first = _first_line(name="BAD", temps="   300.000  abcd.000 1000.00")
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        "cannot read the temperatures",
    )
    assert "'abcd.000' is not a number" in message


def test_a_first_line_with_fewer_than_two_temperatures_is_refused_with_the_line():
    first = "BAD".ljust(24) + "H   2".ljust(20) + "G" + "   300.000"
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card"
    )
    assert "no high temperature in columns 56-65" in message
    assert "no low temperature" not in message


def test_a_non_number_in_a_coefficient_line_names_the_line_and_species():
    lines = _coefficient_lines()
    lines[1] = lines[1][:15] + "   1.0x00000E+00" + lines[1][30:]
    message = _unreadable(
        _thermo_text(_first_line(name="BAD"), *lines), "Thermo section line 5", "'BAD'", "NASA-7 card"
    )
    assert "is not a number" in message


def _bad_temperatures(name):
    return (_first_line(name=name, temps="   300.000  abcd.000 1000.00"), *_coefficient_lines())


def _bad_coefficient(name):
    lines = _coefficient_lines()
    lines[1] = "x".ljust(79) + "3"
    return (_first_line(name=name), *lines)


def _cut_short(name):
    return (_first_line(name=name), *_coefficient_lines()[:2])


def _wrong_index(name):
    lines = _coefficient_lines()
    lines[0] = name.ljust(79) + "3"
    return (_first_line(name="X"), *lines)


def _ampersand(name):
    return (_first_line(name=name).rstrip("1").rstrip() + "&", *_coefficient_lines())


def _composition_digit(name):
    return (_first_line(name=name, comp="H   \u0663"), *_coefficient_lines())


@pytest.mark.parametrize(
    "build",
    [_bad_temperatures, _bad_coefficient, _cut_short, _wrong_index, _ampersand, _composition_digit],
)
def test_thermo_messages_are_ascii_and_echo_non_ascii_input_escaped(build):
    message = _unreadable(_thermo_text(*build("caf\u00e9")), "Thermo section line")
    assert "caf\\xe9" in message


# --- the numbers of a thermo block follow the number grammar of the reaction lines ------------


def _card_with_coefficient(token, field=0, line=0):
    lines = _coefficient_lines()
    row = lines[line]
    lines[line] = row[: field * 15] + token.rjust(15) + row[(field + 1) * 15 :]
    return _thermo_text(_first_line(name="X"), *lines)


@pytest.mark.parametrize("token", ["nan", "inf", "-inf", "1_0.0E+00", "\u0663.0E+00", "1.0E+999", "0x1", "--1.0"])
def test_a_coefficient_outside_the_number_grammar_is_refused_with_line_and_species(token):
    message = _unreadable(_card_with_coefficient(token, field=2, line=1), "Thermo section line 5", "'X'")
    assert "is not a number" in message or "too large" in message


@pytest.mark.parametrize("token", ["nan", "inf", "1_0.0", "\u0663\u0660\u0660.0", "1.0E+999"])
def test_a_temperature_outside_the_number_grammar_is_refused_with_line_and_species(token):
    first = _first_line(name="X", temps=f"   300.000  {token.rjust(8)} 1000.00")
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'X'", "cannot read the temperatures")


@pytest.mark.parametrize("token", ["nan", "inf", "\u0663\u0660\u0660.0"])
def test_a_non_number_in_the_default_temperature_line_is_refused_there(token):
    text = f"THERMO ALL\n   300.000  {token}  5000.000\n" + "\n".join(_HE_CARD) + "\nEND\n"
    _unreadable(text, "Thermo section line 2", "default temperatures", ascii(token))


@pytest.mark.parametrize(
    "token, value",
    [
        ("0.", 0.0),
        ("-.5E+00", -0.5),
        (".5", 0.5),
        ("+1.5E+00", 1.5),
        ("1.00000000D+01", 10.0),
        ("-1.23456789E+01", -12.3456789),
        ("1.0e-3", 0.001),
        ("7", 7.0),
    ],
)
def test_the_fortran_shapes_of_a_coefficient_field_are_read(token, value):
    entry = parse_thermo_file(_card_with_coefficient(token, field=2, line=1))["X"]
    assert entry.coeffs_high[0] == pytest.approx(1.5)
    # Field 3 of card line 3 is the 8th coefficient, the first of the low range.
    assert entry.coeffs_low[0] == pytest.approx(value)


def test_adjacent_coefficient_fields_with_no_space_between_them_are_read():
    # As written by the RMG writer: a negative number fills its whole field.
    entry = parse_thermo_file(_thermo_text(*_ne_card(_NE_SHIFTED_6)))["PS_scission_tail_2_mu0"]
    assert entry.coeffs_low[5:] == [-745.375, 3.35532]


def test_a_coefficient_line_written_with_single_spaces_is_read():
    lines = _coefficient_lines()
    lines[0] = " 1.0 2.0 3.0 4.0 5.0".ljust(79) + "2"
    entry = parse_thermo_file(_thermo_text(_first_line(name="X"), *lines))["X"]
    assert entry.coeffs_high[:5] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_a_loose_coefficient_line_with_a_digit_in_column_80_is_not_taken_for_a_card_index():
    # Whitespace-separated numbers can run past column 80; a digit there is part of a number.
    lines = _coefficient_lines()
    lines[0] = " ".join(["1.23456789012345"] * 5)
    assert lines[0][79] == "1" and lines[0][78] != " " and len(lines[0]) > 80
    entry = parse_thermo_file(_thermo_text(_first_line(name="X"), *lines))["X"]
    assert entry.coeffs_high[:5] == [1.23456789012345] * 5


def test_a_card_without_any_index_is_read_as_before():
    lines = [line[:79].rstrip() for line in _coefficient_lines()]
    first = _first_line(name="X")[:79].rstrip()
    entry = parse_thermo_file(_thermo_text(first, *lines))["X"]
    assert entry.composition == {"H": 2} and len(entry.coeffs_low) == 7


@pytest.mark.parametrize("digit", ["\u0663", "\u0f23", "\uff13"])
def test_a_non_ascii_digit_in_the_composition_is_refused_not_dropped(digit):
    first = _first_line(name="X", comp=f"H   {digit}")
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'X'", "elemental composition"
    )
    assert "not 0-9" in message


# --- coefficient lines are read from their own fields -----------------------------------------

_BLANK = " " * 15


def _raw_line(fields, index, width=79):
    """A coefficient line from 15-column fields (numbers or ready-made text) and a column-80 index."""
    text = "".join(f if isinstance(f, str) else f"{f:15.8E}" for f in fields)
    return text.ljust(width) + str(index)


def test_a_blank_coefficient_field_is_refused_and_does_not_close_up_the_line():
    lines = _coefficient_lines()
    lines[0] = _raw_line([1.0, 2.0, _BLANK, 4.0, 5.0], 2)
    message = _unreadable(
        _thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'X'", "coefficient field 3", "is blank"
    )
    assert "4 numbers, 5 expected" in message


def test_a_blank_fifth_coefficient_field_is_refused_and_the_index_is_not_the_fifth_number():
    lines = _coefficient_lines()
    lines[0] = _raw_line([1.0, 2.0, 3.0, 4.0, _BLANK], 2)
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'X'", "coefficient field 5", "is blank")


def test_a_blank_first_coefficient_field_of_line_3_is_refused():
    lines = _coefficient_lines()
    lines[1] = _raw_line([_BLANK, 2.0, 3.0, 4.0, 5.0], 3)
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 5", "'X'", "coefficient field 1", "is blank")


def test_a_fourth_line_with_three_fields_is_refused_and_the_index_is_not_the_fourth_number():
    lines = _coefficient_lines()
    lines[2] = _raw_line([1.0, 2.0, 3.0], 4)
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 6", "'X'", "coefficient field 4", "is blank")


def test_text_in_columns_76_to_79_of_a_coefficient_line_is_refused():
    lines = _coefficient_lines()
    lines[0] = (_raw_line([1.0, 2.0, 3.0, 4.0, 5.0], 2, width=75) + "  7 ")[:79] + "2"
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'X'", "columns 76-79")


def test_a_coefficient_line_whose_last_field_runs_into_column_76_is_refused_not_misread():
    # A real card: the fifth field is written one column to the right of its place, so its
    # last digit is in column 76 and the 15 columns of the field hold -0.50610280E-1.
    first = "HCOOCH3                 C   2H   4O   20   0G   300.00   5000.00  1000.00      1"
    lines = (
        " 0.65293950E+01 0.13690880E-01-0.48712490E-05 0.80277180E-09 -0.50610280E-13   2",
        "-0.45021240E+05-0.58936040E+01 0.85531940E+00 0.29057660E-01-0.18263180E-04    3",
        " 0.42703160E-08 0.17189620E-12-0.43477960E+05 0.23419240E+02                   4",
    )
    assert len(lines[0]) == 80 and lines[0][75] == "3"
    _unreadable(_thermo_text(first, *lines), "Thermo section line 4", "'HCOOCH3'", "columns 76-79")


def test_the_fifth_number_of_line_4_is_accepted_and_ignored():
    # Some writers put a fifth number in columns 61-75 of line 4; it is not a coefficient.
    values = [(i + 1) * 1.5 for i in range(14)]
    lines = _coefficient_lines(values)
    lines[2] = _raw_line(values[10:14] + [0.0], 4)
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *lines))["X"]
    assert entry.coeffs_high + entry.coeffs_low == values


def test_something_that_is_not_a_number_in_columns_61_to_75_of_line_4_is_refused():
    values = [(i + 1) * 1.5 for i in range(14)]
    lines = _coefficient_lines(values)
    lines[2] = _raw_line(values[10:14] + ["      not a nu"], 4)
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 6", "'X'", "columns 61-75")


@pytest.mark.parametrize(
    "line, count",
    [
        pytest.param(" 1.0 2.0 3.0 4.0".ljust(79) + "2", "4 numbers, 5 expected", id="index-is-not-a-fifth-number"),
        pytest.param(" 1.0 2.0 3.0 4.0 5.0 6.0".ljust(79) + "2", "6 numbers, 5 expected", id="too-many"),
        pytest.param(" 1.0 2.0 x 4.0 5.0".ljust(79) + "2", "is not a number", id="not-a-number"),
    ],
)
def test_a_whitespace_separated_coefficient_line_must_hold_exactly_five_numbers(line, count):
    lines = _coefficient_lines()
    lines[0] = line
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'X'", count)


def test_a_whitespace_separated_fourth_line_must_hold_exactly_four_numbers():
    lines = _coefficient_lines()
    lines[2] = " 1.0 2.0 3.0".ljust(79) + "4"
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 6", "'X'", "3 numbers, 4 expected")
    lines[2] = " 1.0 2.0 3.0 4.0".ljust(79) + "4"
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *lines))["X"]
    assert entry.coeffs_low[3:] == [1.0, 2.0, 3.0, 4.0]


def test_a_whitespace_separated_line_without_an_index_is_read():
    lines = _coefficient_lines()
    lines[0] = " 1.0 2.0 3.0 4.0 5.0"
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *lines))["X"]
    assert entry.coeffs_high[:5] == [1.0, 2.0, 3.0, 4.0, 5.0]


# --- real cards of the shapes literature files use --------------------------------------------

_KONNOV_CN = (
    "CN Cyanogen       IU8/03C  1.N  1.   0.   0.G   200.000  6000.000  1000.0      1",
    " 3.39912850E+00 7.46548662E-04-1.41493852E-07 1.86747736E-11-1.26032540E-15    2",
    " 5.16569715E+04 4.67148681E+00 3.61256069E+00-9.53015737E-04 2.13757271E-06    3",
    "-3.05001808E-10-4.70518097E-13 5.17084034E+04 3.98238722E+00 5.27611901E+04    4",
)
_KONNOV_BLANK_PHASE = (
    "CH3OCHOH                C   2H   5O   2         200.000 3000.000 1000.000      1",
    "+6.45737214E+00+1.74015967E-02-8.09105994E-06+1.86754608E-09-1.72823162E-13    2",
    "-2.55554010E+04-4.49723015E+00+3.73935986E+00+2.73872475E-02-2.00694316E-05    3",
    "+6.73357218E-09-3.28116004E-13-2.50228715E+04+8.69848317E+00+0.00000000E+00    4",
)
_KONNOV_INDEX_31 = (
    "C4H71-3OH               C   4H   8O   1    0G   300.000  5000.000 1385.000    31",
    "+1.42401634E+01+1.83038695E-02-6.37213444E-06+1.00099740E-09-5.85511411E-14    2",
    "-2.68183960E+04-4.83949774E+01+7.16707858E-02+5.04772909E-02-3.50356983E-05    3",
    "+1.30539199E-08-2.07783174E-12-2.16983717E+04+2.82072724E+01+0.00000000E+00    4",
)


def test_a_literature_card_with_dotted_counts_and_words_in_the_name_field_is_read():
    entry = parse_thermo_file(_thermo_text(*_KONNOV_CN))["CN"]
    assert entry.composition == {"C": 1, "N": 1}
    assert (entry.t_low, entry.t_high, entry.t_common) == (200.0, 6000.0, 1000.0)
    assert entry.coeffs_low[6] == 3.98238722


def test_a_card_with_a_blank_phase_column_is_read_with_an_empty_phase():
    entry = parse_thermo_file(_thermo_text(*_KONNOV_BLANK_PHASE))["CH3OCHOH"]
    assert entry.phase == ""
    assert entry.composition == {"C": 2, "H": 5, "O": 2}
    assert (entry.t_low, entry.t_high, entry.t_common) == (200.0, 3000.0, 1000.0)
    assert entry.coeffs_low[6] == 8.69848317


def test_a_card_with_a_fifth_number_on_line_4_and_a_digit_before_the_index_is_read():
    entry = parse_thermo_file(_thermo_text(*_KONNOV_INDEX_31))["C4H71-3OH"]
    assert entry.composition == {"C": 4, "H": 8, "O": 1}
    assert (entry.t_low, entry.t_high, entry.t_common) == (300.0, 5000.0, 1385.0)
    # The fifth number of line 4 (+0.00000000E+00) is not a coefficient.
    assert entry.coeffs_low == [
        7.16707858e-02,
        5.04772909e-02,
        -3.50356983e-05,
        1.30539199e-08,
        -2.07783174e-12,
        -2.16983717e04,
        2.82072724e01,
    ]


# --- the temperatures come from their own fields ----------------------------------------------


def test_a_first_line_with_only_a_low_temperature_is_refused_and_the_index_is_not_a_temperature():
    first = _first_line("CH4", temps="   300.000")
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'CH4'", "is not the first line of a NASA-7 card"
    )
    assert "no high temperature in columns 56-65" in message


def test_a_blank_high_temperature_is_refused_and_the_common_temperature_does_not_move_into_its_place():
    first = _first_line("He", temps="   200.000" + " " * 10 + " 1000.00")
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'He'", "is not the first line of a NASA-7 card"
    )
    assert "no high temperature in columns 56-65" in message


def test_a_blank_low_temperature_is_refused():
    first = _first_line("He", temps=" " * 10 + "  6000.000 1000.00")
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'He'", "is not the first line of a NASA-7 card"
    )
    assert "no low temperature in columns 46-55" in message


def test_a_common_temperature_written_across_column_73_is_not_cut():
    # 1391.57 occupies columns 69-75; columns 66-73 hold only 1391.
    first = (_first_line("X", temps="   300.000  3000.000")[:68].ljust(68) + "1391.57").ljust(79) + "1"
    entry = parse_thermo_file(_thermo_text(first, *_coefficient_lines()))["X"]
    assert entry.t_common == 1391.57


def test_the_common_temperature_stops_at_column_73_when_a_fifth_element_starts_there():
    first = (_first_line("X", temps="   300.000  3000.000")[:65].ljust(65) + " 1000.00" + "O   1").ljust(79) + "1"
    entry = parse_thermo_file(_thermo_text(first, *_coefficient_lines()))["X"]
    assert entry.t_common == 1000.0
    assert entry.composition == {"H": 2, "O": 1}


@pytest.mark.parametrize(
    "low, high, common",
    [
        (3000.0, 300.0, 1000.0),
        (300.0, 300.0, 300.0),
        (300.0, 3000.0, 4000.0),
        (300.0, 3000.0, 200.0),
    ],
)
def test_temperatures_out_of_order_are_refused_with_the_line_and_species(low, high, common):
    first = _first_line("X", temps=f"{low:10.3f}{high:10.3f}{common:8.2f}")
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'X'", "not in order")


@pytest.mark.parametrize("common", [300.0, 3000.0])
def test_a_common_temperature_equal_to_a_bound_is_read(common):
    first = _first_line("X", temps=f"{300.0:10.3f}{3000.0:10.3f}{common:8.2f}")
    assert parse_thermo_file(_thermo_text(first, *_coefficient_lines()))["X"].t_common == common


def test_a_card_with_no_common_temperature_takes_the_default_line():
    first = _first_line("X", temps="   300.000  3000.000")
    text = "THERMO ALL\n   300.000  1200.000  5000.000\n" + "\n".join([first, *_coefficient_lines()]) + "\nEND\n"
    assert parse_thermo_file(text)["X"].t_common == 1200.0


def test_a_card_with_no_common_temperature_and_no_default_line_is_refused():
    first = _first_line("X", temps="   300.000  3000.000")
    text = "THERMO ALL\n" + "\n".join([first, *_coefficient_lines()]) + "\nEND\n"
    _unreadable(
        text,
        "Thermo section line 2",
        "'X'",
        "no common temperature on the card and no default temperature line after THERMO",
    )


def test_a_default_common_temperature_outside_the_range_of_a_card_is_refused():
    first = _first_line("X", temps="   300.000  3000.000")
    text = "THERMO ALL\n   300.000  5000.000  6000.000\n" + "\n".join([first, *_coefficient_lines()]) + "\nEND\n"
    _unreadable(text, "Thermo section line 3", "'X'", "not in order")


# --- the first line must be one -----------------------------------------------------------------


def _shifted_by_two():
    card = _SHIFTED_CARDS[1].values[0]
    assert card[0].startswith("anchor_nitroethane        C   2H   5") and len(card[0]) == 82
    return card


_NAME18 = "abcdefghijklmnopqr"


def _shifted_line_for(comp, gap=8):
    """An 18-character name, `gap` blanks, then a standard line from column 25 on (80 + 2 columns in all)."""
    std = ("X".ljust(24) + comp.ljust(20) + "G" + "   300.000  3000.000 1000.00").ljust(79) + "1"
    return _NAME18 + " " * gap + std[24:], std


def test_a_shifted_first_line_with_exactly_eight_blanks_is_read_as_shifted():
    line, _ = _shifted_line_for("Ne  1")
    assert len(line) == 82 and line[18:26] == " " * 8 and line[26] != " "
    entry = parse_thermo_file(_thermo_text(line, *_coefficient_lines()))[_NAME18]
    assert entry.composition == {"NE": 1} and entry.t_common == 1000.0


def test_a_shifted_first_line_with_seven_blanks_after_the_name_is_not_read_as_shifted():
    # The 7 blanks and the next two characters (N, e) are what a check of 7 blanks would accept.
    line, std = _shifted_line_for("Ne  1", gap=7)
    line = line[:-1] + " 1"  # one blank more before the index: the length is still 82
    assert len(line) == 82 and line[18:25] == " " * 7 and line[25] != " " and line[26] != " "
    _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card")


def test_a_shifted_first_line_with_nine_blanks_after_the_name_is_not_read_as_shifted():
    # The composition starts with a blank (" C  2"), so reading the 9 blanks as 8 would give a card.
    line, _ = _shifted_line_for(" C  2")
    assert len(line) == 82 and line[18:27] == " " * 9 and line[27] != " "
    _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card")


def test_a_real_shifted_card_with_a_blank_after_the_nine_blanks_is_not_read_as_shifted():
    card = _shifted_by_two()
    line = card[0][:18] + " " + card[0][18:]  # 9 blanks after the name
    line = line[:-2] + "1"  # one blank less before the index: the length is still 82
    assert len(line) == 82 and line[18:27] == " " * 9 and line[27] != " "
    _unreadable(_thermo_text(line, *card[1:]), "Thermo section line 3", "is not the first line of a NASA-7 card")


def test_a_shifted_first_line_that_does_not_end_in_the_card_index_is_not_read_as_shifted():
    card = _shifted_by_two()
    line = card[0][:-1] + "0"  # the length and the 8 blanks are right, the index is not 1
    assert len(line) == 82
    _unreadable(_thermo_text(line, *card[1:]), "Thermo section line 3", "'anchor_nitroethane'")


def test_a_first_line_moved_four_columns_to_the_left_is_refused():
    standard = _first_line("X")
    line = (standard[:1] + standard[5:79]).ljust(79) + "1"
    message = _unreadable(
        _thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card"
    )
    assert "no element composition" in message and "column 45 holds '3'" in message


def test_a_tab_after_a_short_name_is_refused():
    line = ("X\t" + "H   2".ljust(20) + "G" + "   300.000  3000.000 1000.00").ljust(79) + "1"
    _unreadable(
        _thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card"
    )


def test_a_first_line_with_no_composition_is_refused():
    message = _unreadable(
        _thermo_text(_first_line("X", comp=""), *_coefficient_lines()),
        "Thermo section line 3",
        "'X'",
        "is not the first line of a NASA-7 card",
    )
    assert "no element composition in columns 25-44" in message


@pytest.mark.parametrize("phase", ["G", "L", "S", "g", "X", " "])
def test_a_phase_letter_or_a_blank_is_accepted(phase):
    entry = parse_thermo_file(_thermo_text(_first_line("X", phase=phase), *_coefficient_lines()))["X"]
    assert entry.phase == phase.strip()


@pytest.mark.parametrize("phase", ["3", "#", "-", "1"])
def test_any_other_phase_character_is_refused(phase):
    message = _unreadable(
        _thermo_text(_first_line("X", phase=phase), *_coefficient_lines()),
        "Thermo section line 3",
        "'X'",
        "is not the first line of a NASA-7 card",
    )
    assert f"column 45 holds {phase!r}" in message


# --- the line after THERMO -----------------------------------------------------------------


@pytest.mark.parametrize(
    "line, fragment",
    [
        (" 300. 1000. nan", "'nan' is not a number"),
        ("300 1000", "2 values"),
        ("300,1000,5000", "1 value"),
        ("300 1000 5000 0", "4 values"),
        ("300 5000 1000", "not in order"),
        ("5000 1000 300", "not in order"),
        ("300 1000 1_000", "'1_000' is not a number"),
    ],
)
def test_a_line_after_thermo_that_is_not_the_three_default_temperatures_is_refused_there(line, fragment):
    text = f"THERMO ALL\n{line}\n" + "\n".join(_HE_CARD) + "\nEND\n"
    message = _unreadable(text, "Thermo section line 2", "default temperatures", fragment, ascii(line.strip()))
    assert "expected line" not in message


@pytest.mark.parametrize("header", ["THERMO ALL\n 300. 1000. 5000.\n", "THERMO\n 300. 1000. 5000.\n", "THERMO 300. 1000. 5000.\n"])
def test_three_default_temperatures_in_the_chemkin_order_are_accepted(header):
    entry = parse_thermo_file(header + "\n".join(_HE_CARD) + "\nEND\n")["He"]
    assert entry.composition == {"HE": 1}


def test_a_section_may_start_with_a_card_whose_name_starts_with_a_digit():
    card = _SHIFTED_CARDS[0].values[0]
    entry = parse_thermo_file("THERMO ALL\n" + "\n".join(card) + "\nEND\n")["1-propene-12-diol"]
    assert entry.t_common == 467.5


# --- duplicate cards -----------------------------------------------------------------------


def test_identical_duplicate_cards_are_accepted():
    text = _thermo_text(*_HE_CARD, *_ne_card(_NE_SHIFTED_6), *_HE_CARD)
    thermo = parse_thermo_file(text)
    assert list(thermo) == ["He", "PS_scission_tail_2_mu0"]


def _changed_he(old, new):
    card = list(_HE_CARD)
    card = [line.replace(old, new) for line in card]
    assert card != list(_HE_CARD)
    return card


@pytest.mark.parametrize(
    "old, new",
    [
        ("9.28724000E-01", "9.28724001E-01"),
        ("200.000", "250.000"),
        ("He  1", "He  2"),
        ("G   200", "S   200"),
    ],
)
def test_two_cards_for_one_species_that_differ_are_refused_naming_both_lines(old, new):
    text = _thermo_text(*_HE_CARD, *_changed_he(old, new))
    _unreadable(text, "Thermo section line 7", "'He'", "differs from the card for 'He' on line 3")


def test_two_thermo_sections_with_cards_for_one_species_are_checked_too():
    block = "THERMO ALL\n   300.000  1000.000  5000.000\n{}\nEND\n"
    same = "SPECIES\nHe\nEND\n" + block.format("\n".join(_HE_CARD)) * 2
    assert list(parse_mechanism(same).thermo) == ["He"]
    differ = "SPECIES\nHe\nEND\n" + block.format("\n".join(_HE_CARD)) + block.format("\n".join(_changed_he("9.28724000E-01", "9.28724001E-01")))
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError, match=r"Thermo section line 13: .*'He'.*on line 6"):
        parse_mechanism(differ)


