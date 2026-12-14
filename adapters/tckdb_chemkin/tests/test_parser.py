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
    assert r6a.reactant_names == r6b.reactant_names == ["O", "H2O"]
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
    reactants, _ = _terms("21-C4H9 1-c4h9 X", "2 1-c4h9<=>X")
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
    reactants, _ = _terms(f"X {digit}.5H2", f"{digit}.5H2<=>X")
    assert reactants == [(1, f"{digit}.5H2")]
    reactants, _ = _terms(f"X {digit}.", f"{digit}.<=>X")
    assert reactants == [(1, f"{digit}.")]
    # Undeclared, it is refused as an undeclared name, not as a decimal coefficient.
    message = _ion_refused("X", f"{digit}.5H2<=>X")
    assert f"{ascii(digit + '.5H2')} is not declared" in message and "decimal" not in message


@pytest.mark.parametrize("digit", ["\u0661", "\uff12"])
def test_a_term_that_starts_with_a_non_ascii_digit_is_an_ordinary_name(digit):
    # Not split as a coefficient, even when the remainder is a declared name.
    reactants, _ = _terms(f"H2 X {digit}H2", f"{digit}H2<=>X")
    assert reactants == [(1, f"{digit}H2")]
    message = _ion_refused("H2 X", f"{digit} H2<=>X")
    assert f"{ascii(digit + ' H2')} is not declared" in message
    reactants, _ = _terms(f"X {digit}H2", f"{digit}H2<=>X")
    assert reactants == [(1, f"{digit}H2")]


def test_a_non_ascii_digit_after_ascii_digits_is_part_of_the_name():
    reactants, _ = _terms("X \u0661H2", "2\u0661H2<=>X")
    assert reactants == [(2, "\u0661H2")]


def test_a_digit_leading_term_with_a_declared_remainder_splits_as_before():
    reactants, _ = _terms("X Y", "2Y<=>X")
    assert reactants == [(2, "Y")]
    text = "SPECIES\nH2 O2 H2O\nEND\nREACTIONS\n2H2+O2<=>2H2O  1.0 0.0 0.0\nEND\n"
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
    reactants, _ = _terms("2C2H4 C2H4 X c2h4", "2c2h4<=>X")
    assert reactants == [(2, "c2h4")]
    # A case-insensitive remainder match would read 21-c4h9 as 2 x 1-c4h9 (rule C).
    reactants, _ = _terms("1-C4H9 X -c4h9", "21-c4h9<=>X")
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


def test_a_term_of_only_digits_with_no_declared_remainder_is_one_species_as_before():
    reactants, _ = _terms("X 222", "222<=>X")
    assert reactants == [(1, "222")]


def test_a_leading_zero_is_not_a_coefficient_of_zero():
    reactants, _ = _terms("2H2 H2 X", "02H2<=>X")
    assert reactants == [(2, "H2")]
    # The prefixes 0 and 00 have the value 0 and are skipped, though 01A and 1A are declared; 001 leaves A.
    reactants, _ = _terms("1A 01A X A", "001A<=>X")
    assert reactants == [(1, "A")]


def test_a_zero_prefix_is_skipped_but_a_longer_prefix_of_a_non_zero_value_is_taken():
    # 0 is not taken, 01 has the value 1 and leaves the declared A (not 0 x 1A).
    reactants, _ = _terms("1A A X", "01A<=>X")
    assert reactants == [(1, "A")]


def test_an_all_digit_term_with_no_declared_remainder_stays_one_species():
    # 00 is not split into a coefficient of 0 and an empty name: it is one species.
    reactants, _ = _terms("X 00", "00<=>X")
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


def test_a_line_of_rule_characters_between_two_cards_is_skipped_and_noted():
    text = _thermo_text(*_ne_card(_NE_SHIFTED_6), _STRAY, *_HE_CARD)
    # The rule line is line 7, where the first line of the next card belongs.
    notes = []
    thermo = parse_thermo_file(text, notes=notes)
    assert list(thermo) == ["PS_scission_tail_2_mu0", "He"] and thermo["He"].line_no == 8
    assert notes == [_rule_note(7)]


def test_a_blank_line_between_cards_does_not_move_a_card():
    text = _thermo_text(*_HE_CARD, "", _first_line(name="Ar"), *_coefficient_lines())
    assert list(parse_thermo_file(text)) == ["He", "Ar"]


def test_a_blank_line_between_a_shifted_card_and_the_next_does_not_move_a_card():
    text = _thermo_text(*_ne_card(_NE_SHIFTED_6), "", *_HE_CARD)
    assert list(parse_thermo_file(text)) == ["PS_scission_tail_2_mu0", "He"]


def test_a_line_of_rule_characters_before_the_first_card_is_skipped_and_noted():
    notes = []
    thermo = parse_thermo_file(_thermo_text(_STRAY, *_HE_CARD), notes=notes)
    assert list(thermo) == ["He"] and thermo["He"].line_no == 4
    assert notes == [_rule_note(3)]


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
    _unreadable(
        _thermo_text(first, *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        "is not the first line of a NASA-7 card",
        "high temperature field (columns 56-65) holds 'abcd.000', which is not a number",
    )


def test_a_first_line_with_fewer_than_two_temperatures_is_refused_with_the_line():
    first = "BAD".ljust(24) + "H   2".ljust(20) + "G" + "   300.000"
    message = _unreadable(
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card"
    )
    assert "no high temperature in columns 56-65" in message
    assert "no low temperature" not in message


def test_a_non_number_in_a_coefficient_line_names_the_line_and_species():
    lines = _coefficient_lines()
    lines[1] = lines[1][:15] + " 1.0x00000E+00" + lines[1][30:]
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
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'X'", "high temperature field (columns 56-65)")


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
        _thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'X'", "composition field 1"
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
    assert "4 numbers" not in message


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
    lines[0] = "".join(f"{v:15.8E}" for v in (1.0, 2.0, 3.0, 4.0, 5.0)) + "  7 " + "2"
    assert len(lines[0]) == 80 and lines[0][77] == "7"
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'X'", "columns 76-79")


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
    _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 6", "'X'", "'not' is not a number")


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


def test_a_tab_in_the_phase_column_is_a_blank_phase():
    card = [_HE_CARD[0][:44] + "\t" + _HE_CARD[0][45:], *_HE_CARD[1:]]
    assert card[0][44] == "\t"
    assert parse_thermo_file(_thermo_text(*card))["He"].phase == ""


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


def _shifted_line_for(comp, gap=8, phase="G"):
    """An 18-character name, `gap` blanks, then a standard line from column 25 on (80 + 2 columns in all)."""
    std = ("X".ljust(24) + comp.ljust(20) + phase + "   300.000  3000.000 1000.00").ljust(79) + "1"
    return _NAME18 + " " * gap + std[24:], std


def test_a_shifted_first_line_with_exactly_eight_blanks_is_read_as_shifted():
    line, _ = _shifted_line_for("Ne  1")
    assert len(line) == 82 and line[18:26] == " " * 8 and line[26] != " "
    entry = parse_thermo_file(_thermo_text(line, *_coefficient_lines()))[_NAME18]
    assert entry.composition == {"NE": 1} and entry.t_common == 1000.0


def test_a_shifted_first_line_with_seven_blanks_after_the_name_is_not_read_as_shifted():
    # The 7 blanks and the next two characters (N, e) are what a check of 7 blanks would accept.
    # The blank phase makes the one-column-late reading of this line (E:1) a first line as well.
    line, std = _shifted_line_for("Ne  1", gap=7, phase=" ")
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
    # The line is read from column 25 on: the count `2` of H is in its symbol columns.
    assert "composition field 1 (columns 25-29) holds '2    ': '2' is not an element symbol" in message
    assert "column 45 holds '3', where a phase letter or a blank belongs" in message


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




# --- one reading of a coefficient line: fixed-width or free-format, never a mix ------------------


def _lines_with(line_2=None, line_3=None, line_4=None):
    lines = _coefficient_lines()
    for i, text in enumerate((line_2, line_3, line_4)):
        if text is not None:
            lines[i] = text
    return lines


def test_a_blank_field_of_line_4_is_refused_and_a_number_in_columns_61_to_75_does_not_fill_it():
    # Fields 1, 3 and 4, a blank field 2, a number in columns 61-75 and the index in column 80:
    # the extra number must not become the fourth coefficient.
    fields = [1.0, _BLANK, 3.0, 4.0, 9.0]
    lines = _lines_with(line_4=_raw_line(fields, 4))
    message = _unreadable(
        _thermo_text(_first_line("X"), *lines), "Thermo section line 6", "'X'", "coefficient field 2", "is blank"
    )
    assert "4 numbers" not in message


def test_a_blank_field_of_line_2_is_refused_whatever_is_in_columns_76_to_79():
    # Fields 1, 2, blank, 4, 5 and 7. in columns 77-78: the 7. must not become the fifth number.
    text = "".join(f if isinstance(f, str) else f"{f:15.8E}" for f in [1.0, 2.0, _BLANK, 4.0, 5.0]) + " 7. 2"
    assert len(text) == 80 and text[76:78] == "7." and text[79] == "2"
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=text)), "Thermo section line 4", "'X'", "coefficient field 3", "is blank")


def test_a_blank_field_is_not_closed_up_even_when_the_other_numbers_add_up_to_the_count():
    # Four numbers and the index fill the five slots only by moving; fixed-width lines never do that.
    text = _raw_line([1.0, _BLANK, 3.0, 4.0, 5.0], 2)
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=text)), "'X'", "coefficient field 2", "is blank")


def test_a_free_format_line_4_with_three_numbers_and_the_index_is_refused():
    # The index is not in column 80: it is the last token, a lone 4, and it is never a coefficient.
    text = "-5.48797062E-09 1.77197817E-12 -3.02937267E+04 4"
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_4=text)), "Thermo section line 6", "'X'", "3 numbers, 4 expected"
    )
    assert "card index" in message


def test_a_free_format_line_2_with_four_numbers_and_the_index_is_refused():
    text = " 1.0 2.0 3.0 4.0 2"
    _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_2=text)), "Thermo section line 4", "'X'", "4 numbers, 5 expected"
    )


@pytest.mark.parametrize("index_at", ["end", "column-80", "after-gap"])
def test_a_free_format_index_is_taken_as_the_index_wherever_it_sits(index_at):
    numbers = "1.0 2.0 3.0 4.0 5.0"
    text = {"end": numbers + " 2", "column-80": numbers.ljust(79) + "2", "after-gap": numbers + "          2"}[index_at]
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *_lines_with(line_2=text)))["X"]
    assert entry.coeffs_high[:5] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_a_lone_digit_that_is_not_this_lines_index_is_a_number_and_so_the_count_is_wrong():
    # A 3 at the end of line 2 is not its index; it makes six numbers.
    text = " 1.0 2.0 3.0 4.0 5.0 3"
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=text)), "'X'", "6 numbers, 5 expected")


def test_a_free_format_line_4_with_a_fifth_number_is_refused_and_a_fixed_width_one_ignores_it():
    free = " 1.0 2.0 3.0 4.0 5.0"
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_4=free.ljust(79) + "4")), "Thermo section line 6", "5 numbers, 4 expected"
    )
    assert "columns 61-75" in message
    fixed = _raw_line([1.0, 2.0, 3.0, 4.0, 5.0], 4)
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *_lines_with(line_4=fixed)))["X"]
    assert entry.coeffs_low[3:] == [1.0, 2.0, 3.0, 4.0]


def test_a_number_that_crosses_a_field_boundary_makes_the_line_free_format_not_fixed_width():
    # The third number ends in column 46: read by fields it would be -3.02937267E+0 and 4.
    text = "-5.48797062E-09 1.77197817E-12 -3.02937267E+04 4"
    assert text[44] == "0" and text[45] == "4"
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_4=text)), "3 numbers, 4 expected")


def test_abutting_signed_numbers_are_still_fixed_width_fields():
    text = "".join(f"{v:+15.8E}" for v in (1.0, -2.0, 3.0, -4.0, 5.0)).ljust(79) + "3"
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *_lines_with(line_3=text)))["X"]
    assert entry.coeffs_high[5:] == [1.0, -2.0] and entry.coeffs_low[:3] == [3.0, -4.0, 5.0]


# --- a line that is not part of a card is reported where it is --------------------------------


@pytest.mark.parametrize("position", [2, 3, 4])
def test_a_stray_prose_line_inside_a_card_is_refused_at_its_own_line_naming_the_card(position):
    card = list(_HE_CARD)
    stray = "group(Cs-CsHHH) see the reference paper"
    card.insert(position - 1, stray)
    message = _unreadable(
        _thermo_text(*card),
        f"Thermo section line {3 + position - 1}:",
        "is not a coefficient line",
        "interrupts the NASA-7 card for 'He' that starts on line 3",
    )
    assert "expected line" not in message
    assert "found card index" not in message
    # The displaced real line is not what the message names.
    assert "2.50000000E+00" not in message and "9.28724000E-01" not in message


def test_a_stray_line_of_numbers_before_line_2_is_refused_as_the_line_before_a_displaced_index():
    # The stray line looks like a coefficient line. The line after it carries index 2, so the
    # stray line is the one that does not belong.
    card = list(_HE_CARD)
    card.insert(1, " 1.0 2.0 3.0 4.0 5.0")
    message = _unreadable(
        _thermo_text(*card), "Thermo section line 4:", "interrupts the NASA-7 card for 'He' that starts on line 3"
    )
    assert "line 5" in message and "card index 2" in message
    assert "1.0 2.0 3.0 4.0 5.0" in message


def test_a_stray_line_of_numbers_before_line_3_is_refused_at_the_stray_line():
    card = list(_HE_CARD)
    card.insert(2, " 1.0 2.0 3.0 4.0 5.0")
    _unreadable(_thermo_text(*card), "Thermo section line 5:", "interrupts the NASA-7 card for 'He' that starts on line 3")


def test_a_card_that_lacks_a_line_still_names_the_line_found_in_its_place():
    card = list(_ne_card(_NE_SHIFTED_6))
    del card[2]
    message = _unreadable(
        _thermo_text(*card, *_HE_CARD), "Thermo section line 5", "expected line 3", "found card index 4"
    )
    assert "interrupts" not in message


# --- the shift is exactly the name length minus 16 --------------------------------------------


def _shifted_line_of_length(comp, phase, temps, delta):
    """A 20-character name, 8 blanks, then a standard line from column 25 on: 84 + delta characters, index 1 last."""
    std = ("X".ljust(24) + comp.ljust(20) + phase + temps).ljust(79 + delta) + "1"
    return "bac_219_nitromethane" + " " * 8 + std[24:]


# A line one character longer than the shift implies would be read as shifted by one more column
# (``Ne  1`` then reads as ``e  1``, element E), and one character shorter by one column less.
# These cases are chosen so that those wrong readings are themselves complete first lines: only
# the exact length makes a shifted line.
_LONGER = ("Ne  1", " ", "   200.000  6000.000 1000.00")
_SHORTER = ("C 1  ", " ", "200.000   6000.000  1000.00 ")


def test_a_first_line_of_exactly_the_implied_length_is_read_as_shifted():
    for case in (_LONGER, _SHORTER):
        exact = _shifted_line_of_length(*case, 0)
        assert len(exact) == 84 and exact[20:28] == " " * 8 and exact[28] != " "
        entry = parse_thermo_file(_thermo_text(exact, *_coefficient_lines()))["bac_219_nitromethane"]
        assert entry.composition == {case[0].split()[0].upper(): 1} and entry.t_low == 200.0


