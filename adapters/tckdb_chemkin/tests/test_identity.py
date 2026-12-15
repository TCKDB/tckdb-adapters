"""M2: identity resolution (RMG adjlist + CSV), fail-loud, formula cross-check."""

import itertools
import random
import re
from pathlib import Path

import pytest
from rdkit import Chem, rdBase

from tckdb_chemkin import identity
from tckdb_chemkin.ast import SpeciesDecl
from tckdb_chemkin.identity import (
    IdentityResolutionError,
    IdentityResolver,
    MissingMultiplicity,
    StructureProblem,
    parse_species_dictionary,
    parse_species_map_csv,
    species_from_smiles,
)
from tckdb_chemkin.parser import parse_mechanism

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


def canon(smiles):
    return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.fixture
def rmg_dict():
    return parse_species_dictionary(read("species_dictionary.txt"))


def test_adjlist_radical_ch3(rmg_dict):
    ch3 = rmg_dict["CH3"]
    assert ch3.smiles == canon("[CH3]")
    assert ch3.multiplicity == 2
    assert ch3.charge == 0
    assert ch3.formula == {"C": 1, "H": 3}
    assert ch3.source == "rmg_dict"


def test_adjlist_closed_shell_ch4(rmg_dict):
    ch4 = rmg_dict["CH4"]
    assert ch4.smiles == canon("C")
    assert ch4.multiplicity == 1
    assert ch4.formula == {"C": 1, "H": 4}


def test_adjlist_triplet_o2(rmg_dict):
    o2 = rmg_dict["O2"]
    assert o2.smiles == canon("[O][O]")
    assert o2.multiplicity == 3


def test_adjlist_atomic_oxygen_triplet(rmg_dict):
    o = rmg_dict["O"]
    assert o.smiles == canon("[O]")
    assert o.multiplicity == 3  # ground-state triplet O


def test_adjlist_hydroxyl(rmg_dict):
    oh = rmg_dict["OH"]
    assert oh.smiles == canon("[OH]")
    assert oh.multiplicity == 2


def test_csv_map_with_explicit_charge_multiplicity():
    m = parse_species_map_csv(read("species_map.csv"))
    assert m["CH3"].smiles == canon("[CH3]")
    assert m["CH3"].multiplicity == 2
    assert m["CH4"].multiplicity == 1


def test_full_mechanism_resolves(rmg_dict):
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    resolver = IdentityResolver(rmg_dict=rmg_dict)
    resolved = resolver.resolve_mechanism(mech)
    # every SPECIES name resolved (AR via bath gas)
    assert set(mech.species_names).issubset(resolved)


def test_csv_takes_priority_over_rmg_dict(rmg_dict):
    csv_map = {"CH4": species_from_smiles("CH4", "C", multiplicity=1, source="csv")}
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg_dict)
    assert resolver.resolve_one(SpeciesDecl(name="CH4")).source == "csv"


def test_inline_comment_smiles():
    text = (
        "SPECIES\n"
        "FOO  ! SMILES=CCO  MULT=1\n"
        "END\n"
    )
    mech = parse_mechanism(text)
    resolver = IdentityResolver()
    resolved = resolver.resolve_one(mech.species[0])
    assert resolved is not None
    assert resolved.smiles == canon("CCO")
    assert resolved.source == "comment"


# --- fail-loud behaviour --------------------------------------------------


def test_unmapped_species_fails_loud(rmg_dict):
    text = (
        "SPECIES\nH2 XYZ ZZZ\nEND\n"
        "REACTIONS\nH2 + XYZ <=> ZZZ  1.0 0.0 0.0\nEND\n"
    )
    mech = parse_mechanism(text)
    resolver = IdentityResolver(rmg_dict=rmg_dict)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert "XYZ" in exc.value.unmapped
    assert "ZZZ" in exc.value.unmapped
    assert "XYZ" in str(exc.value)


def test_formula_mismatch_fails_loud(rmg_dict):
    # Map CH4 to water; its resolved formula H2O1 disagrees with the C1H4
    # NASA thermo composition for CH4 -> hard error.
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    bad_csv = {"CH4": species_from_smiles("CH4", "O", multiplicity=1, source="csv")}
    resolver = IdentityResolver(csv_map=bad_csv, rmg_dict=rmg_dict)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert "CH4" in exc.value.mismatches


def test_allow_pseudo_maps_lump(rmg_dict):
    csv_map = parse_species_map_csv("LUMP123,,0,2\n")
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg_dict, allow_pseudo=True)
    res = resolver.resolve_one(SpeciesDecl(name="LUMP123"))
    assert res is not None
    assert res.molecule_kind == "pseudo"


# --- spin from a TCKDB export's MULT= comment ------------------------------


def test_inline_comment_mult_separates_spin_states_of_one_structure():
    mech = parse_mechanism(
        "SPECIES\n"
        "CH2_T  ! SMILES=[CH2]  MULT=3\n"
        "CH2_S  ! SMILES=[CH2]  MULT=1\n"
        "END\n"
    )
    resolver = IdentityResolver()
    triplet, singlet = (resolver.resolve_one(d) for d in mech.species)
    assert (triplet.smiles, triplet.multiplicity) == (canon("[CH2]"), 3)
    assert (singlet.smiles, singlet.multiplicity) == (canon("[CH2]"), 1)


def test_inline_comment_mult_is_read_beside_stereo_tokens():
    mech = parse_mechanism("SPECIES\nFOO  ! SMILES=C/C=C/C  MULT=1  STEREO=E ref=sp_1\nEND\n")
    resolved = IdentityResolver().resolve_one(mech.species[0])
    assert resolved.multiplicity == 1
    assert resolved.smiles == canon("C/C=C/C")


# --- RMG formal charge (c+1 / c-1 / c+2) ------------------------------------

_CHARGED = """\
CO(11)
multiplicity 1
1 C u0 p1 c-1 {2,T}
2 O u0 p1 c+1 {1,T}

"""


def test_species_dictionary_reads_signed_charges():
    resolved = parse_species_dictionary(_CHARGED)["CO(11)"]
    assert resolved.charge == 0
    assert resolved.smiles == canon("[C-]#[O+]")


def test_species_dictionary_reads_a_net_charge():
    text = "OH-(1)\n1 O u0 p3 c-1 {2,S}\n2 H u0 p0 c0 {1,S}\n\n"
    resolved = parse_species_dictionary(text)["OH-(1)"]
    assert resolved.charge == -1


def test_unreadable_atom_line_is_an_error_not_skipped():
    text = "BAD(1)\n1 C u0 p0 c? {2,S}\n2 H u0 p0 c0 {1,S}\n\n"
    with pytest.raises(ValueError, match=r"BAD\(1\).*c\?"):
        parse_species_dictionary(text)


# --- MULT validation ----------------------------------------------------------


def _comment_species(comment):
    mech = parse_mechanism(f"SPECIES\nFOO  ! {comment}\nEND\n")
    return IdentityResolver().resolve_one(mech.species[0])


@pytest.mark.parametrize("token", ["0", "1.0", "x", "-1", "3x"])
def test_mult_must_be_a_whole_number_at_least_one(token):
    with pytest.raises(ValueError, match=r"FOO.*MULT"):
        _comment_species(f"SMILES=[CH2]  MULT={token}")


@pytest.mark.parametrize(
    "smiles, mult",
    [("[CH2]", 2), ("CC", 2), ("[CH3]", 1), ("[O]", 2), ("[OH]", 1)],
)
def test_mult_with_the_wrong_parity_for_the_electron_count_is_refused(smiles, mult):
    with pytest.raises(ValueError, match=r"FOO.*disagrees"):
        _comment_species(f"SMILES={smiles}  MULT={mult}")


def test_mult_key_is_case_insensitive_but_a_whole_token():
    assert _comment_species("SMILES=[CH2]  mult=1").multiplicity == 1
    # STEREO_MULT= is some other key, not this one, so no multiplicity is stated.
    with pytest.raises(IdentityResolutionError):
        _comment_species("SMILES=[CH2]  STEREO_MULT=7")


# --- RMG labels and isotopes ----------------------------------------------------


def test_labelled_atoms_are_parsed():
    text = "CH3(1)\n1 *1 C u1 p0 c0 {2,S} {3,S} {4,S}\n2 H u0 p0 c0 {1,S}\n3 H u0 p0 c0 {1,S}\n4 H u0 p0 c0 {1,S}\n\n"
    resolved = parse_species_dictionary(text)["CH3(1)"]
    assert resolved.smiles == canon("[CH3]")
    assert resolved.multiplicity == 2


def test_isotope_tag_is_carried_into_the_smiles():
    text = "CH4(1)\n1 C u0 p0 c0 i13 {2,S} {3,S} {4,S} {5,S}\n" + "".join(
        f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5)
    ) + "\n"
    resolved = parse_species_dictionary(text)["CH4(1)"]
    assert resolved.smiles == canon("[13CH4]")


@pytest.mark.parametrize("line", ["1 *x C u0 p0 c0 {2,S}", "1 C u0 p0 c0 j13 {2,S}", "1 C uX p0 c0 {2,S}"])
def test_any_atom_like_line_that_does_not_parse_raises(line):
    with pytest.raises(ValueError, match="Malformed adjacency-list atom line"):
        parse_species_dictionary(f"BAD(1)\n{line}\n2 H u0 p0 c0 {{1,S}}\n\n")


# --- a multiplicity is stated, never derived from a SMILES ------------------------


def _resolve(mech_text, csv_text=None, rmg_text=None):
    resolver = IdentityResolver(
        csv_map=parse_species_map_csv(csv_text) if csv_text is not None else {},
        rmg_dict=parse_species_dictionary(rmg_text) if rmg_text is not None else {},
    )
    return resolver.resolve_mechanism(parse_mechanism(mech_text))


def _single_missing(exc_info, name, source, row):
    missing = exc_info.value.missing_multiplicity
    assert [(m.name, m.source, m.row) for m in missing] == [(name, source, row)]


def test_csv_o2_without_multiplicity_is_refused():
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve("SPECIES\nO2\nEND\n", "O2,O=O\n")
    _single_missing(exc, "O2", "csv", 1)


def test_csv_co_without_multiplicity_is_refused():
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve("SPECIES\nCO\nEND\n", "CO,[C]=O\n")
    _single_missing(exc, "CO", "csv", 1)


def test_csv_explicit_multiplicity_wins():
    m = parse_species_map_csv("O2,O=O,0,3\nCO,[C]=O,0,1\nO2b,O=O,,3\n")
    assert m["O2"].multiplicity == 3
    assert m["CO"].multiplicity == 1
    assert (m["O2b"].multiplicity, m["O2b"].charge) == (3, 0)


def test_csv_multiplicity_with_wrong_parity_is_refused():
    with pytest.raises(ValueError, match=r"row 1.*disagrees"):
        parse_species_map_csv("O2,O=O,0,2\n")
    with pytest.raises(ValueError, match=r"row 1.*disagrees"):
        parse_species_map_csv("CH3,[CH3],0,1\n")


@pytest.mark.parametrize("token", ["0", "1.0", "x", "-1", "+3"])
def test_csv_multiplicity_must_be_a_whole_number(token):
    with pytest.raises(ValueError, match=r"row 1.*multiplicity.*whole number"):
        parse_species_map_csv(f"O2,O=O,0,{token}\n")


def test_csv_parity_uses_the_charge_that_is_sent():
    # [CH3+] has 8 electrons: it takes an odd multiplicity, not the even one a neutral CH3 takes.
    assert parse_species_map_csv("X,[CH3+],1,1\n")["X"].multiplicity == 1
    with pytest.raises(ValueError, match=r"row 1.*multiplicity 2 disagrees"):
        parse_species_map_csv("X,[CH3+],1,2\n")


def test_csv_row_the_mechanism_never_uses_does_not_block():
    resolved = _resolve("SPECIES\nCH4\nEND\n", "CH4,C,0,1\nZZ,O=O\n")
    assert resolved["CH4"].multiplicity == 1


def test_csv_row_without_multiplicity_does_not_fall_through(rmg_dict):
    # The dictionary states O2 as a triplet; the CSV row wins the name and is refused.
    resolver = IdentityResolver(csv_map=parse_species_map_csv("O2,O=O\n"), rmg_dict=rmg_dict)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nO2\nEND\n"))
    _single_missing(exc, "O2", "csv", 1)
    # The same holds for a name the bath-gas table also knows.
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve("SPECIES\nAR\nEND\n", "AR,[Ar]\n")
    _single_missing(exc, "AR", "csv", 1)


def test_comment_smiles_without_mult_is_refused():
    mech = parse_mechanism("SPECIES\nOXY  ! SMILES=O=O\nEND\n")
    resolver = IdentityResolver()
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    _single_missing(exc, "OXY", "comment", None)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_one(mech.species[0])
    _single_missing(exc, "OXY", "comment", None)


def test_comment_smiles_with_mult_is_accepted():
    mech = parse_mechanism("SPECIES\nOXY  ! SMILES=O=O  MULT=3\nEND\n")
    assert IdentityResolver().resolve_mechanism(mech)["OXY"].multiplicity == 3


_MIXED_MECH = "SPECIES\nOXY\nCMO  ! SMILES=[C]=O\nQQQ\nEND\n"


def test_missing_multiplicities_are_reported_together():
    csv_text = "name,smiles,charge,multiplicity\nOXY,O=O\n"
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve(_MIXED_MECH, csv_text)
    msg = str(exc.value)
    for fragment in ("OXY", "species-map row 2", "fourth column", "CMO", "MULT=<n>", "SPECIES entry CMO"):
        assert fragment in msg
    assert exc.value.unmapped == ["QQQ"]
    assert [(m.name, m.source) for m in exc.value.missing_multiplicity] == [("CMO", "comment"), ("OXY", "csv")]


def test_missing_multiplicity_message_suggests_no_value():
    # The only numbers are the count of species and the row, so no value is hinted.
    csv_text = "# map\n#\n\n#\nOXY,O=O\n"
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve("SPECIES\nOXY\nCMO  ! SMILES=[C]=O\nEND\n", csv_text)
    msg = str(exc.value)
    assert set(re.findall(r"\d+", msg)) == {"2", "5"}
    assert not re.search(r"MULT\s*=\s*\d", msg)


def test_missing_multiplicity_message_text():
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve("SPECIES\nO2\nCO  ! SMILES=[C]=O\nEND\n", "# map\nname,smiles\nO2,O=O\n")
    assert str(exc.value) == (
        "2 problems in the structure inputs:\n"
        "Multiplicity not stated for 2 species. The adapter does not derive a multiplicity "
        "from a SMILES; state it and run again:\n"
        "  CO: the structure comment on SPECIES entry CO has SMILES= and no MULT=. "
        "Add MULT=<n> to that comment.\n"
        "  O2: species-map row 3 has no multiplicity. Add it as the fourth column of that row "
        "(name,smiles,charge,multiplicity; charge may be left empty)."
    )


def test_species_from_smiles_requires_a_multiplicity():
    with pytest.raises(TypeError):
        species_from_smiles("X", "[CH3]")


def test_species_from_smiles_checks_parity():
    with pytest.raises(ValueError):
        species_from_smiles("X", "O=O", multiplicity=2)


@pytest.mark.parametrize(
    "name, smiles", [("AR", "[Ar]"), ("HE", "[He]"), ("NE", "[Ne]"), ("N2", "N#N")]
)
def test_bath_gases_are_singlets_from_the_table(name, smiles):
    mech = parse_mechanism(f"SPECIES\n{name}\nEND\n")
    res = IdentityResolver().resolve_mechanism(mech)[name]
    assert res.smiles == canon(smiles)
    assert (res.multiplicity, res.source) == (1, "bath_gas")


# --- the RMG multiplicity line --------------------------------------------------

_CH3_ATOMS = (
    "1 C u1 p0 c0 {2,S} {3,S} {4,S}\n2 H u0 p0 c0 {1,S}\n3 H u0 p0 c0 {1,S}\n4 H u0 p0 c0 {1,S}\n"
)
_CH4_ATOMS = "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}\n" + "".join(
    f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5)
)
_C2H4_BIRADICAL_ATOMS = (
    "1 C u1 p0 c0 {2,S} {3,S} {4,S}\n2 C u1 p0 c0 {1,S} {5,S} {6,S}\n"
    + "".join(f"{i} H u0 p0 c0 {{{c},S}}\n" for i, c in ((3, 1), (4, 1), (5, 2), (6, 2)))
)


def _adjlist(label, atoms, *extra_lines):
    return label + "\n" + "".join(f"{ln}\n" for ln in extra_lines) + atoms + "\n"


def test_adjlist_multiplicity_line_is_used():
    singlet = parse_species_dictionary(_adjlist("C2H4(1)", _C2H4_BIRADICAL_ATOMS, "multiplicity 1"))
    triplet = parse_species_dictionary(_adjlist("C2H4(2)", _C2H4_BIRADICAL_ATOMS, "multiplicity 3"))
    assert singlet["C2H4(1)"].multiplicity == 1
    assert triplet["C2H4(2)"].multiplicity == 3


def test_adjlist_multiplicity_line_with_wrong_parity_is_refused():
    with pytest.raises(ValueError, match=r"CH3\(1\).*disagrees"):
        parse_species_dictionary(_adjlist("CH3(1)", _CH3_ATOMS, "multiplicity 1"))


def test_adjlist_multiplicity_above_the_unpaired_count_is_refused():
    with pytest.raises(ValueError, match=r"CH4\(1\).*unpaired"):
        parse_species_dictionary(_adjlist("CH4(1)", _CH4_ATOMS, "multiplicity 3"))


@pytest.mark.parametrize(
    "lines",
    [
        ["multiplicity [1,2]"],
        ["multiplicity x"],
        ["multiplicity 1 2"],
        ["multiplicity"],
        ["multiplicity 1", "multiplicity 1"],
    ],
)
def test_adjlist_multiplicity_line_must_be_one_whole_number(lines):
    with pytest.raises(ValueError, match=r"CH4\(1\)"):
        parse_species_dictionary(_adjlist("CH4(1)", _CH4_ATOMS, *lines))


def test_adjlist_without_a_line_uses_the_formats_rule(rmg_dict):
    # The RMG format defines an absent line as unpaired electrons + 1.
    assert [rmg_dict[n].multiplicity for n in ("CH3", "O", "CH4")] == [2, 3, 1]


# --- the RMG block admits only atom lines and RMG's keyword lines -----------------

_O2_ATOMS = "1 O u1 p2 c0 {2,S}\n2 O u1 p2 c0 {1,S}\n"


@pytest.mark.parametrize(
    "line",
    ["mult 1", "multiplicity1", "spin 1", "Multiplicity: 1"],
)
def test_adjlist_line_that_is_not_an_atom_or_a_keyword_is_refused(line):
    # A mistyped multiplicity line must not fall back to unpaired electrons + 1.
    with pytest.raises(ValueError, match=r"O2\(1\)"):
        parse_species_dictionary(_adjlist("O2(1)", _O2_ATOMS, line))


def test_adjlist_block_without_a_label_is_refused():
    with pytest.raises(ValueError, match="label"):
        parse_species_dictionary("multiplicity 1\n" + _O2_ATOMS + "\n")
    with pytest.raises(ValueError, match="label"):
        parse_species_dictionary(_O2_ATOMS + "\n")


@pytest.mark.parametrize("line", ["metal Fe", "facet 111"])
def test_adjlist_metal_and_facet_lines_are_accepted_and_unused(line):
    # RMG's molecule reader accepts these keyword lines beside the atoms.
    resolved = parse_species_dictionary(_adjlist("CH4(1)", _CH4_ATOMS, line))["CH4(1)"]
    assert resolved.multiplicity == 1


@pytest.mark.parametrize("line", ["metal [Cu,Fe]", "metal", "facet [111]", "facet 1 2"])
def test_adjlist_metal_and_facet_lines_must_have_the_molecule_form(line):
    with pytest.raises(ValueError, match=r"CH4\(1\)"):
        parse_species_dictionary(_adjlist("CH4(1)", _CH4_ATOMS, line))


# --- ASCII digits only ---------------------------------------------------------------

_FULLWIDTH_THREE = "\uff13"


def _assert_refused_in_ascii(exc_info):
    assert "whole number" in str(exc_info.value)
    assert str(exc_info.value).isascii()


def test_fullwidth_digits_are_not_a_multiplicity_in_the_csv():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv(f"O2,O=O,0,{_FULLWIDTH_THREE}\n")
    _assert_refused_in_ascii(exc)


def test_fullwidth_digits_are_not_a_multiplicity_in_mult():
    with pytest.raises(ValueError) as exc:
        _comment_species(f"SMILES=O=O  MULT={_FULLWIDTH_THREE}")
    _assert_refused_in_ascii(exc)


def test_fullwidth_digits_are_not_a_multiplicity_on_the_rmg_line():
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_adjlist("O2(1)", _O2_ATOMS, f"multiplicity {_FULLWIDTH_THREE}"))
    _assert_refused_in_ascii(exc)


def test_a_mistyped_rmg_line_is_reported_in_ascii():
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_adjlist("O2(1)", _O2_ATOMS, f"mult {_FULLWIDTH_THREE}"))
    assert str(exc.value).isascii()


# --- conflicting statements are refused, not resolved by order -----------------------


def test_csv_second_row_for_a_name_is_refused():
    with pytest.raises(ValueError, match=r"'O2'.*rows 1 and 3"):
        parse_species_map_csv("O2,O=O\nCH4,C,0,1\nO2,O=O,0,1\n")


def test_comment_with_two_mult_tokens_is_refused():
    with pytest.raises(ValueError, match=r"FOO.*MULT"):
        _comment_species("SMILES=O=O  MULT=1  MULT=3")


def test_comment_with_two_smiles_tokens_is_refused():
    with pytest.raises(ValueError, match=r"FOO.*SMILES"):
        _comment_species("SMILES=O=O  SMILES=C  MULT=3")


# --- a stated multiplicity has an upper bound --------------------------------------


def test_csv_multiplicity_above_what_the_electrons_allow_is_refused():
    with pytest.raises(ValueError, match=r"row 1.*higher than the electron count") as exc:
        parse_species_map_csv("X,[H],,4\n")
    assert str(exc.value).isascii()
    # The message names no limit and offers no replacement value.
    assert not re.search(r"\b2\b|plus one|at most", str(exc.value))


def test_csv_multiplicity_up_to_the_electron_bound_is_accepted():
    m = parse_species_map_csv("X,[H],,2\nO,[O],,5\n")
    assert (m["X"].multiplicity, m["O"].multiplicity) == (2, 5)


def test_rmg_multiplicity_keeps_its_own_tighter_bound():
    # 10 electrons would allow 11, but 0 unpaired electrons are stated.
    with pytest.raises(ValueError, match="unpaired"):
        parse_species_dictionary(_adjlist("CH4(1)", _CH4_ATOMS, "multiplicity 5"))


# --- a UTF-8 byte-order mark ------------------------------------------------------------

_BOM = "\ufeff"


def test_csv_header_after_a_byte_order_mark_is_skipped():
    m = parse_species_map_csv(_BOM + "name,smiles,charge,multiplicity\nCH4,C,0,1\n")
    assert m["CH4"].multiplicity == 1


def test_csv_data_row_after_a_byte_order_mark_is_read():
    assert parse_species_map_csv(_BOM + "CH4,C,0,1\n")["CH4"].multiplicity == 1


def test_species_dictionary_after_a_byte_order_mark_is_read():
    text = _BOM + _adjlist("CH4(1)", _CH4_ATOMS)
    assert parse_species_dictionary(text)["CH4(1)"].multiplicity == 1


# --- user input echoed in an error is ASCII --------------------------------------------

_E_ACUTE = "\u00e9"


def _assert_ascii_error(exc_info, fragment):
    msg = str(exc_info.value)
    assert fragment in msg
    assert msg.isascii()


def test_non_ascii_name_in_a_duplicate_row_error_is_ascii():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv(f"O2{_E_ACUTE},O=O\nO2{_E_ACUTE},O=O,0,1\n")
    _assert_ascii_error(exc, "mapped twice")


def test_non_ascii_name_in_a_parity_error_is_ascii():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv(f"O2{_E_ACUTE},O=O,0,2\n")
    _assert_ascii_error(exc, "disagrees")


def test_non_ascii_charge_in_the_csv_is_an_ascii_error():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv(f"X,C,{_E_ACUTE},1\n")
    _assert_ascii_error(exc, "charge")


def test_non_ascii_names_in_the_missing_multiplicity_block_are_ascii():
    mech = f"SPECIES\nO2{_E_ACUTE}\nC{_E_ACUTE}  ! SMILES=[C]=O\nQ{_E_ACUTE}\nEND\n"
    with pytest.raises(IdentityResolutionError) as exc:
        _resolve(mech, f"O2{_E_ACUTE},O=O\n")
    _assert_ascii_error(exc, "species-map row 1")
    assert exc.value.unmapped == [f"Q{_E_ACUTE}"]


def test_non_ascii_names_in_a_formula_mismatch_are_ascii():
    exc = IdentityResolutionError(mismatches={f"C{_E_ACUTE}": ("H2O1", "C1H4")})
    assert str(exc).isascii()


def test_non_ascii_label_in_an_rmg_line_error_is_ascii():
    label = f"CH3{_E_ACUTE}"
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_adjlist(label, _CH3_ATOMS, "mult 2"))
    _assert_ascii_error(exc, "Unrecognised line")
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_adjlist(label, _CH3_ATOMS, "multiplicity 1"))
    _assert_ascii_error(exc, "disagrees")
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_adjlist(label, _CH3_ATOMS, "1 C u0 p0 c? {2,S}"))
    _assert_ascii_error(exc, "Malformed")


def test_non_ascii_smiles_error_is_ascii():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv(f"X,X{_E_ACUTE},0,1\n")
    _assert_ascii_error(exc, "SMILES")


# --- a structure comment key has a left boundary ---------------------------------------


def test_a_longer_key_ending_in_smiles_is_not_a_structure_comment():
    mech = parse_mechanism("SPECIES\nFOO  ! CANONICAL_SMILES=C\nEND\n")
    with pytest.raises(IdentityResolutionError) as exc:
        IdentityResolver().resolve_mechanism(mech)
    assert exc.value.unmapped == ["FOO"]


def test_a_longer_key_ending_in_smiles_is_not_a_second_smiles_token():
    resolved = _comment_species("SMILES=O=O  MULT=3  CANONICAL_SMILES=O=O")
    assert (resolved.smiles, resolved.multiplicity) == (canon("O=O"), 3)


def test_the_colon_form_of_smiles_still_works():
    resolved = _comment_species("SMILES: O=O  MULT=3")
    assert (resolved.smiles, resolved.multiplicity) == (canon("O=O"), 3)


# --- a CSV charge must agree with the SMILES ---------------------------------------------


def test_csv_charge_that_disagrees_with_the_smiles_is_refused():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv("X,[CH3],1,1\n")
    msg = str(exc.value)
    assert "'X'" in msg and "row 1" in msg
    assert "charge 1" in msg and "formal charge 0" in msg
    # The message points at neither value as the one to change.
    assert "correct whichever is wrong" in msg
    assert "left empty" not in msg and "must be written" not in msg
    assert msg.isascii()


@pytest.mark.parametrize("row", ["X,[CH3+],0,1", "X,C,-1,1", "X,[O-],0,2"])
def test_csv_charge_that_differs_from_the_smiles_in_either_direction_is_refused(row):
    with pytest.raises(ValueError, match=r"row 1.*disagrees with the formal charge"):
        parse_species_map_csv(row + "\n")


@pytest.mark.parametrize(
    "row, charge",
    [
        ("X,[CH3+],1,1", 1),
        ("X,[NH4+],1,1", 1),
        ("X,[CH3+],,1", 1),  # an empty cell takes the formal charge of the SMILES
        ("X,[O-],-1,2", -1),
        ("X,[CH3],0,2", 0),
        ("X,C,,1", 0),
    ],
)
def test_csv_charge_that_agrees_with_the_smiles_or_is_empty_is_accepted(row, charge):
    assert parse_species_map_csv(row + "\n")["X"].charge == charge


def test_species_from_smiles_refuses_a_charge_that_disagrees_with_the_smiles():
    with pytest.raises(ValueError, match=r"charge 1 disagrees with the formal charge 0"):
        species_from_smiles("X", "[CH3]", 1, multiplicity=1)
    assert species_from_smiles("X", "[CH3+]", 1, multiplicity=1).charge == 1


# --- one report for every problem -------------------------------------------------------

# One row per problem; the numbers are the CSV line numbers.
_BAD_CSV = (
    "A,O=O,0,2\n"  # 1 wrong parity
    "B,[CH3],1,1\n"  # 2 charge disagrees with the SMILES
    "C,CC,0,x\n"  # 3 bad multiplicity token
    "D,C(,0,1\n"  # 4 unparsable SMILES
    "E,CC,q,1\n"  # 5 bad charge
    "F,[H],,4\n"  # 6 multiplicity too high
    "G\n"  # 7 malformed row with a name
    ",CC\n"  # 8 malformed row without a name
    "A,C,0,1\n"  # 9 duplicate name
    "H,CC,0,1\n"  # 10 valid
    "I,CC\n"  # 11 no multiplicity (not an invalid value)
)

_CH4 = (
    "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}\n"
    + "".join(f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5))
)
_CH3 = "1 C u1 p0 c0 {2,S} {3,S} {4,S}\n" + "".join(f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4))
_C5H = (
    "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S} {6,S}\n"
    + "".join(f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5, 6))
)

_BAD_DICT = (
    _adjlist("GOOD(1)", _CH4)
    + _adjlist("LINE(2)", _CH4, "mult 1")  # unrecognised line
    + _adjlist("ATOM(3)", "1 C u0 p0 c? {2,S}\n2 H u0 p0 c0 {1,S}\n")  # malformed atom line
    + _adjlist("TOKEN(4)", _CH4, "multiplicity x")  # bad multiplicity
    + _adjlist("TWICE(5)", _CH4, "multiplicity 1", "multiplicity 1")  # repeated line
    + _adjlist("PARITY(6)", _CH3, "multiplicity 1")  # wrong parity
    + _adjlist("HIGH(7)", _CH4, "multiplicity 3")  # above unpaired + 1
    + _O2_ATOMS + "\n"  # no label line
    + _adjlist("VALENCE(8)", _C5H)  # impossible valence
    + _adjlist("DANGLING(9)", "1 C u0 p0 c0 {2,S}\n")  # bond to an atom no line defines
)


def _collect(csv_text=None, rmg_text=None):
    """Parse the way the CLI does: every problem goes into one shared list."""
    problems = []
    csv_map = parse_species_map_csv(csv_text, problems=problems) if csv_text is not None else {}
    rmg = parse_species_dictionary(rmg_text, problems=problems) if rmg_text is not None else {}
    return csv_map, rmg, problems


def test_csv_collects_every_invalid_row_not_the_first():
    csv_map, _rmg, problems = _collect(csv_text=_BAD_CSV)
    assert [p.position for p in problems] == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert [p.name for p in problems] == ["A", "B", "C", "D", "E", "F", "G", None, "A"]
    assert {p.source for p in problems} == {"csv"}
    # A name with a problem maps to the problem, never to a usable species.
    for name in "ABCDEFG":
        assert isinstance(csv_map[name], StructureProblem), name
    assert csv_map["H"].multiplicity == 1
    assert isinstance(csv_map["I"], MissingMultiplicity)
    assert "" not in csv_map


def test_csv_strict_parse_raises_one_error_listing_every_row():
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_map_csv(_BAD_CSV)
    assert isinstance(exc.value, ValueError)
    assert len(exc.value.problems) == 9
    assert str(exc.value).startswith("9 problems in the structure inputs:\n")


def test_dictionary_collects_every_invalid_block_not_the_first():
    _csv, rmg, problems = _collect(rmg_text=_BAD_DICT)
    assert [p.name for p in problems] == [
        "LINE(2)", "ATOM(3)", "TOKEN(4)", "TWICE(5)", "PARITY(6)", "HIGH(7)", None, "VALENCE(8)", "DANGLING(9)",
    ]
    positions = [p.position for p in problems]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)
    assert {p.source for p in problems} == {"rmg_dict"}
    assert rmg["GOOD(1)"].multiplicity == 1
    for label in ("LINE(2)", "ATOM(3)", "TOKEN(4)", "TWICE(5)", "PARITY(6)", "HIGH(7)", "VALENCE(8)", "DANGLING(9)"):
        assert isinstance(rmg[label], StructureProblem), label


def test_dictionary_strict_parse_raises_one_error_listing_every_block():
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(_BAD_DICT)
    assert len(exc.value.problems) == 9


def test_a_block_with_an_impossible_valence_or_a_dangling_bond_is_a_problem_not_a_traceback():
    _csv, _rmg, problems = _collect(rmg_text=_BAD_DICT)
    by_name = {p.name: p.message for p in problems}
    assert "VALENCE(8)" in by_name["VALENCE(8)"] and "RDKit" in by_name["VALENCE(8)"]
    assert "DANGLING(9)" in by_name["DANGLING(9)"] and "atom 2" in by_name["DANGLING(9)"]
    assert all(m.isascii() for m in by_name.values())


def test_invalid_csv_row_does_not_fall_through_to_the_dictionary_or_become_unmapped(rmg_dict):
    csv_map, _rmg, problems = _collect(csv_text="O2,O=O,0,2\n")
    mech = parse_mechanism("SPECIES\nO2\nEND\n")
    for kwargs in ({"problems": problems}, {}):  # the CLI hands the list over; a library caller may not
        resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg_dict, **kwargs)
        with pytest.raises(IdentityResolutionError) as exc:
            resolver.resolve_mechanism(mech)
        assert exc.value.unmapped == []
        assert [p.name for p in exc.value.problems] == ["O2"]
        assert str(exc.value).count("'O2'") == 1
        with pytest.raises(IdentityResolutionError):
            resolver.resolve_one(mech.species[0])