def test_a_first_line_one_character_longer_than_the_shift_implies_is_not_read_as_shifted():
    longer = _shifted_line_of_length(*_LONGER, 1)
    assert len(longer) == 85 and longer[20:28] == " " * 8 and longer[28] != " " and longer.endswith("1")
    _unreadable(_thermo_text(longer, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card")


def test_a_first_line_one_character_shorter_than_the_shift_implies_is_not_read_as_shifted():
    shorter = _shifted_line_of_length(*_SHORTER, -1)
    assert len(shorter) == 83 and shorter[20:28] == " " * 8 and shorter[28] != " " and shorter.endswith("1")
    _unreadable(_thermo_text(shorter, *_coefficient_lines()), "Thermo section line 3", "is not the first line of a NASA-7 card")


# --- composition fields: five columns each, a symbol and a count --------------------------------


def _comp_first_line(comp, name="X"):
    return (name.ljust(24) + comp.ljust(20) + "G" + "   300.000  3000.000 1000.00").ljust(79) + "1"


@pytest.mark.parametrize(
    "comp, expected",
    [
        ("H   2", {"H": 2}),
        ("H  12", {"H": 12}),
        ("H 2  ", {"H": 2}),
        ("Ar  1", {"AR": 1}),
        ("Ar1  ", {"AR": 1}),
        ("AR  1", {"AR": 1}),
        ("C  3.", {"C": 3}),
        ("C 1.0", {"C": 1}),
        ("C 2. ", {"C": 2}),
        ("c  1 ", {"C": 1}),
        (" h  1", {"H": 1}),
        ("C   0H   2", {"H": 2}),
        ("    0H   2", {"H": 2}),
        ("   0.H   2", {"H": 2}),
        ("   0 H   2", {"H": 2}),
        ("C   1     H   2", {"C": 1, "H": 2}),
    ],
)
def test_the_composition_shapes_real_files_use_are_read(comp, expected):
    entry = parse_thermo_file(_thermo_text(_comp_first_line(comp), *_coefficient_lines()))["X"]
    assert entry.composition == expected


def test_an_all_blank_composition_is_refused():
    _unreadable(_thermo_text(_comp_first_line(""), *_coefficient_lines()), "no element composition")


@pytest.mark.parametrize(
    "comp, field, fragment",
    [
        ("C    H   4", 1, "an element symbol with no count"),
        ("C 1000H   4", 2, "is not an element symbol"),
        ("C  1.5H   4", 2, "is not an element symbol"),
        ("C 1.5 H   4", 1, "a count that is not a whole number"),
        ("C  ?1H   4", 1, "neither an element symbol nor a count"),
        ("H 4 7", 1, "neither an element symbol nor a count"),
        ("O E 1", 1, "neither an element symbol nor a count"),
        ("H  -4", 1, "a negative count"),
        ("H  1x", 1, "neither an element symbol nor a count"),
        ("    1H   4", 1, "a count with no element symbol"),
        ("H   4    7", 2, "a count with no element symbol"),
        ("H   41   B", 2, "is not an element symbol"),
        ("C 1250H 812   ", 2, "is not an element symbol"),
        ("H   4O    ", 2, "an element symbol with no count"),
    ],
)
def test_a_malformed_composition_field_is_refused_with_the_line_the_species_and_the_field(comp, field, fragment):
    first_column = 25 + 5 * (field - 1)
    message = _unreadable(
        _thermo_text(_comp_first_line(comp, name="BAD"), *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        f"composition field {field} (columns {first_column}-{first_column + 4})",
        fragment,
    )
    assert "is not the first line of a NASA-7 card" in message


@pytest.mark.parametrize(
    "comp, expected",
    [
        ("H   3O   1E  -1", {"H": 3, "O": 1, "E": -1}),
        ("H   3O   1e  -1", {"H": 3, "O": 1, "E": -1}),
        ("H   3O   1E -1.", {"H": 3, "O": 1, "E": -1}),
        ("C   1H   2E  -2", {"C": 1, "H": 2, "E": -2}),
        ("O   1H   1E   1", {"O": 1, "H": 1, "E": 1}),
        ("O   1H   1E   0", {"O": 1, "H": 1}),
        ("O   1H   1E  -0", {"O": 1, "H": 1}),
    ],
)
def test_the_electron_count_of_an_ion_card_may_be_negative(comp, expected):
    entry = parse_thermo_file(_thermo_text(_comp_first_line(comp, name="ION"), *_coefficient_lines()))["ION"]
    assert entry.composition == expected


@pytest.mark.parametrize(
    "comp, field, fragment",
    [
        ("H   3C  -1", 2, "a negative count"),
        ("H   3H  -1", 2, "a negative count"),
        ("H  -3O   1E   1", 1, "a negative count"),
        ("H   3O   1E -.5", 3, "a count that is not a whole number"),
    ],
)
def test_only_the_electron_count_may_be_negative_and_it_must_be_a_whole_number(comp, field, fragment):
    first_column = 25 + 5 * (field - 1)
    _unreadable(
        _thermo_text(_comp_first_line(comp, name="BAD"), *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        f"composition field {field} (columns {first_column}-{first_column + 4})",
        fragment,
    )


@pytest.mark.parametrize("comp", ["H   3O   1E -1.0", "H   3O   1e -1.0", "H   3O   1E  1.0", "H   3O   1E  3.5"])
def test_a_count_that_runs_past_its_five_columns_is_hinted_at_in_the_next_field(comp):
    message = _unreadable(
        _thermo_text(_comp_first_line(comp, name="BAD"), *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        "composition field 4 (columns 40-44)",
        "is not an element symbol",
    )
    assert "the count of field 3 may have run past its 5 columns" in message


def test_the_hint_is_not_added_where_the_field_before_has_no_decimal_point():
    message = _unreadable(
        _thermo_text(_comp_first_line("C 1250H   4", name="BAD"), *_coefficient_lines()),
        "composition field 2",
    )
    assert "run past its 5 columns" not in message


@pytest.mark.parametrize("comp", ["H   3O   1e   1", "H   3O   1E   1", "H   3O   1e  -1", "H   3O   1E  -1"])
def test_the_electron_is_stored_under_an_upper_case_key_whatever_the_sign(comp):
    entry = parse_thermo_file(_thermo_text(_comp_first_line(comp, name="ION"), *_coefficient_lines()))["ION"]
    assert set(entry.composition) == {"H", "O", "E"}


def test_a_real_line_with_a_symbol_one_column_to_the_left_and_a_four_digit_count_is_refused_not_read_as_h_812():
    first = ("BIN7AJ" + " " * 17 + "C 1250H 812").ljust(44) + "G" + "   300.000  3000.000 1000.00"
    first = first.ljust(79) + "1"
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "'BIN7AJ'", "composition field 1")


def test_a_fifth_composition_field_with_a_symbol_and_no_count_is_refused():
    first = (_comp_first_line("H   2")[:73] + "O    ").ljust(79) + "1"
    _unreadable(_thermo_text(first, *_coefficient_lines()), "Thermo section line 3", "composition field 5 (columns 74-78)")


# --- the line of default temperatures and the THERMO header -------------------------------------

def _card_without_common(name="X"):
    first = (name.ljust(24) + "H   2".ljust(20) + "G" + "   300.000  3000.000").ljust(79) + "1"
    return [first, *_coefficient_lines()]


@pytest.mark.parametrize("header", ["THERMO ALL 300 1200 5000", "THERMO 300 1200 5000", "thermo all 300. 1200. 5000.", "THERM ALL 300 1200 5000"])
def test_default_temperatures_written_on_the_header_line_are_read(header):
    text = header + "\n" + "\n".join(_card_without_common()) + "\nEND\n"
    assert parse_thermo_file(text)["X"].t_common == 1200.0


def test_default_temperatures_on_the_header_line_do_not_make_a_card_for_a_species_called_all():
    text = "THERMO ALL 300 1200 5000\n" + "\n".join(_card_without_common()) + "\nEND\n"
    assert list(parse_thermo_file(text)) == ["X"]
    mech = parse_mechanism("SPECIES\nX\nEND\n" + text)
    assert list(mech.thermo) == ["X"]


@pytest.mark.parametrize(
    "header, fragment",
    [
        ("THERMO ALL 300 1200", "2 values"),
        ("THERMO 300 1200 5000 0", "4 values"),
        ("THERMO ALL 300 nan 5000", "'nan' is not a number"),
        ("THERMO ALL 300 1_200 5000", "'1_200' is not a number"),
        ("THERMO ALL 5000 1200 300", "not in order"),
    ],
)
def test_malformed_default_temperatures_on_the_header_line_are_refused_there(header, fragment):
    text = header + "\n" + "\n".join(_card_without_common()) + "\nEND\n"
    _unreadable(text, "Thermo section line 1", "default temperatures", fragment)


def test_a_species_named_2_with_a_well_formed_short_first_line_is_a_card_not_a_default_line():
    first = "2".ljust(24) + "H   2".ljust(20) + "G" + "   300.000  3000.000 1000.00"
    assert len(first) < 80
    text = "THERMO ALL\n" + "\n".join([first, *_coefficient_lines()]) + "\nEND\n"
    entry = parse_thermo_file(text)["2"]
    assert entry.composition == {"H": 2} and entry.t_common == 1000.0


@pytest.mark.parametrize(
    "line, fragment",
    [
        ("300 1000", "2 values"),
        ("300 1000 5000 0", "4 values"),
        ("300 1000 5000 0 1", "5 values"),
        ("nan nan nan", "'nan' is not a number"),
        ("300 1000 1_000", "'1_000' is not a number"),
        ("300,1000,5000", "1 value"),
        ("300, 1000, 5000", "'300,' is not a number"),
    ],
)
def test_a_line_of_numeric_looking_tokens_after_the_header_that_is_not_three_numbers_is_refused_there(line, fragment):
    text = f"THERMO ALL\n{line}\n" + "\n".join(_HE_CARD) + "\nEND\n"
    _unreadable(text, "Thermo section line 2", "default temperatures", fragment, ascii(line))


def test_a_line_after_the_header_with_any_other_shape_is_read_as_a_first_line_and_judged_as_one():
    text = "THERMO ALL\ncomments written without a bang 300 1000\n" + "\n".join(_HE_CARD) + "\nEND\n"
    message = _unreadable(text, "Thermo section line 2", "is not the first line of a NASA-7 card")
    assert "default temperatures" not in message


def test_three_numbers_between_cards_are_not_a_default_line():
    text = _thermo_text(*_HE_CARD, "300 1000 5000", *_HE_CARD)
    message = _unreadable(text, "Thermo section line 7", "is not the first line of a NASA-7 card")
    assert "default temperatures" not in message


def test_a_default_line_that_is_not_directly_after_the_header_is_not_looked_for():
    text = "THERMO ALL\n" + "\n".join(_HE_CARD) + "\n300 1000 5000\nEND\n"
    _unreadable(text, "Thermo section line 6", "is not the first line of a NASA-7 card")


def test_a_header_less_thermo_file_may_start_with_its_default_temperatures():
    text = "300 1200 5000\n" + "\n".join(_card_without_common()) + "\n"
    assert parse_thermo_file(text)["X"].t_common == 1200.0


# --- the first line is read as shifted or standard, never wrongly as one of them ---------------

_NAME17 = "ABCDEFGHIJKLMNOPQ"


def test_a_standard_line_that_also_meets_the_shift_rule_is_read_as_standard_when_the_shifted_reading_fails():
    # A 17-character name, 8 blanks, a right-justified symbol in columns 25-26; 81 characters.
    line = (_NAME17.ljust(24) + " C  2" + "H   4".ljust(15) + "G" + "   300.000  3000.000 1000.00").ljust(80) + "1"
    assert len(line) == 81 and line[17:25] == " " * 8 and line[25] != " "
    entry = parse_thermo_file(_thermo_text(line, *_coefficient_lines()))[_NAME17]
    assert entry.composition == {"C": 2, "H": 4}
    assert entry.phase == "G"
    assert (entry.t_low, entry.t_high, entry.t_common) == (300.0, 3000.0, 1000.0)


def test_a_line_that_reads_in_two_ways_with_different_results_is_refused_as_ambiguous():
    # Both the standard reading (from column 25) and the shifted one (from column 26) give a
    # composition, a blank phase and temperatures in order, and they differ.
    line = (_NAME17.ljust(24) + " C  1" * 4 + "  " + "  300.000" + "55000.00").ljust(80) + "1"
    assert len(line) == 81 and line[17:25] == " " * 8 and line[25] != " " and line[44] == " " and line[45] == " "
    message = _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "ambiguous")
    assert "standard" in message and "shifted" in message


def test_a_real_shifted_line_whose_standard_reading_fails_is_still_read_as_shifted():
    entry = parse_thermo_file(_thermo_text(*_ne_card(_NE_SHIFTED_6)))["PS_scission_tail_2_mu0"]
    assert entry.composition == {"NE": 1} and entry.phase == "G"


# --- duplicate cards say what differs ------------------------------------------------------------


def _he_with(old, new):
    return [line.replace(old, new) for line in _HE_CARD]


@pytest.mark.parametrize(
    "old, new, fragment",
    [
        ("200.000", "250.000", "low temperature: 200.0 on line 3, 250.0 on line 7"),
        ("6000.000", "5000.000", "high temperature: 6000.0 on line 3, 5000.0 on line 7"),
        ("1000.00", "1100.00", "common temperature: 1000.0 on line 3, 1100.0 on line 7"),
        ("He  1", "He  2", "composition: {'HE': 1} on line 3, {'HE': 2} on line 7"),
        ("G   200", "S   200", "phase: 'G' on line 3, 'S' on line 7"),
        (
            "9.28724000E-01",
            "9.28724001E-01",
            "coefficient 7 of the high-temperature range: 0.928724 on line 3, 0.928724001 on line 7",
        ),
    ],
)
def test_the_duplicate_message_names_what_differs_first(old, new, fragment):
    text = _thermo_text(*_HE_CARD, *_he_with(old, new))
    _unreadable(text, "Thermo section line 7", "differs from the card for 'He' on line 3", fragment)


def test_a_difference_in_the_low_range_is_named_with_the_number_of_the_coefficient_in_that_range():
    other = list(_HE_CARD)
    other[2] = "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 1.00000000E+00    3"
    _unreadable(
        _thermo_text(*_HE_CARD, *other),
        "Thermo section line 7",
        "'He'",
        "coefficient 3 of the low-temperature range: 0.0 on line 3, 1.0 on line 7",
    )


def test_the_first_difference_is_the_one_reported_when_several_differ():
    other = _he_with("200.000", "250.000")
    other[2] = "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 1.00000000E+00    3"
    message = _unreadable(_thermo_text(*_HE_CARD, *other), "low temperature: 200.0 on line 3, 250.0 on line 7")
    assert "coefficient 3" not in message


# --- messages ----------------------------------------------------------------------------------


def test_an_echoed_line_is_cut_at_80_characters_followed_by_three_dots():
    stray = "x" * 700
    message = _unreadable(_thermo_text(stray, *_HE_CARD), "Thermo section line 3", "is not the first line of a NASA-7 card")
    assert "'" + "x" * 80 + "'..." in message
    assert "x" * 81 not in message
    assert len(message) < 800


def test_a_line_of_80_characters_or_fewer_is_echoed_whole_without_dots():
    stray = "y" * 80
    message = _unreadable(_thermo_text(stray, *_HE_CARD), "is not the first line of a NASA-7 card")
    assert "'" + "y" * 80 + "'" in message and "..." not in message


def test_a_stray_coefficient_line_is_cut_too():
    card = list(_HE_CARD)
    card[1] = "z" * 400
    message = _unreadable(_thermo_text(*card), "Thermo section line 4")
    assert "z" * 81 not in message and "..." in message


def test_a_long_token_that_is_not_a_number_is_cut_in_the_message():
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_2=("q" * 300).ljust(79) + "2")),
        "Thermo section line 4",
    )
    assert "q" * 81 not in message


def test_a_prose_line_with_a_bad_temperature_field_is_not_the_first_line_of_a_card_and_reads_well():
    prose = "ab".ljust(24) + "H   2".ljust(20) + "G" + "group(Cs-C" + "  3000.000" + " 1000.00"
    message = _unreadable(
        _thermo_text(prose.ljust(79) + "1", *_coefficient_lines()),
        "Thermo section line 3",
        "is not the first line of a NASA-7 card",
        "low temperature field (columns 46-55) holds 'group(Cs-C', which is not a number",
    )
    assert "cannot read the temperatures" not in message
    assert "hold 'group(Cs-C' is not a number" not in message
    assert "NASA-7 card for 'ab'" not in message


def test_a_prose_line_is_not_called_a_card_for_its_first_word():
    prose = "Reference data from the 2005 evaluation of small hydrocarbons by the authors, see paper"
    message = _unreadable(_thermo_text(prose, *_HE_CARD), "Thermo section line 3", "is not the first line of a NASA-7 card")
    assert "a NASA-7 card for 'Reference'" not in message and "card for 'Reference'" not in message


def test_a_coefficient_error_says_card_line_beside_the_thermo_section_line():
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_3=_raw_line([1.0, _BLANK, 3.0, 4.0, 5.0], 3))),
        "Thermo section line 5",
        "card line 3",
        "coefficient field 2",
    )
    assert "-- line 3" not in message


def test_the_phase_in_the_entry_docstring_matches_what_the_parser_accepts():
    from tckdb_chemkin.ast import ThermoEntry

    doc = ThermoEntry.__doc__
    assert "any other letter" in doc and "(``G``, ``L`` or ``S``); empty" not in doc


# --- the rules of the default line, the stray-line report and the two readings, one by one ------


def test_a_line_with_a_single_number_after_the_header_is_a_card_line_not_a_default_line():
    text = "THERMO ALL\n1000\n" + "\n".join(_HE_CARD) + "\nEND\n"
    message = _unreadable(text, "Thermo section line 2", "is not the first line of a NASA-7 card")
    assert "default temperatures" not in message


def test_four_numbers_after_the_header_are_a_malformed_default_line():
    text = "THERMO ALL\n300 1000 5000 7000\n" + "\n".join(_HE_CARD) + "\nEND\n"
    _unreadable(text, "Thermo section line 2", "default temperatures", "4 values")


def test_a_card_cut_short_before_a_card_with_no_indices_reports_the_missing_line_not_a_stray_line():
    # Lines 1 and 2 state no index; the line found as line 3 is the first line of the next card
    # (index 1). Nothing interrupts the card: it is short of a line.
    bare = [line[:79].rstrip() for line in _HE_CARD]
    text = _thermo_text(bare[0], bare[1], *_HE_CARD)
    message = _unreadable(text, "Thermo section line 5", "expected line 3", "found card index 1")
    assert "interrupts" not in message


def test_a_line_with_as_many_numbers_as_words_is_a_coefficient_line_with_a_bad_number():
    # Two numbers and two words: not a prose line, a coefficient line with unreadable numbers.
    lines = _lines_with(line_2="1.0 2.0 foo bar")
    message = _unreadable(_thermo_text(_first_line("X"), *lines), "Thermo section line 4", "'foo' is not a number")
    assert "is not a coefficient line" not in message and "card line 2" in message


def test_a_line_that_reads_in_two_ways_with_the_same_result_is_read():
    # Both readings of this line (from column 25 and from column 26) give composition C4, a blank
    # phase and 300 / 3000 / 1000, so there is nothing to choose between.
    line = (_NAME17.ljust(24) + " C  1" * 4 + "  " + "300.000  " + " " + "3000.000 " + " " + "1000.00").ljust(80) + "1"
    assert len(line) == 81 and line[17:25] == " " * 8 and line[25] != " "
    entry = parse_thermo_file(_thermo_text(line, *_coefficient_lines()))[_NAME17]
    assert entry.composition == {"C": 4} and entry.phase == ""
    assert (entry.t_low, entry.t_high, entry.t_common) == (300.0, 3000.0, 1000.0)


# --- surface mechanisms are refused, gas-phase mechanisms that share letters with them are not ---

_SURFACE_REFUSAL = "reads gas-phase mechanisms only"


def _surface_refused(text, *fragments):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    message = str(exc.value)
    assert message.isascii()
    assert _SURFACE_REFUSAL in message, message
    for fragment in fragments:
        assert fragment in message, (fragment, message)
    assert "Unrecognised" not in message and "is not a number" not in message
    return message


_GAS_HEAD = "ELEMENTS\nH O\nEND\nSPECIES\nH2\nO2\nEND\n"


@pytest.mark.parametrize(
    "header, keyword",
    [
        ("SITE   SDEN/2.4830E-09/ ! mol/cm^2", "SITE"),
        ("SITE/SURF0/  SDEN/2.4830E-09/ ! mol/cm^2", "SITE"),
        ("site/surf0/ sden/2.483e-09/", "SITE"),
        ("  Site /SURF0/", "SITE"),
        ("SITE", "SITE"),
        ("BULK/BULK1/ DENSITY/5.0/", "BULK"),
        ("bulk", "BULK"),
    ],
)
def test_a_site_or_bulk_section_header_is_refused_at_its_line(header, keyword):
    text = _GAS_HEAD + header + "\n    X(1)\nEND\nREACTIONS\nEND\n"
    message = _surface_refused(text, f"starts a {keyword} section of a surface mechanism")
    assert message.startswith("Line 8:")


def test_a_site_section_with_no_reactions_is_refused_not_read_as_an_empty_mechanism():
    # The shape of a file that held only the sites: it parsed as a mechanism with no reactions.
    text = (
        "SITE   SDEN/2.4830E-09/ ! mol/cm^2\n    site(6)\nEND\n\nTHERM ALL\n   298.000  1000.000  3000.000\nEND\n"
        "REACTIONS KCAL/MOLE MOLES\nEND\n"
    )
    _surface_refused(text, "Line 1", "SITE section")


def test_a_site_header_inside_a_section_that_has_no_end_is_refused_when_it_states_a_site_density():
    text = "SPECIES\nH2\nSITE/SURF0/ SDEN/2.4830E-09/\n    X(1)\nEND\n"
    _surface_refused(text, "Line 3", "SITE section")


def test_the_echoed_site_header_is_ascii_and_cut_at_80_characters():
    message = _surface_refused(_GAS_HEAD + "SITE/SURF\u00e90/ SDEN/2.4830E-09/\n", "Line 8", "SURF\\xe90")
    assert "..." not in message
    message = _surface_refused(_GAS_HEAD + "SITE/SURF0/ SDEN/2.4830E-09/ " + "x" * 120 + "\n", "Line 8")
    assert message.count("x") == 80 - len("SITE/SURF0/ SDEN/2.4830E-09/ ") and "..." in message