def test_invalid_dictionary_block_does_not_fall_through_to_the_bath_gas():
    _csv, rmg, problems = _collect(rmg_text=_adjlist("N2", _CH4, "mult 1"))
    mech = parse_mechanism("SPECIES\nN2\nEND\n")
    resolver = IdentityResolver(rmg_dict=rmg, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["N2"]
    assert exc.value.unmapped == []


def test_an_invalid_row_the_mechanism_never_uses_is_still_reported():
    csv_map, _rmg, problems = _collect(csv_text="CH4,C,0,1\nZZ,O=O,0,2\n")
    resolver = IdentityResolver(csv_map=csv_map, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4\nEND\n"))
    assert [(p.name, p.position) for p in exc.value.problems] == [("ZZ", 2)]


def test_a_library_caller_that_ignores_the_problems_still_gets_no_invalid_species():
    csv_map, _rmg, _problems = _collect(csv_text="CH4,C,0,1\nZZ,O=O,0,2\n")  # the list is dropped
    resolver = IdentityResolver(csv_map=csv_map)
    # An unused invalid row blocks nothing and yields nothing.
    resolved = resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4\nEND\n"))
    assert set(resolved) == {"CH4"}
    # A used one raises.
    with pytest.raises(IdentityResolutionError):
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nZZ\nEND\n"))


def test_an_invalid_structure_comment_is_a_problem_of_the_species_that_uses_it():
    mech = parse_mechanism(
        "SPECIES\nBAD1  ! SMILES=O=O  MULT=x\nBAD2  ! SMILES=O=O  MULT=3  MULT=3\nOK  ! SMILES=O=O  MULT=3\nEND\n"
    )
    with pytest.raises(IdentityResolutionError) as exc:
        IdentityResolver().resolve_mechanism(mech)
    assert [(p.name, p.source) for p in exc.value.problems] == [("BAD1", "comment"), ("BAD2", "comment")]


_REPORT_MECH = (
    "SPECIES\nWRONGPAR\nNOMULTCSV\nBADMULT  ! SMILES=O=O  MULT=x\nNOMULTCMT  ! SMILES=[C]=O\n"
    "RMGBLOCK\nUNMAPPED\nEND\n"
)
_REPORT_CSV = "WRONGPAR,O=O,0,2\nNOMULTCSV,O=O\nUNUSEDBAD,CC,0,x\n"
_REPORT_DICT = _adjlist("RMGBLOCK", _O2_ATOMS, "mult 3")


def _report():
    csv_map, rmg, problems = _collect(_REPORT_CSV, _REPORT_DICT)
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism(_REPORT_MECH))
    return exc.value


def test_one_report_holds_every_kind_of_problem_once():
    err = _report()
    text = str(err)
    assert text.startswith("7 problems in the structure inputs:\n")
    for name in ("WRONGPAR", "UNUSEDBAD", "RMGBLOCK", "BADMULT", "NOMULTCSV", "NOMULTCMT", "UNMAPPED"):
        entries = [ln for ln in text.splitlines() if ln.startswith("  ") and re.search(rf"\b{name}\b", ln)]
        assert len(entries) == 1, (name, entries)
    assert err.unmapped == ["UNMAPPED"]
    assert [m.name for m in err.missing_multiplicity] == ["NOMULTCMT", "NOMULTCSV"]
    assert [p.name for p in err.problems] == ["WRONGPAR", "UNUSEDBAD", "RMGBLOCK", "BADMULT"]


def test_the_report_is_grouped_under_headings_in_a_fixed_order():
    text = str(_report())
    headings = [
        "Species-map CSV:",
        "RMG species dictionary:",
        "Structure comments:",
        "Multiplicity not stated for 2 species.",
        "Unmapped species (no structure map entry), 1:",
    ]
    positions = [text.index(h) for h in headings]
    assert positions == sorted(positions)
    # Within the CSV group the rows are in row order.
    assert text.index("WRONGPAR") < text.index("UNUSEDBAD")
    assert str(_report()) == text  # and the same on every run


def test_the_order_does_not_depend_on_the_order_the_problems_were_found():
    a = StructureProblem("B", "csv", "Species 'B' (species-map row 9): bad.", 9)
    b = StructureProblem("A", "csv", "Species 'A' (species-map row 2): bad.", 2)
    c = StructureProblem("Z", "rmg_dict", "Species 'Z' (species dictionary): bad.", 1)
    d = StructureProblem("M", "comment", "Species 'M' (structure comment): bad.")
    e = StructureProblem("C", "comment", "Species 'C' (structure comment): bad.")
    texts = {str(IdentityResolutionError(problems=list(p))) for p in itertools.permutations([a, b, c, d, e])}
    assert len(texts) == 1
    lines = texts.pop().splitlines()
    assert [ln.strip().split()[1] for ln in lines if ln.startswith("  Species")] == ["'A'", "'B'", "'Z'", "'C'", "'M'"]


def test_the_report_counts_one_problem_in_the_singular():
    err = IdentityResolutionError(unmapped=["Q"])
    assert str(err).startswith("1 problem in the structure inputs:\n")


def test_the_report_is_ascii_for_non_ascii_input_in_every_group():
    e = _E_ACUTE
    mech = (
        f"SPECIES\nWP{e}\nNM{e}\nBM{e}  ! SMILES=O=O  MULT=x{e}\nNC{e}  ! SMILES=[C]=O\nRB{e}\nUN{e}\nEND\n"
    )
    csv_text = f"WP{e},O=O,0,2\nNM{e},O=O\nUB{e},CC{e},0,1\n"
    dict_text = _adjlist(f"RB{e}", _O2_ATOMS, f"mult {e}")
    csv_map, rmg, problems = _collect(csv_text, dict_text)
    with pytest.raises(IdentityResolutionError) as exc:
        IdentityResolver(csv_map=csv_map, rmg_dict=rmg, problems=problems).resolve_mechanism(parse_mechanism(mech))
    assert str(exc.value).isascii()
    assert str(exc.value).startswith("7 problems in the structure inputs:")


def test_the_report_suggests_no_multiplicity_or_charge():
    # In the missing-multiplicity group the only digits are the species count and the CSV row.
    text = str(_report())
    section = text[text.index("Multiplicity not stated"):text.index("Unmapped species")]
    assert re.findall(r"\d+", section) == ["2", "2"]
    assert not re.search(r"(?i)\buse\b|\btry\b|should be", text)


def test_a_formula_mismatch_is_reported_with_the_other_problems():
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    csv_map, rmg, problems = _collect("CH4,O,0,1\nBAD,O=O,0,2\n", read("species_dictionary.txt"))
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert "CH4" in exc.value.mismatches
    assert [p.name for p in exc.value.problems] == ["BAD"]
    text = str(exc.value)
    assert text.startswith("2 problems in the structure inputs:\n")
    assert "Formula mismatches" in text and "resolved=H2O1 vs thermo=C1H4" in text


# --- SMILES alphabet -----------------------------------------------------------------------

_JUNK_SMILES = [
    "CC\u00e9\u00e9",  # RDKit drops the trailing junk and reads ethane
    "\uff23",  # a fullwidth C
    "C C",  # RDKit reads C and drops the rest
    "CC name",
    "CC\tname",
    "CC ",
    " CC",
    "CC\n",
    "CC\r",
    "CC\u00a0",
    "CC\u200b",
    "C\u0308",  # C and a combining mark
    "\ufeffCC",
]


def _assert_not_smiles(exc_info, name="X"):
    msg = str(exc_info.value)
    assert "not part of SMILES" in msg
    assert f"'{name}'" in msg
    assert msg.isascii()


@pytest.mark.parametrize("smiles", _JUNK_SMILES)
def test_species_from_smiles_refuses_a_character_outside_the_smiles_alphabet(smiles):
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    _assert_not_smiles(exc)
    assert ascii(smiles) in str(exc.value)


def test_species_from_smiles_refuses_an_empty_smiles():
    with pytest.raises(ValueError, match=r"'X'.*SMILES '' is empty"):
        species_from_smiles("X", "", multiplicity=1)


def test_csv_refuses_a_smiles_with_trailing_junk():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv("X,CC\u00e9\u00e9,0,1\n")
    _assert_not_smiles(exc)
    assert "row 1" in str(exc.value)


def test_csv_refuses_a_smiles_with_trailing_junk_when_the_multiplicity_is_missing_too():
    with pytest.raises(ValueError) as exc:
        parse_species_map_csv("X,CC\u00e9\u00e9\n")
    _assert_not_smiles(exc)


def test_comment_refuses_a_smiles_with_trailing_junk():
    with pytest.raises(ValueError) as exc:
        _comment_species("SMILES=CC\u00e9\u00e9  MULT=1")
    msg = str(exc.value)
    assert "FOO" in msg and "not part of SMILES" in msg and msg.isascii()
    with pytest.raises(ValueError) as exc:  # also when MULT= is absent
        _comment_species("SMILES=CC\u00e9\u00e9")
    assert "not part of SMILES" in str(exc.value)


def _any_valid_multiplicity(smiles):
    mol = Chem.MolFromSmiles(smiles)
    electrons = sum(a.GetAtomicNum() for a in Chem.AddHs(mol).GetAtoms()) - Chem.GetFormalCharge(mol)
    return 1 if electrons % 2 == 0 else 2


_VALID_SMILES = [
    "[13CH4]",
    "[NH4+]",
    "C/C=C\\C",
    "C/C=C/C",
    "[C@H](F)(Cl)Br",
    "F[C@@H](Cl)Br",
    "c1ccccc1",
    "C%10CCCCCCCCC%10",
    "[H][H]",
    "[O-][N+]#N",
    "[CH3:1]",  # an atom-map number
    "C$C",  # a quadruple bond
    "C=C",
    "C#C",
    "C:C",
    "[Na+].[Cl-]",  # a dot
    "C[Si](C)(C)C",
    "[C-]#[O+]",
    "[2H]C",
    "[NH3]->[Cu]",  # RDKit writes a dative bond with '>'
    "[Cu]<-N",
]


@pytest.mark.parametrize("smiles", _VALID_SMILES)
def test_a_valid_smiles_is_still_accepted(smiles):
    res = species_from_smiles("X", smiles, multiplicity=_any_valid_multiplicity(smiles))
    assert res.smiles == canon(smiles)


def test_every_smiles_in_the_fixtures_and_their_canonical_forms_is_accepted(rmg_dict):
    cells = [
        line.split(",")[1:4]
        for line in read("species_map.csv").splitlines()
        if line and not line.startswith(("#", "name"))
    ]
    for smiles, _charge, mult in cells:
        assert species_from_smiles("X", smiles, multiplicity=int(mult)).smiles == canon(smiles)
    for res in rmg_dict.values():
        again = species_from_smiles(res.name, res.smiles, multiplicity=res.multiplicity)
        assert again.smiles == res.smiles


@pytest.mark.parametrize("smiles", ["C(", "C1", "[CH5", "X", "CC)", "C==C"])
def test_a_smiles_rdkit_cannot_read_is_still_refused_by_rdkit(smiles):
    with pytest.raises(ValueError, match="RDKit could not parse"):
        species_from_smiles("X", smiles, multiplicity=1)


# --- a repeated label in the RMG dictionary ----------------------------------------------

_O2_SINGLET_ATOMS = "1 O u0 p2 c0 {2,D}\n2 O u0 p2 c0 {1,D}\n"
# Each block is the label, two atom lines and a blank line: block 1 starts on line 1,
# block 2 on line 5, block 3 on line 9.
_O2_TRIPLET_BLOCK = _adjlist("O2(1)", _O2_ATOMS)
_O2_SINGLET_BLOCK = _adjlist("O2(1)", _O2_SINGLET_ATOMS)


def test_a_repeated_dictionary_label_is_a_problem_not_a_silent_override():
    _csv, rmg, problems = _collect(rmg_text=_O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK)
    assert [(p.name, p.source) for p in problems] == [("O2(1)", "rmg_dict")]
    msg = problems[0].message
    assert "'O2(1)'" in msg and "lines 1 and 5" in msg and msg.isascii()
    # Neither block is usable.
    assert isinstance(rmg["O2(1)"], StructureProblem)


def test_identical_repeated_blocks_are_refused_too():
    _csv, rmg, problems = _collect(rmg_text=_O2_TRIPLET_BLOCK + _O2_TRIPLET_BLOCK)
    assert len(problems) == 1 and "lines 1 and 5" in problems[0].message
    assert isinstance(rmg["O2(1)"], StructureProblem)


def test_three_blocks_with_one_label_are_one_problem():
    text = _O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK + _O2_TRIPLET_BLOCK
    _csv, rmg, problems = _collect(rmg_text=text)
    assert len(problems) == 1
    assert "lines 1, 5 and 9" in problems[0].message
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(text)
    assert len(exc.value.problems) == 1


def test_a_repeated_label_in_strict_mode_raises_one_error():
    with pytest.raises(IdentityResolutionError, match=r"'O2\(1\)'.*lines 1 and 5") as exc:
        parse_species_dictionary(_O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK)
    assert str(exc.value).startswith("1 problem in the structure inputs:\n")


def test_a_used_repeated_label_is_reported_once_and_not_as_unmapped_or_resolved():
    _csv, rmg, problems = _collect(rmg_text=_O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK)
    mech = parse_mechanism("SPECIES\nO2(1)\nEND\n")
    for kwargs in ({"problems": problems}, {}):
        resolver = IdentityResolver(rmg_dict=rmg, **kwargs)
        with pytest.raises(IdentityResolutionError) as exc:
            resolver.resolve_mechanism(mech)
        assert exc.value.unmapped == []
        assert len(exc.value.problems) == 1
        assert str(exc.value).count("'O2(1)'") == 1
        with pytest.raises(IdentityResolutionError):
            resolver.resolve_one(mech.species[0])


def test_an_unused_repeated_label_is_reported_when_the_resolver_has_the_problems():
    text = _O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK + _adjlist("CH4(1)", _CH4)
    problems = []
    rmg_map = parse_species_dictionary(text, problems=problems)
    resolver = IdentityResolver(rmg_dict=rmg_map, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4(1)\nEND\n"))
    assert [p.name for p in exc.value.problems] == ["O2(1)"]
    # A library caller that dropped the list is not blocked by an unused repeat.
    assert set(IdentityResolver(rmg_dict=rmg_map).resolve_mechanism(parse_mechanism("SPECIES\nCH4(1)\nEND\n"))) == {
        "CH4(1)"
    }


# --- an atom value outside what an atom can hold ----------------------------------------

_BAD_ATOM_VALUES = [
    ("1 C u-1 p0 c0", "unpaired"),  # RDKit raises OverflowError for a negative count
    ("1 C u9 p0 c0", "unpaired"),
    ("1 C u300 p0 c0", "unpaired"),  # RDKit wraps 300 to 44
    ("1 C u99999999999999999999999 p0 c0", "unpaired"),
    ("1 C u0 p-1 c0", "lone pairs"),
    ("1 C u0 p9 c0", "lone pairs"),
    ("1 C u0 p0 c+300", "charge"),  # RDKit wraps 300 to 44
    ("1 C u0 p0 c128", "charge"),  # wraps to -128
    ("1 C u0 p0 c-129", "charge"),  # wraps to 127
    ("1 C u0 p0 c99999999999999999999999", "charge"),
    ("1 C u0 p0 c0 i70000", "isotope"),  # wraps to 4464
    ("1 C u0 p0 c0 i65536", "isotope"),  # wraps to 0
    ("1 C u0 p0 c0 i99999999999999999999999", "isotope"),
]


@pytest.mark.parametrize("line, what", _BAD_ATOM_VALUES)
def test_an_atom_value_outside_the_range_is_a_block_problem(line, what):
    text = f"BAD(1)\n{line}\n\n" + _adjlist("CH4(1)", _CH4)
    csv_map, rmg, problems = _collect(rmg_text=text)  # nothing is raised
    assert [(p.name, p.source) for p in problems] == [("BAD(1)", "rmg_dict")]
    msg = problems[0].message
    assert "'BAD(1)'" in msg and what in msg and "outside" in msg and msg.isascii()
    assert isinstance(rmg["BAD(1)"], StructureProblem)
    assert rmg["CH4(1)"].multiplicity == 1  # the other block is still read
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(text)
    assert [p.name for p in exc.value.problems] == ["BAD(1)"]


# The digits below are Arabic-Indic (U+0660 to U+0669), written as escapes: str.isdigit() and
# the regex class \d accept them, int() reads them, and the adapter must not.
_NON_ASCII_DIGIT_ATOM_LINES = [
    "1 C u\u0664 p0 c0",  # unpaired electrons
    "1 C u0 p\u0661 c0",  # lone pairs
    "1 C u0 p0 c\u0661",  # formal charge
    "1 C u0 p0 c+\u0661",  # signed formal charge
    "1 C u0 p0 c0 i\u0661\u0663",  # isotope
    "\u0661 C u0 p0 c0",  # atom index
    "1 *\u0661 C u0 p0 c0",  # atom label
    "1 C u0 p0 c0 {\u0662,S}",  # bond partner
]


@pytest.mark.parametrize("line", _NON_ASCII_DIGIT_ATOM_LINES)
def test_an_atom_line_with_digits_of_another_script_is_a_malformed_atom_line(line):
    text = f"BAD(1)\n{line}\n\n" + _adjlist("CH4(1)", _CH4)
    _csv, rmg, problems = _collect(rmg_text=text)
    assert [p.name for p in problems] == ["BAD(1)"]
    assert "Malformed adjacency-list atom line" in problems[0].message
    assert problems[0].message.isascii()
    assert rmg["CH4(1)"].multiplicity == 1


def test_a_bond_partner_in_another_script_is_not_read_as_a_bond():
    atoms = _CH4.replace("{2,S}", "{\u0662,S}", 1)
    _csv, rmg, problems = _collect(rmg_text=_adjlist("CH4(1)", atoms))
    assert [p.name for p in problems] == ["CH4(1)"]
    assert "Malformed adjacency-list atom line" in problems[0].message


@pytest.mark.parametrize("exc_type", [OverflowError, RuntimeError, TypeError, ValueError])
@pytest.mark.parametrize("rdkit_call", ["Atom", "SanitizeMol", "AddHs", "RemoveHs", "MolToSmiles", "GetFormalCharge"])
def test_any_exception_rdkit_raises_while_building_a_block_is_a_block_problem(monkeypatch, exc_type, rdkit_call):
    def boom(*_args, **_kwargs):
        raise exc_type("synthetic failure")

    monkeypatch.setattr(f"tckdb_chemkin.identity.Chem.{rdkit_call}", boom)
    _csv, rmg, problems = _collect(rmg_text=_adjlist("CH4(1)", _CH4))
    assert [p.name for p in problems] == ["CH4(1)"]
    assert "RDKit" in problems[0].message and problems[0].message.isascii()
    assert isinstance(rmg["CH4(1)"], StructureProblem)


@pytest.mark.parametrize(
    "own_function", ["_check_multiplicity", "_number_in_range", "_formula_from_mol", "_electron_count"]
)
def test_an_error_in_the_adapters_own_block_code_is_not_blamed_on_rdkit(monkeypatch, own_function):
    def boom(*_args, **_kwargs):
        raise TypeError("a bug in the adapter")

    monkeypatch.setattr(f"tckdb_chemkin.identity.{own_function}", boom)
    with pytest.raises(TypeError, match="a bug in the adapter"):
        parse_species_dictionary(_adjlist("CH4(1)", _CH4), problems=[])


@pytest.mark.parametrize("smiles", ["[70000C]", "[C+300]", "[C+128]", "[65536C]", "[C+99999999999]"])
def test_a_smiles_with_an_isotope_or_charge_rdkit_would_wrap_is_refused(smiles):
    with pytest.raises(ValueError, match=r"'X'.*(isotope|charge) .*outside"):
        species_from_smiles("X", smiles, multiplicity=1)
    with pytest.raises(ValueError, match=r"row 1.*(isotope|charge) .*outside"):
        parse_species_map_csv(f"X,{smiles},,1\n")


@pytest.mark.parametrize("smiles", ["[200Hg]", "[13CH4]", "[Fe+3]", "[O-2]", "[N+](=O)[O-]", "[CH3:12]", "[Cu++]"])
def test_a_smiles_with_an_ordinary_isotope_or_charge_is_still_accepted(smiles):
    species_from_smiles("X", smiles, multiplicity=_any_valid_multiplicity(smiles))


@pytest.mark.parametrize("smiles", ["[999C]", "[C+118]", "[C-118]", "[C+++]", "[13CH4]", "[CH99]"])
def test_the_smiles_number_check_accepts_the_edge_of_what_tckdb_accepts(smiles):
    identity._check_smiles_text(smiles, "where")


# --- an unknown element and RDKit's own logging ------------------------------------------


@pytest.mark.parametrize("element", ["R", "L", "Xx"])
def test_an_unknown_element_is_a_block_problem_and_rdkit_prints_nothing(capfd, element):
    text = f"SURF(1)\n1 {element} u0 p0 c0\n\n" + _adjlist("CH4(1)", _CH4)
    _csv, rmg, problems = _collect(rmg_text=text)
    err = capfd.readouterr().err
    assert [p.name for p in problems] == ["SURF(1)"]
    assert "not in the periodic table" in problems[0].message
    assert "Violation" not in err and "Stacktrace" not in err
    assert err == ""


def test_rdkit_logs_nothing_for_other_bad_input_and_the_logger_is_restored(capfd):
    before = rdBase.LogStatus()
    csv_text = "A,C(,0,1\nB,C==C,0,1\nC,CC\n"  # unparsable SMILES
    dict_text = _adjlist("VAL(1)", _C5H)  # a valence RDKit refuses
    _csv, _rmg, problems = _collect(csv_text, dict_text)
    with pytest.raises(ValueError, match="RDKit could not parse"):
        species_from_smiles("X", "C(C)(C)(C)(C)C", multiplicity=1)
    assert len(problems) == 3
    assert capfd.readouterr().err == ""
    assert rdBase.LogStatus() == before


# --- unpinned behaviour -------------------------------------------------------------------


def test_a_charge_that_disagrees_is_refused_on_a_row_with_no_multiplicity():
    with pytest.raises(ValueError, match=r"row 1.*charge 1 disagrees with the formal charge 0"):
        parse_species_map_csv("X,[CH3],1\n")
    _csv_map, _rmg, problems = _collect("X,[CH3],1\n")
    assert [p.name for p in problems] == ["X"]
    # A matching charge on a row with no multiplicity is a missing multiplicity, not a charge problem.
    assert isinstance(parse_species_map_csv("X,[CH3+],1\n")["X"], MissingMultiplicity)


def test_a_smiles_with_a_tilde_is_refused():
    # RDKit reads CC~C (a SMARTS any-bond); it is not SMILES.
    assert Chem.MolFromSmiles("CC~C") is not None
    with pytest.raises(ValueError, match="not part of SMILES"):
        species_from_smiles("X", "CC~C", multiplicity=1)


def test_a_problem_built_with_a_non_ascii_message_has_an_ascii_message():
    problem = StructureProblem("X", "csv", "caf" + chr(0xE9) + " " + chr(0xFF23), 1)
    assert problem.message.isascii()
    assert problem.message == "caf\\xe9 \\uff23"


# --- a block problem names the block's line -----------------------------------------------


def test_a_block_problem_names_the_line_the_block_starts_on():
    text = "\n\n" + _adjlist("LINE(2)", _CH4, "mult 1") + _O2_ATOMS + "\n"
    _csv, _rmg, problems = _collect(rmg_text=text)
    lines = [p.message.split(":", 1)[0] for p in problems]
    assert lines == ["Species dictionary line 3", "Species dictionary line 11"]
    assert [p.position for p in problems] == [3, 11]


# === only the dictionary blocks the mechanism uses are checked ===============================

_SURFACE_BLOCK = "SURF(3)\n1 X u0 p0 c0\n\n"
# Five blocks. Line numbers: CH4(1) starts on 1, CH3(2) on 8, SURF(3) on 14, BAD(4) on 17, O2(5) on 24.
_FIVE_BLOCKS = (
    _adjlist("CH4(1)", _CH4)
    + _adjlist("CH3(2)", _CH3)
    + _SURFACE_BLOCK
    + _adjlist("BAD(4)", _CH4, "mult 1")
    + _adjlist("O2(5)", _O2_ATOMS)
)
_USED_TWO = {"CH4(1)", "CH3(2)"}


def test_only_the_named_blocks_are_validated_and_the_rest_are_counted():
    problems = []
    rmg = parse_species_dictionary(_FIVE_BLOCKS, problems=problems, names=_USED_TWO)
    assert problems == []
    assert set(rmg) == _USED_TWO
    assert rmg["CH3(2)"].multiplicity == 2
    assert rmg.unchecked_blocks == 3


def test_a_whole_dictionary_parse_checks_every_block_and_counts_none_as_unchecked():
    problems = []
    rmg = parse_species_dictionary(_FIVE_BLOCKS, problems=problems)
    assert [p.name for p in problems] == ["SURF(3)", "BAD(4)"]
    assert rmg.unchecked_blocks == 0
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(_FIVE_BLOCKS)
    assert [p.name for p in exc.value.problems] == ["SURF(3)", "BAD(4)"]


def test_a_named_block_is_validated_as_before():
    problems = []
    rmg = parse_species_dictionary(_FIVE_BLOCKS, problems=problems, names={"CH4(1)", "BAD(4)"})
    assert [p.name for p in problems] == ["BAD(4)"]
    assert isinstance(rmg["BAD(4)"], StructureProblem)
    assert rmg.unchecked_blocks == 3
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(_FIVE_BLOCKS, names={"BAD(4)"})
    assert [p.name for p in exc.value.problems] == ["BAD(4)"]


def test_a_named_surface_block_is_refused_as_a_surface_species():
    problems = []
    rmg = parse_species_dictionary(_FIVE_BLOCKS, problems=problems, names={"SURF(3)"})
    assert [p.name for p in problems] == ["SURF(3)"]
    msg = problems[0].message
    assert "surface species are not supported" in msg
    assert "'SURF(3)'" in msg and "Species dictionary line 14" in msg
    assert "periodic table" not in msg and msg.isascii()
    assert isinstance(rmg["SURF(3)"], StructureProblem)


def test_a_surface_site_is_refused_whatever_the_rest_of_the_block_is():
    text = _adjlist("CO*(1)", "1 C u0 p0 c0 {2,D}\n2 O u0 p2 c0 {1,D} {3,S}\n3 X u0 p0 c0 {2,S}\n")
    _csv, _rmg, problems = _collect(rmg_text=text)
    assert len(problems) == 1 and "surface species are not supported" in problems[0].message


def test_a_label_the_mechanism_does_not_use_is_skipped_even_when_it_repeats():
    text = _O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK + _adjlist("CH4(1)", _CH4)
    problems = []
    rmg = parse_species_dictionary(text, problems=problems, names={"CH4(1)"})
    assert problems == []
    assert set(rmg) == {"CH4(1)"}
    assert rmg.unchecked_blocks == 2  # counted once per block


def test_a_label_the_mechanism_uses_is_refused_when_it_repeats():
    text = _O2_TRIPLET_BLOCK + _O2_SINGLET_BLOCK + _adjlist("CH4(1)", _CH4)
    problems = []
    rmg = parse_species_dictionary(text, problems=problems, names={"O2(1)", "CH4(1)"})
    assert [p.name for p in problems] == ["O2(1)"]
    assert "lines 1 and 5" in problems[0].message
    assert isinstance(rmg["O2(1)"], StructureProblem)
    assert rmg.unchecked_blocks == 0


def test_a_block_with_no_label_is_a_problem_even_when_only_some_blocks_are_named():
    text = _adjlist("CH4(1)", _CH4) + _O2_ATOMS + "\n" + _SURFACE_BLOCK
    problems = []
    rmg = parse_species_dictionary(text, problems=problems, names={"CH4(1)"})
    assert [(p.name, p.position) for p in problems] == [(None, 8)]
    assert "no label line" in problems[0].message
    assert rmg.unchecked_blocks == 1  # SURF(3); the label-less block is a problem, not a skip


def test_no_names_means_nothing_is_skipped_and_an_empty_set_skips_every_block():
    rmg = parse_species_dictionary(_adjlist("CH4(1)", _CH4) + _adjlist("CH3(2)", _CH3), names=set())
    assert dict(rmg) == {} and rmg.unchecked_blocks == 2


def test_the_labels_in_use_are_the_mechanism_names_the_species_map_does_not_map():
    mech = parse_mechanism(
        "SPECIES\nA B C D E F G H I J\nEND\n"
        "REACTIONS\nA + D <=> E + B  1.0 0.0 0.0\n"
        "    F/2.0/  G/3.0/\n"
        "H (+ I) <=> J (+ I)  1.0 0.0 0.0\n"
        "    LOW / 1.0 0.0 0.0 /\n"
        "END\n"
    )
    # The reaction names (participants, efficiency colliders, fall-off collider) are all declared now.
    assert identity._reaction_species_names(mech) == {"A", "B", "D", "E", "F", "G", "H", "I", "J"}
    names = identity.dictionary_labels_in_use(mech)
    assert {"A", "B", "C", "D", "E", "F", "G", "H", "I", "J"} <= names
    assert "M" not in names
    mapped = parse_species_map_csv("A,C,0,1\nB,C,0,x\nZ,C,0,1\n", problems=[])
    assert identity.dictionary_labels_in_use(mech, mapped) == names - {"A", "B"}


def test_the_resolver_seeds_a_name_used_only_in_a_reaction_of_a_mechanism_built_by_hand():
    # The parser refuses such a mechanism; the resolver is a public entry and takes any Mechanism.
    from tckdb_chemkin.ast import Mechanism, Reaction

    rxn = Reaction(
        reactants=[(1, "A"), (1, "D")], products=[(1, "B")], reversible=True, a=1.0, n=0.0, ea=0.0,
        is_falloff=True, falloff_collider="F",
    )
    rxn.efficiencies["E"] = 2.0
    mech = Mechanism(species=[SpeciesDecl(name="A"), SpeciesDecl(name="B")], reactions=[rxn])
    assert identity._reaction_species_names(mech) == {"A", "D", "B", "E", "F"}
    csv_map = parse_species_map_csv(
        "A,[H],0,2\nB,[H][H],0,1\nD,O,0,1\nE,[Ar],0,1\nF,[He],0,1\n"
    )
    resolved = IdentityResolver(csv_map=csv_map).resolve_mechanism(mech)
    assert set(resolved) == {"A", "B", "D", "E", "F"}
    assert resolved["F"].smiles == "[He]" and resolved["D"].source == "csv"
    # Without a row for a reaction-only name it is reported as unmapped, as a declared name is.
    with pytest.raises(identity.IdentityResolutionError) as exc:
        IdentityResolver(csv_map=parse_species_map_csv("A,[H],0,2\nB,[H][H],0,1\n")).resolve_mechanism(mech)
    assert set(exc.value.unmapped) == {"D", "E", "F"}


def test_a_malformed_block_for_a_name_the_species_map_maps_is_no_problem():
    mech = parse_mechanism("SPECIES\nO2(1)\nEND\n")
    csv_map = parse_species_map_csv("O2(1),O=O,0,3\n")
    text = _adjlist("O2(1)", _O2_ATOMS, "mult 1")  # malformed, and the CSV row wins the name
    problems = []
    rmg = parse_species_dictionary(text, problems=problems, names=identity.dictionary_labels_in_use(mech, csv_map))
    assert problems == [] and dict(rmg) == {} and rmg.unchecked_blocks == 1
    resolved = IdentityResolver(csv_map=csv_map, rmg_dict=rmg, problems=problems).resolve_mechanism(mech)
    assert resolved["O2(1)"].source == "csv"


# === a lone MULT= must agree with the source that resolves the species =======================


def _lone_mult(name, mult_text, *, csv_text=None, rmg_text=None):
    comment = f"  ! {mult_text}" if mult_text else ""
    mech = parse_mechanism(f"SPECIES\n{name}{comment}\nEND\n")
    resolver = IdentityResolver(
        csv_map=parse_species_map_csv(csv_text) if csv_text is not None else {},
        rmg_dict=parse_species_dictionary(rmg_text) if rmg_text is not None else {},
    )
    return resolver, mech


_BATH_SOURCE = "built-in bath-gas table"


def test_a_lone_mult_that_contradicts_the_bath_gas_table_is_a_problem():
    resolver, mech = _lone_mult("AR", "MULT=3")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [(p.name, p.source) for p in exc.value.problems] == [("AR", "comment")]
    assert exc.value.unmapped == []
    msg = exc.value.problems[0].message
    assert "'AR'" in msg and "MULT=3" in msg and "structure comment" in msg and _BATH_SOURCE in msg
    assert "multiplicity 1" in msg and msg.isascii()
    for advice in ("should", "correct", "instead", "wrong", "try", "use "):
        assert advice not in msg
    with pytest.raises(IdentityResolutionError):
        resolver.resolve_one(mech.species[0])


def test_a_lone_mult_that_equals_the_bath_gas_multiplicity_is_accepted():
    resolver, mech = _lone_mult("AR", "MULT=1")
    resolved = resolver.resolve_mechanism(mech)["AR"]
    assert (resolved.multiplicity, resolved.source) == (1, "bath_gas")


def test_a_lone_mult_is_compared_with_a_species_map_row():
    resolver, mech = _lone_mult("O2", "MULT=1", csv_text="O2,O=O,0,3\n")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    msg = exc.value.problems[0].message
    assert "'O2'" in msg and "MULT=1" in msg and "species map" in msg and "multiplicity 3" in msg
    resolver, mech = _lone_mult("O2", "MULT=3", csv_text="O2,O=O,0,3\n")
    assert resolver.resolve_mechanism(mech)["O2"].multiplicity == 3


def test_a_lone_mult_is_compared_with_a_dictionary_block():
    rmg_text = _adjlist("O2(1)", _O2_ATOMS)
    resolver, mech = _lone_mult("O2(1)", "MULT=1", rmg_text=rmg_text)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    msg = exc.value.problems[0].message
    assert "'O2(1)'" in msg and "MULT=1" in msg and "species dictionary" in msg and "multiplicity 3" in msg
    resolver, mech = _lone_mult("O2(1)", "MULT=3", rmg_text=rmg_text)
    assert resolver.resolve_mechanism(mech)["O2(1)"].multiplicity == 3


def test_a_species_map_row_is_not_a_contradiction_of_the_bath_gas_table():
    # The row is a full statement and wins by priority: an excited argon on purpose.
    resolver, mech = _lone_mult("AR", None, csv_text="AR,[Ar],0,3\n")
    assert resolver.resolve_mechanism(mech)["AR"].multiplicity == 3
    resolver, mech = _lone_mult("AR", "MULT=3", csv_text="AR,[Ar],0,3\n")
    assert resolver.resolve_mechanism(mech)["AR"].multiplicity == 3


@pytest.mark.parametrize("token", ["x", "0", "1.0", "-1", "3x"])
def test_a_lone_mult_that_is_not_a_whole_number_is_a_problem_when_a_source_resolves_the_species(token):
    resolver, mech = _lone_mult("AR", f"MULT={token}")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["AR"]
    assert "MULT" in exc.value.problems[0].message and exc.value.unmapped == []
    # A species map row and a dictionary block are sources too.
    resolver, mech = _lone_mult("O2", f"MULT={token}", csv_text="O2,O=O,0,3\n")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["O2"]


def test_two_lone_mult_tokens_are_a_problem():
    resolver, mech = _lone_mult("AR", "MULT=1 MULT=1")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert "more than one MULT= token" in exc.value.problems[0].message


def test_a_lone_mult_does_not_resolve_an_unmapped_species_and_is_reported_once():
    resolver, mech = _lone_mult("XYZ", "MULT=3")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.unmapped == ["XYZ"] and exc.value.problems == []
    assert str(exc.value).count("XYZ") == 1


def test_a_lone_mult_is_not_compared_with_a_csv_row_that_states_none():
    resolver, mech = _lone_mult("O2", "MULT=3", csv_text="O2,O=O\n")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [m.name for m in exc.value.missing_multiplicity] == ["O2"] and exc.value.problems == []


# === conflicting bonds in an RMG block =======================================================

_ETHENE_HEAD = "1 C u0 p0 c0 {2,%s} {3,S} {4,S}\n"
_ETHENE_TAIL = "2 C u0 p0 c0 {1,%s} {5,S} {6,S}\n" + "".join(
    f"{i} H u0 p0 c0 {{{c},S}}\n" for i, c in ((3, 1), (4, 1), (5, 2), (6, 2))
)


def _ethene(first, second):
    return (_ETHENE_HEAD % first) + (_ETHENE_TAIL % second)


def _bond_problem(atoms):
    problems = []
    parse_species_dictionary(_adjlist("BOND(1)", atoms), problems=problems)
    assert len(problems) == 1, problems
    msg = problems[0].message
    assert "'BOND(1)'" in msg and "Species dictionary line 1" in msg and msg.isascii()
    return msg


def test_a_bond_stated_with_two_orders_is_refused():
    msg = _bond_problem(_ethene("D", "S"))
    assert "atoms 1 and 2" in msg and "{2,D}" in msg and "{1,S}" in msg
    assert "atoms 1 and 2" in _bond_problem(_ethene("S", "D"))


def test_a_bond_stated_by_one_atom_only_is_refused():
    one_sided = _CH4_ATOMS.replace("5 H u0 p0 c0 {1,S}", "5 H u0 p0 c0")
    msg = _bond_problem(one_sided)
    assert "atom 1" in msg and "atom 5" in msg and "does not list" in msg
    # The other way round: the hydrogen lists the bond, the carbon does not.
    reverse = _CH4_ATOMS.replace("1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}", "1 C u0 p0 c0 {2,S} {3,S} {4,S}")
    msg = _bond_problem(reverse)
    assert "atom 5" in msg and "atom 1" in msg and "does not list" in msg


def test_an_atom_index_used_twice_is_refused():
    twice = _CH4_ATOMS + "5 H u0 p0 c0 {1,S}\n" * 2  # three lines numbered 5; the extra hydrogens keep the parity
    msg = _bond_problem(twice)
    assert "atom index 5" in msg and "more than one atom line" in msg


def test_the_same_partner_listed_twice_on_one_atom_is_refused():
    twice = _CH4_ATOMS.replace("{2,S} {3,S}", "{2,S} {2,S} {3,S}")
    msg = _bond_problem(twice)
    assert "atom 1" in msg and "atom 2" in msg and "more than once" in msg


def test_a_bond_conflict_is_a_problem_in_strict_mode_and_for_a_used_block():
    text = _adjlist("BOND(1)", _ethene("D", "S")) + _adjlist("CH4(1)", _CH4)
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(text)
    assert [p.name for p in exc.value.problems] == ["BOND(1)"]
    problems = []
    parse_species_dictionary(text, problems=problems, names={"BOND(1)"})
    assert len(problems) == 1


def test_bonds_listed_the_way_rmg_writes_them_are_accepted():
    benzene = "".join(
        f"{i} C u0 p0 c0 {{{(i % 6) + 1},B}} {{{(i - 2) % 6 + 1},B}} {{{i + 6},S}}\n" for i in range(1, 7)
    ) + "".join(f"{i + 6} H u0 p0 c0 {{{i},S}}\n" for i in range(1, 7))
    for atoms, smiles in ((benzene, "c1ccccc1"), (_ethene("D", "D"), "C=C"), (_CH4_ATOMS, "C")):
        resolved = parse_species_dictionary(_adjlist("OK(1)", atoms))["OK(1)"]
        assert resolved.smiles == canon(smiles)


def test_an_ordinary_rmg_species_still_passes_the_hydrogen_bond_check():
    # The adjacency-list path shares the check; its hydrogens are atoms joined by single bonds.
    h_atom = "1 H u1 p0 c0\n"
    h2 = "1 H u0 p0 c0 {2,S}\n2 H u0 p0 c0 {1,S}\n"
    for atoms, smiles in ((_CH4_ATOMS, "C"), (_CH3_ATOMS, "[CH3]"), (_ethene("D", "D"), "C=C"), (h_atom, "[H]"), (h2, "[H][H]")):
        resolved = parse_species_dictionary(_adjlist("OK(1)", atoms))["OK(1)"]
        assert resolved.smiles == canon(smiles)


# === a wildcard atom is not a species ========================================================


@pytest.mark.parametrize("smiles", ["*", "[*]", "C*", "[*:1]", "*C", "C[*]C"])
def test_a_wildcard_atom_is_not_a_species(smiles):
    with pytest.raises(ValueError, match=r"'X'.*wildcard atom is not a species") as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    assert str(exc.value).isascii()
    with pytest.raises(ValueError, match="wildcard atom is not a species"):
        parse_species_map_csv(f"X,{smiles},0,1\n")
    with pytest.raises(ValueError, match="wildcard atom is not a species"):
        parse_species_map_csv(f"X,{smiles}\n")
    with pytest.raises(ValueError, match="wildcard atom is not a species"):
        _comment_species(f"SMILES={smiles}  MULT=1")


def test_an_atom_map_number_is_not_a_wildcard():
    assert species_from_smiles("X", "[CH3:1]", multiplicity=2).smiles == canon("[CH3:1]")


def test_allow_pseudo_does_not_go_through_the_smiles_check():
    mech = parse_mechanism("SPECIES\nLUMP*A\nEND\n")
    resolver = IdentityResolver(csv_map=parse_species_map_csv("LUMP*A,,0,1\n"), allow_pseudo=True)
    resolved = resolver.resolve_mechanism(mech)["LUMP*A"]
    assert (resolved.smiles, resolved.molecule_kind) == ("LUMP*A", "pseudo")


# === a cell after the fourth in a species-map row ============================================


@pytest.mark.parametrize(
    "row, cell",
    [("O2,O=O,0,3,extra", 5), ("O2,O=O,0,3,,x", 6), ("O2,O=O,0,3,x,y", 5), ("O2,O=O,0,,x", 5), ("O2,O=O,,,,,z", 7)],
)
def test_a_non_empty_cell_after_the_fourth_is_a_row_problem(row, cell):
    problems = []
    csv_map = parse_species_map_csv(row + "\n", problems=problems)
    assert [(p.name, p.position) for p in problems] == [("O2", 1)]
    assert isinstance(csv_map["O2"], StructureProblem)
    msg = problems[0].message
    assert "'O2'" in msg and "row 1" in msg and f"cell {cell}" in msg and msg.isascii()
    with pytest.raises(IdentityResolutionError):
        parse_species_map_csv(row + "\n")


@pytest.mark.parametrize("row", ["O2,O=O,0,3,", "O2,O=O,0,3,,", "O2,O=O,,3,,,", "O2,O=O,0,3, ,\t,"])
def test_trailing_empty_cells_are_accepted(row):
    assert parse_species_map_csv(row + "\n")["O2"].multiplicity == 3


def test_a_header_is_recognised_by_its_first_two_cells_whatever_follows():
    for header in ("name,smiles,charge,multiplicity,notes", "Name,SMILES", "NAME, SMILES ,a,b,c,d,e"):
        csv_map = parse_species_map_csv(header + "\nO2,O=O,0,3\n")
        assert set(csv_map) == {"O2"}


# === a lone MULT= resolves nothing, so it matters only beside a source that resolves the species ===

_PSEUDO_IDENTITY = {"molecule_kind": "pseudo", "smiles": "QQ", "charge": 0, "multiplicity": 2}


@pytest.mark.parametrize("comment", ["MULT=abc", "MULT=1 MULT=2", "MULT=0", "mult=-1"])
def test_a_lone_mult_in_any_form_leaves_an_unmapped_species_unmapped(comment):
    resolver, mech = _lone_mult("QQ", comment)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.unmapped == ["QQ"]
    assert exc.value.problems == [] and exc.value.missing_multiplicity == []
    text = str(exc.value)
    assert text.count("QQ") == 1 and "Unmapped species" in text
    assert "Structure comments" not in text and text.startswith("1 problem in the structure inputs:")


@pytest.mark.parametrize("comment", ["MULT=abc", "MULT=1 MULT=2", "MULT=3"])
def test_a_lone_mult_in_any_form_is_ignored_for_a_species_no_row_declares_with_allow_pseudo(comment):
    resolver, mech = _lone_mult("QQ", comment)
    resolver.allow_pseudo = True
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.unmapped == ["QQ"] and exc.value.problems == []
    assert resolver.resolve_one(mech.species[0]) is None


def test_a_lone_mult_equal_to_a_pseudo_row_is_accepted():
    resolver, mech = _lone_mult("QQ", "MULT=2", csv_text="QQ,,0,2\n")
    resolver.allow_pseudo = True
    assert resolver.resolve_mechanism(mech)["QQ"].identity_payload() == _PSEUDO_IDENTITY
    assert resolver.resolve_one(mech.species[0]).identity_payload() == _PSEUDO_IDENTITY


def test_a_lone_mult_that_contradicts_a_pseudo_row_is_a_problem():
    resolver, mech = _lone_mult("LUMP", "MULT=3", csv_text="LUMP,,0,2\n")
    resolver.allow_pseudo = True
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [(p.name, p.source) for p in exc.value.problems] == [("LUMP", "comment")]
    msg = exc.value.problems[0].message
    assert "MULT=3" in msg and "multiplicity 2" in msg and "species map" in msg and msg.isascii()
    assert exc.value.unmapped == []


# === a pseudo species is declared by a species-map row with no SMILES =========================

_LUMP_MECH = "SPECIES\nLUMP\nEND\n"
_ROW_PREFIX = "Species 'LUMP' (species-map row 1)"
_NEEDS_VALUES = (
    "a row with no SMILES is a pseudo species and must state its charge and multiplicity "
    "(name,,charge,multiplicity)."
)


def _lump(csv_text=None, *, allow_pseudo=True, mech_text=_LUMP_MECH):
    problems = []
    csv_map = (
        parse_species_map_csv(csv_text, problems=problems, allow_pseudo=allow_pseudo)
        if csv_text is not None
        else {}
    )
    resolver = IdentityResolver(csv_map=csv_map, problems=problems, allow_pseudo=allow_pseudo)
    return resolver, parse_mechanism(mech_text)


def test_with_allow_pseudo_and_no_row_a_species_stays_unmapped():
    resolver, mech = _lump()
    assert resolver.resolve_one(mech.species[0]) is None
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.unmapped == ["LUMP"] and exc.value.problems == []
    text = str(exc.value)
    assert "Unmapped species (no structure map entry), 1:" in text
    assert "a pseudo species needs a species-map row name,,charge,multiplicity" in text
    assert text.isascii()


def test_without_allow_pseudo_the_unmapped_report_has_no_pseudo_line():
    resolver, mech = _lump(allow_pseudo=False)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.unmapped == ["LUMP"]
    assert "pseudo" not in str(exc.value)


@pytest.mark.parametrize(
    "row, charge, multiplicity",
    [("LUMP,,0,2", 0, 2), ("LUMP,,1,1", 1, 1), ("LUMP,,-1,2", -1, 2), ("LUMP,,+1,3", 1, 3), ("LUMP,,0,4", 0, 4)],
)
def test_a_row_with_no_smiles_declares_a_pseudo_species(row, charge, multiplicity):
    resolver, mech = _lump(row + "\n")
    assert resolver.problems == []
    resolved = resolver.resolve_mechanism(mech)["LUMP"]
    assert resolved.identity_payload() == {
        "molecule_kind": "pseudo",
        "smiles": "LUMP",
        "charge": charge,
        "multiplicity": multiplicity,
    }
    assert resolved.source == "csv" and resolved.formula == {} and resolved.molecule_kind == "pseudo"
    assert resolver.resolve_one(mech.species[0]) == resolved


def test_a_pseudo_row_without_allow_pseudo_is_a_problem_naming_the_flag():
    resolver, mech = _lump("LUMP,,0,2\n", allow_pseudo=False)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [(p.name, p.source, p.position) for p in exc.value.problems] == [("LUMP", "csv", 1)]
    assert exc.value.unmapped == []
    msg = exc.value.problems[0].message
    assert msg.startswith(_ROW_PREFIX) and "--allow-pseudo" in msg and msg.isascii()
    with pytest.raises(IdentityResolutionError):
        resolver.resolve_one(mech.species[0])


@pytest.mark.parametrize("row, message", [
    ("LUMP,,x,1", "charge 'x' is not a whole number."),
    ("LUMP,,1.5,1", "charge '1.5' is not a whole number."),
    ("LUMP,,0,0", "multiplicity '0' is not a whole number >= 1."),
    ("LUMP,,0,-2", "multiplicity '-2' is not a whole number >= 1."),
    ("LUMP,,0,1.0", "multiplicity '1.0' is not a whole number >= 1."),
])
def test_a_pseudo_row_with_an_invalid_value_gets_the_existing_message(row, message):
    problems = []
    csv_map = parse_species_map_csv(row + "\n", problems=problems)
    assert isinstance(csv_map["LUMP"], StructureProblem)
    assert [p.message for p in problems] == [f"{_ROW_PREFIX}: {message}"]
    with pytest.raises(IdentityResolutionError):
        parse_species_map_csv(row + "\n")


@pytest.mark.parametrize("row", ["LUMP", "LUMP,", "LUMP,,", "LUMP,,,2", "LUMP,,0", "LUMP,,0,", "LUMP,, ,2", "LUMP,,,"])
def test_a_row_with_no_smiles_and_a_missing_charge_or_multiplicity_is_a_problem(row):
    problems = []
    csv_map = parse_species_map_csv(row + "\n", problems=problems, allow_pseudo=True)
    assert isinstance(csv_map["LUMP"], StructureProblem)
    (problem,) = problems
    assert (problem.name, problem.source, problem.position) == ("LUMP", "csv", 1)
    assert problem.message == f"{_ROW_PREFIX}: {_NEEDS_VALUES}"
    for advice in ("should", "use ", "try", "suggest", "default"):
        assert advice not in problem.message
    with pytest.raises(IdentityResolutionError):
        parse_species_map_csv(row + "\n", allow_pseudo=True)


@pytest.mark.parametrize("row", ["LUMP", "LUMP,", "LUMP,,", "LUMP,,,2", "LUMP,,0", "LUMP,,0,", "LUMP,, ,2", "LUMP,,,"])
def test_without_allow_pseudo_an_incomplete_row_with_no_smiles_keeps_the_missing_smiles_message(row):
    problems = []
    parse_species_map_csv(row + "\n", problems=problems)
    (problem,) = problems
    assert problem.message == f"Species-map row 1 needs at least name,smiles: {ascii(row)}"
    assert "pseudo" not in problem.message
    resolver, mech = _lump(row + "\n", allow_pseudo=False)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert "needs at least name,smiles" in str(exc.value) and "pseudo" not in str(exc.value)


def test_a_complete_pseudo_row_without_allow_pseudo_names_the_flag_and_an_incomplete_one_with_it_states_the_values():
    # The four combinations of a row and the flag.
    outcome = {}
    for row in ("LUMP,,0,2", "LUMP,,0"):
        for flag in (False, True):
            resolver, mech = _lump(row + "\n", allow_pseudo=flag)
            try:
                resolver.resolve_mechanism(mech)
            except IdentityResolutionError as exc:
                outcome[row, flag] = exc.problems[0].message
            else:
                outcome[row, flag] = None
    assert outcome["LUMP,,0,2", True] is None
    assert "--allow-pseudo" in outcome["LUMP,,0,2", False]
    assert outcome["LUMP,,0", False].startswith("Species-map row 1 needs at least name,smiles")
    assert _NEEDS_VALUES in outcome["LUMP,,0", True]


def test_a_pseudo_row_with_a_non_empty_cell_after_the_fourth_is_a_row_problem():
    problems = []
    parse_species_map_csv("LUMP,,0,2,extra\n", problems=problems)
    assert len(problems) == 1 and "cell 5" in problems[0].message and "'LUMP'" in problems[0].message


def test_a_row_with_no_name_keeps_its_message():
    problems = []
    parse_species_map_csv(",,0,2\n", problems=problems)
    assert [p.name for p in problems] == [None]
    assert "needs at least name,smiles" in problems[0].message


def test_a_structure_comment_does_not_override_a_pseudo_row():
    mech = parse_mechanism("SPECIES\nLUMP  ! SMILES=[C]=O MULT=3\nEND\n")
    resolver = IdentityResolver(csv_map=parse_species_map_csv("LUMP,,0,2\n"), allow_pseudo=True)
    resolved = resolver.resolve_mechanism(mech)["LUMP"]
    assert resolved.molecule_kind == "pseudo" and resolved.source == "csv" and resolved.multiplicity == 2


def test_a_dictionary_entry_does_not_override_a_pseudo_row(rmg_dict):
    resolver = IdentityResolver(
        csv_map=parse_species_map_csv("CH4,,0,2\n"), rmg_dict=rmg_dict, allow_pseudo=True
    )
    resolved = resolver.resolve_one(SpeciesDecl(name="CH4"))
    assert resolved.molecule_kind == "pseudo" and resolved.multiplicity == 2


def test_a_pseudo_species_with_a_thermo_card_is_refused_by_the_formula_cross_check(rmg_dict):
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    csv_map = parse_species_map_csv("CH4,,0,1\n")
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg_dict, allow_pseudo=True)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert exc.value.mismatches == {"CH4": ("", "C1H4")}
    text = str(exc.value)
    assert (
        "CH4: declared as a pseudo species (no structure) in the species map, "
        "but the thermo card states the composition C1H4"
    ) in text
    assert "resolved=" not in text and text.isascii()


def test_a_structure_mismatch_of_a_real_species_keeps_its_formula_line(rmg_dict):
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    csv_map = {"CH4": species_from_smiles("CH4", "O", multiplicity=1, source="csv")}
    with pytest.raises(IdentityResolutionError) as exc:
        IdentityResolver(csv_map=csv_map, rmg_dict=rmg_dict).resolve_mechanism(mech)
    assert "CH4: resolved=H2O1 vs thermo=C1H4" in str(exc.value)


# --- the electron count of an ion's thermo card against the charge of its structure -----------------


def _ion_card(name, comp):
    """A real 80-column card for ``name`` whose composition columns hold ``comp``."""
    first = (name.ljust(24) + comp.ljust(20) + "G" + "   300.000  3000.000 1000.00").ljust(79) + "1"
    rows = []
    for n, row in enumerate([range(0, 5), range(5, 10), range(10, 14)], start=2):
        rows.append("".join(f"{(i + 1) * 1.5:15.8E}" for i in row).ljust(79) + str(n))
    return [first, *rows]


def _ion_mech(**cards):
    """A mechanism of the species in ``cards`` (name -> composition columns) with an inline THERMO section."""
    thermo = ["THERMO ALL", "   300.000  1000.000  5000.000"]
    for name, comp in cards.items():
        thermo += _ion_card(name, comp)
    return parse_mechanism("SPECIES\n" + "\n".join(cards) + "\nEND\n" + "\n".join(thermo) + "\nEND\n")


def _ion_resolver(csv_text, **kwargs):
    return IdentityResolver(csv_map=parse_species_map_csv(csv_text), **kwargs)


def test_a_cation_card_with_a_negative_electron_count_matches_its_charge():
    mech = _ion_mech(**{"H3O+": "H   3O   1E  -1"})
    resolved = _ion_resolver("H3O+,[OH3+],1,1\n").resolve_mechanism(mech)
    assert resolved["H3O+"].charge == 1


def test_an_anion_card_with_a_positive_electron_count_matches_its_charge():
    mech = _ion_mech(**{"OH-": "O   1H   1E   1"})
    resolved = _ion_resolver("OH-,[OH-],-1,1\n").resolve_mechanism(mech)
    assert resolved["OH-"].charge == -1


def test_a_charged_species_whose_card_writes_no_electron_count_is_not_compared():
    mech = _ion_mech(**{"H3O+": "H   3O   1"})
    assert _ion_resolver("H3O+,[OH3+],1,1\n").resolve_mechanism(mech)["H3O+"].charge == 1


def test_a_card_with_an_electron_count_of_zero_is_read_as_writing_none():
    mech = _ion_mech(**{"H3O+": "H   3O   1E   0"})
    assert _ion_resolver("H3O+,[OH3+],1,1\n").resolve_mechanism(mech)["H3O+"].charge == 1


def test_a_cation_whose_card_counts_an_added_electron_is_a_charge_mismatch():
    mech = _ion_mech(**{"H3O+": "H   3O   1E   1"})
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("H3O+,[OH3+],1,1\n").resolve_mechanism(mech)
    assert exc.value.charge_mismatches == {"H3O+": (1, 1)}
    assert exc.value.mismatches == {} and exc.value.count == 1
    text = str(exc.value)
    assert text == (
        "1 problem in the structure inputs:\n"
        "Charge mismatches (structure vs thermo card electron count), 1:\n"
        "  H3O+: charge 1 from the structure vs -1 from the thermo card (E 1)"
    )
    assert text.isascii()


def test_a_neutral_structure_with_an_ion_card_is_a_charge_mismatch():
    mech = _ion_mech(H2O="H   2O   1E  -1")
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("H2O,O,0,1\n").resolve_mechanism(mech)
    assert exc.value.charge_mismatches == {"H2O": (0, -1)}
    assert "  H2O: charge 0 from the structure vs 1 from the thermo card (E -1)" in str(exc.value)


def test_the_electron_count_is_not_part_of_the_formula_that_is_compared():
    # The atoms of the card are H2 O1 once the electron count is set aside: this is a formula mismatch only.
    mech = _ion_mech(**{"H3O+": "H   2O   1E  -1"})
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("H3O+,[OH3+],1,1\n").resolve_mechanism(mech)
    assert exc.value.mismatches == {"H3O+": ("H3O1", "H2O1")}
    assert exc.value.charge_mismatches == {}


def test_several_charge_mismatches_are_listed_in_one_report_after_the_formula_mismatches():
    mech = _ion_mech(**{"H3O+": "H   3O   1E   1", "OH-": "O   1H   1E  -1", "H2O": "H   2O   1"})
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("H3O+,[OH3+],1,1\nOH-,[OH-],-1,1\nH2O,[H][H],0,1\n").resolve_mechanism(mech)
    text = str(exc.value)
    assert text.startswith("3 problems in the structure inputs:\n")
    assert text.index("Formula mismatches") < text.index("Charge mismatches")
    assert "Charge mismatches (structure vs thermo card electron count), 2:\n" in text
    assert text.index("  H3O+: charge 1 from the structure vs -1 from the thermo card (E 1)") < text.index(
        "  OH-: charge -1 from the structure vs 1 from the thermo card (E -1)"
    )


def test_a_species_named_e_with_an_electron_card_and_no_structure_stays_unmapped():
    # No structure is derived for the electron from its card: the species is unmapped as before.
    mech = _ion_mech(E="E   1")
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("").resolve_mechanism(mech)
    assert exc.value.unmapped == ["E"]
    assert exc.value.charge_mismatches == {} and exc.value.mismatches == {}


def test_a_pseudo_species_with_an_electron_only_card_is_still_a_formula_mismatch():
    mech = _ion_mech(E="E   1")
    with pytest.raises(IdentityResolutionError) as exc:
        _ion_resolver("E,,-1,2\n", allow_pseudo=True).resolve_mechanism(mech)
    assert exc.value.mismatches == {"E": ("", "E1")}
    assert exc.value.charge_mismatches == {}


def test_several_bad_pseudo_rows_are_all_listed_in_one_report():
    mech = parse_mechanism("SPECIES\nA B C D E F\nEND\n")
    resolver, _ = _lump("A,,0\nB,,x,1\nC,,0,0\nD,,0,2\nE,\n")
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["A", "B", "C", "E"]
    assert exc.value.unmapped == ["F"]
    text = str(exc.value)
    assert text.startswith("5 problems in the structure inputs:")
    assert text.count(_NEEDS_VALUES) == 2
    assert "charge 'x'" in text and "multiplicity '0'" in text
    assert text.index("Species-map CSV:") < text.index("Unmapped species")


# === a surface site is a surface species whatever its bond list looks like ====================


@pytest.mark.parametrize("order", ["vdW", "0", "H", "R", "1.5", "S", "D"])
def test_an_x_atom_gets_the_surface_message_whatever_its_bond_order(order):
    text = f"SURF(1)\n1 X u0 p0 c0 {{2,{order}}}\n2 C u0 p0 c0 {{1,{order}}}\n\n" + _adjlist("CH4(1)", _CH4)
    problems = []
    parse_species_dictionary(text, problems=problems)
    assert [p.name for p in problems] == ["SURF(1)"]
    msg = problems[0].message
    assert "surface species are not supported" in msg and "'SURF(1)'" in msg
    assert "Species dictionary line 1" in msg and "Malformed" not in msg and msg.isascii()
    # Only a block the mechanism uses is read.
    skipped = []
    rmg = parse_species_dictionary(text, problems=skipped, names={"CH4(1)"})
    assert skipped == [] and rmg.unchecked_blocks == 1


def test_a_labelled_x_atom_and_one_after_other_atoms_get_the_surface_message():
    for atoms in ("1 *1 X u0 p0 c0 {2,vdW}\n", "1 C u0 p0 c0 {2,S}\n2 X u0 p0 c0 {1,vdW}\n"):
        problems = []
        parse_species_dictionary(_adjlist("SURF(1)", atoms), problems=problems)
        assert len(problems) == 1 and "surface species are not supported" in problems[0].message


def test_an_element_that_only_starts_with_x_is_not_a_surface_site():
    # Xe is xenon: an ordinary element.
    resolved = parse_species_dictionary(_adjlist("Xe(1)", "1 Xe u0 p4 c0\n"))["Xe(1)"]
    assert resolved.smiles == canon("[Xe]")


@pytest.mark.parametrize("order", ["vdW", "0", "H", "1.5"])
def test_a_bond_order_the_adapter_does_not_read_is_a_clear_problem_on_any_other_atom(order):
    text = _adjlist("BOND(1)", f"1 C u0 p0 c0 {{2,{order}}}\n2 C u0 p0 c0 {{1,{order}}}\n")
    problems = []
    parse_species_dictionary(text, problems=problems)
    assert [p.name for p in problems] == ["BOND(1)"]
    msg = problems[0].message
    assert "Malformed adjacency-list atom line" in msg and f"'{order}'" in msg
    assert "bond order" in msg and "not supported" in msg and msg.isascii()
    assert "surface" not in msg


def test_an_atom_bonded_to_itself_is_a_block_problem_with_its_own_message():
    problems = []
    rmg = parse_species_dictionary(_adjlist("SELF(1)", "1 H u0 p0 c0 {1,S}\n"), problems=problems)
    assert [p.name for p in problems] == ["SELF(1)"]
    assert "atom 1 has a bond to atom 1, which is itself" in problems[0].message
    assert isinstance(rmg["SELF(1)"], StructureProblem)


# === a zero-padded number is not outside a range ================================================


@pytest.mark.parametrize("line, what", [("1 C u0 p0 c0 i0000002", "isotope"), ("1 C u0 p0 c+0000002", "charge"),
                                       ("1 C u00000001 p0 c0", "unpaired")])
def test_a_zero_padded_atom_value_is_refused_for_its_digits_and_not_for_a_range(line, what):
    problems = []
    parse_species_dictionary(f"PAD(1)\n{line}\n\n", problems=problems)
    msg = problems[0].message
    assert what in msg and "too many digits" in msg and "outside" not in msg and msg.isascii()


@pytest.mark.parametrize("smiles, what", [("[0000013C]", "isotope"), ("[C+0000002]", "charge")])
def test_a_zero_padded_smiles_number_is_refused_for_its_digits_and_not_for_a_range(smiles, what):
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    msg = str(exc.value)
    assert what in msg and "too many digits" in msg and "outside" not in msg


def test_a_number_beyond_the_range_still_says_outside_the_range():
    with pytest.raises(ValueError, match=r"isotope .*outside the range 0 to 65535"):
        species_from_smiles("X", "[70000C]", multiplicity=1)
    with pytest.raises(ValueError, match=r"isotope .*outside the range 0 to 65535"):
        species_from_smiles("X", "[00070000C]", multiplicity=1)


# === the surface message holds wherever the X line sits in the block ===========================

_PHYSISORBED_CH4 = (
    "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S} {6,vdW}\n"
    + "".join(f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5))
    + "6 X u0 p0 c0 {1,vdW}\n"
)