def test_species_and_text_that_contain_the_letters_of_a_surface_header_still_parse():
    text = (
        "! SITE of the reaction, BULK data\n"
        "ELEMENTS\nH O\nEND ! the SITE\n"
        "SPECIES\nSITEX\nBULKY\nSITE(6)\nSITE ! a gas species called SITE\nH2\nO2\nEND\n"
        "REACTIONS\n"
        "SITEX + H2 = BULKY + H2   1.0E10 0.0 0.0 ! SITE comment\n"
        "SITE+H2 = SITEX + H2   1.0E10 0.0 0.0\n"
        "SITE + O2 = SITEX + O2   1.0E10 0.0 0.0\n"
        "END\n"
    )
    mech = parse_mechanism(text)
    assert mech.species_names == ["SITEX", "BULKY", "SITE(6)", "SITE", "H2", "O2"]
    assert [r.reactants for r in mech.reactions] == [
        [(1, "SITEX"), (1, "H2")],
        [(1, "SITE"), (1, "H2")],
        [(1, "SITE"), (1, "O2")],
    ]


def test_a_species_named_site_or_bulk_keeps_its_thermo_card_and_its_collider_efficiency():
    he = [
        "SITE                    He  1               G   200.000  6000.000 1000.00      1",
        " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2",
        "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3",
        " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4",
    ]
    # In a THERMO section, and in a thermo file that has no header at all.
    text = "SPECIES\nSITE\nH2\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n" + "\n".join(he) + "\nEND\n"
    assert set(parse_mechanism(text).thermo) == {"SITE"}
    assert set(parse_thermo_file("\n".join(he) + "\n")) == {"SITE"}
    reactions = (
        "SPECIES\nSITE\nBULK\nH2\nH\nEND\nREACTIONS\nH + H + M = H2 + M 1.0E10 0.0 0.0\n"
        "SITE/2.0/ BULK/3.0/\nEND\n"
    )
    assert parse_mechanism(reactions).reactions[0].efficiencies == {"SITE": 2.0, "BULK": 3.0}


_SURFACE_REACTIONS = (
    "ELEMENTS\nH O\nEND\nSPECIES\nH2\nO2\nEND\nREACTIONS KCAL/MOLE MOLES\n"
    "H2 + O2 = H2 + O2   8.000e-03 0.000 0.000\n"
)


@pytest.mark.parametrize(
    "aux, keyword",
    [
        ("    STICK", "STICK"),
        ("stick", "STICK"),
        ("  COV / O*(11) 0 0 -57.500 /", "COV"),
        ("COV/CO*(14) 0.0 0.0 -7.887/", "COV"),
        ("MWON", "MWON"),
        ("   MWOFF", "MWOFF"),
    ],
)
def test_a_surface_reaction_keyword_line_is_refused_at_its_line(aux, keyword):
    message = _surface_refused(
        _SURFACE_REACTIONS + aux + "\nEND\n",
        f"{keyword} is a surface-reaction keyword",
    )
    assert message.startswith("Reaction section line 10:")


def test_a_surface_keyword_after_other_auxiliary_lines_is_refused_at_its_own_line():
    text = _SURFACE_REACTIONS + "DUP\n    STICK\nEND\n"
    _surface_refused(text, "Reaction section line 11", "STICK is a surface-reaction keyword")


def test_a_surface_keyword_line_is_ascii_and_cut_at_80_characters():
    message = _surface_refused(_SURFACE_REACTIONS + "COV / O\u00e9*(11) 0 0 -57.500 /\nEND\n", "Reaction section line 10", "O\\xe9")
    assert "..." not in message
    message = _surface_refused(_SURFACE_REACTIONS + "COV / " + "x " * 60 + "/\nEND\n", "Reaction section line 10")
    assert message.count("x") == (80 - len("COV / ")) // 2 and "..." in message


def test_species_and_efficiencies_that_share_letters_with_surface_keywords_still_parse():
    text = (
        "ELEMENTS\nH\nEND\nSPECIES\nSTICKY\nCOV2\nSTICK\nCOV\nH\nH2\nEND\n"
        "REACTIONS\n"
        "H + H + M = H2 + M   1.0E10 0.0 0.0\n"
        "STICKY/2.0/ COV2/3.0/\n"
        "STICK + H = COV   1.0E10 0.0 0.0\n"
        "STICK/2.0/ COV/3.0/\n"
        "END\n"
    )
    mech = parse_mechanism(text)
    assert mech.reactions[0].efficiencies == {"STICKY": 2.0, "COV2": 3.0}
    assert mech.reactions[1].efficiencies == {"STICK": 2.0, "COV": 3.0}


# --- the index columns of a coefficient line: a number never runs into them ----------------------


def test_an_index_glued_to_the_last_coefficient_is_not_read_as_part_of_its_exponent():
    # Line 2 is 76 characters long: the card index 2 is written in column 76, touching E+00. It
    # was read as E+002, a fifth coefficient of 550.0.
    line = " 1.10000000E+00 2.20000000E-03 3.30000000E-06 4.40000000E-10 5.50000000E+002"
    assert len(line) == 76
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "'X'", "columns 76-79")


def test_a_free_format_line_whose_index_is_glued_to_the_last_number_is_refused_as_ambiguous():
    # The last number ends in column 79 and the index is column 80: read together they are
    # 5.5E-142 (a fifth coefficient of about 1e-142), read apart 5.5E-14 and the index 2.
    line = "1.1 2.2 3.3 4.4".ljust(72) + "5.5E-14" + "2"
    assert len(line) == 80
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "'X'", "card line 2"
    )
    assert "ambiguous" in message and "5.5E-142" in message


def test_a_free_format_number_that_runs_into_the_index_columns_is_refused():
    line = "1.1 2.2 3.3 4.4".ljust(72) + "5.5E-14"
    assert len(line) == 79
    message = _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "'X'")
    assert "runs into columns 76-80" in message


def test_a_free_format_number_that_ends_in_column_76_is_refused():
    line = "1.1 2.2 3.3 4.4".ljust(70) + "5.5E+0"
    assert len(line) == 76 and line[75] == "0"
    message = _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "'X'")
    assert "runs into columns 76-80" in message


@pytest.mark.parametrize(
    "start, token",
    [
        (76, "0.02"),  # columns 77-80: 0.0 and the index 2, or 0.02
        (76, "1.52"),
        (75, "-1.52"),  # columns 76-80
        (75, "1E-52"),
    ],
)
def test_a_free_format_number_that_ends_in_column_80_with_the_lines_index_is_refused_as_ambiguous(start, token):
    line = "1.1 2.2 3.3 4.4".ljust(start) + token
    assert len(line) == 80 and line[79] == "2" and line[start - 1] == " "
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "'X'", "card line 2"
    )
    assert "ambiguous" in message and repr(token) in message and "column 80" in message


def test_a_free_format_line_with_its_index_standing_alone_in_column_80_is_read():
    line = "1.1 2.2 3.3 4.4 0.02".ljust(79) + "2"
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *_lines_with(line_2=line)))["X"]
    assert entry.coeffs_high[:5] == [1.1, 2.2, 3.3, 4.4, 0.02]
    short = ("1.1 2.2 3.3 4.4".ljust(70) + "0.02").ljust(79) + "2"
    assert len(short) == 80 and short[79] == "2" and short[78] == " "
    entry = parse_thermo_file(_thermo_text(_first_line("X"), *_lines_with(line_2=short)))["X"]
    assert entry.coeffs_high[:5] == [1.1, 2.2, 3.3, 4.4, 0.02]


def test_three_digit_exponents_in_fields_that_end_before_column_76_are_read():
    fields = [" 1.0000000E+100", "-2.0000000E-100", " 3.0000000E+000", " 4.0000000E+099", "-5.0000000E-101"]
    assert all(len(f) == 15 for f in fields)
    entry = parse_thermo_file(_thermo_text(_first_line("X"), _raw_line(fields, 2), *_coefficient_lines()[1:]))["X"]
    assert entry.coeffs_high[:5] == [1e100, -2e-100, 3.0, 4e99, -5e-101]
    free = "1.0E+100 2.0E-100 3.0 4.0E+099 5.0E-101".ljust(79) + "2"
    entry = parse_thermo_file(_thermo_text(_first_line("X"), free, *_coefficient_lines()[1:]))["X"]
    assert entry.coeffs_high[:5] == [1e100, 2e-100, 3.0, 4e99, 5e-101]


def test_a_line_that_is_fixed_width_in_columns_1_to_75_is_classified_by_them_alone():
    # Columns 1-75 are five fields. What sits in columns 76-80 does not make the line free-format
    # (so a field is never read as a whitespace-separated number), and any text in 76-79 is refused.
    line = "".join(f"{v:15.8E}" for v in (1.0, 2.0, 3.0, 4.0, 5.0)) + "x" + "   2"
    assert len(line) == 80 and line[75] == "x"
    _unreadable(_thermo_text(_first_line("X"), *_lines_with(line_2=line)), "Thermo section line 4", "columns 76-79")


def test_a_coefficient_line_whose_last_field_runs_into_column_76_is_refused_not_misread():
    # A real card (Konnov's thermo file): the fifth field is written one column to the right of its
    # place, so its last digit is in column 76 and the 15 columns of the field hold -0.50610280E-1.
    # Its zero-padded composition field (`0   0`) is read; the card is refused for its line 2.
    first = "HCOOCH3                 C   2H   4O   20   0G   300.00   5000.00  1000.00      1"
    lines = (
        " 0.65293950E+01 0.13690880E-01-0.48712490E-05 0.80277180E-09 -0.50610280E-13   2",
        "-0.45021240E+05-0.58936040E+01 0.85531940E+00 0.29057660E-01-0.18263180E-04    3",
        " 0.42703160E-08 0.17189620E-12-0.43477960E+05 0.23419240E+02                   4",
    )
    assert len(lines[0]) == 80 and lines[0][75] == "3"
    message = _unreadable(_thermo_text(first, *lines), "Thermo section line 4", "'HCOOCH3'", "card line 2", "columns 76-79")
    assert "composition" not in message


# --- zero-padded composition fields ---------------------------------------------------------------

_KONNOV_H = (
    "H                 L 6/94H   10   00   00   0G   200.000  6000.00  1000.0       1",
    " 0.25000000E+01 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2",
    " 0.25473660E+05-0.44668285E+00 0.25000000E+01 0.00000000E+00 0.00000000E+00    3",
    " 0.00000000E+00 0.00000000E+00 0.25473660E+05-0.44668285E+00 0.26219035E+05    4",
)
_KONNOV_HCO = (
    "HCO               T 5/03H   1C   1O   10   0G   200.000  6000.00  1000.0       1",
    " 3.92001542E+00 2.52279324E-03-6.71004164E-07 1.05615948E-10-7.43798261E-15    2",
    " 3.65342928E+03 3.58077056E+00 4.23754610E+00-3.32075257E-03 1.40030264E-05    3",
    "-1.34239995E-08 4.37416208E-12 3.87241185E+03 3.30834869E+00 5.08749163E+03    4",
)


def test_konnov_cards_with_zero_padded_composition_fields_are_read():
    assert all(len(card[0]) == 80 for card in (_KONNOV_H, _KONNOV_HCO))
    thermo = parse_thermo_file(_thermo_text(*_KONNOV_H, *_KONNOV_HCO))
    assert thermo["H"].composition == {"H": 1}
    assert thermo["HCO"].composition == {"C": 1, "H": 1, "O": 1}
    assert (thermo["H"].t_low, thermo["H"].t_high, thermo["H"].t_common) == (200.0, 6000.0, 1000.0)


@pytest.mark.parametrize(
    "comp, expected",
    [
        ("H   10   00   00   0", {"H": 1}),
        ("H   10   0", {"H": 1}),
        ("H   1 0  0", {"H": 1}),
        ("H   10  00", {"H": 1}),
        ("H   10  0.", {"H": 1}),
        ("H   10  0 ", {"H": 1}),
        ("H   1O   0", {"H": 1}),
        ("00  0H   2", {"H": 2}),
    ],
)
def test_a_field_with_a_zero_count_and_symbol_columns_blank_or_zeros_is_an_absent_element(comp, expected):
    entry = parse_thermo_file(_thermo_text(_comp_first_line(comp), *_coefficient_lines()))["X"]
    assert entry.composition == expected


@pytest.mark.parametrize(
    "comp, field, fragment",
    [
        ("H   1.   0", 2, "is not an element symbol"),
        ("H   11   0", 2, "is not an element symbol"),
        ("H   10   1", 2, "is not an element symbol"),
        ("H   1X1  0", 2, "is not an element symbol"),
    ],
)
def test_a_zero_padded_field_with_anything_else_in_its_symbol_columns_or_a_count_is_still_refused(comp, field, fragment):
    first_column = 25 + 5 * (field - 1)
    _unreadable(
        _thermo_text(_comp_first_line(comp, name="BAD"), *_coefficient_lines()),
        "Thermo section line 3",
        "'BAD'",
        f"composition field {field} (columns {first_column}-{first_column + 4})",
        fragment,
    )


def test_the_hint_about_a_count_of_more_than_3_digits_appears_only_when_that_is_what_happened():
    wide = _unreadable(
        _thermo_text(_comp_first_line("C 1250H 812   ", name="BAD"), *_coefficient_lines()), "composition field 2"
    )
    assert "count of more than 3 digits" in wide
    narrow = _unreadable(
        _thermo_text(_comp_first_line("H   41   B", name="BAD"), *_coefficient_lines()), "composition field 2"
    )
    assert "count of more than 3 digits" not in narrow


# --- a number or text in columns 76-79 of a first line ---------------------------------------------


def test_a_common_temperature_that_runs_past_column_75_is_refused_not_cut():
    # The number sits in columns 73-78; 0.7.13 read the temperatures of columns 46-73 and so read 6.0.
    line = "CH4                     C   1H   4          G    10.000  3000.000       656.95 1"
    assert len(line) == 80 and line[72:78] == "656.95"
    message = _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "'CH4'", "columns 76-79")
    assert "656" in message


def test_text_in_columns_76_to_78_of_a_first_line_with_no_fifth_element_is_refused():
    line = list(_first_line("X"))
    line[75:78] = "12 "
    _unreadable(_thermo_text("".join(line), *_coefficient_lines()), "Thermo section line 3", "'X'", "columns 76-79")


def test_a_lone_digit_in_column_79_of_a_first_line_is_read_as_real_files_write_it():
    # Konnov's file writes `1385.000    31`: a stray digit in column 79 and the index 1 in column 80.
    line = list(_first_line("X"))
    line[78] = "3"
    entry = parse_thermo_file(_thermo_text("".join(line), *_coefficient_lines()))["X"]
    assert entry.t_common == 1000.0


def _first_line_with_fifth(fifth, column_79=" "):
    """A CH4-style first line: the fifth element in columns 74-78, column 79 as given, the index in 80."""
    assert len(fifth) == 5 and len(column_79) == 1
    line = _first_line("CH4", comp="C   1H   4")[:73] + fifth + column_79 + "1"
    assert len(line) == 80 and line[73:78] == fifth and line[78] == column_79
    return line


@pytest.mark.parametrize(
    "fifth, column_79",
    [
        ("N  12", "3"),  # a count of 12 with a 3 against it: not 123, and not 12 with a stray digit
        ("N   1", "2"),  # a count of 1 with a 2 in column 79
        ("AR  1", "5"),  # a two-letter symbol: column 75 is a letter, not the end of a temperature
        ("N 123", "4"),  # a count that fills its columns
    ],
)
def test_text_in_column_79_after_a_fifth_element_is_refused_not_cut(fifth, column_79):
    message = _unreadable(
        _thermo_text(_first_line_with_fifth(fifth, column_79), *_coefficient_lines()),
        "Thermo section line 3",
        "'CH4'",
        "column 79",
        "fifth element",
    )
    assert repr(column_79) in message
    assert "ends in column 75" not in message and "must be blank, or hold one digit" not in message


def test_a_fifth_element_with_its_count_in_columns_76_to_78_and_a_blank_column_79_is_read():
    entry = parse_thermo_file(_thermo_text(_first_line_with_fifth("N  12"), *_coefficient_lines()))["CH4"]
    assert entry.composition == {"C": 1, "H": 4, "N": 12}
    assert entry.t_common == 1000.0


def test_the_digit_in_column_79_of_the_real_shape_with_no_fifth_element_is_still_read():
    # Konnov's `1385.000    31`: no element in columns 74-78, a digit in column 79 after blanks.
    line = _KONNOV_INDEX_31[0]
    assert line[78] == "3" and line[74:78] == "    " and line[79] == "1" and not re.search("[A-Za-z]", line[73:78])
    entry = parse_thermo_file(_thermo_text(*_KONNOV_INDEX_31))["C4H71-3OH"]
    assert entry.t_common == 1385.0 and entry.composition == {"C": 4, "H": 8, "O": 1}
    # The same with the temperature ending in column 73: five blanks before the digit.
    five = list(_first_line("X", temps="   300.000  5000.0001385.000"))
    five[78] = "3"
    five = "".join(five)
    assert five[73:78] == "     " and five[78] == "3" and five[79] == "1"
    assert parse_thermo_file(_thermo_text(five, *_coefficient_lines()))["X"].t_common == 1385.0


def test_a_digit_after_a_number_that_touches_column_76_is_refused_not_read_as_the_end_of_it():
    # `  1000.000` fills columns 66-75 and a 5 sits in column 76: the 5 may be the end of the number.
    line = (_first_line("X", temps="   300.000  3000.000")[:65] + "  1000.000" + "5").ljust(79) + "1"
    assert line[65:76] == "  1000.0005"
    _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "'X'", "columns 76-79")


def test_a_common_temperature_that_runs_into_column_74_before_a_fifth_element_is_refused():
    # Columns 66-74 hold 1000.0000 and an element starts in column 75: the temperature field of that
    # layout ends in column 73.
    line = (_first_line("X", temps="   300.000  3000.000")[:65] + "1000.0000" + "N  1").ljust(79) + "1"
    assert line[65:74] == "1000.0000" and line[73:78] == "0N  1"
    message = _unreadable(_thermo_text(line, *_coefficient_lines()), "Thermo section line 3", "'X'")
    assert "ends in column 73" in message
    clean = (_first_line("X", temps="   300.000  3000.000")[:65] + " 1000.00" + "N  12").ljust(79) + "1"
    assert parse_thermo_file(_thermo_text(clean, *_coefficient_lines()))["X"].t_common == 1000.0


# --- a stray line at the last position of an indexed card --------------------------------------


def test_an_extra_line_before_line_4_of_an_indexed_card_is_reported_as_an_extra_line_of_that_card():
    card = list(_HE_CARD)
    # Five numbers in their fields and no index: taken for line 4, its fifth number ignored.
    card.insert(3, "".join(f"{v:15.8E}" for v in (1.0, 2.0, 3.0, 4.0, 5.0)))
    message = _unreadable(_thermo_text(*card), "Thermo section line 7", "card index 4", "'He'", "starts on line 3", "extra line")
    assert "line 6" in message
    assert "is not the first line of a NASA-7 card" not in message


def test_an_extra_line_in_a_card_with_no_indices_is_reported_as_a_possible_extra_or_missing_line():
    bare = [line[:79].rstrip() for line in _HE_CARD]
    message = _unreadable(
        _thermo_text(*bare, *_HE_CARD[1:]), "Thermo section line 7", "card index 2", "'He'", "starts on line 3"
    )
    assert "no card indices" in message and "extra or missing line" in message


def test_a_card_line_with_an_index_where_a_card_starts_names_both_possible_causes_when_the_card_before_is_indexed():
    message = _unreadable(
        _thermo_text(*_HE_CARD, *_HE_CARD[1:]), "Thermo section line 7", "card index 2", "'He'", "starts on line 3"
    )
    assert "extra line" in message and "first line of the next card is missing" in message