@pytest.mark.parametrize(
    "atoms",
    [
        "1 H u0 p0 c0 {2,vdW}\n2 X u0 p0 c0 {1,vdW}\n",  # the adsorbate first, X last, as RMG writes it
        _PHYSISORBED_CH4,
        "1 C u9 p0 c0 junk\n2 X u0 p0 c0\n",  # an earlier line is malformed in another way
        "1 * X u0 p0 c0\n",  # a label with no digits
        "1 *1 X u0 p0 c0 {2,vdW}\n2 H u0 p0 c0 {1,vdW}\n",
    ],
)
def test_the_surface_message_is_given_whichever_line_the_x_atom_is(atoms):
    problems = []
    parse_species_dictionary(_adjlist("SURF(1)", atoms), problems=problems)
    assert [p.name for p in problems] == ["SURF(1)"]
    msg = problems[0].message
    assert "surface species are not supported" in msg and "Malformed" not in msg and msg.isascii()
    assert " X u0 p0 c0" in msg
    # An unused block of that shape is still skipped, and counted.
    skipped = []
    rmg = parse_species_dictionary(_adjlist("SURF(1)", atoms), problems=skipped, names={"OTHER"})
    assert skipped == [] and dict(rmg) == {} and rmg.unchecked_blocks == 1