def test_a_complete_card_with_one_unindexed_line_followed_by_a_card_that_lost_its_first_line_does_not_blame_the_card():
    # AAA is four lines, its line 3 (file line 5) carries no card index; the next card is BBB whose
    # first line is missing, so its line 2 stands where a card starts.
    aaa = [_HE_CARD[0].replace("He  ", "AAA ", 1), _HE_CARD[1], _HE_CARD[2][:79].rstrip(), _HE_CARD[3]]
    message = _unreadable(
        _thermo_text(*aaa, *_HE_CARD[1:]), "Thermo section line 7", "card index 2", "'AAA'", "starts on line 3"
    )
    assert "AAA' has an extra line" not in message
    assert "may have an extra line" in message and "its card line 3, line 5," in message
    assert "the first line of the next card is missing" in message


def test_a_line_with_a_card_index_where_a_card_starts_that_is_not_all_numbers_is_not_a_stray_coefficient_line():
    text = " 1.0 2.0 3.0 4.0 x.5".ljust(79) + "2"
    message = _unreadable(_thermo_text(*_HE_CARD, text, *_HE_CARD[1:]), "Thermo section line 7")
    assert "is not the first line of a NASA-7 card" in message
    assert "carries card index" not in message


# --- glued numbers on a line that is not fixed-width -----------------------------------------------


def test_a_line_shifted_one_column_with_glued_negatives_is_a_coefficient_line_with_unreadable_fields_not_a_stray_line():
    line = (" " + "".join(f"{v:15.8E}" for v in (1.0, -2.0, 3.0, -4.0))).ljust(79) + "4"
    assert "E+00-2.00000000E+00" in line
    message = _unreadable(
        _thermo_text(_first_line("X"), *_lines_with(line_4=line)), "Thermo section line 6", "'X'", "card line 4"
    )
    assert "is not a coefficient line" not in message and "interrupts" not in message


# --- duplicate cards: phase letters, and the line a message names -------------------------------


def test_duplicate_cards_whose_phase_letters_differ_only_in_case_are_the_same_card():
    other = [_HE_CARD[0].replace("G   200", "g   200"), *_HE_CARD[1:]]
    assert other[0] != _HE_CARD[0]
    thermo = parse_thermo_file(_thermo_text(*_HE_CARD, *other))
    assert list(thermo) == ["He"] and thermo["He"].line_no == 3


def test_a_g_card_and_an_otherwise_identical_blank_phase_card_are_the_same_card():
    """The payload maps both to gas, so neither order is a difference."""
    blank = [_HE_CARD[0].replace("G   200", "    200"), *_HE_CARD[1:]]
    assert blank[0] != _HE_CARD[0] and "G" not in blank[0][44:45]
    for first, second in ((_HE_CARD, blank), (blank, _HE_CARD)):
        thermo = parse_thermo_file(_thermo_text(*first, *second))
        assert list(thermo) == ["He"] and thermo["He"].line_no == 3


def test_a_g_card_and_a_liquid_card_of_one_species_are_still_refused():
    liquid = [_HE_CARD[0].replace("G   200", "L   200"), *_HE_CARD[1:]]
    message = _unreadable(
        _thermo_text(*_HE_CARD, *liquid), "'He'", "differs from the card for 'He' on line 3"
    )
    assert "phase: 'G' on line 3, 'L' on line 7" in message


def test_a_blank_phase_card_and_a_liquid_card_of_one_species_are_still_refused():
    blank = [_HE_CARD[0].replace("G   200", "    200"), *_HE_CARD[1:]]
    liquid = [_HE_CARD[0].replace("G   200", "L   200"), *_HE_CARD[1:]]
    message = _unreadable(_thermo_text(*blank, *liquid), "'He'", "differs from the card for 'He' on line 3")
    assert "phase: '' on line 3, 'L' on line 7" in message


def test_a_differing_card_after_several_identical_ones_names_the_first_cards_line():
    other = _changed_he("9.28724000E-01", "9.28724001E-01")
    text = _thermo_text(*_HE_CARD, *_HE_CARD, *_HE_CARD, *other)
    _unreadable(text, "Thermo section line 15", "'He'", "differs from the card for 'He' on line 3")


# --- which lines are the header of a SITE or BULK section --------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Site mechanism for H2",
        "Bulk gas mechanism",
        "SITE mechanism for H2 on Pt",
        "bulk: gas phase",
        "Site-specific data",
        "Site(6) is a surface site",
        "SITES of the reaction",
        "BULKY species ahead",
    ],
)
def test_a_title_line_outside_any_section_that_starts_with_site_or_bulk_is_ignored_as_before(title):
    text = title + "\n" + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


@pytest.mark.parametrize(
    "header",
    [
        "SITE",
        "Site",
        "bulk",
        "BULK  ! the bulk phase",
        "SITE/SURF0/",
        "SITE/PT_SURFACE/    SDEN/2.72E-9/",
        "site/Pt/sden/2.72e-9/",
        "SITE /SURF0/",
        "SITE       SDEN/2.72E-9/",
        "SITE   SDEN/2.4830E-09/ ! mol/cm^2",
        "Site\tSDEN/2.72E-9/",
        "BULK/PT_BULK/ DENSITY/2.0/",
        "BULK /PT_BULK/",
        "Bulk SDEN/1/",
    ],
)
def test_a_header_form_outside_any_section_is_refused(header):
    text = header + "\n    X(1)\nEND\n" + _GAS_HEAD
    _surface_refused(text, "Line 1", "section of a surface mechanism")


def test_a_title_line_before_a_site_header_is_ignored_and_the_header_is_refused_at_its_line():
    text = "Site mechanism for H2\nSITE/SURF0/ SDEN/2.4830E-09/\n"
    _surface_refused(text, "Line 2", "SITE section")


@pytest.mark.parametrize(
    "header, keyword",
    [
        ("SITE/PT/SDEN/2.7E-9/", "SITE"),
        ("SITE/PT_SURFACE/", "SITE"),
        ("BULK /PT_BULK/ DENSITY/2.0/", "BULK"),
        ("bulk/pt_bulk/", "BULK"),
        ("SITE   SDEN/2.4830E-09/", "SITE"),
        ("SITE /SURF0/", "SITE"),
        ("site   sden/2.4830e-09/", "SITE"),
        ("Site\tsDen/2.4830e-09/", "SITE"),
        ("SITE/SURF0/SDEN/2.4830E-09/ ! mol/cm^2", "SITE"),
    ],
)
@pytest.mark.parametrize("section", ["SPECIES", "ELEMENTS", "THERMO ALL", "REACTIONS"])
def test_a_header_inside_a_section_with_no_end_is_refused_in_every_form(section, header, keyword):
    text = section + "\nH2\n" + header + "\n    X(1)\nEND\n"
    message = _surface_refused(text, "Line 3", f"starts a {keyword} section of a surface mechanism")
    assert message.startswith("Line 3:")


@pytest.mark.parametrize("density", ["SDEN/2.7E-9/", "sden/2.7e-9/", "Sden /2.7e-9/", "x/SDEN/2.7E-9/"])
def test_a_site_density_anywhere_on_a_line_that_starts_with_the_keyword_makes_it_a_header_in_any_case(density):
    # Not a form with `/name/` right after the keyword: only the site density marks this line.
    _surface_refused("SPECIES\nH2\nSITE  PT  " + density + "\nEND\n", "Line 3", "SITE section")


def test_a_word_that_merely_starts_with_sden_is_not_a_site_density():
    mech = parse_mechanism("SPECIES\nH2\nSITE SDENSITY SDEN2\nO2\nEND\n")
    assert mech.species_names == ["H2", "SITE", "SDENSITY", "SDEN2", "O2"]


@pytest.mark.parametrize("name", ["SITE", "BULK", "site", "Bulk"])
def test_a_bare_site_or_bulk_alone_on_a_line_inside_a_species_section_is_a_species(name):
    text = f"SPECIES\nH2\n{name}\nO2\nEND\n"
    assert parse_mechanism(text).species_names == ["H2", name, "O2"]


@pytest.mark.parametrize(
    "line, expected",
    [
        ("SITE/2.0/", {"SITE": 2.0}),
        ("BULK/3.5/ H2O/6.0/", {"BULK": 3.5, "H2O": 6.0}),
        ("site/2/", {"site": 2.0}),
        ("SITE /2.0/ BULK /3.0/", {"SITE": 2.0, "BULK": 3.0}),
        ("SITE/2.0/ O2/6.0/ OH/.7", {"SITE": 2.0, "O2": 6.0, "OH": 0.7}),
    ],
)
def test_a_name_and_number_line_inside_the_reactions_section_stays_an_efficiency_list(line, expected):
    text = "SPECIES\nH\nH2\nSITE\nBULK\nsite\nO2\nOH\nH2O\nEND\nREACTIONS\nH + H + M = H2 + M 1.0E10 0.0 0.0\n" + line + "\nEND\n"
    assert parse_mechanism(text).reactions[0].efficiencies == expected


def test_a_site_header_with_a_name_inside_the_reactions_section_is_not_an_efficiency_list():
    text = "SPECIES\nH\nH2\nEND\nREACTIONS\nH + H + M = H2 + M 1.0E10 0.0 0.0\nSITE/PT_SURFACE/\n"
    _surface_refused(text, "Line 7", "SITE section")


@pytest.mark.parametrize(
    "line",
    ["STICK/2.0/ O2/6.0/ OH/.7", "COV/2.0/", "COV/2.0/ H2O/6.0/", "MWON/2/", "mwoff/1.5/", "STICK / 2.0 /"],
)
def test_an_efficiency_list_for_a_species_named_like_a_surface_keyword_is_read_as_the_parser_reads_it(line):
    text = "SPECIES\nH\nH2\nSTICK\nCOV\nMWON\nMWOFF\nmwoff\nO2\nOH\nH2O\nEND\nREACTIONS\nH + H + M = H2 + M 1.0E10 0.0 0.0\n" + line + "\nEND\n"
    assert parse_mechanism(text).reactions[0].efficiencies


@pytest.mark.parametrize(
    "line, keyword",
    [
        ("COV/H/", "COV"),
        ("STICK/H2O/ O2/6.0/", "STICK"),
        ("COV/H_Pt 0.0 0.0 -6000.0/", "COV"),
        ("COV / O*(11) 0 0 -57.500 /", "COV"),
        ("STICK", "STICK"),
        ("MWON", "MWON"),
    ],
)
def test_a_surface_keyword_whose_value_is_not_a_number_is_a_surface_line(line, keyword):
    text = _SURFACE_REACTIONS + line + "\nEND\n"
    _surface_refused(text, f"{keyword} is a surface-reaction keyword")


def test_the_first_difference_of_two_cards_ignores_a_phase_letter_that_differs_only_in_case():
    other = _changed_he("9.28724000E-01", "9.28724001E-01")
    other[0] = other[0].replace("G   200", "g   200")
    assert other[0] != _HE_CARD[0]
    message = _unreadable(_thermo_text(*_HE_CARD, *other), "'He'", "differs from the card for 'He' on line 3")
    assert "coefficient 7 of the high-temperature range" in message
    assert "phase" not in message


# --- a header names its section between slashes; the density is a word of its own -------------------


@pytest.mark.parametrize("title", ["Bulk/gas mechanism", "Site/Pt data for H2", "BULK/gas", "site/pt"])
def test_a_title_line_with_a_slash_but_no_closing_slash_is_not_a_header_outside_a_section(title):
    text = title + "\n" + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


@pytest.mark.parametrize("header", ["SITE/PT/", "BULK/PT_BULK/", "bulk/b/ extra words", "SITE/PT_SURFACE/ SDEN/2.5E-9/"])
def test_a_keyword_followed_directly_by_a_name_between_slashes_is_a_header_outside_a_section(header):
    _surface_refused(header + "\n" + _GAS_HEAD, "Line 1", "section of a surface mechanism")


@pytest.mark.parametrize("line", ["SITE SITE-SDEN", "SITE X.SDEN", "SITE PT(SDEN", "SITE PT  (SDEN/2.7E-9/)", "SITE PT-SDEN/1/"])
def test_a_site_density_word_must_follow_the_start_a_blank_or_a_slash_to_count(line):
    # `SDEN` after `-`, `(` or `.` is part of another word: the line is species names, not a header.
    mech = parse_mechanism("SPECIES\nH2\n" + line + "\nO2\nEND\n")
    assert mech.species_names[0] == "H2" and mech.species_names[-1] == "O2" and "SITE" in mech.species_names


@pytest.mark.parametrize("line", ["SITE PT SDEN/2.7E-9/", "SITE PT/SDEN/2.7E-9/", "SITE PT /SDEN/2.7E-9/", "SITE sden/2.7E-9/"])
def test_a_site_density_word_after_a_blank_or_a_slash_makes_the_line_a_header(line):
    _surface_refused("SPECIES\nH2\n" + line + "\nEND\n", "Line 3", "SITE section")


_REACTIONS_SO_FAR = "SPECIES\nH\nH2\nAR\nEND\nREACTIONS\nH + H + M = H2 + M 1.0E10 0.0 0.0\n"


@pytest.mark.parametrize(
    "line, token",
    [
        ("SITE/1.0/ AR/0.7e/", "'0.7e'"),
        ("BULK/3.5/ AR/1.0.0/", "'1.0.0'"),
        ("SITE/1e+/", "'1e+'"),
    ],
)
def test_a_malformed_efficiency_list_that_starts_with_a_surface_word_is_reported_as_an_efficiency_error(line, token):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_REACTIONS_SO_FAR + line + "\nEND\n")
    message = str(exc.value)
    assert token in message and "is not a number" in message and "Reaction section line 8" in message
    assert "starts a" not in message and _SURFACE_REFUSAL not in message


@pytest.mark.parametrize("line", ["SITE/PT/SDEN/2.7E-9/", "SITE/PT_SURFACE/", "BULK/PT_BULK/ DENSITY/2.0/", "SITE/PT_SURFACE/ SDEN/2.5E-9/"])
def test_a_header_inside_the_reactions_section_is_still_a_header_where_the_line_is_not_an_efficiency_list(line):
    _surface_refused(_REACTIONS_SO_FAR + line + "\nEND\n", "Line 8", "section of a surface mechanism")


def test_a_site_density_before_any_section_is_a_header_in_lower_case_too():
    _surface_refused("site sden/1e-9/\n" + _GAS_HEAD, "Line 1", "SITE section")
    _surface_refused("bulk   Sden/1e-9/\n" + _GAS_HEAD, "Line 1", "BULK section")


def test_an_efficiency_shaped_line_is_a_header_inside_a_species_section_that_has_no_end():
    # The exemption for an efficiency list holds in the REACTIONS section only: in a SPECIES section
    # `SITE/2.0/` is a `/name/` group after the keyword, so it is read as a header and refused.
    _surface_refused("SPECIES\nH2\nSITE/2.0/\nO2\nEND\n", "Line 3", "SITE section")
    _surface_refused("THERMO ALL\nSITE/2.0/ AR/0.7/\nEND\n", "Line 2", "SITE section")


def test_a_thermo_file_is_not_checked_for_surface_headers():
    # A card named SITE whose name field carries the word SDEN, as a header would: with no sections
    # to open, parse_thermo_file reads it as a card.
    card = [_first_line(name="SITE SDEN note"), *_coefficient_lines()]
    assert card[0].upper().startswith("SITE SDEN")
    thermo = parse_thermo_file("\n".join(card) + "\n")
    assert list(thermo) == ["SITE"] and thermo["SITE"].composition == {"H": 2}


# --- species names that contain a plus sign (ions) -----------------------------------------------


def _ion_terms(species, equation):
    """The one reaction of ``equation`` over the SPECIES list ``species``, so a test can read its flags too."""
    text = f"SPECIES\n{species}\nEND\nREACTIONS\n{equation}  1.0 0.0 0.0\nEND\n"
    return parse_mechanism(text).reactions[0]


@pytest.mark.parametrize("equation", ["CH+ + O = HCO+ + E", "CH++O=HCO++E", "CH+ +O=HCO+ +E"])
def test_a_declared_ion_name_that_ends_in_a_plus_is_one_species(equation):
    reactants, products = _terms("CH CH+ O HCO HCO+ E", equation)
    assert reactants == [(1, "CH+"), (1, "O")]
    assert products == [(1, "HCO+"), (1, "E")]


def test_a_plus_between_declared_names_is_a_separator_when_the_ion_reading_does_not_fit():
    reactants, products = _terms("A A+ B", "A++B=A+B")
    assert reactants == [(1, "A+"), (1, "B")]
    assert products == [(1, "A"), (1, "B")]


def test_a_coefficient_before_an_ion_name_is_read():
    reactants, products = _terms("A A+ B", "2A+ + B => A+ + A+ + B")
    assert reactants == [(2, "A+"), (1, "B")]
    assert products == [(1, "A+"), (1, "A+"), (1, "B")]


def test_a_third_body_beside_an_ion_is_still_a_third_body():
    rxn = _ion_terms("A A+ E", "A+ + M = A + E + M")
    assert rxn.is_third_body and not rxn.is_falloff
    assert rxn.reactants == [(1, "A+")]
    assert rxn.products == [(1, "A"), (1, "E")]


def test_a_falloff_collider_after_an_ion_is_removed_before_the_side_is_read():
    rxn = _ion_terms("A A+ B", "A+(+M)<=>B(+M)")
    assert rxn.is_falloff and rxn.falloff_collider == "M"
    assert rxn.reactants == [(1, "A+")] and rxn.products == [(1, "B")]


def test_a_falloff_collider_may_be_an_ion():
    rxn = _ion_terms("A B C H3O+", "A + B (+H3O+) <=> C (+H3O+)")
    assert rxn.is_falloff and rxn.falloff_collider == "H3O+"
    assert rxn.reactants == [(1, "A"), (1, "B")] and rxn.products == [(1, "C")]


def test_two_falloff_colliders_are_not_run_together_by_a_trailing_plus():
    rxn = _ion_terms("A B C", "A (+M) + B <=> C (+M)")
    assert rxn.falloff_collider == "M" and rxn.reactants == [(1, "A"), (1, "B")]
    rxn = _ion_terms("A B C", "A(+M)+B<=>C(+M)")
    assert rxn.falloff_collider == "M" and rxn.reactants == [(1, "A"), (1, "B")]


@pytest.mark.parametrize("arrow", ["=", "<=>", "=>"])
def test_an_arrow_written_right_after_an_ion_name_leaves_the_name_whole(arrow):
    reactants, products = _terms("A A+ B", f"A+{arrow}B")
    assert reactants == [(1, "A+")] and products == [(1, "B")]


def _ion_refused(species, equation):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        _terms(species, equation)
    message = str(exc.value)
    assert message.isascii()
    return message


@pytest.mark.parametrize(
    "species, equation, side, readings",
    [
        ("A A+ B +B", "A++B=>A", "'A++B'", "('A+' + 'B'; 'A' + '+B')"),
        ("A B A+B", "A+B=>A", "'A+B'", "('A' + 'B'; 'A+B')"),
    ],
)
def test_a_side_that_reads_two_ways_as_declared_species_is_refused(species, equation, side, readings):
    message = _ion_refused(species, equation)
    assert message.startswith("Reaction section line 5: the side " + side + " can be read in more than one way")
    assert readings in message
    assert "the file does not say which is meant" in message
    assert f"-- {ascii(equation + '  1.0 0.0 0.0')}" in message