def test_xenon_after_other_atoms_is_not_a_surface_site():
    problems = []
    parse_species_dictionary(_adjlist("XeH(1)", "1 H u0 p0 c0 {2,S}\n2 Xe u0 p3 c0 {1,S}\n"), problems=problems)
    assert all("surface" not in p.message for p in problems)


# === a used block with a label and no atom line is a problem, never a fall-through ===========


@pytest.mark.parametrize("block", ["AR\nmultiplicity 3\n", "AR\n", "AR\nmetal Pt\n"])
def test_a_block_with_a_label_and_no_atom_line_is_a_problem_lenient_and_strict(block):
    problems = []
    rmg = parse_species_dictionary(block + "\n" + _adjlist("CH4(1)", _CH4), problems=problems)
    assert [(p.name, p.position) for p in problems] == [("AR", 1)]
    assert "no atom lines" in problems[0].message and "Species dictionary line 1" in problems[0].message
    assert "'AR'" in problems[0].message and problems[0].message.isascii()
    assert isinstance(rmg["AR"], StructureProblem) and rmg["CH4(1)"].multiplicity == 1
    with pytest.raises(IdentityResolutionError) as exc:
        parse_species_dictionary(block)
    assert [p.name for p in exc.value.problems] == ["AR"] and "no atom lines" in str(exc.value)


def test_a_used_block_with_no_atom_line_does_not_fall_through_to_the_bath_gas_table():
    mech = parse_mechanism("SPECIES\nAR\nEND\n")
    problems = []
    rmg = parse_species_dictionary("AR\nmultiplicity 3\n", problems=problems, names={"AR"})
    resolver = IdentityResolver(rmg_dict=rmg, problems=problems)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["AR"] and exc.value.unmapped == []
    assert "no atom lines" in str(exc.value)


def test_a_used_block_with_no_atom_line_does_not_fall_through_to_a_pseudo_species():
    mech = parse_mechanism("SPECIES\nLUMP*A\nEND\n")
    problems = []
    rmg = parse_species_dictionary("LUMP*A\n", problems=problems, names={"LUMP*A"})
    resolver = IdentityResolver(rmg_dict=rmg, problems=problems, allow_pseudo=True)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["LUMP*A"] and exc.value.unmapped == []


def test_an_unused_block_with_no_atom_line_is_skipped_and_counted():
    problems = []
    rmg = parse_species_dictionary(
        "AR\nmultiplicity 3\n\nHE\n\n" + _adjlist("CH4(1)", _CH4), problems=problems, names={"CH4(1)"}
    )
    assert problems == [] and set(rmg) == {"CH4(1)"} and rmg.unchecked_blocks == 2