@pytest.mark.parametrize(
    "species, equation",
    [
        ("CH O HCO E", "CH+ + O = HCO + E"),
        ("E AR", "AR+ + E => AR"),
        ("A B", "A + + B => A"),
        ("A B", "+A => B"),
        ("A B", "A + => B"),
        ("A B", "A + B + => A"),
        ("A B", "A + B + <=> A"),
        ("A B", "A + B +(+M) <=> A"),
        ("A B", "+A + B => A"),
        ("A B", "A++B => A"),
    ],
)
def test_a_plus_with_no_species_beside_it_is_refused_not_dropped(species, equation):
    message = _ion_refused(species, equation)
    assert message.startswith("Reaction section line 5:")
    assert "must be declared in SPECIES" in message and "ends in '+'" in message
    assert f"-- {ascii(equation + '  1.0 0.0 0.0')}" in message


def test_an_ambiguous_term_is_never_given_up_for_another_reading_of_the_side():
    # `2 C+` is 2 x `C+` or the species `2C+`; the reading 2 x `C` + `+B` must not win because of it.
    message = _ion_refused("C C+ 2C+ +B B", "2 C++B => B")
    assert message.startswith("Reaction section line 5:")
    assert "the term '2 C+' reads as 2 x 'C+'" in message and "does not say which is meant" in message
    assert "can be read in more than one way" not in message


def test_an_ambiguous_term_with_no_other_term_is_refused_as_ambiguous_not_as_an_empty_term():
    for equation in ("2 C+ => B", "2 C+ + B => B"):
        message = _ion_refused("C C+ 2C+ B", equation)
        assert "the term '2 C+' reads as 2 x 'C+'" in message, message
        assert "must be declared in SPECIES" not in message


def test_a_decimal_coefficient_beside_an_ion_is_reported_as_a_decimal_coefficient():
    message = _ion_refused("A+ B", "0.5A++B => B")
    assert message.startswith("Reaction section line 5:")
    assert "the term '0.5A' starts with a decimal number" in message
    assert "must be declared in SPECIES" not in message


def test_a_side_with_no_reading_as_declared_species_and_a_stray_plus_says_so_in_one_line():
    message = _ion_refused("A+ B", "X++B => B")
    assert message.startswith("Reaction section line 5: no reading of the side 'X++B' uses only declared species")
    assert "a species whose name ends in '+' must be declared in SPECIES" in message
    assert message.isascii() and "\n" not in message
    assert "(not declared: 'X+')" in message
    assert "no name beside it" not in message


@pytest.mark.parametrize(
    "equation, undeclared",
    [
        # A coefficient is dropped only when a blank separates it from the name.
        ("2 X++B => B", "'X+'"),
        ("02 X++B => B", "'X+'"),
        ("B+2 X++B => B", "'X+'"),
        ("2 X++2 Y++B => B", "'X+', 'Y+'"),
        ("3 Y+B+ => B", "'Y', 'B+'"),
        # Digits written against the name are part of it, as in a species such as 13C4H6.
        ("2X++B => B", "'2X+'"),
        ("13C4H6+Q+ => B", "'13C4H6', 'Q+'"),
        ("2-C4H9+Q+ => B", "'2-C4H9', 'Q+'"),
        ("1C4H8+Q+ => B", "'1C4H8', 'Q+'"),
        ("3-ONE+ +A => B", "'3-ONE+', 'A'"),
    ],
)
def test_an_undeclared_name_is_named_without_a_coefficient_a_blank_separates(equation, undeclared):
    message = _ion_refused("A+ B", equation)
    head = message.split(" -- ")[0]
    assert f"(not declared: {undeclared})" in head, message


@pytest.mark.parametrize(
    "equation, fragment",
    [
        ("2Y+++B => B", "two in a row after '2Y+'"),
        ("2 Y+++B => B", "two in a row after 'Y+'"),
        ("13C4H6 + + B => B", "two in a row after '13C4H6'"),
        ("2 Z + + B => B", "two in a row after 'Z'"),
    ],
)
def test_the_two_in_a_row_fragment_names_the_item_as_the_not_declared_list_does(equation, fragment):
    message = _ion_refused("A+ B", equation)
    assert fragment in message.split(" -- ")[0], message


@pytest.mark.parametrize(
    "species, equation, named, not_named",
    [
        # A trailing `+` after a declared ion: the problem is the `+`, not a fragment of the ion.
        ("A+ B", "A+ + => B", ["at the end of the side"], ["not declared", "'A'"]),
        ("A+ B", "+ A+ => B", ["at the start of the side"], ["not declared", "'A'"]),
        ("AB+ C D", "AB+ + + C => D", ["two in a row after 'AB+'"], ["not declared", "'AB'", "'C'"]),
        # `X+` is the undeclared name, written with its trailing `+`; `A+` is declared and whole.
        ("A+ B", "X+ + A+ => B", ["(not declared: 'X+')"], ["'X'", "'A'", "no name beside it"]),
        ("A+ B", "UNDECL + + A+ => B", ["(not declared: 'UNDECL'", "two in a row after 'UNDECL'"], ["'UNDECL+'", "'A'"]),
        ("A B", "A+ => B", ["(not declared: 'A+')"], ["'A'"]),
    ],
)
def test_the_no_reading_message_names_what_is_wrong_and_no_fragment_of_a_declared_ion(species, equation, named, not_named):
    message = _ion_refused(species, equation)
    assert message.startswith("Reaction section line 5: no reading of the side")
    assert "must be declared in SPECIES" in message and "\n" not in message
    for text in named:
        assert text in message, (text, message)
    # The line echoed after `--` may hold anything; look at the part before it.
    head = message.split(" -- ")[0]
    for text in not_named:
        assert text not in head, (text, message)


@pytest.mark.parametrize(
    "equation, name",
    [("UNDECL + A+ => B", "UNDECL"), ("A+ + UNDECL => B", "UNDECL"), ("A++X => B", "X")],
)
def test_an_undeclared_name_beside_a_declared_ion_is_refused_as_an_undeclared_name(equation, name):
    # The only obstacle is the undeclared name; it is no longer passed on to the identity stage.
    message = _ion_refused("A+ B", equation)
    assert message.startswith("Reaction section line 5:")
    assert f"{ascii(name)}" in message.split(" -- ")[0] and "not declared" in message


def test_a_stray_plus_beside_an_undeclared_name_is_refused_naming_the_undeclared_name():
    message = _ion_refused("A+ B", "UNDECL + + A+ => B")
    assert message.startswith("Reaction section line 5: no reading of the side 'UNDECL + + A+' uses only declared")
    assert "(not declared: 'UNDECL'" in message and "must be declared in SPECIES" in message


def test_an_ambiguous_term_that_no_reading_of_the_side_uses_does_not_refuse_the_side():
    # `2 C` is ambiguous (2 x C or the species 2C) but the side has no reading that contains it.
    reactants, products = _terms("C C+ 2C B", "2 C+ + B = C + B")
    assert reactants == [(2, "C+"), (1, "B")] and products == [(1, "C"), (1, "B")]
    reactants, products = _terms("CH2 3CH2 CH2+ E", "3 CH2+ + E = CH2 + E")
    assert reactants == [(3, "CH2+"), (1, "E")] and products == [(1, "CH2"), (1, "E")]


@pytest.mark.parametrize("equation", ["2 C + A+ + B => B", "A+ + 2 C => B"])
def test_an_ambiguous_term_that_the_one_reading_of_the_side_uses_is_refused_as_ambiguous(equation):
    message = _ion_refused("C 2C A+ B", equation)
    assert message.startswith("Reaction section line 5:")
    assert "the term '2 C' reads as 2 x 'C'" in message and "does not say which is meant" in message


@pytest.mark.parametrize(
    "species, equation, fragment",
    [
        ("C4H8 1C4H8 2C4H8 X", "2 C4H8 => X", "the term '2 C4H8' reads as 2 x 'C4H8'"),
        ("CH2 2CH2 X", "2 CH2 => X", "the term '2 CH2' reads as 2 x 'CH2'"),
    ],
)
@pytest.mark.parametrize("ion", ["", " H3O+"])
def test_the_spaced_coefficient_ambiguity_reads_the_same_with_or_without_an_ion_declared(species, equation, fragment, ion):
    message = _ion_refused(species + ion, equation)
    assert fragment in message and message.startswith("Reaction section line 5: the term")


@pytest.mark.parametrize(
    "species, equation, reactants, products",
    [
        ("OH H2O2 H3O+", "2 OH + M = H2O2 + M", [(2, "OH")], [(1, "H2O2")]),
        ("CH3 C2H6 H3O+", "2 CH3 (+M) = C2H6 (+M)", [(2, "CH3")], [(1, "C2H6")]),
        ("H O2 HO2 H3O+", "H + 2 O2 = 2 HO2", [(1, "H"), (2, "O2")], [(2, "HO2")]),
        ("A+ B C", "2 A+ + B = C", [(2, "A+"), (1, "B")], [(1, "C")]),
        ("A+ B C", "A+ + 2 B = C", [(1, "A+"), (2, "B")], [(1, "C")]),
        ("E AR AR+", "2 E + AR+ = AR", [(2, "E"), (1, "AR+")], [(1, "AR")]),
        ("CH2+ E CH2", "2 CH2+ + E = CH2 + E", [(2, "CH2+"), (1, "E")], [(1, "CH2"), (1, "E")]),
    ],
)
def test_coefficients_beside_ions_and_third_bodies_are_read_as_before(species, equation, reactants, products):
    rxn = _ion_terms(species, equation)
    assert rxn.reactants == reactants and rxn.products == products


def test_an_undeclared_name_beside_a_plus_is_refused_when_no_term_is_empty():
    assert _terms("H2 X", "H2+X=>H2") == ([(1, "H2"), (1, "X")], [(1, "H2")])  # X is declared here
    message = _ion_refused("H2 A+", "H2+X=>H2")
    assert message.startswith("Reaction section line 5: 'X' is not declared in the SPECIES section; ")


@pytest.mark.parametrize("extra", ["", " S0+"])
def test_a_side_with_hundreds_of_plus_signs_is_read_fast(extra):
    import time

    names = [f"S{i}" for i in range(301)]
    equation = "+".join(names) + "=>S0"
    start = time.perf_counter()
    reactants, _ = _terms(" ".join(names) + extra, equation)
    assert time.perf_counter() - start < 2.0
    assert [name for _, name in reactants] == names


def test_a_coefficient_of_zero_before_an_ion_is_still_refused():
    message = _ion_refused("A A+ B", "0A+ + B => A")
    assert "stoichiometric coefficient of 0" in message


# --- a SITE or BULK header outside any section that names no section ------------------------------


@pytest.mark.parametrize(
    "header, tail, keyword",
    [
        ("BULK C(D)/3.52/", "", "BULK"),
        ("bulk c(d)/3.52/", "", "BULK"),
        ("BULK  C(D) /3.52/", "", "BULK"),
        ("BULK SI(D) END", "", "BULK"),
        ("BULK C(D) SI(D)", "END\n", "BULK"),
        ("BULK C(D) SI(D)", "\n  \n! a comment\nEND ! done\n", "BULK"),
        ("SITE PT(S)/1/ H(S)", "", "SITE"),
        ("SITE PT(S) H(S)", "END\n", "SITE"),
        ("site pt(s) h(s)", "end\n", "SITE"),
        ("SITE PT(S) H(S) SDEN/2.7E-9/", "", "SITE"),
        ("SITE PT(S) H(S) SDEN/2.7D-9/ BULK2/ 1e3 /", "", "SITE"),
        ("SITE END", "", "SITE"),
    ],
)
def test_a_site_or_bulk_header_that_names_no_section_is_refused_outside_any_section(header, tail, keyword):
    text = "Surface mechanism\n" + header + "\n" + tail + _GAS_HEAD
    message = _surface_refused(text, "Line 2", f"starts a {keyword} section of a surface mechanism")
    assert message.startswith("Line 2:")


@pytest.mark.parametrize(
    "title",
    [
        "Site mechanism for Pt/Rh/Al2O3",
        "Bulk gas mechanism",
        "BULK C(D) SI(D)",
        "SITE PT(S) H(S)",
        "site pt(s) h(s) ! an END in a comment",
    ],
)
@pytest.mark.parametrize("between", ["", "\n  \n", "! a note\n"])
def test_a_title_that_starts_with_site_or_bulk_stays_ignored_when_no_end_comes_next(title, between):
    text = title + "\n" + between + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


def test_a_title_with_a_number_between_slashes_is_a_header_whatever_follows():
    _surface_refused("Site density /2.5/ mol\n" + _GAS_HEAD, "Line 1", "SITE section")


@pytest.mark.parametrize("header", ["BULK 2C(D)/3.52/", "SITE 2PT(S)/1/", "SITE _PT(S)/1/", "bulk 2c(d) /3.52/"])
def test_a_header_whose_name_starts_with_a_digit_or_underscore_is_refused_with_no_end_after_it(header):
    _surface_refused(header + "\n" + _GAS_HEAD, "Line 1", "section of a surface mechanism")


@pytest.mark.parametrize("title", ["Bulk 3/4 scale", "site 3/4/5 mm", "Site 2.5/3/ data"])
def test_a_title_with_a_fraction_or_a_number_before_the_slash_group_is_ignored(title):
    text = title + "\n" + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


def test_a_slash_group_glued_to_the_one_before_it_does_not_count_as_following_a_name():
    # `/2/` follows `a/1`, a token with a slash in it: only the first group, `/1/`, follows a name.
    _surface_refused("Site a/1/ data\n" + _GAS_HEAD, "Line 1")
    mech = parse_mechanism("Site 1/a/2/ data\n" + _GAS_HEAD)
    assert mech.species_names == ["H2", "O2"]


@pytest.mark.parametrize(
    "title",
    ["site measurements 1/2/2020", "Site data of 12/31/2019 and 1/1/2020", "SITE 3/4/5", "Bulk values 1.5/2.5/"],
)
def test_a_title_whose_slash_group_follows_a_number_not_a_name_is_ignored(title):
    text = title + "\n" + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


@pytest.mark.parametrize(
    "title, keyword",
    [
        ("BULK MODULUS /1.0/", "BULK"),
        ("Site of combustion END", "SITE"),
        ("Bulk flow reactor data", "BULK"),
    ],
)
def test_a_comment_less_title_that_looks_like_a_header_is_refused_and_a_comment_mark_avoids_it(title, keyword):
    # Pinned: such a title is read as a surface header. Putting a `!` in front of it avoids that.
    ends = "END\n" if title == "Bulk flow reactor data" else ""
    _surface_refused(title + "\n" + ends + _GAS_HEAD, "Line 1", f"starts a {keyword} section")
    mech = parse_mechanism("! " + title + "\n" + ends + _GAS_HEAD)
    assert mech.species_names == ["H2", "O2"]


def test_a_title_with_a_name_and_no_number_between_slashes_followed_by_elements_is_ignored():
    text = "Site mechanism for Pt/Rh/Al2O3\n" + _GAS_HEAD + "REACTIONS\nH2 + O2 = H2 + O2 1.0E10 0.0 0.0\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["H2", "O2"] and len(mech.reactions) == 1


def test_a_site_or_bulk_line_inside_a_section_keeps_the_rule_it_had():
    # Inside a section the keyword with a name, a density or nothing else is read as before.
    mech = parse_mechanism("SPECIES\nH2\nSITE PT-SDEN/1/\nO2\nEND\n")
    assert "SITE" in mech.species_names and "PT-SDEN/1/" in mech.species_names
    mech = parse_mechanism("SPECIES\nH2\nBULK C(D)\nO2\nEND\n")
    assert mech.species_names == ["H2", "BULK", "C(D)", "O2"]


# --- Chebyshev blocks: every line and the whole block must say what they hold -------------------------

# The reaction is on line 5; the lines of a block start on line 6.
_CHEB_RATE = "A <=> B  1.0 0.0 0.0"
_T = "TCHEB/300 2500/"
_P = "PCHEB/0.01 100/"


def _cheb_text(*lines, tail=""):
    return "SPECIES\nA B\nEND\nREACTIONS\n" + _CHEB_RATE + "\n" + "\n".join(lines) + "\n" + tail + "END\n"


def _cheb(*lines):
    return parse_mechanism(_cheb_text(*lines)).reactions[0].chebyshev


def _cheb_refused(*lines, tail=""):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_cheb_text(*lines, tail=tail))
    message = str(exc.value)
    assert message.isascii(), message
    return message


def test_a_chebyshev_block_with_one_line_per_group_is_read():
    cheb = _cheb(_T, _P, "CHEB/2 3/", "CHEB/1 2 3/", "CHEB/4 5 6/")
    assert (cheb.n_temperature, cheb.n_pressure) == (2, 3)
    assert (cheb.tmin, cheb.tmax, cheb.pmin_atm, cheb.pmax_atm) == (300.0, 2500.0, 0.01, 100.0)
    assert cheb.coefficients == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]


def test_a_chebyshev_header_and_its_coefficients_may_share_a_line():
    cheb = _cheb(_T, _P, "CHEB/2 2 1 2 3 4/")
    assert cheb.coefficients == [[1.0, 2.0], [3.0, 4.0]]


@pytest.mark.parametrize("header", ["CHEB/ 2. 2.0 /", "cheb /2 2/", "CHEB  /  2.0   2  /", "CHEB / 2 +2 /"])
def test_a_chebyshev_order_may_be_written_with_a_point_a_space_or_any_case(header):
    cheb = _cheb(_P, header, "CHEB/1 2 3 4/", _T)
    assert (cheb.n_temperature, cheb.n_pressure) == (2, 2)


def test_the_groups_of_a_chebyshev_block_may_come_in_any_order_and_the_coefficients_may_be_split_anywhere():
    cheb = _cheb("CHEB/2 2 1/", "CHEB/2 3/", "CHEB/4/", _P, _T)
    assert cheb.coefficients == [[1.0, 2.0], [3.0, 4.0]]


def test_two_reactions_each_carry_their_own_chebyshev_block():
    text = (
        "SPECIES\nA B\nEND\nREACTIONS\n"
        + _CHEB_RATE
        + "\n"
        + "\n".join([_T, _P, "CHEB/1 1 5/"])
        + "\nB <=> A  1.0 0.0 0.0\n"
        + "\n".join(["TCHEB/400 800/", _P, "CHEB/1 2 7 8/"])
        + "\nEND\n"
    )
    first, second = parse_mechanism(text).reactions
    assert first.chebyshev.coefficients == [[5.0]] and second.chebyshev.coefficients == [[7.0, 8.0]]
    assert second.chebyshev.tmin == 400.0