# === small message and coverage fixes ============================================================


@pytest.mark.parametrize("bonds", ["{2,}", "{2, }"])
def test_an_empty_bond_order_is_called_empty(bonds):
    problems = []
    parse_species_dictionary(_adjlist("E(1)", f"1 C u0 p0 c0 {bonds}\n2 H u0 p0 c0 {{1,S}}\n"), problems=problems)
    msg = problems[0].message
    assert "the bond order is empty" in msg and "''" not in msg and msg.isascii()


@pytest.mark.parametrize("token", ["x", "0", "3x"])
def test_an_invalid_lone_mult_beside_a_dictionary_block_is_a_problem(token):
    resolver, mech = _lone_mult("O2(1)", f"MULT={token}", rmg_text=_adjlist("O2(1)", _O2_ATOMS, "multiplicity 3"))
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["O2(1)"] and exc.value.unmapped == []
    assert "MULT" in exc.value.problems[0].message


# === species_from_smiles takes real integers ================================================


@pytest.mark.parametrize("value", [2.0, True, "2", None, 2.5])
def test_species_from_smiles_refuses_a_multiplicity_that_is_not_an_integer(value):
    with pytest.raises(identity.StructureValueError, match=r"'X'.*multiplicity .* is not an int\.") as exc:
        species_from_smiles("X", "[CH3]", multiplicity=value)
    assert ascii(value) in str(exc.value) and str(exc.value).isascii()


@pytest.mark.parametrize("value", [0.0, False, "0", 0.5])
def test_species_from_smiles_refuses_a_charge_that_is_not_an_integer(value):
    with pytest.raises(identity.StructureValueError, match=r"'X'.*charge .* is not an int\.") as exc:
        species_from_smiles("X", "[CH3]", value, multiplicity=2)
    assert ascii(value) in str(exc.value) and str(exc.value).isascii()


@pytest.mark.parametrize("what", ["multiplicity", "charge"])
def test_species_from_smiles_refuses_a_numpy_integer(what):
    numpy = pytest.importorskip("numpy")
    kwargs = {"multiplicity": 2, "charge": None}
    kwargs[what] = numpy.int64(kwargs[what] if kwargs[what] is not None else 0)
    with pytest.raises(identity.StructureValueError, match=rf"'X'.*{what} .* is not an int\.") as exc:
        species_from_smiles("X", "[CH3]", kwargs["charge"], multiplicity=kwargs["multiplicity"])
    assert str(exc.value).isascii()


def test_species_from_smiles_accepts_integers_and_no_charge():
    assert species_from_smiles("X", "[CH3]", multiplicity=2).multiplicity == 2
    assert species_from_smiles("X", "[CH3]", 0, multiplicity=2).charge == 0


def test_the_non_integer_message_echoes_a_non_ascii_value_as_ascii():
    with pytest.raises(identity.StructureValueError) as exc:
        species_from_smiles("X", "[CH3]", multiplicity="\u00e9")
    assert str(exc.value).isascii() and "\\xe9" in str(exc.value)


# === a block skipped by names= never falls through when the name is resolved later ==========

_AR_TRIPLET = _adjlist("AR", "1 Ar u2 p2 c0\n", "multiplicity 3")


def _skipped_ar_dictionary(*, mech_text="SPECIES\nCH4(1)\nEND\n"):
    """A dictionary with a triplet AR block, parsed for a mechanism that does not use AR."""
    names = identity.dictionary_labels_in_use(parse_mechanism(mech_text), {})
    problems = []
    rmg = parse_species_dictionary(_AR_TRIPLET + _adjlist("CH4(1)", _CH4), problems=problems, names=names)
    assert problems == [] and "AR" not in rmg
    return rmg


def test_a_skipped_block_is_recorded_by_label():
    rmg = _skipped_ar_dictionary()
    assert rmg.unchecked_labels == frozenset({"AR"}) and rmg.unchecked_blocks == 1
    assert parse_species_dictionary(_AR_TRIPLET, problems=[]).unchecked_labels == frozenset()


def test_a_skipped_block_does_not_fall_through_to_the_bath_gas_table_in_a_later_resolution():
    rmg = _skipped_ar_dictionary()
    resolver = IdentityResolver(rmg_dict=rmg)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4(1) AR\nEND\n"))
    assert [(p.name, p.source) for p in exc.value.problems] == [("AR", "rmg_dict")]
    assert exc.value.unmapped == []
    msg = exc.value.problems[0].message
    assert "'AR'" in msg and "not checked" in msg and "names" in msg
    assert "Species dictionary line 1" in msg and msg.isascii()
    with pytest.raises(IdentityResolutionError):
        resolver.resolve_one(SpeciesDecl(name="AR"))


def test_a_skipped_block_does_not_fall_through_to_a_pseudo_species_in_a_later_resolution():
    rmg = _skipped_ar_dictionary()
    resolver = IdentityResolver(rmg_dict=rmg, allow_pseudo=True)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4(1) AR\nEND\n"))
    assert [p.name for p in exc.value.problems] == ["AR"]


def test_a_skipped_block_does_not_fall_through_to_a_pseudo_species_for_an_unknown_name():
    names = {"CH4(1)"}
    rmg = parse_species_dictionary(
        _adjlist("LUMP*A", _CH4) + _adjlist("CH4(1)", _CH4), problems=[], names=names
    )
    resolver = IdentityResolver(rmg_dict=rmg, allow_pseudo=True)
    with pytest.raises(IdentityResolutionError) as exc:
        resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4(1) LUMP*A\nEND\n"))
    assert [p.name for p in exc.value.problems] == ["LUMP*A"] and exc.value.unmapped == []


def test_a_skipped_block_does_not_fall_through_to_a_structure_comment():
    rmg = _skipped_ar_dictionary()
    mech = parse_mechanism("SPECIES\nAR  ! SMILES=[Ar] MULT=1\nEND\n")
    with pytest.raises(IdentityResolutionError) as exc:
        IdentityResolver(rmg_dict=rmg).resolve_mechanism(mech)
    assert [p.name for p in exc.value.problems] == ["AR"]


def test_a_species_map_row_still_wins_a_name_whose_dictionary_block_was_skipped():
    rmg = _skipped_ar_dictionary()
    csv_map = parse_species_map_csv("AR,[Ar],0,1\n")
    resolver = IdentityResolver(csv_map=csv_map, rmg_dict=rmg)
    resolved = resolver.resolve_mechanism(parse_mechanism("SPECIES\nCH4(1) AR\nEND\n"))
    assert resolved["AR"].source == "csv" and resolved["AR"].multiplicity == 1


def test_a_name_in_the_names_given_still_resolves_from_its_block():
    mech = parse_mechanism("SPECIES\nCH4(1) AR\nEND\n")
    rmg = parse_species_dictionary(
        _AR_TRIPLET + _adjlist("CH4(1)", _CH4), problems=[], names=identity.dictionary_labels_in_use(mech, {})
    )
    assert rmg.unchecked_labels == frozenset()
    assert IdentityResolver(rmg_dict=rmg).resolve_mechanism(mech)["AR"].multiplicity == 3


def test_duplicates_of_a_skipped_label_count_per_block_and_the_label_once():
    text = _AR_TRIPLET + _AR_TRIPLET + _adjlist("CH4(1)", _CH4)
    rmg = parse_species_dictionary(text, problems=[], names={"CH4(1)"})
    assert rmg.unchecked_blocks == 2 and rmg.unchecked_labels == frozenset({"AR"})


def test_a_plain_dict_is_still_accepted_as_the_dictionary():
    plain = dict(parse_species_dictionary(_adjlist("CH4(1)", _CH4)))
    resolved = IdentityResolver(rmg_dict=plain).resolve_mechanism(parse_mechanism("SPECIES\nCH4(1) AR\nEND\n"))
    assert resolved["CH4(1)"].source == "rmg_dict" and resolved["AR"].source == "bath_gas"


# === text TCKDB refuses (species_smiles_invalid) is refused here too ==============================

#: (text, the reason the report gives). RDKit wraps or reads each of these as another molecule: a hydrogen count
#: above 255 wraps to its low byte, a charge above 118 or an isotope of four digits is stored as written, and
#: [#0] is a wildcard atom written without a star.
_TCKDB_REFUSED = [
    ("[CH256]", "hydrogen count above 99"),
    ("[CH257]", "hydrogen count above 99"),
    ("[CH260]", "hydrogen count above 99"),
    ("[NH256]", "hydrogen count above 99"),
    ("[OH258]", "hydrogen count above 99"),
    ("[C+119].[U].[U].[U]", "charge beyond 118"),
    ("[U+119].[U].[U]", "charge beyond 118"),
    ("[#0]", "wildcard atom"),
    ("[#0]C", "wildcard atom"),
    ("[1000C]", "isotope of more than three digits"),
    ("[9999C]", "isotope of more than three digits"),
    ("[65535C]", "isotope of more than three digits"),
]


@pytest.mark.parametrize(("smiles", "reason"), _TCKDB_REFUSED)
def test_species_from_smiles_refuses_text_tckdb_refuses(smiles, reason):
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=2)
    msg = str(exc.value)
    assert reason in msg and "position" in msg and "'X'" in msg and ascii(smiles) in msg and msg.isascii()


@pytest.mark.parametrize(("smiles", "reason"), _TCKDB_REFUSED)
def test_the_csv_a_comment_and_the_report_name_the_source_of_refused_text(smiles, reason):
    for text in (f"X,{smiles},0,2\n", f"X,{smiles}\n"):  # with and without a multiplicity
        csv_map, _rmg, problems = _collect(text)
        assert [p.name for p in problems] == ["X"] and isinstance(csv_map["X"], StructureProblem)
        assert "species-map row 1" in problems[0].message and reason in problems[0].message
        with pytest.raises(IdentityResolutionError) as exc:
            IdentityResolver(csv_map=csv_map).resolve_mechanism(parse_mechanism("SPECIES\nX\nEND\n"))
        report = str(exc.value)
        assert "'X'" in report and "species-map row 1" in report and reason in report and report.isascii()
    with pytest.raises(ValueError, match=reason) as comment_exc:
        _comment_species(f"SMILES={smiles}  MULT=2")
    assert "FOO" in str(comment_exc.value)


@pytest.mark.parametrize("smiles", ["[CH99]", "[C+118].[U].[U]", "[200Hg]", "[13CH4]", "[CH3:1]", "[#6]", "C.C"])
def test_text_next_to_the_refused_text_behaves_as_before(smiles):
    if smiles == "[CH99]":  # RDKit refuses the valence; the hydrogen-count rule does not
        with pytest.raises(ValueError) as exc:
            species_from_smiles("X", smiles, multiplicity=1)
        assert "hydrogen count" not in str(exc.value) and "could not parse" in str(exc.value)
        return
    multiplicity = {"[CH3:1]": 2}.get(smiles, 1)
    assert species_from_smiles("X", smiles, multiplicity=multiplicity).smiles


_RMG_REFUSED = [
    (  # the charge of the first atom is 119; the SMILES RDKit writes is [C+119].[U].[U].[U]
        "1 C u1 p0 c+119\n2 U u0 p0 c0\n3 U u0 p0 c0\n4 U u0 p0 c0\n", "charge beyond 118"),
    ("1 C u0 p0 c0 i1000\n", "isotope of more than three digits"),
    ("1 C u0 p0 c0 i65535\n", "isotope of more than three digits"),
]


@pytest.mark.parametrize(("atoms", "reason"), _RMG_REFUSED)
def test_a_dictionary_block_whose_smiles_tckdb_refuses_is_a_problem_of_that_block(atoms, reason):
    text = _adjlist("A(1)", atoms, "multiplicity 2" if "u1" in atoms else "multiplicity 1")
    problems = []
    rmg = parse_species_dictionary(text, problems=problems)
    assert [p.name for p in problems] == ["A(1)"] and isinstance(rmg["A(1)"], StructureProblem)
    msg = problems[0].message
    assert reason in msg and "'A(1)'" in msg and "species dictionary" in msg and msg.isascii()


def test_a_dictionary_block_with_an_isotope_tckdb_knows_is_still_a_species():
    text = _adjlist("A(1)", "1 Hg u0 p0 c0 i200\n", "multiplicity 1")
    assert parse_species_dictionary(text)["A(1)"].smiles == "[200Hg]"


def test_a_dictionary_block_with_an_isotope_that_does_not_exist_is_a_problem_of_that_block():
    """Three digits pass TCKDB's text check, but TCKDB's reading refuses ``[999C]``: no such isotope."""
    text = _adjlist("A(1)", "1 C u0 p0 c0 i999\n", "multiplicity 1")
    problems = []
    rmg = parse_species_dictionary(text, problems=problems)
    assert [p.name for p in problems] == ["A(1)"] and isinstance(rmg["A(1)"], StructureProblem)
    assert "is refused by TCKDB" in problems[0].message and "not a known isotope" in problems[0].message


#: Valid and invalid text, written by hand. Where TCKDB refuses one, the adapter must refuse it as well.
_PROPERTY_STRINGS = [
    "C", "CC", "CCO", "C=C", "C#C", "c1ccccc1", "[CH3]", "[CH2]C=C", "[OH-]", "[NH4+]", "[13CH4]", "[2H]O[2H]",
    "[CH3:1]", "C.C", "[#6]", "[#6]C", "C/C=C/C", "F[C@H](Cl)Br", "CN(->O)=O", "[Fe+3]", "[C+118].[U].[U]", "[999C]",
    "[CH99]", "[0C]", "[C+0]", "[C-]", "[C--]", "[O-2]", "C%10CC%10", "[Na+].[Cl-]",
    "CC O", "C C", "C\tC", "CC\n", "C C\n", "C\u2003C", "CC\u00e9", "C\u00a0C", "C~C", "C_C", "C,C", "C;C", "C?C", "C&C", "C^C",
    "*", "*C", "C*", "[*]", "[*:1]", "[#0]", "[#00]", "[#0]C", "[C+119]", "[C+127]", "[C+128]", "[C-119]", "[C+200]",
    "[1000C]", "[0013C]", "[9999C]", "[65535C]", "[CH100]", "[CH256]", "[NH256]", "[OH258]", "[CH2+119]",
]


def test_the_adapter_refuses_whatever_tckdb_refuses():
    """Text only: the CSV reader strips whitespace around a cell, and the SMILES sent is RDKit's own, so a padded
    cell (" C") is the molecule it holds and is not in the list."""
    import csv
    import io

    from tckdb_chemkin.species_smiles import check_species_smiles

    assert 55 <= len(_PROPERTY_STRINGS) <= 70
    refused_by_tckdb = []
    for smiles in _PROPERTY_STRINGS:
        try:
            check_species_smiles(smiles)
        except ValueError:
            refused_by_tckdb.append(smiles)
    assert len(refused_by_tckdb) >= 30  # the list holds both kinds
    assert len(refused_by_tckdb) < len(_PROPERTY_STRINGS)
    not_refused = []
    for smiles in refused_by_tckdb:
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerow(["X", smiles, "", "1"])
        try:
            csv_map = parse_species_map_csv(buffer.getvalue())
        except ValueError:
            continue
        if not isinstance(csv_map["X"], StructureProblem):
            not_refused.append(smiles)
    assert not_refused == []


def test_the_text_check_is_one_implementation_shared_with_the_identity_module():
    from tckdb_chemkin import species_smiles

    assert identity.check_species_smiles is species_smiles.check_species_smiles


# --- the SMILES sent is the molecule the text states (bracket hydrogens, isotope 0) ------------------


def _stated(text):
    """The molecule ``text`` states, with every hydrogen atom kept as written (None if RDKit cannot read it)."""
    params = Chem.SmilesParserParams()
    params.removeHs = False
    blocker = rdBase.BlockLogs()
    try:
        return Chem.MolFromSmiles(text, params)
    finally:
        del blocker


def _graph_key(mol):
    """A canonical key of the atom graph of ``mol`` with every hydrogen an atom of its own.

    Independent of the adapter's comparison: the nodes carry (element, formal charge, isotope) and the
    edges carry nothing (every bond is written single, so bond orders and dative bonds do not count), and
    two molecules have one key exactly when those labelled graphs are isomorphic.
    """
    full = Chem.AddHs(mol)
    rw = Chem.RWMol()
    for atom in full.GetAtoms():
        new = Chem.Atom(atom.GetAtomicNum())
        new.SetFormalCharge(atom.GetFormalCharge())
        new.SetIsotope(atom.GetIsotope())
        new.SetNoImplicit(True)
        rw.AddAtom(new)
    for bond in full.GetBonds():
        rw.AddBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), Chem.BondType.SINGLE)
    rw.UpdatePropertyCache(strict=False)
    return Chem.MolToSmiles(rw, canonical=True)


def _states_what_is_sent(text, sent):
    """Whether the molecule ``text`` states (hydrogens kept as written) is the molecule ``sent`` is, read as TCKDB reads it."""
    blocker = rdBase.BlockLogs()
    try:
        stated = _stated(text)
        received = Chem.MolFromSmiles(sent)
    finally:
        del blocker
    return stated is not None and received is not None and _graph_key(stated) == _graph_key(received)


# Text RDKit's default reading turns into a different molecule at 0.7.18; the charge of each as written.
_DROPPED_HYDROGEN = {
    "C[H+]": 1,
    "C[H--]": -2,
    "C[H-2]": -2,
    "C[#1--]": -2,
    "[Na+].C[H--]": -1,
    "C[HH9]": 0,
    "C([#1H9])O": 0,
    "C[HH1]": 0,
    "[H]=C": 0,
    "C[H+:1]": 1,
    # Charged hydrogens whose charges cancel: the totals agree, the atoms do not.
    "C([H+2])[H-2]": 0,
    "C([H++])[#1--]": 0,
    "C([H+3])[H-3]": 0,
    "S([H+2])([H--])": 0,
    "[H+:1].[#1+].C([#1--])[H+2]": 2,
    "S([H+:1])([H:1]).[Pt]([H-2])([#1+])": 0,
}

_ADVICE = re.compile(r"\b(use|try)\b|should be")


def _assert_refusal_message(msg, name, place):
    assert ascii(name) in msg and place in msg
    assert msg.isascii()
    assert "disagrees with the formal charge" not in msg
    assert not _ADVICE.search(msg.lower())
    assert msg.rstrip().endswith("The species is not sent.")


@pytest.mark.parametrize("smiles", list(_DROPPED_HYDROGEN))
def test_species_from_smiles_refuses_a_molecule_rdkit_reads_differently(smiles):
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=1)
    _assert_refusal_message(str(exc.value), "X", "Species")


@pytest.mark.parametrize("cell", ["", "0", None])
@pytest.mark.parametrize("smiles", list(_DROPPED_HYDROGEN))
def test_csv_row_with_a_dropped_bracket_hydrogen_is_refused(smiles, cell):
    if cell is None:
        cell = str(_DROPPED_HYDROGEN[smiles])  # the charge the text states
    problems = []
    result = parse_species_map_csv(f"X,{smiles},{cell},1\n", problems)
    assert len(problems) == 1 and isinstance(result["X"], StructureProblem)
    _assert_refusal_message(problems[0].message, "X", "row 1")


@pytest.mark.parametrize("smiles", list(_DROPPED_HYDROGEN))
def test_csv_row_without_a_multiplicity_still_refuses_a_dropped_bracket_hydrogen(smiles):
    problems = []
    parse_species_map_csv(f"X,{smiles},,\n", problems)
    assert len(problems) == 1
    _assert_refusal_message(problems[0].message, "X", "row 1")


@pytest.mark.parametrize("smiles", list(_DROPPED_HYDROGEN))
def test_comment_with_a_dropped_bracket_hydrogen_is_refused(smiles):
    with pytest.raises(ValueError) as exc:
        _comment_species(f"SMILES={smiles}  MULT=1")
    _assert_refusal_message(str(exc.value), "FOO", "FOO")
    mech = parse_mechanism(f"SPECIES\nFOO  ! SMILES={smiles}\nEND\n")
    assert isinstance(identity._from_inline_comment(mech.species[0]), StructureProblem)


def test_the_refusal_states_the_two_compositions_and_not_the_canonical_smiles():
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", "[Na+].C[H--]", multiplicity=1)
    msg = str(exc.value)
    assert "charge -1" in msg and "charge +1" in msg
    assert "C.[Na+]" not in msg
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", "C[H+]", multiplicity=1)
    assert "charge +1" in str(exc.value) and "charge 0" in str(exc.value)


# Text that states what RDKit's default reading sends: the SMILES sent is the one at 0.7.18.
_LEGITIMATE = [
    "[H]C([H])([H])[H]",
    "[H]O[H]",
    "[H][H]",
    "[H+]",
    "[H-]",
    "[H]",
    "[2H]",
    "[2H]C",
    "[H:1]C",
    "[OH-]",
    "[NH4+]",
    "[OH3+]",
    "[H][H+]",
    "[BH2-]1[H+][BH2-][H+]1",
    "C[H-]",
    "C[2H-]",
    "[H][Fe+]",
    "[FeH+]",
    "C/C=C/C",
    "C[C@H](N)C(=O)O",
    "[CH3]",
    "[O]O",
    "[Na+].[Cl-]",
]


def _first_accepted(smiles):
    for multiplicity in (1, 2, 3):
        try:
            return species_from_smiles("X", smiles, multiplicity=multiplicity)
        except ValueError:
            continue
    return None


@pytest.mark.parametrize("smiles", _LEGITIMATE)
def test_text_that_states_what_rdkit_reads_is_accepted_and_sends_the_same_smiles(smiles):
    resolved = _first_accepted(smiles)
    assert resolved is not None
    default = Chem.MolFromSmiles(smiles)
    assert resolved.smiles == Chem.MolToSmiles(default)
    assert resolved.charge == Chem.GetFormalCharge(default)
    assert _states_what_is_sent(smiles, resolved.smiles)


@pytest.mark.parametrize(
    "smiles, kind, partner, multiplicity",
    [
        ("[H]->[Fe]", "dative", "Fe", 2),
        ("[Fe]<-[H]", "dative", "Fe", 2),
        ("[H]->[Fe]<-[H]", "dative", "Fe", 1),
        ("[H]->O", "dative", "O", 1),
    ],
)
def test_a_dative_bond_to_a_folded_hydrogen_is_refused(smiles, kind, partner, multiplicity):
    # RDKit writes a neutral, unlabelled hydrogen of one bond as a hydrogen count, so the bond type is lost.
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=multiplicity)
    msg = str(exc.value)
    assert msg == (
        f"Species 'X': SMILES {ascii(smiles)} states {'an' if kind[0] in 'aeiou' else 'a'} {kind} bond between H and {partner}, and "
        f"RDKit reads it as a single bond between H and {partner} (it writes the hydrogen as a hydrogen count), "
        "so the SMILES sent would not state the bond the text states. The species is not sent."
    )
    assert msg.isascii() and not _ADVICE.search(msg.lower())


def test_an_aromatic_bond_to_a_folded_hydrogen_is_refused_on_every_rdkit_version():
    # Which refusal this is depends on the RDKit version: one that reads the text with its hydrogens kept reaches
    # the bond check; one that cannot read it that way refuses the species earlier. Both are refusals.
    smiles = "[H]:[Fe]"
    bond_message = (
        f"Species 'X': SMILES {ascii(smiles)} states an aromatic bond between H and Fe, and "
        "RDKit reads it as a single bond between H and Fe (it writes the hydrogen as a hydrogen count), "
        "so the SMILES sent would not state the bond the text states. The species is not sent."
    )
    unreadable_message = (
        f"Species 'X': RDKit cannot read SMILES {ascii(smiles)} with its hydrogen atoms kept as written, "
        "so the molecule it states cannot be checked against the one RDKit sends. The species is not sent."
    )
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", smiles, multiplicity=2)
    msg = str(exc.value)
    assert msg in (bond_message, unreadable_message)
    assert msg.isascii()


@pytest.mark.parametrize(
    "smiles",
    [
        "[H-]->[Fe+]",
    ],
)
def test_a_dative_bond_to_a_kept_hydrogen_is_accepted(smiles):
    # RDKit keeps this hydrogen as an atom (a charge), so the bond it sends is the bond stated. A hydride may
    # donate a dative bond. A hydrogen of charge 0 or above that RDKit keeps (an isotope, a second bond, a bond to
    # another hydrogen) is a donor TCKDB refuses (species_smiles_hydrogen_dative_donor): tests/test_dative_acceptor.py.
    resolved = _first_accepted(smiles)
    assert resolved is not None
    assert resolved.smiles == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


def test_an_aromatic_bond_to_a_hydrogen_that_rdkit_reads_as_single_is_accepted_or_refused_as_unreadable():
    # Not a dative bond, and the hydrogen is folded into a hydrogen count. RDKit's own sanitisation turns the
    # aromatic bond into a single bond, so the bond check has nothing to refuse. Whether RDKit reads the text
    # with its hydrogens kept depends on its version: either the species is sent as benzene, or it is refused
    # earlier because the text cannot be read that way.
    smiles = "c1ccccc1:[H]"
    unreadable_message = (
        f"Species 'X': RDKit cannot read SMILES {ascii(smiles)} with its hydrogen atoms kept as written, "
        "so the molecule it states cannot be checked against the one RDKit sends. The species is not sent."
    )
    try:
        resolved = species_from_smiles("X", smiles, multiplicity=1)
    except ValueError as exc:
        assert str(exc) == unreadable_message
    else:
        assert resolved.smiles == "c1ccccc1"


def test_cancelling_charges_on_removed_hydrogens_name_the_atoms_that_differ():
    with pytest.raises(ValueError) as exc:
        species_from_smiles("X", "C([H+2])[H-2]", multiplicity=1)
    msg = str(exc.value)
    assert "H (charge +2)" in msg and "H (charge -2)" in msg and "individual atoms" in msg
    assert "formula CH4, charge 0" in msg
    assert msg.rstrip().endswith("The species is not sent.") and msg.isascii()
    assert not _ADVICE.search(msg.lower())


def test_radical_electrons_are_not_part_of_the_comparison():
    # The unpaired electrons of a metal depend on where its hydrogen is written; the multiplicity is stated apart.
    assert _first_accepted("[H][Fe+]") is not None
    assert _first_accepted("[FeH+]") is not None


def _ch3_block(h5):
    return (
        "CH3(1)\n"
        "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}\n"
        "2 H u0 p0 c0 {1,S}\n"
        "3 H u0 p0 c0 {1,S}\n"
        "4 H u0 p0 c0 {1,S}\n"
        f"5 H {h5} {{1,S}}\n\n"
    )


def test_rmg_block_with_a_charged_hydrogen_is_refused_naming_the_block():
    with pytest.raises(ValueError) as exc:
        parse_species_dictionary(_ch3_block("u0 p1 c-2"))
    msg = str(exc.value)
    assert "CH3(1)" in msg and "species dictionary" in msg
    assert msg.isascii() and not _ADVICE.search(msg.lower())
    assert "The species is not sent." in msg


def test_rmg_block_with_an_isotope_hydrogen_is_accepted_as_deuterium():
    resolved = parse_species_dictionary(_ch3_block("u0 p0 c0 i2"))["CH3(1)"]
    assert resolved.smiles == canon("[2H]C")
    assert resolved.charge == 0


def test_rmg_charge_sent_is_the_formal_charge_of_the_smiles_sent():
    checked = 0
    for entry in parse_species_dictionary(read("species_dictionary.txt")).values():
        assert entry.charge == Chem.GetFormalCharge(_stated(entry.smiles))
        checked += 1
    assert checked >= 5


def _ch4_block(h4, h5):
    return (
        "CH4(1)\n"
        "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}\n"
        "2 H u0 p0 c0 {1,S}\n"
        "3 H u0 p0 c0 {1,S}\n"
        f"4 H {h4} {{1,S}}\n"
        f"5 H {h5} {{1,S}}\n\n"
    )


@pytest.mark.parametrize("magnitude", [2, 3])
def test_rmg_block_with_cancelling_charges_on_two_hydrogens_is_refused(magnitude):
    text = _ch4_block(f"u0 p0 c+{magnitude}", f"u0 p1 c-{magnitude}")
    with pytest.raises(ValueError, match=r"CH4\(1\)") as exc:
        parse_species_dictionary(text)
    assert "The species is not sent." in str(exc.value)


def test_rmg_block_with_cancelling_charges_in_two_fragments_is_refused():
    text = (
        "CH4(1)\n"
        "1 C u0 p0 c0 {2,S} {3,S} {4,S} {5,S}\n"
        "2 H u0 p0 c0 {1,S}\n"
        "3 H u0 p0 c0 {1,S}\n"
        "4 H u0 p0 c0 {1,S}\n"
        "5 H u0 p0 c+2 {1,S}\n"
        "6 O u0 p2 c0 {7,S} {8,S}\n"
        "7 H u0 p0 c0 {6,S}\n"
        "8 H u0 p1 c-2 {6,S}\n\n"
    )
    with pytest.raises(ValueError, match=r"CH4\(1\)"):
        parse_species_dictionary(text)


def test_rmg_block_with_one_charged_hydrogen_is_refused():
    with pytest.raises(ValueError, match=r"CH4\(1\)"):
        parse_species_dictionary(_ch4_block("u0 p0 c0", "u0 p1 c-2"))


@pytest.mark.parametrize(
    "text, smiles, charge",
    [
        ("OH-(1)\n1 O u0 p3 c-1 {2,S}\n2 H u0 p0 c0 {1,S}\n\n", "[OH-]", -1),
        (
            "NH4(1)\n1 N u0 p0 c+1 {2,S} {3,S} {4,S} {5,S}\n"
            + "".join(f"{i} H u0 p0 c0 {{1,S}}\n" for i in (2, 3, 4, 5))
            + "\n",
            "[NH4+]",
            1,
        ),
    ],
)
def test_rmg_block_of_an_ordinary_charged_species_is_accepted_with_the_charge_of_its_smiles(text, smiles, charge):
    resolved = next(iter(parse_species_dictionary(text).values()))
    assert resolved.smiles == canon(smiles)
    assert resolved.charge == charge == Chem.GetFormalCharge(Chem.MolFromSmiles(resolved.smiles))


@pytest.mark.parametrize("smiles", ["[0C]", "[0CH4]", "C[0H]", "[00C]", "[000C]"])
def test_a_bracket_isotope_of_zero_is_refused(smiles):
    with pytest.raises(ValueError, match="isotope 0"):
        species_from_smiles("X", smiles, multiplicity=1)
    with pytest.raises(ValueError, match="row 1"):
        parse_species_map_csv(f"X,{smiles},,1\n")


def test_an_rmg_atom_with_isotope_zero_is_refused():
    text = _ch3_block("u0 p0 c0 i0")
    with pytest.raises(ValueError, match=r"CH3\(1\).*isotope"):
        parse_species_dictionary(text)


def test_the_text_check_shared_with_tckdb_still_accepts_what_the_adapter_now_refuses():
    from tckdb_chemkin.species_smiles import check_species_smiles

    check_species_smiles("C[H+]")
    check_species_smiles("[0C]")


def _corpus():
    tokens = []
    for isotope in ("", "0", "2"):
        for spelling in ("H", "#1"):
            for hydrogens in ("", "H", "H2"):
                for charge in ("", "+", "-", "+2", "-2", "+3", "-3"):
                    tokens.append(f"[{isotope}{spelling}{hydrogens}{charge}]")
    contexts = ["{h}", "C{h}", "O{h}", "[Fe]{h}", "C={h}", "[Na+].C{h}", "{h}C", "[Fe+]{h}"]
    corpus = []
    for index, token in enumerate(tokens):
        for offset in (0, 3):
            corpus.append(contexts[(index + offset) % len(contexts)].format(h=token))
    # Two or three hydrogen defects in one string, in one fragment or two, with the charges cancelling or not.
    hosts = [
        "C({a}){b}",
        "S({a})({b})",
        "[Pt]({a})({b})",
        "{a}.C{b}",
        "{a}.[Fe]{b}",
        "C({a})({b}){c}",
        "{a}.{b}.C{c}",
        "N({a})({b}){c}",
        "{a}.O({b}){c}",
    ]
    rng = random.Random(7)
    for _ in range(400):
        host = rng.choice(hosts)
        corpus.append(host.format(a=rng.choice(tokens), b=rng.choice(tokens), c=rng.choice(tokens)))
    for host in hosts:
        for magnitude in ("+", "+2", "+3"):
            minus = magnitude.replace("+", "-")
            for spelling in ("H", "#1"):
                corpus.append(host.format(a=f"[{spelling}{magnitude}]", b=f"[{spelling}{minus}]", c="[H]"))
    corpus.extend(_LEGITIMATE)
    corpus.extend(_DROPPED_HYDROGEN)
    return list(dict.fromkeys(corpus))


def test_whatever_is_accepted_sends_the_molecule_the_text_states():
    corpus = _corpus()
    assert 600 <= len(corpus) <= 1200
    accepted = refused = 0
    blocker = rdBase.BlockLogs()
    try:
        for text in corpus:
            sent = _first_accepted(text)
            if sent is None:
                refused += 1
                continue
            accepted += 1
            assert _states_what_is_sent(text, sent.smiles), (text, sent.smiles)
            assert sent.charge == Chem.GetFormalCharge(Chem.MolFromSmiles(sent.smiles)), text
    finally:
        del blocker
    assert accepted >= 50 and refused >= 20