@pytest.mark.parametrize(
    "lines, line, fragment",
    [
        ([_T, _P, "CHEB/2.5 2 1 2 3 4/"], 8, "whole number"),
        ([_T, _P, "CHEB/2 2.5 1 2 3 4/"], 8, "whole number"),
        ([_T, _P, "CHEB/2/"], 8, "at least 2 values"),
        ([_T, _P, "CHEB/0 2/"], 8, "whole number"),
        ([_T, _P, "CHEB/2 -1/"], 8, "whole number"),
        ([_T, _P, "CHEB/2 0/"], 8, "whole number"),
        ([_T, _P, "CHEB/2 2"], 8, "must be written"),
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2"], 9, "must be written"),
        ([_T, _P, "CHEB/2 2/ extra"], 8, "must be written"),
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2/ 3"], 9, "must be written"),
        ([_T, _P, "CHEB//"], 8, "no values"),
        ([_T, _P, "CHEB/2 2/", "CHEB/ /"], 9, "no values"),
        ([_T, _P, "CHEB 2 2"], 8, "must be written"),
        ([_T, "CHEB/2 2/ PCHEB/0.01 100/"], 7, "must be written"),
        (["TCHEB/300 2500/ PCHEB/0.01 100/", "CHEB/2 2/"], 6, "must be written"),
        (["TCHEB/300 2500 3000/", _P, "CHEB/2 2/"], 6, "exactly 2 values"),
        (["TCHEB/300/", _P, "CHEB/2 2/"], 6, "exactly 2 values"),
        (["TCHEB//", _P, "CHEB/2 2/"], 6, "no values"),
        ([_T, "PCHEB/0.01 100 5/", "CHEB/2 2/"], 7, "exactly 2 values"),
        (["TCHEB/2500 300/", _P, "CHEB/2 2/"], 6, "0 < min < max"),
        (["TCHEB/300 300/", _P, "CHEB/2 2/"], 6, "0 < min < max"),
        (["TCHEB/0 300/", _P, "CHEB/2 2/"], 6, "0 < min < max"),
        (["TCHEB/-5 300/", _P, "CHEB/2 2/"], 6, "0 < min < max"),
        ([_T, "PCHEB/100 0.01/", "CHEB/2 2/"], 7, "0 < min < max"),
        ([_T, _P, "TCHEB/400 900/", "CHEB/2 2/"], 8, "second TCHEB"),
        ([_T, _P, "PCHEB/1 9/", "CHEB/2 2/"], 8, "second PCHEB"),
        ([_T, _P, "CHEB/2 nan/"], 8, "'nan' is not a number"),
        (["TCHEB/300 nan/", _P, "CHEB/2 2/"], 6, "'nan' is not a number"),
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2 \u00e9/"], 9, "is not a number"),
    ],
)
def test_a_chebyshev_line_that_does_not_say_what_it_holds_is_refused_at_its_line(lines, line, fragment):
    message = _cheb_refused(*lines)
    assert message.startswith(f"Reaction section line {line}:"), message
    assert fragment in message, message


@pytest.mark.parametrize(
    "lines, fragments",
    [
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2/"], ("line 8", "N=2", "M=2", "4 coefficients", "has 2")),
        ([_T, _P, "CHEB/2 2/"], ("line 8", "4 coefficients", "has 0")),
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2 3/", "CHEB/4 5 6/"], ("line 8", "4 coefficients", "has 6")),
        ([_T, _P, "CHEB/2 2 1 2 3 4 5/"], ("line 8", "4 coefficients", "has 5")),
        ([_T, _P, "CHEB/2 2/", "CHEB/1 2 3 4/", "CHEB/9/"], ("line 8", "4 coefficients", "has 5")),
        ([_T, _P], ("TCHEB", "PCHEB", "no CHEB line")),
        ([_T], ("TCHEB", "no CHEB line")),
        ([_P], ("PCHEB", "no CHEB line")),
        (["CHEB/2 2/", "CHEB/1 2 3 4/"], ("line 6", "no TCHEB", "no PCHEB")),
        ([_P, "CHEB/2 2/", "CHEB/1 2 3 4/"], ("line 7", "no TCHEB")),
        ([_T, "CHEB/2 2/", "CHEB/1 2 3 4/"], ("line 7", "no PCHEB")),
    ],
)
def test_a_chebyshev_block_that_does_not_add_up_is_refused_naming_the_reaction_and_the_block(lines, fragments):
    message = _cheb_refused(*lines)
    assert message.startswith("Reaction section line 5:"), message
    for fragment in fragments:
        assert fragment in message, (fragment, message)


def test_a_chebyshev_block_that_does_not_add_up_names_its_own_reaction_when_another_reaction_follows():
    text = (
        "SPECIES\nA B\nEND\nREACTIONS\n"
        + _CHEB_RATE
        + "\n"
        + "\n".join([_T, _P, "CHEB/2 2/", "CHEB/1 2/"])
        + "\nB <=> A  1.0 0.0 0.0\nEND\n"
    )
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    assert str(exc.value).startswith("Reaction section line 5:") and "line 8" in str(exc.value)


def test_a_chebyshev_range_and_order_are_no_longer_filled_in_when_the_file_states_none():
    # The default 300-2500 K and 0.001-100 atm are gone: the block is refused.
    message = _cheb_refused("CHEB/1 1 5/")
    assert "no TCHEB" in message and "no PCHEB" in message


def test_a_chebyshev_message_is_ascii_whatever_the_line_holds():
    message = _cheb_refused(_T, _P, "CHEB/2 2/ \u00e9")
    assert message.startswith("Reaction section line 8:") and "\\xe9" in message


# --- a comment that is wrapped by hand onto lines with no '!' of their own -----------------------------

_WRAP_NOTE = (
    "[thermo_comment_continuation_skipped] Thermo section: {count} line{s} after a '!' comment, with no '!' of {own} own and not the shape of "
    "a card line, {were} read as {a}continuation{s} of the comment and skipped ({where})"
)


def _wrap_note(*numbers):
    many = len(numbers) > 1
    where = ("lines " if many else "line ") + ", ".join(str(n) for n in numbers)
    return _WRAP_NOTE.format(
        count=len(numbers),
        s="s" if many else "",
        own="their" if many else "its",
        a="" if many else "a ",
        were="were" if many else "was",
        where=where,
    )


def _read_wrapped(*lines):
    """``parse_thermo_file`` of a THERMO section made of ``lines`` (the first card line is line 3), with its notes."""
    notes = []
    thermo = parse_thermo_file(_thermo_text(*lines), notes=notes)
    return thermo, notes


def test_a_comment_wrapped_onto_a_line_with_no_comment_mark_is_skipped_and_noted():
    thermo, notes = _read_wrapped("! He from the tables,", "fitted over a wide range of temperatures", *_HE_CARD)
    assert list(thermo) == ["He"] and thermo["He"].line_no == 5
    assert notes == [_wrap_note(4)]


def test_a_chain_of_wrapped_comment_lines_is_skipped_and_noted_once():
    thermo, notes = _read_wrapped(
        "! He from the tables,", "fitted over a wide range", "of temperatures and then", "checked twice", *_HE_CARD
    )
    assert list(thermo) == ["He"] and thermo["He"].line_no == 7
    assert notes == [_wrap_note(4, 5, 6)]


def test_a_wrapped_line_after_a_card_line_that_ends_in_a_comment_is_skipped():
    commented = (*_HE_CARD[:3], _HE_CARD[3] + " ! the fit of the reference")
    thermo, notes = _read_wrapped(*commented, "which was repeated for the argon card", _first_line(name="Ar"), *_coefficient_lines())
    assert list(thermo) == ["He", "Ar"] and thermo["Ar"].line_no == 8
    assert notes == [_wrap_note(7)]


def test_a_wrapped_line_among_the_leading_lines_before_the_default_temperatures_is_skipped():
    text = "THERMO ALL\n! the default temperatures\nfollow on the next line\n   300.000  1000.000  5000.000\n" + "\n".join(_HE_CARD) + "\nEND\n"
    notes = []
    thermo = parse_thermo_file(text, notes=notes)
    assert list(thermo) == ["He"] and notes == [_wrap_note(3)]


def test_a_thermo_file_without_a_header_skips_a_wrapped_line_too():
    notes = []
    text = "! He from the tables,\nfitted over a wide range\n" + "\n".join(_HE_CARD) + "\n"
    thermo = parse_thermo_file(text, notes=notes)
    assert list(thermo) == ["He"] and notes == [_wrap_note(2)]


def test_a_wrapped_line_is_skipped_without_a_notes_list():
    assert list(parse_thermo_file(_thermo_text("! note", "continued here", *_HE_CARD))) == ["He"]


def test_a_mechanism_reports_the_skipped_lines_in_parse_warnings():
    text = (
        "SPECIES\nHe\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n! He from the tables,\n"
        "fitted over a wide range\n" + "\n".join(_HE_CARD) + "\nEND\n"
    )
    mech = parse_mechanism(text)
    assert list(mech.thermo) == ["He"]
    assert mech.parse_warnings == [_wrap_note(7)]


def test_a_mechanism_with_no_wrapped_line_has_no_parse_warnings(mech):
    assert mech.parse_warnings == []


def test_the_separate_thermo_text_of_parse_mechanism_adds_its_skipped_lines_to_parse_warnings():
    thermo_text = "THERMO ALL\n   300.000  1000.000  5000.000\n! note\ncontinued here\n" + "\n".join(_HE_CARD) + "\nEND\n"
    mech = parse_mechanism("SPECIES\nHe\nEND\n", thermo_text=thermo_text)
    assert list(mech.thermo) == ["He"] and mech.parse_warnings == [_wrap_note(4)]


def test_a_note_shows_at_most_ten_line_numbers():
    wrapped = [f"words {n} of the wrapped comment" for n in range(13)]
    thermo, notes = _read_wrapped("! a long comment", *wrapped, *_HE_CARD)
    assert list(thermo) == ["He"]
    (note,) = notes
    assert "13 lines after a '!' comment" in note
    assert "(lines 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, and 3 more)" in note
    assert note.isascii()


def test_a_line_after_a_blank_line_that_follows_a_comment_is_still_refused():
    _unreadable(
        _thermo_text("! He from the tables,", "", "fitted over a wide range", *_HE_CARD),
        "Thermo section line 5",
        "is not the first line of a NASA-7 card",
    )


def test_a_line_after_a_card_line_with_no_comment_is_still_refused():
    _unreadable(
        _thermo_text(*_HE_CARD, "fitted over a wide range", _first_line(name="Ar"), *_coefficient_lines()),
        "Thermo section line 7",
        "is not the first line of a NASA-7 card",
    )


def test_a_line_after_the_thermo_header_comment_is_not_taken_for_a_continuation():
    text = "THERMO ALL ! the section\nfitted over a wide range\n" + "\n".join(_HE_CARD) + "\nEND\n"
    _unreadable(text, "Thermo section line 2")


def test_a_line_that_has_a_comment_of_its_own_is_not_taken_for_a_continuation():
    _unreadable(
        _thermo_text("! He from the tables,", "fitted over a wide range ! and more", *_HE_CARD),
        "Thermo section line 4",
        "is not the first line of a NASA-7 card",
    )


@pytest.mark.parametrize(
    "line",
    [
        "fitted over a wide range 1",
        "the fit of the second range 4",
        "the number of the card is 2",
        "He                      He  1",
        "Compiled by hand in the lab and checked & rechecked",
        "ALL",
        " 1.0 2.0 3.0",
        "300 1000 5000 and so on",
        "1.0E+00-2.0E+00 and then",
        "x" * 79 + " 1" + "y" * 10 + "1",
    ],
)
def test_a_line_that_could_be_a_line_of_a_card_after_a_comment_is_refused_not_skipped(line):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_thermo_file(_thermo_text("! He from the tables,", line, *_HE_CARD))
    assert str(exc.value).isascii() and "Thermo section line" in str(exc.value)


def test_a_composition_bearing_line_with_no_temperatures_after_a_comment_is_refused():
    line = _first_line(name="Ar")[:45]
    _unreadable(
        _thermo_text("! the argon card", line, _first_line(name="Ar"), *_coefficient_lines()),
        "Thermo section line 4",
        "is not the first line of a NASA-7 card",
    )


def test_a_first_line_with_two_temperatures_after_a_comment_is_a_card_and_is_read():
    thermo, notes = _read_wrapped("! the argon card", _first_line(name="Ar"), *_coefficient_lines())
    assert list(thermo) == ["Ar"] and notes == []


def test_a_bad_first_line_after_a_comment_is_refused_at_its_own_line():
    bad = _first_line(name="Ar", temps="   300.000  3000.000 5000.00")  # common above high
    _unreadable(
        _thermo_text("! the argon card", bad, *_coefficient_lines()),
        "Thermo section line 4",
        "'Ar'",
        "not in order",
    )


def test_a_prose_line_inside_a_card_after_a_comment_is_still_refused_at_its_line():
    card = list(_HE_CARD)
    card[1:1] = ["! a note in the card", "prose that interrupts the card"]
    _unreadable(
        _thermo_text(*card),
        "Thermo section line 5",
        "interrupts the NASA-7 card for 'He' that starts on line 3",
    )


def test_an_indexed_extra_line_after_a_skipped_continuation_names_the_card_before_it():
    extra = " 1.0 2.0 3.0 4.0 5.0".ljust(79) + "2"
    _unreadable(
        _thermo_text(*_HE_CARD, "! a note", "continued here", extra, _first_line(name="Ar"), *_coefficient_lines()),
        "Thermo section line 9",
        "carries card index 2 where a new card starts",
        "the NASA-7 card for 'He' that starts on line 3",
    )


def test_a_second_card_after_a_skipped_continuation_is_read_with_the_right_card_for_a_later_extra_line():
    extra = " 1.0 2.0 3.0 4.0 5.0".ljust(79) + "2"
    _unreadable(
        _thermo_text(
            *_HE_CARD, "! a note", "continued here", _first_line(name="Ar"), *_coefficient_lines(), extra
        ),
        "the NASA-7 card for 'Ar' that starts on line 9",
    )


def test_ordinary_english_prose_with_an_element_like_token_in_the_composition_columns_is_refused():
    # Columns 25-29 hold "He  2": read as a composition, so the line may be a card line and is not skipped.
    line = "Values from the book".ljust(24) + "He  2 and more words"
    assert line[24:29] == "He  2"
    message = _unreadable(
        _thermo_text("! see the book", line, *_HE_CARD), "Thermo section line 4", "is not the first line of a NASA-7 card"
    )
    assert "no low temperature" in message


@pytest.mark.parametrize(
    "sentence",
    [
        "Data from the NIST-JANAF tables, fitted by Arkane",
        "see the Burcat database entry for the details of the fit",
        "valid for 300-1000 K, accuracy within 2 percent",
        "Heat of formation taken from Ruscic ATcT version 1.122",
        "Cp from experiment and a correction of 1.5 kcal/mol applied",
        "This species is the ground state triplet O2 at 298 K",
        "calculated at CBS-QB3 level with 1 hindered rotor included",
        "from GRI-Mech 3.0, modified by Smith et al.",
        "the radical formed by H abstraction from CH4 in the first step of the chain",
        "Fit refit on 2024 data for temperatures between 200 and 6000 K",
    ],
)
def test_plausible_wrapped_comment_sentences_are_skipped(sentence):
    thermo, notes = _read_wrapped("! comment", sentence, *_HE_CARD)
    assert list(thermo) == ["He"] and notes == [_wrap_note(4)]


def test_a_plausible_wrapped_sentence_that_ends_in_a_lone_digit_is_refused():
    # The last token 1 is a card index as far as the reader can tell: the line is refused, not skipped.
    _unreadable(
        _thermo_text("! comment", "Estimated by group additivity, see J. Phys. Chem. A 2004, 108, 1", *_HE_CARD),
        "Thermo section line 4",
        "is not the first line of a NASA-7 card",
    )


# --- one reaction, one form of its rate -----------------------------------------------------------

_PLOG_1 = "PLOG/0.1 1.0E10 0.0 1000.0/"
_PLOG_2 = "PLOG/1.0 2.0E10 0.0 1000.0/"
_LOW = "LOW/1.0E20 -1.5 0.0/"
_TROE = "TROE/0.6 100 1000 5000/"
_SRI = "SRI/0.5 100 1000/"
_CHEB_BLOCK = ["TCHEB/300 2500/", "PCHEB/0.01 100/", "CHEB/1 1 5.0/"]
_PLAIN = "A+B<=>C  1.0 0.0 0.0"
_FALLOFF = "A+B(+M)<=>C(+M)  1.0 0.0 0.0"
_THIRD_BODY = "A+B+M<=>C+M  1.0 0.0 0.0"


def _forms_text(equation, *aux):
    """A mechanism whose reaction is on line 5 and whose auxiliary lines start on line 6."""
    species = "A B C H2 AR"
    return f"SPECIES\n{species}\nEND\nREACTIONS\n" + equation + "\n" + "".join(line + "\n" for line in aux) + "END\n"


def _forms_refused(equation, *aux):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_forms_text(equation, *aux))
    message = str(exc.value)
    assert message.isascii(), message
    assert message.startswith("Reaction section line 5: "), message
    assert message.endswith(f"-- {equation.strip()!r}"), message
    return message


@pytest.mark.parametrize(
    "equation, aux, fragments",
    [
        (_PLAIN, [_PLOG_1, *_CHEB_BLOCK], ["PLOG (line 6) and TCHEB (line 7), two forms of its rate", "does not choose"]),
        (_PLAIN, [_PLOG_1, "CHEB/1 1 5.0/", "PCHEB/0.01 100/", "TCHEB/300 2500/"], ["PLOG (line 6) and CHEB (line 7)"]),
        (_FALLOFF, [_LOW, _TROE, *_CHEB_BLOCK], ["LOW (line 6) and TCHEB (line 8), two forms of its rate"]),
        (_FALLOFF, [_LOW, _PLOG_1], ["LOW (line 6) and PLOG (line 7), two forms of its rate"]),
        (_PLAIN, [_PLOG_1, _LOW], ["PLOG (line 6) and LOW (line 7), two forms of its rate"]),
        (_PLAIN, [_LOW], ["LOW (line 6)", "not a falloff reaction"]),
        (_PLAIN, [_LOW, _TROE], ["LOW (line 6)", "not a falloff reaction"]),
        (_PLAIN, [_LOW, _SRI], ["LOW (line 6)", "not a falloff reaction"]),
        (_THIRD_BODY, [_LOW], ["LOW (line 6)", "plain third body"]),
        (_THIRD_BODY, [_PLOG_1], ["PLOG (line 6)", "plain third body"]),
        (_THIRD_BODY, _CHEB_BLOCK, ["TCHEB (line 6)", "plain third body"]),
        (_FALLOFF, [_PLOG_1], ["PLOG (line 6)", "(+M)", "two forms"]),
        (_FALLOFF, [_LOW, _TROE, _SRI], ["TROE (line 7) and SRI (line 8)", "does not choose"]),
        (_FALLOFF, [_TROE], ["TROE (line 6)", "no LOW line"]),
        (_FALLOFF, [_SRI], ["SRI (line 6)", "no LOW line"]),
        (_FALLOFF, [_LOW, "HIGH/1.0E20 -1.5 0.0/"], ["a chemically activated rate (HIGH) is not supported", "line 7"]),
        (_FALLOFF, ["HIGH/1.0E20 -1.5 0.0/"], ["a chemically activated rate (HIGH) is not supported", "line 6"]),
        (_FALLOFF, [_LOW, "LOW/2.0E20 -1.5 0.0/"], ["LOW is stated twice (lines 6 and 7)", "does not choose"]),
        (_FALLOFF, [_LOW, _TROE, "TROE/0.7 100 1000 5000/"], ["TROE is stated twice (lines 7 and 8)"]),
        (_FALLOFF, [_LOW, _SRI, "SRI/0.6 100 1000/"], ["SRI is stated twice (lines 7 and 8)"]),
    ],
)
def test_a_reaction_that_states_two_forms_of_its_rate_is_refused_naming_its_line_and_both_keywords(
    equation, aux, fragments
):
    message = _forms_refused(equation, *aux)
    for fragment in fragments:
        assert fragment in message, (fragment, message)
    assert "has no LOW" not in message


def test_a_falloff_reaction_with_plog_is_not_refused_as_having_no_low_block():
    message = _forms_refused(_FALLOFF, _PLOG_1, _PLOG_2)
    assert "PLOG (line 6)" in message and "has no LOW" not in message


def test_a_conflict_on_the_last_reaction_of_the_section_is_refused():
    text = "SPECIES\nA B C\nEND\nREACTIONS\n" + _PLAIN + "\n" + _PLAIN + "\n" + _PLOG_1 + "\n" + _LOW + "\nEND\n"
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    assert str(exc.value).startswith("Reaction section line 6: the reaction states PLOG (line 7) and LOW (line 8)")


def test_a_conflict_is_reported_against_its_own_reaction_when_another_follows():
    from tckdb_chemkin.parser import ChemkinParseError

    text = _forms_text(_PLAIN, _PLOG_1, _LOW)[: -len("END\n")] + _PLAIN + "\nEND\n"
    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    assert str(exc.value).startswith("Reaction section line 5: ")


def test_a_conflict_is_named_before_an_incomplete_chebyshev_block_is():
    message = _forms_refused(_PLAIN, _PLOG_1, "TCHEB/300 2500/")
    assert "PLOG (line 6) and TCHEB (line 7), two forms of its rate" in message
    assert "no CHEB line" not in message


def test_the_chebyshev_family_is_named_by_its_first_keyword_as_written():
    message = _forms_refused(_PLAIN, "PCHEB/0.01 100/", _PLOG_1, "TCHEB/300 2500/", "CHEB/1 1 5.0/")
    assert "PCHEB (line 6) and PLOG (line 7)" in message


def test_a_falloff_reaction_with_low_and_troe_is_still_read():
    rxn = parse_mechanism(_forms_text(_FALLOFF, _LOW, _TROE, "H2/2.0/ AR/0.7/")).reactions[0]
    assert rxn.is_falloff and rxn.low == (1.0e20, -1.5, 0.0)
    assert rxn.troe == [0.6, 100, 1000, 5000] and rxn.efficiencies == {"H2": 2.0, "AR": 0.7}


def test_a_falloff_reaction_with_low_and_sri_is_still_read():
    rxn = parse_mechanism(_forms_text(_FALLOFF, _LOW, _SRI)).reactions[0]
    assert rxn.low == (1.0e20, -1.5, 0.0) and rxn.sri == [0.5, 100, 1000]


def test_a_falloff_reaction_with_a_named_collider_and_low_is_still_read():
    rxn = parse_mechanism(_forms_text("A+B(+AR)<=>C(+AR)  1.0 0.0 0.0", _LOW)).reactions[0]
    assert rxn.is_falloff and rxn.low is not None


def test_a_falloff_reaction_with_a_chebyshev_block_is_still_read():
    rxn = parse_mechanism(_forms_text(_FALLOFF, *_CHEB_BLOCK)).reactions[0]
    assert rxn.is_falloff and rxn.chebyshev is not None and rxn.low is None


def test_a_chebyshev_reaction_without_a_falloff_mark_is_still_read():
    assert parse_mechanism(_forms_text(_PLAIN, *_CHEB_BLOCK)).reactions[0].chebyshev is not None


def test_a_plog_reaction_with_several_lines_and_a_duplicate_mark_is_still_read():
    rxn = parse_mechanism(_forms_text(_PLAIN, _PLOG_1, _PLOG_2, "PLOG/1.0 3.0E10 0.5 2000.0/", "DUP")).reactions[0]
    assert len(rxn.plog) == 3 and rxn.duplicate


def test_a_third_body_reaction_with_efficiencies_is_still_read():
    rxn = parse_mechanism(_forms_text(_THIRD_BODY, "H2/2.0/ AR/0.7/")).reactions[0]
    assert rxn.is_third_body and rxn.efficiencies == {"H2": 2.0, "AR": 0.7}


# --- a line of rule characters where a card's first line belongs ----------------------------------

_RULE_NOTE = (
    "[thermo_rule_lines_skipped] Thermo section: {count} line{s} made only of the characters # - = * ~ _ {were} skipped where a card's "
    "first line belongs ({where})"
)


def _rule_note(*numbers):
    many = len(numbers) > 1
    shown = ", ".join(str(n) for n in numbers[:10])
    if len(numbers) > 10:
        shown += f", and {len(numbers) - 10} more"
    return _RULE_NOTE.format(
        count=len(numbers),
        s="s" if many else "",
        were="were" if many else "was",
        where=("lines " if many else "line ") + shown,
    )


def _read_ruled(*lines, head=_THERMO_HEAD):
    notes = []
    thermo = parse_thermo_file(head + "\n".join(lines) + "\nEND\n", notes=notes)
    return thermo, notes


@pytest.mark.parametrize("rule", [_STRAY, "----", "  ###  ", "# # #", "#-=*~_", "====", "\t***\t", "_", "~ ~ ~"])
def test_a_line_made_only_of_rule_characters_is_skipped_where_a_card_starts(rule):
    thermo, notes = _read_ruled(rule, *_HE_CARD)
    assert list(thermo) == ["He"] and thermo["He"].line_no == 4
    assert notes == [_rule_note(3)]


def test_rule_lines_after_the_last_card_and_between_cards_are_skipped_and_noted_once():
    thermo, notes = _read_ruled("####", *_HE_CARD, "----", _first_line(name="Ar"), *_coefficient_lines(), "====")
    assert list(thermo) == ["He", "Ar"]
    assert notes == [_rule_note(3, 8, 13)]


def test_a_rule_line_among_the_leading_lines_before_the_default_temperatures_is_skipped():
    card = _card_without_common("X")
    text = "THERMO ALL\n####\n   300.000  1000.000  5000.000\n" + "\n".join(card) + "\nEND\n"
    notes = []
    thermo = parse_thermo_file(text, notes=notes)
    assert thermo["X"].t_common == 1000.0
    assert notes == [_rule_note(2)]


def test_a_rule_line_after_the_all_line_is_skipped_too():
    card = _card_without_common("X")
    text = "THERMO\nALL\n----\n   300.000  1000.000  5000.000\n" + "\n".join(card) + "\nEND\n"
    notes = []
    assert parse_thermo_file(text, notes=notes)["X"].t_common == 1000.0
    assert notes == [_rule_note(3)]


def test_rule_lines_in_a_mechanism_reach_the_parse_warnings():
    text = "SPECIES\nHe\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n####\n" + "\n".join(_HE_CARD) + "\nEND\n"
    mech = parse_mechanism(text)
    assert list(mech.thermo) == ["He"] and mech.parse_warnings == [_rule_note(6)]


@pytest.mark.parametrize(
    "lines, wrapped",
    [
        # A rule line that directly follows a comment, or a line skipped as its continuation, is
        # part of that chain and is counted in the wrap note, as it was before rule lines were read.
        (["! He from the tables,", "fitted over a wide range", "####"], (4, 5)),
        (["! c", "####", "prose follows here"], (4, 5)),
        (["! c", "=====", "wraps here"], (4, 5)),
        (["! heading", "####"], (4,)),
        (["! heading", "====", "----", "~~~~"], (4, 5, 6)),
    ],
)
def test_a_rule_line_in_a_chain_of_wrapped_comment_lines_belongs_to_the_chain(lines, wrapped):
    thermo, notes = _read_ruled(*lines, *_HE_CARD)
    assert list(thermo) == ["He"]
    assert notes == [_wrap_note(*wrapped)]


def test_a_rule_line_after_a_card_line_that_ends_in_a_comment_is_a_continuation_too():
    commented = (*_HE_CARD[:3], _HE_CARD[3] + " ! x")
    thermo, notes = _read_ruled(*commented, "####", _first_line(name="Ar"), *_coefficient_lines())
    assert list(thermo) == ["He", "Ar"] and notes == [_wrap_note(7)]


def test_a_rule_line_after_a_blank_line_or_a_card_is_skipped_by_the_rule_and_starts_no_chain():
    thermo, notes = _read_ruled("! c", "", "####", *_HE_CARD)
    assert list(thermo) == ["He"] and notes == [_rule_note(5)]
    from tckdb_chemkin.parser import ChemkinParseError

    # The line after the rule line is not a continuation of anything: it is refused as a first line.
    with pytest.raises(ChemkinParseError) as exc:
        parse_thermo_file(_thermo_text(*_HE_CARD, "####", "prose here", _first_line(name="Ar"), *_coefficient_lines()))
    assert str(exc.value).startswith("Thermo section line 8: ")


def test_the_rule_note_follows_the_wrap_note_and_each_is_its_own_note():
    thermo, notes = _read_ruled("! heading", "", "####", *_HE_CARD, "====", "! next", "wrapped")
    assert list(thermo) == ["He"]
    assert notes == [_wrap_note(12), _rule_note(5, 10)]


def test_more_than_ten_rule_lines_are_listed_as_ten_and_a_count():
    lines = []
    for _ in range(12):
        lines += ["####"]
    thermo, notes = _read_ruled(*lines, *_HE_CARD)
    assert list(thermo) == ["He"]
    assert notes == [_rule_note(*range(3, 15))]
    assert notes[0].endswith("(lines 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, and 2 more)")


@pytest.mark.parametrize("stray", ["#### 1", "+++", "...", "#a", "#### x ####", "-- 1 --"])
def test_a_line_with_anything_but_rule_characters_is_still_refused_as_a_first_line(stray):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_thermo_file(_thermo_text(stray, *_HE_CARD))
    message = str(exc.value)
    assert message.startswith("Thermo section line 3: ") and "is not the first line of a NASA-7 card" in message


def test_a_rule_line_inside_a_card_is_still_refused():
    from tckdb_chemkin.parser import ChemkinParseError

    card = [*_HE_CARD[:2], "####", *_HE_CARD[2:]]
    with pytest.raises(ChemkinParseError) as exc:
        parse_thermo_file(_thermo_text(*card))
    assert str(exc.value).startswith("Thermo section line 5: ")


# --- the unit words of the REACTIONS line ---------------------------------------------------------


def _header_text(header, *lines):
    """A mechanism whose REACTIONS line is line 4: ``header`` is the whole line."""
    return "SPECIES\nA B C\nEND\n" + header + "\n" + "".join(line + "\n" for line in lines) + "END\n"


def _header_units(header):
    """What the reaction ``A+B=>C`` carries under ``header``: the AST units and the normalized ones."""
    from tckdb_chemkin.normalizer import normalize_mechanism

    mech = parse_mechanism(_header_text(header, "A+B=>C  1.0E+10 0.0 1000.0"))
    (rxn,) = normalize_mechanism(mech).reactions
    return mech.ea_units, mech.a_conc_basis, rxn.a_units, rxn.reported_ea_units


def _header_refused(header):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_header_text(header, "A+B=>C  1.0E+10 0.0 1000.0"))
    message = str(exc.value)
    assert message.isascii(), message
    assert message.startswith("Reaction section line 4: "), message
    assert message.endswith(f"-- {header.strip()!r}"), message
    return message


@pytest.mark.parametrize(
    "header, expected",
    [
        ("REACTIONS CAL/MOLE MOLES", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS CAL/MOLE MOLE", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS  MOLES   CAL/MOLE", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS KCAL/MOLE MOLEC", ("KCAL/MOLE", "MOLECULES", "cm3_molecule_s", "kcal_mol")),
        ("REACTIONS KCAL/MOLE MOLECULES", ("KCAL/MOLE", "MOLECULES", "cm3_molecule_s", "kcal_mol")),
        ("REACTIONS KCAL/MOLE MOLECULE", ("KCAL/MOLE", "MOLECULES", "cm3_molecule_s", "kcal_mol")),
        ("REACTIONS KCAL/MOLE MOL", ("KCAL/MOLE", "MOLES", "cm3_mol_s", "kcal_mol")),
        ("REACTIONS KCAL/MOLE molecules", ("KCAL/MOLE", "MOLECULES", "cm3_molecule_s", "kcal_mol")),
        ("REACTIONS MOLE", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS MOLECULES", ("CAL/MOLE", "MOLECULES", "cm3_molecule_s", "cal_mol")),
        ("REACTIONS", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS  ! units are not stated", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS KCAL/MOLE   MOLES", ("KCAL/MOLE", "MOLES", "cm3_mol_s", "kcal_mol")),
        ("REACTIONS kcal/mol", ("KCAL/MOL", "MOLES", "cm3_mol_s", "kcal_mol")),
        ("REACTIONS JOULES/MOLE", ("JOULES/MOLE", "MOLES", "cm3_mol_s", "j_mol")),
        ("REACTIONS KJOULES/MOLE", ("KJOULES/MOLE", "MOLES", "cm3_mol_s", "kj_mol")),
        # Every word the adapter read before 0.7.21, as written.
        ("REACTIONS CAL/MOL", ("CAL/MOL", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS KCAL/MOL", ("KCAL/MOL", "MOLES", "cm3_mol_s", "kcal_mol")),
        ("REACTIONS JOULES/MOL", ("JOULES/MOL", "MOLES", "cm3_mol_s", "j_mol")),
        ("REACTIONS JOUL/MOLE", ("JOUL/MOLE", "MOLES", "cm3_mol_s", "j_mol")),
        ("REACTIONS KJOULES/MOL", ("KJOULES/MOL", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS KJOU/MOLE", ("KJOU/MOLE", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS KELVIN", ("KELVIN", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS EVOLT", ("EVOLT", "MOLES", "cm3_mol_s", "kj_mol")),
        # The four-character forms CHEMKIN reads, and no other word that starts with them.
        ("REACTIONS CAL/", ("CAL/MOLE", "MOLES", "cm3_mol_s", "cal_mol")),
        ("REACTIONS KCAL", ("KCAL/MOLE", "MOLES", "cm3_mol_s", "kcal_mol")),
        ("REACTIONS JOUL", ("JOULES/MOLE", "MOLES", "cm3_mol_s", "j_mol")),
        ("REACTIONS joul", ("JOULES/MOLE", "MOLES", "cm3_mol_s", "j_mol")),
        ("REACTIONS KJOU", ("KJOULES/MOLE", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS KELVINS", ("KELVINS", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS KELV", ("KELVINS", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS EVOLTS", ("EVOLTS", "MOLES", "cm3_mol_s", "kj_mol")),
        ("REACTIONS EVOL", ("EVOLTS", "MOLES", "cm3_mol_s", "kj_mol")),
    ],
)
def test_the_unit_words_of_the_reactions_line_are_read(header, expected):
    assert _header_units(header) == expected


@pytest.mark.parametrize(
    "header, fragments",
    [
        ("REACTIONS CAL/MOLE KCAL/MOLE", ["two energy units", "'CAL/MOLE' and 'KCAL/MOLE'", "does not choose"]),
        ("REACTIONS CAL/MOLE cal/mol", ["two energy units"]),
        ("REACTIONS MOLES MOLECULES", ["two quantity units", "'MOLES' and 'MOLECULES'", "does not choose"]),
        ("REACTIONS MOLE MOLEC", ["two quantity units"]),
        ("REACTIONS MOLES MOLES", ["two quantity units"]),
        ("REACTIONS JUNK", ["'JUNK'", "not a unit word"]),
        ("REACTIONS CAL/MOLE JUNK", ["'JUNK'", "not a unit word"]),
        ("REACTIONS KCAL/MOLE MOLES FOO", ["'FOO'", "not a unit word"]),
        ("REACTIONS CAL", ["'CAL'", "not a unit word"]),
        ("REACTIONS MOLEX", ["'MOLEX'", "not a unit word"]),
        # A word that only starts like a unit says something else: per molecule, per kilomole.
        ("REACTIONS CAL/MOLECULE", ["'CAL/MOLECULE'", "not a unit word"]),
        ("REACTIONS KJOULES/KMOL", ["'KJOULES/KMOL'", "not a unit word"]),
        ("REACTIONS KCALORIES", ["'KCALORIES'", "not a unit word"]),
        ("REACTIONS KCALS", ["'KCALS'", "not a unit word"]),
        ("REACTIONS JOULE", ["'JOULE'", "not a unit word"]),
        ("REACTIONS JOULES", ["'JOULES'", "not a unit word"]),
        ("REACTIONS KCAL/GMOLE", ["'KCAL/GMOLE'", "not a unit word"]),
        ("REACTIONS MOLECS", ["'MOLECS'", "not a unit word"]),
        ("REACTIONS MOLES/", ["'MOLES/'", "not a unit word"]),
        ("REACTIONS KELVINX", ["'KELVINX'", "not a unit word"]),
    ],
)
def test_a_reactions_line_with_two_words_of_a_kind_or_an_unknown_word_is_refused_at_that_line(header, fragments):
    message = _header_refused(header)
    for fragment in fragments:
        assert fragment in message, (fragment, message)


def test_units_on_the_line_after_a_bare_reactions_line_are_not_read_as_the_header():
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_header_text("REACTIONS", "KCAL/MOLE", "A+B=>C  1.0E+10 0.0 1000.0"))
    assert str(exc.value).startswith("Auxiliary line 5 before any reaction: 'KCAL/MOLE'")


def test_a_reaction_on_the_line_after_a_bare_reactions_line_gets_the_defaults():
    mech = parse_mechanism(_header_text("REACTIONS", "A+B=>C  1.0E+10 0.0 1000.0"))
    assert (mech.ea_units, mech.a_conc_basis) == ("CAL/MOLE", "MOLES")


# --- one ELEMENTS, one SPECIES and one REACTIONS section ------------------------------------------


@pytest.mark.parametrize(
    "text, kind, line, first",
    [
        ("SPECIES\nA B\nEND\nSPECIES\nC\nEND\n", "SPECIES", 4, 1),
        ("SPECIES\nA B\nEND\nREACTIONS\nEND\nSPECIES C\nEND\n", "SPECIES", 6, 1),
        ("SPECIES\nA B\nEND\nSPEC\nC\nEND\n", "SPECIES", 4, 1),
        ("ELEMENTS\nH\nEND\nELEMENTS\nO\nEND\n", "ELEMENTS", 4, 1),
        ("ELEM H\nEND\nSPECIES\nA\nEND\nELEMENTS\nO\nEND\n", "ELEMENTS", 6, 1),
        ("SPECIES\nA B\nEND\nREACTIONS\nA=>B 1.0 0.0 0.0\nEND\nREACTIONS\nB=>A 1.0 0.0 0.0\nEND\n", "REACTIONS", 7, 4),
        ("SPECIES\nA B\nEND\nREACTIONS\nA=>B 1.0 0.0 0.0\nEND\nREAC KCAL/MOLE\nEND\n", "REACTIONS", 7, 4),
    ],
)
def test_a_second_elements_species_or_reactions_section_is_refused(text, kind, line, first):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    assert str(exc.value) == (
        f"Line {line}: a second {kind} section (the first starts on line {first}); "
        f"tckdb-chemkin reads one {kind} section"
    )


def test_several_thermo_sections_are_still_merged():
    cards = [_first_line(name="He", comp="He  1"), *_coefficient_lines()]
    more = [_first_line(name="Ar", comp="Ar  1"), *_coefficient_lines()]
    text = (
        "SPECIES\nHe Ar\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n" + "\n".join(cards) + "\nEND\n"
        "THERMO\n" + "\n".join(more) + "\nEND\n"
    )
    assert list(parse_mechanism(text).thermo) == ["He", "Ar"]


# --- SPECIES and ELEMENTS written on one line, with END ----------------------------------------


def _species_of(text):
    return [(s.name, s.comment, s.line_no) for s in parse_mechanism(text).species]


@pytest.mark.parametrize(
    "text, names",
    [
        ("SPECIES H O OH END\n", ["H", "O", "OH"]),
        ("SPECIES H2 O2 END\n", ["H2", "O2"]),
        ("SPECIES H2 O2 end\n", ["H2", "O2"]),
        ("SPEC H2 O2 END\n", ["H2", "O2"]),
        ("SPECIES H2 O2\nEND\n", ["H2", "O2"]),
        ("SPECIES\nH O\nOH END\n", ["H", "O", "OH"]),
        ("SPECIES\nH O END\n", ["H", "O"]),
        ("SPECIES\nH O\nEND\n", ["H", "O"]),
        ("SPECIES\nEND1 ENDO XEND\nEND\n", ["END1", "ENDO", "XEND"]),
        ("SPECIES END1 ENDO END\n", ["END1", "ENDO"]),
        ("SPECIES END\n", []),
        ("SPECIES H2\nO2\nEND\n", ["H2", "O2"]),
    ],
)
def test_a_species_section_is_read_from_its_body_and_closed_by_a_whole_word_end(text, names):
    assert [name for name, _comment, _line in _species_of(text)] == names


def test_the_species_keyword_on_the_line_of_a_name_is_not_a_species():
    assert "SPECIES" not in parse_mechanism("SPECIES H2 O2 END\n").species_names
    assert "SPECIES" not in parse_mechanism("SPECIES H2\nO2\nEND\n").species_names


def test_a_comment_after_the_one_name_on_the_species_line_is_attached_to_it():
    species = _species_of("SPECIES H2 ! SMILES=[H][H] MULT=1\nEND\n")
    assert species == [("H2", "SMILES=[H][H] MULT=1", 1)]


def test_a_comment_after_several_names_is_attached_to_none():
    assert _species_of("SPECIES H2 O2 ! two\nEND\n") == [("H2", None, 1), ("O2", None, 1)]


def test_a_comment_after_end_on_the_species_line_is_not_text_after_end():
    assert _species_of("SPECIES H2 END ! SMILES=[H][H]\n") == [("H2", "SMILES=[H][H]", 1)]


@pytest.mark.parametrize(
    "text, line",
    [
        ("SPECIES\nH O END N\nEND\n", 2),
        ("SPECIES H O END N\n", 1),
        ("SPECIES\nH\nEND N\n", 3),
        ("ELEMENTS H O END N\n", 1),
        ("ELEMENTS\nH END O\n", 2),
        ("SPECIES\nA END REACTIONS\n", 2),
    ],
)
def test_text_after_end_on_the_line_of_a_species_or_elements_section_is_refused(text, line):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    message = str(exc.value)
    assert message.startswith(f"Line {line}: "), message
    assert "after END" in message and message.isascii()


@pytest.mark.parametrize(
    "text, line, kind, first",
    [
        # What follows an END that closed the section on a line with other words is not read.
        ("SPECIES\nH2 O2 END\nOH\nEND\n", 3, "SPECIES", 1),
        ("SPECIES\nH2 O2 END\nEND\n", 3, "SPECIES", 1),
        ("SPECIES H2 O2 END\nOH\n", 2, "SPECIES", 1),
        ("SPECIES H2 END\n\n! c\nOH\n", 4, "SPECIES", 1),
        ("SPECIES END\nOH\n", 2, "SPECIES", 1),
        ("ELEMENTS H O END\nN\n", 2, "ELEMENTS", 1),
        ("ELEMENTS H O\nN END\nC\n", 3, "ELEMENTS", 1),
        ("ELEMENTS H END\nEND\nSPECIES A\nEND\n", 2, "ELEMENTS", 1),
    ],
)
def test_text_between_an_inline_end_and_the_next_section_is_refused(text, line, kind, first):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    message = str(exc.value)
    assert message.startswith(f"Line {line}: text after the END that closed the {kind} section on line {first}; "), message
    assert message.isascii()


@pytest.mark.parametrize(
    "text, species",
    [
        ("SPECIES H2 O2 END\n\n! comment\n   \n", ["H2", "O2"]),
        ("SPECIES H2 O2 END\nTHERMO\nEND\n", ["H2", "O2"]),
        ("ELEMENTS H O END\nSPECIES\nH2\nEND\n", ["H2"]),
        ("ELEMENTS H O END\n\nSPECIES\nH2\nEND\n", ["H2"]),
        # An END alone on its line closes the section as before, and nothing after it is checked.
        ("SPECIES\nH2 O2\nEND\nOH\n", ["H2", "O2"]),
        ("SPECIES\nH2\nEND\nEND\n", ["H2"]),
    ],
)
def test_blank_lines_comments_and_the_next_section_may_follow_an_inline_end(text, species):
    assert parse_mechanism(text).species_names == species


def test_an_elements_section_on_one_line_with_end_is_read_and_the_next_section_follows():
    mech = parse_mechanism("ELEMENTS H O END\nSPECIES\nH2\nEND\n")
    assert mech.elements == ["H", "O"] and mech.species_names == ["H2"]
    assert parse_mechanism("ELEM H C O N END\nSPECIES H2 END\n").elements == ["H", "C", "O", "N"]


def test_the_elements_line_of_real_rmg_files_is_read_as_before():
    mech = parse_mechanism("ELEMENTS H C O N Ne Ar He Si S Cl END\nSPECIES\nH2\nEND\n")
    assert mech.elements == ["H", "C", "O", "N", "Ne", "Ar", "He", "Si", "S", "Cl"]


def test_one_section_of_each_kind_in_any_order_is_read():
    text = "REACTIONS\nA=>B 1.0 0.0 0.0\nEND\nSPECIES\nA B\nEND\nELEMENTS\nH\nEND\n"
    mech = parse_mechanism(text)
    assert mech.species_names == ["A", "B"] and mech.elements == ["H"] and len(mech.reactions) == 1


# --- a reaction on the REACTIONS line --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "header, echoed",
    [
        ("REACTIONS  H+O2=OH+O 1e13 0 0", "REACTIONS  H+O2=OH+O 1e13 0 0"),
        ("REACTIONS KCAL/MOLE H+O2=OH+O 1e13 0 0", "REACTIONS KCAL/MOLE H+O2=OH+O 1e13 0 0"),
        ("REACTIONS CAL/MOLE MOLES H+O2=OH+O 1e13 0 0", "REACTIONS CAL/MOLE MOLES H+O2=OH+O 1e13 0 0"),
        ("REACTIONS H+O2=OH+O 1e13 0 0 ! a comment", "REACTIONS H+O2=OH+O 1e13 0 0"),
        ("REACTIONS H+O2(+M)<=>OH+O(+M) 1e13 0 0", "REACTIONS H+O2(+M)<=>OH+O(+M) 1e13 0 0"),
    ],
)
def test_a_reaction_on_the_reactions_line_is_refused_naming_the_line(header, echoed):
    message = _refused(f"SPECIES\nH O2 OH O\nEND\n{header}\nEND\n")
    assert message == (
        "Reaction section line 4: the REACTIONS line holds a reaction equation; that line carries unit "
        "words only (an energy unit such as CAL/MOLE or KCAL/MOLE, and MOLES or MOLECULES) -- " + ascii(echoed)
    )


def test_unit_words_alone_on_the_reactions_line_are_still_read():
    mech = parse_mechanism("SPECIES\nH O2 OH O\nEND\nREACTIONS KCAL/MOLE MOLECULES ! units\nH+O2=OH+O 1e13 0 0\nEND\n")
    assert mech.ea_units == "KCAL/MOLE" and mech.a_conc_basis == "MOLECULES" and len(mech.reactions) == 1


# --- a reaction may name only the species the SPECIES section declares ------------------------------------------


def _refused(text):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(text)
    message = str(exc.value)
    assert message.isascii() and "\n" not in message
    return message


def test_an_undeclared_participant_is_refused_naming_the_line():
    message = _refused("SPECIES\nH H2\nEND\nREACTIONS\nH+H+X<=>H2+X  1.0E+10 0.0 0.0\nEND\n")
    assert message == (
        "Reaction section line 5: 'X' is not declared in the SPECIES section; a reaction may name only "
        "declared species -- 'H+H+X<=>H2+X  1.0E+10 0.0 0.0'"
    )


def test_several_undeclared_names_are_listed_up_to_five():
    message = _refused("SPECIES\nH\nEND\nREACTIONS\nH+A+B<=>C+D+E+F+G  1.0 0.0 0.0\nEND\n")
    assert message.startswith(
        "Reaction section line 5: 'A', 'B', 'C', 'D', 'E', ... are not declared in the SPECIES section; "
    )
    two = _refused("SPECIES\nH\nEND\nREACTIONS\nH+A<=>B+A  1.0 0.0 0.0\nEND\n")
    assert two.startswith("Reaction section line 5: 'A', 'B' are not declared in the SPECIES section; ")


def test_an_undeclared_efficiency_collider_is_refused_naming_its_line():
    text = "SPECIES\nH H2\nEND\nREACTIONS\nH+H+M<=>H2+M  1.0E+17 -1.0 0.0\n    H2/2.0/ XX/3.0/\nEND\n"
    message = _refused(text)
    assert message == (
        "Reaction section line 6: 'XX' is not declared in the SPECIES section; a reaction may name only "
        "declared species -- 'H2/2.0/ XX/3.0/'"
    )


def test_an_undeclared_falloff_collider_is_refused():
    text = "SPECIES\nH H2\nEND\nREACTIONS\nH+H(+N2)<=>H2(+N2)  1.0E+17 -1.0 0.0\n    LOW/1 2 3/\nEND\n"
    message = _refused(text)
    assert message.startswith("Reaction section line 5: 'N2' is not declared in the SPECIES section; ")


def test_a_declared_falloff_collider_and_the_plain_third_body_need_no_declaration():
    text = (
        "SPECIES\nH H2 N2\nEND\nREACTIONS\n"
        "H+H(+N2)<=>H2(+N2)  1.0E+17 -1.0 0.0\n    LOW/1 2 3/\n"
        "H+H+M<=>H2+M  1.0E+17 -1.0 0.0\n"
        "H+H(+M)<=>H2(+M)  1.0E+17 -1.0 0.0\n    LOW/1 2 3/\nEND\n"
    )
    assert len(parse_mechanism(text).reactions) == 3


def test_an_empty_species_section_refuses_every_reaction():
    message = _refused("SPECIES\nEND\nREACTIONS\nA=>B  1.0 0.0 0.0\nEND\n")
    assert message.startswith("Reaction section line 4: 'A', 'B' are not declared in the SPECIES section; ")
    assert message.endswith("(the SPECIES section declares no species)")


def test_a_file_without_a_species_section_refuses_its_reactions():
    message = _refused("REACTIONS\nA=>B  1.0 0.0 0.0\nEND\n")
    assert message.startswith("Reaction section line 2: 'A', 'B' are not declared in the SPECIES section; ")
    assert message.endswith("(the file has no SPECIES section)")


def test_an_undeclared_name_beside_a_declared_ion_gets_the_no_reading_message():
    message = _ion_refused("A+ B", "UNDECL + A+ => B")
    assert message.startswith("Reaction section line 5: no reading of the side 'UNDECL + A+' uses only declared")
    assert "(not declared: 'UNDECL')" in message


# --- one fall-off collider per reaction -------------------------------------------------------------------------


def _falloff_text(equation):
    return f"SPECIES\nH O2 HO2 N2 AR\nEND\nREACTIONS\n{equation}  1.0E10 0.0 0.0\n    LOW/1.0 2.0 3.0/\nEND\n"


@pytest.mark.parametrize(
    "equation, names",
    [
        ("H+O2(+N2)<=>HO2(+XX)", "'N2' and 'XX'"),
        ("H+O2(+M)<=>HO2(+XX)", "'M' and 'XX'"),
        ("H+O2(+N2)<=>HO2(+AR)", "'N2' and 'AR'"),
        ("H+O2(+N2)<=>HO2(+M)", "'N2' and 'M'"),
        ("H+O2(+AR)<=>HO2(+ar)", "'AR' and 'ar'"),
    ],
)
def test_a_fall_off_collider_that_differs_between_the_two_sides_is_refused(equation, names):
    message = _refused(_falloff_text(equation))
    assert message == (
        f"Reaction section line 5: the fall-off collider differs between the two sides ({names}); "
        f"tckdb-chemkin does not choose -- {ascii(equation + '  1.0E10 0.0 0.0')}"
    )


@pytest.mark.parametrize(
    "equation, side, names",
    [
        ("H+O2(+N2)(+XX)<=>HO2(+N2)", "left", "'N2', 'XX'"),
        ("H+O2(+M)<=>HO2(+N2)(+N2)", "right", "'N2', 'N2'"),
        ("H(+M)+O2(+M)<=>HO2(+M)", "left", "'M', 'M'"),
    ],
)
def test_a_side_with_more_than_one_fall_off_collider_is_refused(equation, side, names):
    message = _refused(_falloff_text(equation))
    assert message == (
        f"Reaction section line 5: the {side} side states more than one fall-off collider ({names}); "
        f"tckdb-chemkin does not choose -- {ascii(equation + '  1.0E10 0.0 0.0')}"
    )


@pytest.mark.parametrize(
    "equation, collider",
    [
        ("H+O2(+N2)<=>HO2(+N2)", "N2"),
        ("H+O2(+M)<=>HO2(+m)", "M"),
        ("H+O2(+m)<=>HO2(+M)", "m"),
        ("H+O2(+M)<=>HO2(+M)", "M"),
        # A group on one side only is read as a fall-off with that collider, as it always was.
        ("H+O2(+M)<=>HO2", "M"),
        ("H+O2<=>HO2(+N2)", "N2"),
    ],
)
def test_matching_and_one_sided_fall_off_colliders_are_still_read(equation, collider):
    rxn = parse_mechanism(_falloff_text(equation)).reactions[0]
    assert rxn.is_falloff and rxn.falloff_collider == collider
    assert rxn.reactants == [(1, "H"), (1, "O2")] and rxn.products == [(1, "HO2")]


def _eff_text(*lines):
    body = "".join(f"    {line}\n" for line in lines)
    return f"SPECIES\nH H2 H2O AR XX\nEND\nREACTIONS\nH+H+M<=>H2+M  1.0E17 -1.0 0.0\n{body}END\n"


@pytest.mark.parametrize(
    "lines, line_no, dangling, echoed",
    [
        (["H2/2.0/ XX"], 6, "XX", "H2/2.0/ XX"),
        (["H2/2.0/ XX/"], 6, "XX", "H2/2.0/ XX/"),
        (["H2/2.0/ H2O/", "6.0/"], 6, "H2O", "H2/2.0/ H2O/"),
        (["H2/2.0/", "H2O/6.0/ AR"], 7, "AR", "H2O/6.0/ AR"),
        (["H2/2.0/", "6.0/"], 7, "6.0", "6.0/"),
    ],
)
def test_an_efficiency_line_with_a_name_but_no_number_is_refused_naming_the_line(lines, line_no, dangling, echoed):
    message = _refused(_eff_text(*lines))
    assert message == (
        f"Reaction section line {line_no}: the efficiency line ends with {ascii(dangling)} and no efficiency "
        f"after it (a collider is written NAME/value/) -- {ascii(echoed)}"
    )


@pytest.mark.parametrize(
    "lines, name, values",
    [
        (["H2/2.0/", "H2/3.0/"], "H2", "2.0 and 3.0"),
        (["H2/2.0/ AR/0.7/ H2/3.0/"], "H2", "2.0 and 3.0"),
        (["H2/2.0/", "H2/2.0/"], "H2", "2.0 and 2.0"),
    ],
)
def test_a_collider_given_twice_for_one_reaction_is_refused_even_with_the_same_value(lines, name, values):
    message = _refused(_eff_text(*lines))
    assert message.startswith(
        f"Reaction section line {5 + len(lines) if len(lines) > 1 else 6}: the collider {ascii(name)} is "
        f"given an efficiency twice for this reaction ({values}); tckdb-chemkin does not choose -- "
    )


def test_the_same_collider_in_two_reactions_and_whole_lists_are_still_read():
    text = (
        "SPECIES\nH H2 H2O AR\nEND\nREACTIONS\n"
        "H+H+M<=>H2+M  1.0E17 -1.0 0.0\n    H2/2.0/ H2O/6.0/\n    AR/0.7/\n"
        "H+H+M<=>H2+M  2.0E17 -1.0 0.0\n    H2/3.0/ H2O /5.0/ AR / 0.5 /\nEND\n"
    )
    first, second = parse_mechanism(text).reactions
    assert first.efficiencies == {"H2": 2.0, "H2O": 6.0, "AR": 0.7}
    assert second.efficiencies == {"H2": 3.0, "H2O": 5.0, "AR": 0.5}


def test_an_undeclared_collider_on_both_sides_is_refused_as_undeclared():
    message = _refused(_falloff_text("H+O2(+XX)<=>HO2(+XX)"))
    assert message.startswith("Reaction section line 5: 'XX' is not declared in the SPECIES section; ")


# --- arrows -------------------------------------------------------------------


def _arrow_mechanism(reaction_line):
    return f"SPECIES\nA B\nEND\nREACTIONS\n{reaction_line}\nEND\n"


@pytest.mark.parametrize(
    ("arrow", "reversible"),
    [("<=>", True), ("=", True), ("=>", False)],
)
def test_the_three_chemkin_arrows_are_read_as_before(arrow, reversible):
    (reaction,) = parse_mechanism(_arrow_mechanism(f"A {arrow} B  1.0E+10 0.0 0.0")).reactions
    assert reaction.reversible is reversible
    assert reaction.reactants == [(1, "A")] and reaction.products == [(1, "B")]


@pytest.mark.parametrize("line", ["A <= B  1.0E+10 0.0 0.0", "A<=B  1.0E+10 0.0 0.0", "A <=B  1.0E+10 0.0 0.0"])
def test_a_less_than_equals_arrow_is_refused(line):
    from tckdb_chemkin.parser import ChemkinParseError

    with pytest.raises(ChemkinParseError) as exc:
        parse_mechanism(_arrow_mechanism(line))
    assert str(exc.value) == (
        "Reaction section line 5: '<=' is not a CHEMKIN arrow (the arrows are '=', '<=>' and '=>') -- "
        f"{line!r}"
    )
    assert str(exc.value).isascii()


def test_a_less_than_equals_in_a_comment_is_not_an_arrow():
    mech = parse_mechanism(_arrow_mechanism("A <=> B  1.0E+10 0.0 0.0  ! rate for A <= B"))
    (reaction,) = mech.reactions
    assert reaction.reversible is True
