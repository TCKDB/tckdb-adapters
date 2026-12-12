"""M3: payload builder correctness for each kinetics form + units + thermo/transport."""

from pathlib import Path

import pytest
from rdkit import Chem

from tckdb_chemkin.identity import (
    IdentityResolver,
    parse_species_dictionary,
    parse_species_map_csv,
)
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_all_payloads
from tckdb_chemkin.transport import parse_transport_file

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


def canon(smiles):
    return Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.fixture
def built():
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    mech.transport = parse_transport_file(read("tran.dat"))
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    config = ImportConfig(scientific_origin="experimental", mechanism_name="MiniMech", mechanism_version="1.0")
    return build_all_payloads(mech, resolver, config)


def _kin_by_reactants(built, reactants):
    want = sorted(canon(s) for s in reactants)
    for p in built.kinetics:
        got = sorted(x["species_entry"]["smiles"] for x in p["reaction"]["reactants"])
        if got == want:
            return p
    raise AssertionError(f"no kinetics payload with reactants {reactants}")


# --- kinetics forms -------------------------------------------------------


def test_arrhenius_payload(built):
    p = _kin_by_reactants(built, ["[H]", "[O][O]"])
    assert p["model_kind"] == "arrhenius"
    assert p["a"] == pytest.approx(2.0e14)
    assert p["a_units"] == "cm3_mol_s"
    assert p["reported_ea"] == pytest.approx(16800.0)
    assert p["reported_ea_units"] == "cal_mol"
    assert p["reversible"] is True
    assert "reversible" not in p["reaction"]
    assert p["scientific_origin"] == "experimental"
    assert p["workflow_tool_release"] == {"name": "MiniMech", "version": "1.0"}


def test_troe_falloff_payload(built):
    p = _kin_by_reactants(built, ["[CH3]", "[H]"])
    assert p["model_kind"] == "troe"
    # Falloff main line is k∞ (order = real reactants); the +M order lives on
    # falloff.low_a_units, so the simple-third-body flag must stay unset.
    assert "is_third_body" not in p
    fo = p["falloff"]
    assert fo["low_a"] == pytest.approx(2.477e33)
    assert fo["low_a_units"] == "cm6_mol2_s"
    assert fo["low_ea_kj_mol"] == pytest.approx(2440.0 * 4.184e-3)
    assert fo["troe_alpha"] == pytest.approx(0.783)
    assert fo["troe_t3"] == pytest.approx(74.0)
    assert fo["troe_t1"] == pytest.approx(2941.0)
    assert fo["troe_t2"] == pytest.approx(6964.0)
    # collider efficiencies resolved to identities
    effs = {e["collider"]["smiles"]: e["efficiency"] for e in p["third_body_efficiencies"]}
    assert effs[canon("[H][H]")] == pytest.approx(2.0)
    assert effs[canon("O")] == pytest.approx(6.0)
    assert effs[canon("[Ar]")] == pytest.approx(0.7)


def test_plog_payload(built):
    p = _kin_by_reactants(built, ["[OH]", "[H][H]"])
    assert p["model_kind"] == "plog"
    entries = p["plog_entries"]
    assert len(entries) == 3
    assert [e["entry_index"] for e in entries] == [1, 2, 3]
    assert entries[0]["pressure_bar"] == pytest.approx(0.1 * 1.01325)
    assert entries[0]["a_units"] == "cm3_mol_s"
    assert entries[2]["ea_kj_mol"] == pytest.approx(3700.0 * 4.184e-3)


def test_chebyshev_payload(built):
    p = _kin_by_reactants(built, ["[H][H]", "[O][O]"])
    assert p["model_kind"] == "chebyshev"
    c = p["chebyshev"]
    assert (c["n_temperature"], c["n_pressure"]) == (3, 3)
    assert c["pmin_bar"] == pytest.approx(0.01 * 1.01325)
    assert len(c["coefficients"]) == 3
    assert c["coefficients"][0] == pytest.approx([10.0, 0.2, 0.03])


def test_no_payload_carries_a_bath_gas(built):
    """A CHEMKIN file does not say which bath gas a PLOG or Chebyshev fit was obtained for.

    The importer leaves it empty on every record: a collider is not inferred from the third-body
    efficiencies, the mechanism's name or the pressure, so no payload has the field at all.
    """
    assert built.kinetics
    assert {p["model_kind"] for p in built.kinetics} >= {"plog", "chebyshev"}
    for payload in built.kinetics:
        assert "bath_gas" not in payload
        assert "pressure_context" not in payload


def test_simple_third_body_payload(built):
    p = _kin_by_reactants(built, ["[O]", "[O]"])
    assert p["model_kind"] == "modified_arrhenius"
    assert p["a_units"] == "cm6_mol2_s"
    assert p["is_third_body"] is True
    assert p["reversible"] is False
    assert "reversible" not in p["reaction"]
    assert "third-body" in p.get("note", "").lower()


def test_duplicate_collapses_to_multi_arrhenius(built):
    # The R6 DUPLICATE pair collapses into ONE multi_arrhenius payload whose
    # two summed modified-Arrhenius terms live in ``arrhenius_entries`` (the
    # scalar ``a`` must stay unset, per the backend upload contract).
    dups = [
        p for p in built.kinetics
        if sorted(x["species_entry"]["smiles"] for x in p["reaction"]["reactants"])
        == sorted([canon("[O]"), canon("[OH]")])
    ]
    assert len(dups) == 1
    p = dups[0]
    assert p["model_kind"] == "multi_arrhenius"
    assert "a" not in p
    entries = p["arrhenius_entries"]
    assert [e["entry_index"] for e in entries] == [1, 2]
    assert sorted(e["a"] for e in entries) == pytest.approx([3.0e12, 1.0e13])
    # O + OH is bimolecular -> each term shares cm3_mol_s.
    assert all(e["a_units"] == "cm3_mol_s" for e in entries)
    assert sorted(e["reported_ea"] for e in entries) == pytest.approx([500.0, 700.0])
    assert all(e["reported_ea_units"] == "cal_mol" for e in entries)
    assert "DUPLICATE" in p.get("note", "")


# --- thermo / transport ---------------------------------------------------


def test_thermo_nasa_payload_high_low_mapping(built):
    ch4 = next(p for p in built.thermo if p["species_entry"]["smiles"] == canon("C"))
    nasa = ch4["nasa"]
    assert nasa["t_low"] == pytest.approx(300.0)
    assert nasa["t_mid"] == pytest.approx(1000.0)
    assert nasa["t_high"] == pytest.approx(5000.0)
    # TCKDB convention: a1..a7 = LOW-temperature coefficients (seeded 16.xx),
    # b1..b7 = HIGH-temperature (seeded 15.xx). CHEMKIN lists high-T first,
    # so coeffs_low -> a*, coeffs_high -> b*.
    assert nasa["a1"] == pytest.approx(16.0)
    assert nasa["a7"] == pytest.approx(16.06)
    assert nasa["b1"] == pytest.approx(15.0)
    assert nasa["b7"] == pytest.approx(15.06)


def test_thermo_payload_declares_formation_298k_enthalpy_reference(built):
    """CHEMKIN NASA-7 is formation-referenced by definition (payloads.py
    comment); this pins that the adapter actually asserts it, so deleting
    the line does not silently ship an undeclared enthalpy."""
    assert built.thermo, "fixture produced no thermo payloads"
    for payload in built.thermo:
        assert payload["enthalpy_reference_kind"] == "formation_298k"


def test_transport_payload(built):
    h2o = next(p for p in built.transport if p["species_entry"]["smiles"] == canon("O"))
    assert h2o["sigma_angstrom"] == pytest.approx(2.605)
    assert h2o["epsilon_over_k_k"] == pytest.approx(572.4)
    assert h2o["dipole_debye"] == pytest.approx(1.844)


def test_counts(built):
    counts = built.counts()
    assert counts["thermo"] == 9
    assert counts["transport"] == 9
    # 7 logical reactions: R1..R7, with the R6 DUPLICATE pair collapsed into a
    # single multi_arrhenius record.
    assert counts["kinetics"] == 7


def test_warnings_include_lt_skip(built):
    assert any("Unsupported aux" in w for w in built.warnings)


# --- units fixture --------------------------------------------------------


def test_units_kcal_molecules_payload():
    mech = parse_mechanism(read("units_kcal.inp"))
    resolver = IdentityResolver(csv_map=parse_species_map_csv(read("species_map.csv")))
    # H and H2 need resolving too; add via bath/dict-free CSV.
    from tckdb_chemkin.identity import species_from_smiles

    resolver.csv_map["H"] = species_from_smiles("H", "[H]", multiplicity=2, source="csv")
    resolver.csv_map["H2"] = species_from_smiles("H2", "[H][H]", multiplicity=1, source="csv")
    config = ImportConfig(scientific_origin="experimental")
    built = build_all_payloads(mech, resolver, config)
    p = built.kinetics[0]
    assert p["a_units"] == "cm3_molecule_s"
    assert p["reported_ea"] == pytest.approx(12.0)
    assert p["reported_ea_units"] == "kcal_mol"


# --- thermo target and phase come from the card's phase letter ----------------


def _thermo_payloads_with_phase_letter(letter):
    """Import mini.inp with every thermo card's column-45 phase letter replaced by ``letter``."""
    lines = []
    for line in read("therm.dat").splitlines():
        if len(line) > 79 and line[79] == "1" and line[44] == "G":
            line = line[:44] + letter + line[45:]
        lines.append(line)
    mech = parse_mechanism(read("mini.inp"), thermo_text="\n".join(lines) + "\n")
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    config = ImportConfig(scientific_origin="experimental", mechanism_name="MiniMech", mechanism_version="1.0")
    return mech, build_all_payloads(mech, resolver, config).thermo


def test_gas_phase_letter_declares_gas_and_the_ensemble_target_as_chemkin_format():
    _, thermo = _thermo_payloads_with_phase_letter("G")
    assert thermo
    for p in thermo:
        assert p["phase"] == "gas"
        assert p["thermodynamic_target"] == {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}


def test_lowercase_gas_letter_is_gas_too():
    _, thermo = _thermo_payloads_with_phase_letter("g")
    assert all(p["phase"] == "gas" and "thermodynamic_target" in p for p in thermo)


def _only_thermo_warnings(built):
    return [w for w in built.warnings if w.startswith("[thermo_not_sent_not_gas_phase] ")]


def test_every_gas_thermo_block_declares_the_target():
    """Every block sent carries ``thermodynamic_target`` (TCKDB refuses a thermo block without it)."""
    from tckdb_schemas.thermo_declarations import thermo_declaration_error

    mech, thermo = _thermo_payloads_with_phase_letter("G")
    assert [thermo_declaration_error(p) for p in thermo] == [None] * 9
    assert len(thermo) == len(mech.thermo) == 9
    assert [p["thermodynamic_target"] for p in thermo] == [
        {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}
    ] * 9


def test_thermo_from_a_separate_library_file_declares_the_target_too():
    """``therm.dat`` is read by ``parse_thermo_file`` and merged into the mechanism; its cards are sent as any other."""
    from tckdb_chemkin.parser import parse_thermo_file

    mech = parse_mechanism(read("mini.inp"))
    assert mech.thermo == {}
    mech.thermo.update(parse_thermo_file(read("therm.dat")))
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    built = build_all_payloads(mech, resolver, ImportConfig())
    assert len(built.thermo) == 9
    from tckdb_schemas.thermo_declarations import thermo_declaration_error

    for p in built.thermo:
        assert p["phase"] == "gas"
        assert p["thermodynamic_target"] == {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}
        assert thermo_declaration_error(p) is None
    assert _only_thermo_warnings(built) == []


@pytest.mark.parametrize(
    ("letter", "stated"),
    [
        ("L", "phase liquid"),
        ("S", "phase solid"),
        ("X", "the phase letter 'X', which is not G, L or S"),
    ],
)
def test_a_card_that_is_not_gas_phase_is_not_sent_and_is_reported(letter, stated):
    """TCKDB takes ``declared_by: chemkin_format`` only for a gas-phase NASA-7 record. Any other target would be
    the importer's own statement, so the block is withheld and reported (the species keeps its kinetics)."""
    mech, _ = _thermo_payloads_with_phase_letter(letter)
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    built = build_all_payloads(mech, resolver, ImportConfig())
    assert len(mech.thermo) == 9
    assert built.thermo == [] and built.thermo_names == []
    assert built.counts()["thermo"] == 0
    assert len(built.kinetics) == 7
    warnings = _only_thermo_warnings(built)
    assert len(warnings) == 9
    assert warnings[0] == (
        "[thermo_not_sent_not_gas_phase] Thermo of species 'H' not sent: TCKDB takes the thermodynamic target of a CHEMKIN NASA-7 record "
        f"only when the record is gas phase, and this card states {stated}."
    )
    assert all(w.isascii() for w in warnings)


def _built_with_phase(letter, **phases):
    mech, _ = _thermo_payloads_with_phase_letter(letter)
    for name, phase in phases.items():
        mech.thermo[name].phase = phase
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    return build_all_payloads(mech, resolver, ImportConfig())


def _blank_phase_warnings(built):
    return [w for w in built.warnings if w.startswith("[thermo_blank_phase_read_as_gas] ")]


def test_a_card_with_a_blank_phase_column_is_read_as_gas_and_sent_with_the_chemkin_target():
    built = _built_with_phase(" ")
    assert built.thermo_names == ["H", "H2", "O", "O2", "OH", "H2O", "CH3", "CH4", "AR"]
    assert len(built.thermo) == 9 and built.thermo_withheld == []
    for payload in built.thermo:
        assert payload["phase"] == "gas"
        assert payload["thermodynamic_target"] == {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}
    assert _only_thermo_warnings(built) == []


def test_blank_phase_cards_are_reported_in_one_warning_for_the_import_not_one_per_card():
    built = _built_with_phase(" ")
    assert _blank_phase_warnings(built) == [
        "[thermo_blank_phase_read_as_gas] 9 thermo cards ('H', 'H2', 'O', 'O2', 'OH', ...) have a blank phase "
        "column and were read as gas phase, sent with phase gas and the equilibrium_ensemble thermodynamic "
        "target declared by the CHEMKIN format."
    ]
    assert _blank_phase_warnings(built)[0].isascii()


def test_one_blank_card_among_gas_cards_is_named_in_a_singular_warning():
    built = _built_with_phase("G", H2O=" ")
    assert _blank_phase_warnings(built) == [
        "[thermo_blank_phase_read_as_gas] 1 thermo card ('H2O') has a blank phase column and was read as gas "
        "phase, sent with phase gas and the equilibrium_ensemble thermodynamic target declared by the CHEMKIN "
        "format."
    ]
    assert len(built.thermo) == 9


def test_cards_with_a_stated_gas_phase_draw_no_blank_phase_warning():
    assert _blank_phase_warnings(_built_with_phase("G")) == []
    assert _blank_phase_warnings(_built_with_phase("g")) == []


def test_liquid_and_solid_cards_are_withheld_beside_blank_ones_and_listed_for_the_run_report():
    built = _built_with_phase(" ", H2O="L", CH4="S", AR="X")
    assert [name for name, _ in built.thermo_withheld] == ["H2O", "CH4", "AR"]
    assert built.thermo_withheld == [("H2O", "L"), ("CH4", "S"), ("AR", "X")]
    assert len(built.thermo) == 6
    assert len(_only_thermo_warnings(built)) == 3
    (blank,) = _blank_phase_warnings(built)
    assert blank.startswith("[thermo_blank_phase_read_as_gas] 6 thermo cards ('H', 'H2', 'O', 'O2', 'OH', ...) ")


def test_only_the_non_gas_cards_of_a_mechanism_are_withheld():
    mech, _ = _thermo_payloads_with_phase_letter("G")
    mech.thermo["H2O"].phase = "L"
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    built = build_all_payloads(mech, resolver, ImportConfig())
    assert "H2O" not in built.thermo_names and len(built.thermo) == len(built.thermo_names) == 8
    assert all("thermodynamic_target" in p for p in built.thermo)
    assert _only_thermo_warnings(built) == [
        "[thermo_not_sent_not_gas_phase] Thermo of species 'H2O' not sent: TCKDB takes the thermodynamic target of a CHEMKIN NASA-7 record "
        "only when the record is gas phase, and this card states phase liquid."
    ]


def test_thermo_payloads_validate_against_the_shipped_schema(built):
    jsonschema = pytest.importorskip("jsonschema")
    from tckdb_schemas.contract import json_schema

    validator = jsonschema.Draft202012Validator(json_schema("ThermoUploadRequest"))
    assert len(built.thermo) == 9
    from tckdb_schemas.thermo_declarations import thermo_declaration_error

    for p in built.thermo:
        validator.validate(p)
        assert thermo_declaration_error(p) is None
        # the adapter states both, although TCKDB accepts a record that states neither
        assert p["thermodynamic_target"] == {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}
        assert p["enthalpy_reference_kind"] == "formation_298k"
    without = {k: v for k, v in built.thermo[0].items() if k != "thermodynamic_target"}
    validator.validate(without)  # optional in the shipped contract: TCKDB warns and holds the record back


@pytest.mark.parametrize("letter", ["L", "S", "X"])
def test_a_withheld_card_is_one_the_shipped_rule_refuses_with_the_target(letter):
    """The card is withheld exactly when TCKDB's own rule refuses the chemkin_format target on it."""
    from tckdb_schemas.thermo_declarations import thermo_declaration_error

    mech, _ = _thermo_payloads_with_phase_letter(letter)
    phase = {"L": "liquid", "S": "solid"}.get(letter)
    error = thermo_declaration_error(
        {"phase": phase, "nasa": {}, "thermodynamic_target": {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}}
    )
    assert error is not None and error[0] == "thermo_declared_by_record_incoherent"
    from tckdb_chemkin.payloads import thermo_withheld_reason

    assert all(thermo_withheld_reason(e) is not None for e in mech.thermo.values())


def test_build_thermo_payload_refuses_a_card_that_is_not_gas_phase():
    from tckdb_chemkin.payloads import build_thermo_payload

    mech, _ = _thermo_payloads_with_phase_letter("L")
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    species = resolver.resolve_mechanism(mech)["H"]
    with pytest.raises(ValueError, match="Thermo of species 'H' cannot be built: .* this card states phase liquid"):
        build_thermo_payload(mech.thermo["H"], species, ImportConfig())


# --- stoichiometric coefficients: one participant per occurrence ---------------------------------

_STRUCTURES = """name,smiles,charge,multiplicity
H,[H],0,2
H2,[H][H],0,1
O,[O],0,3
O2,[O][O],0,3
OH,[OH],0,2
H2O,O,0,1
H2O2,OO,0,1
CH3,[CH3],0,2
C2H6,CC,0,1
HO2,O[O],0,2
"""

_LOW = "    LOW / 1.0E+30 -3.0 0.0 /\n"
_TROE = "    TROE / 0.6 100.0 1000.0 5000.0 /\n"


def _kinetics(body, species="H H2 O O2 OH H2O H2O2 CH3 C2H6 HO2 AR"):
    text = f"ELEMENTS\nH O C AR\nEND\nSPECIES\n{species}\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(_STRUCTURES))
    config = ImportConfig(scientific_origin="experimental", mechanism_name="Mech", mechanism_version="1")
    return build_all_payloads(parse_mechanism(text), resolver, config)


def _smiles(side):
    return [x["species_entry"]["smiles"] for x in side]


def _pseudo_kinetics(body, rows="A,,0,2\nB,,1,1\n"):
    text = f"SPECIES\nA B\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(rows), allow_pseudo=True)
    return build_all_payloads(parse_mechanism(text), resolver, ImportConfig(scientific_origin="experimental"))


def test_a_pseudo_participant_carries_the_stated_charge_and_multiplicity():
    (p,) = _pseudo_kinetics("A=>B  1.0E+10 0.0 0.0\n").kinetics
    assert [x["species_entry"] for x in p["reaction"]["reactants"]] == [
        {"molecule_kind": "pseudo", "smiles": "A", "charge": 0, "multiplicity": 2}
    ]
    assert [x["species_entry"] for x in p["reaction"]["products"]] == [
        {"molecule_kind": "pseudo", "smiles": "B", "charge": 1, "multiplicity": 1}
    ]


def test_a_pseudo_third_body_collider_carries_the_stated_values():
    body = "A+M=>B+M  1.0E+10 0.0 0.0\n    B/2.0/\n"
    (p,) = _pseudo_kinetics(body).kinetics
    assert p["third_body_efficiencies"][0]["collider"] == {
        "molecule_kind": "pseudo",
        "smiles": "B",
        "charge": 1,
        "multiplicity": 1,
    }


def test_a_pseudo_kinetics_payload_validates_against_the_shipped_schema():
    jsonschema = pytest.importorskip("jsonschema")
    from tckdb_schemas.contract import json_schema

    validator = jsonschema.Draft202012Validator(json_schema("KineticsUploadRequest"))
    built = _pseudo_kinetics("A=>B  1.0E+10 0.0 0.0\nA+M=>B+M  1.0E+10 0.0 0.0\n    B/2.0/\n")
    assert len(built.kinetics) == 2
    for p in built.kinetics:
        validator.validate(p)


def test_a_coefficient_and_a_repeated_name_build_the_same_payload():
    with_coefficient = _kinetics("2H2+O2=>2H2O  1.0E+10 0.0 0.0\n").kinetics
    repeated = _kinetics("H2+H2+O2=>H2O+H2O  1.0E+10 0.0 0.0\n").kinetics
    assert with_coefficient == repeated
    (p,) = with_coefficient
    assert _smiles(p["reaction"]["reactants"]) == [canon("[H][H]"), canon("[H][H]"), canon("[O][O]")]
    assert _smiles(p["reaction"]["products"]) == [canon("O"), canon("O")]
    assert p["a_units"] == "cm6_mol2_s"


def test_participants_keep_the_written_order():
    h2, o2 = canon("[H][H]"), canon("[O][O]")
    (p,) = _kinetics("H2+O2+H2=>H2O2+O  1.0E+10 0.0 0.0\n").kinetics
    assert _smiles(p["reaction"]["reactants"]) == [h2, o2, h2]
    (p,) = _kinetics("2H2+O2=>H2O2+O  1.0E+10 0.0 0.0\n").kinetics
    assert _smiles(p["reaction"]["reactants"]) == [h2, h2, o2]


def test_two_reactions_that_differ_only_in_a_coefficient_stay_two():
    built = _kinetics("2CH3=>C2H6  1.0E+13 0.0 0.0\nCH3=>C2H6  5.0 0.0 0.0\n")
    first, second = built.kinetics
    ch3, c2h6 = canon("[CH3]"), canon("CC")
    assert first["a"] == pytest.approx(1.0e13) and first["a_units"] == "cm3_mol_s"
    assert _smiles(first["reaction"]["reactants"]) == [ch3, ch3]
    assert _smiles(first["reaction"]["products"]) == [c2h6]
    assert second["a"] == pytest.approx(5.0) and second["a_units"] == "per_s"
    assert _smiles(second["reaction"]["reactants"]) == [ch3]


def test_a_duplicate_pair_written_two_ways_is_one_multi_arrhenius():
    body = "OH+OH<=>H2O2  1.0E+10 0.0 100.0\nDUP\n2OH<=>H2O2  3.0E+10 0.0 200.0\nDUP\n"
    (p,) = _kinetics(body).kinetics
    assert p["model_kind"] == "multi_arrhenius"
    assert _smiles(p["reaction"]["reactants"]) == [canon("[OH]")] * 2
    assert [e["entry_index"] for e in p["arrhenius_entries"]] == [1, 2]
    assert all(e["a_units"] == "cm3_mol_s" for e in p["arrhenius_entries"])


def test_third_body_and_falloff_reactions_with_a_coefficient():
    o, o2, ch3, oh = canon("[O]"), canon("[O][O]"), canon("[CH3]"), canon("[OH]")
    body = (
        "2O+M<=>O2+M  1.0E+17 -1.0 0.0\n    AR/0.83/\n"
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW + _TROE
        + "H2O2(+M)<=>2OH(+M)  1.0E+13 0.0 0.0\n" + _LOW
        + "2CH3(+AR)<=>C2H6(+AR)  1.0E+13 0.0 0.0\n" + _LOW
    )
    third, troe, fall, collider = _kinetics(body).kinetics
    assert _smiles(third["reaction"]["reactants"]) == [o, o]
    assert third["is_third_body"] is True and third["a_units"] == "cm6_mol2_s"
    assert [e["collider"]["smiles"] for e in third["third_body_efficiencies"]] == [canon("[Ar]")]
    assert canon("[Ar]") not in _smiles(third["reaction"]["reactants"] + third["reaction"]["products"])
    assert _smiles(troe["reaction"]["reactants"]) == [ch3, ch3]
    assert "is_third_body" not in troe
    assert troe["falloff"]["low_a_units"] == "cm6_mol2_s"
    assert _smiles(fall["reaction"]["products"]) == [oh, oh]
    assert _smiles(collider["reaction"]["reactants"]) == [ch3, ch3]
    assert canon("[Ar]") not in _smiles(collider["reaction"]["reactants"] + collider["reaction"]["products"])
    assert "AR" in collider["note"]


_COEFFICIENT_MECHANISM = (
    "2H2+O2=>2H2O  1.0E+10 0.0 0.0\n"
    "2OH<=>H2O+O  1.5E+09 1.14 100.0\n"
    "2O+M<=>O2+M  1.0E+17 -1.0 0.0\n    AR/0.83/\n"
    "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW + _TROE
    + "H2O2(+M)<=>2OH(+M)  1.0E+13 0.0 0.0\n" + _LOW
    + "2CH3(+AR)<=>C2H6(+AR)  1.0E+13 0.0 0.0\n" + _LOW
    + "2OH=>H2O2  1.0E+12 0.0 0.0\n"
    "    PLOG / 0.1 1.0E+11 0.0 0.0 /\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\n"
    "2HO2<=>H2O2+O2  1.0E+11 0.0 0.0\nDUP\n"
    "HO2+HO2<=>H2O2+O2  2.0E+11 0.0 100.0\nDUP\n"
    "H2O+2O2=>H2O2+O2+O  1.0E+08 0.0 0.0\n"
)


def _order(a_units):
    return {"per_s": 1, "cm3_mol_s": 2, "cm3_molecule_s": 2, "cm6_mol2_s": 3, "cm6_molecule2_s": 3}[a_units]


def _every_payload():
    return list(_kinetics(_COEFFICIENT_MECHANISM).kinetics)


def test_every_a_units_order_matches_the_participant_count(built):
    """The order of every A-units value equals the number of participant slots TCKDB counts.

    TCKDB checks the A-units of a kinetics upload against the number of entries in the reactant list
    (and the product list), plus one for a simple third body; the order of a fall-off low-pressure
    limit is one more than that.
    """
    payloads = list(built.kinetics) + _every_payload()
    checked = 0
    for p in payloads:
        slots = len(p["reaction"]["reactants"])
        main = slots + (1 if p.get("is_third_body") else 0)
        if "a_units" in p:
            assert _order(p["a_units"]) == main, p
            checked += 1
        for entry in p.get("plog_entries", []) + p.get("arrhenius_entries", []):
            assert _order(entry["a_units"]) == main, p
            checked += 1
        if "falloff" in p:
            assert _order(p["falloff"]["low_a_units"]) == slots + 1, p
            checked += 1
    assert checked > 15


def test_kinetics_payloads_validate_against_the_shipped_schema(built):
    jsonschema = pytest.importorskip("jsonschema")
    from tckdb_schemas.contract import json_schema

    validator = jsonschema.Draft202012Validator(json_schema("KineticsUploadRequest"))
    payloads = list(built.kinetics) + _every_payload()
    assert len(payloads) > 15
    for p in payloads:
        validator.validate(p)


def test_a_mechanism_without_coefficients_sends_one_participant_per_term(built):
    mech = parse_mechanism(read("mini.inp"))
    assert all(coeff == 1 for rxn in mech.reactions for coeff, _ in rxn.reactants + rxn.products)
    expected = [
        (["[H]", "[O][O]"], ["[O]", "[OH]"]),
        (["[CH3]", "[H]"], ["C"]),
        (["[OH]", "[H][H]"], ["[H]", "O"]),
        (["[H][H]", "[O][O]"], ["[OH]", "[OH]"]),
        (["[O]", "[O]"], ["[O][O]"]),
        (["[O]", "[OH]"], ["[O][O]", "[H]"]),
        (["[H]", "[OH]"], ["[O]", "[H][H]"]),
    ]
    got = [(_smiles(p["reaction"]["reactants"]), _smiles(p["reaction"]["products"])) for p in built.kinetics]
    assert got == [([canon(s) for s in r], [canon(s) for s in q]) for r, q in expected]


# --- CHEMKIN names that TCKDB stores as one species -----------------------------------------------------------


def _named(csv_rows, species, body="", allow_pseudo=False):
    """Build payloads for a mechanism whose names map to the given CSV rows (``name,smiles,charge,multiplicity``)."""
    text = f"SPECIES\n{species}\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    csv_map = parse_species_map_csv("name,smiles,charge,multiplicity\n" + csv_rows)
    resolver = IdentityResolver(csv_map=csv_map, allow_pseudo=allow_pseudo)
    return build_all_payloads(parse_mechanism(text), resolver, ImportConfig())


def _one_species(built):
    return [w for w in built.warnings if "as one species" in w]


def test_two_names_for_one_radical_are_reported_by_label():
    built = _named("A,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n", "A B")
    (warning,) = _one_species(built)
    assert f"'A' drawn as {canon('C=C(C)[O]')}" in warning
    assert f"'B' drawn as {canon('[CH2]C(C)=O')}" in warning
    assert "charge 0" in warning and "multiplicity 2" in warning
    assert "InChI=1/C3H5O/c1-3(2)4/h1H2,2H3" in warning
    assert "DUPLICATE" not in warning
    assert warning.isascii()


def test_two_names_with_one_smiles_are_reported():
    built = _named("A,CCO,0,1\nB,OCC,0,1\n", "A B")
    (warning,) = _one_species(built)
    assert "'A'" in warning and "'B'" in warning
    assert warning.count(f"drawn as {canon('CCO')}") == 2
    assert "multiplicity 1" in warning


def test_each_group_is_one_warning_and_names_all_its_labels():
    rows = "A,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\nC,[CH2]C=C,0,2\nD,C=C[CH2],0,2\nE,CC=O,0,1\nF,[O][O],0,3\n"
    warnings = _one_species(_named(rows, "A B C D E F"))
    assert len(warnings) == 2
    assert "'A'" in warnings[0] and "'B'" in warnings[0] and "'C'" not in warnings[0]
    assert "'C'" in warnings[1] and "'D'" in warnings[1]
    assert not any("'E'" in w or "'F'" in w for w in warnings)


def test_a_label_is_echoed_in_ascii():
    label = "A\u00e9"
    built = _named(f"{label},C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n", f"{label} B")
    (warning,) = _one_species(built)
    assert warning.isascii()
    assert ascii(label) in warning


# Guards: these hold before and after the change.


def test_payload_bodies_keep_each_drawing():
    built = _named("A,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n", "A B", "A=>B  1.0E+10 0.0 0.0\n")
    (p,) = built.kinetics
    assert _smiles(p["reaction"]["reactants"]) == [canon("C=C(C)[O]")]
    assert _smiles(p["reaction"]["products"]) == [canon("[CH2]C(C)=O")]


def test_triplet_and_singlet_are_not_reported():
    assert _one_species(_named("S,[CH2],0,1\nT,[CH2],0,3\n", "S T")) == []


def test_tautomers_are_not_reported():
    assert _one_species(_named("A,CC=O,0,1\nB,C=CO,0,1\n", "A B")) == []


def test_charge_keeps_species_apart():
    assert _one_species(_named("A,[CH2-]C=C,-1,1\nB,C=C[CH2+],1,1\n", "A B")) == []


def test_pseudo_species_are_not_reported():
    built = _named("A,,0,1\nB,,0,1\n", "A B", allow_pseudo=True)
    assert _one_species(built) == []


def test_a_pseudo_species_whose_label_is_a_smiles_is_not_reported_beside_that_molecule():
    """The pseudo label ``CO`` parses as methanol; TCKDB reads no structure from a pseudo species."""
    built = _named("M,CO,0,1\nCO,,0,1\nOC,,0,1\n", "M CO OC", allow_pseudo=True)
    assert _one_species(built) == []


def test_duplicate_lines_naming_two_drawings_stay_two_payloads():
    rows = "A,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\nH,[H],0,2\nX,CC(C)=O,0,1\n"
    body = "A+H=>X  1.0E+10 0.0 0.0\nDUP\nB+H=>X  2.0E+10 0.0 0.0\nDUP\n"
    built = _named(rows, "A B H X", body)
    assert len(built.kinetics) == 2


# --- the wording when the names are not one entry -------------------------------------------------------------

_FILED_TOGETHER = "TCKDB files the thermo and transport records of these names on that species"


def test_a_resonance_pair_keeps_the_filed_together_wording():
    (warning,) = _one_species(_named("A,C=C(C)[O],0,2\nB,[CH2]C(C)=O,0,2\n", "A B"))
    assert _FILED_TOGETHER in warning
    assert "separate entries" not in warning


def test_identical_drawings_with_isotopes_or_stereo_keep_the_filed_together_wording():
    for smiles in ("[2H]C", "C/C=C/C"):
        (warning,) = _one_species(_named(f"A,{smiles},0,1\nB,{smiles},0,1\n", "A B"))
        assert _FILED_TOGETHER in warning
        assert "separate entries" not in warning


def test_a_cis_and_a_trans_name_are_separate_entries_of_one_species():
    built = _named("A,C/C=C/C,0,1\nB,C/C=C\\C,0,1\n", "A B")
    (warning,) = _one_species(built)
    cis, trans = canon("C/C=C/C"), canon("C/C=C\\C")
    assert f"'A' drawn as {cis}" in warning
    assert f"'B' drawn as {trans}" in warning
    assert "differ in stereo or isotopes" in warning
    assert "TCKDB keeps those as separate entries of one species" in warning
    assert "'A' alone" in warning and "'B' alone" in warning
    assert _FILED_TOGETHER not in warning
    assert "\\\\" not in warning


def test_a_hydrogen_and_a_deuterium_name_are_separate_entries_of_one_species():
    (warning,) = _one_species(_named("A,C,0,1\nB,[2H]C,0,1\n", "A B"))
    assert "differ in stereo or isotopes" in warning
    assert "TCKDB keeps those as separate entries of one species" in warning
    assert _FILED_TOGETHER not in warning


def test_a_mixed_group_is_worded_by_entry():
    rows = "A,C/C=C/C,0,1\nB,C/C=C/C,0,1\nC,C/C=C\\C,0,1\n"
    (warning,) = _one_species(_named(rows, "A B C"))
    assert "'A' and 'B' together" in warning
    assert "'C' alone" in warning
    assert "2 entries" in warning
    assert _FILED_TOGETHER not in warning


def test_a_drawing_that_states_stereo_beside_one_that_does_not_may_be_separate_entries():
    (warning,) = _one_species(_named("A,CC=CC,0,1\nB,C/C=C/C,0,1\n", "A B"))
    assert "may keep them as separate entries" in warning
    assert "do not show whether they are one entry" in warning
    assert "differ in stereo or isotopes" not in warning
    assert _FILED_TOGETHER not in warning


def test_a_backslash_in_a_drawing_is_not_doubled_and_non_ascii_is_escaped():
    label = "A" + chr(233)
    built = _named(f"{label},C/C=C\\C,0,1\nB,C/C=C\\C,0,1\n", f"{label} B")
    (warning,) = _one_species(built)
    assert "drawn as C/C=C\\C" in warning
    assert "C\\\\C" not in warning
    assert warning.isascii()
    assert ascii(label) in warning


def test_a_comment_wrapped_in_the_thermo_section_is_reported_in_the_payload_warnings():
    text = (
        "SPECIES\nHe\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n! He from the tables,\n"
        "fitted over a wide range\n"
        "He                      He  1               G   200.000  6000.000 1000.00      1\n"
        " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2\n"
        "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3\n"
        " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4\n"
        "END\n"
    )
    mech = parse_mechanism(text)
    built = build_all_payloads(mech, IdentityResolver(allow_pseudo=True), ImportConfig(scientific_origin="experimental"))
    assert mech.parse_warnings and mech.parse_warnings[0] in built.warnings
    assert mech.parse_warnings[0].startswith("[thermo_comment_continuation_skipped] ")
    assert "continuation of the comment and skipped (line 7)" in mech.parse_warnings[0]


def test_a_rule_line_in_the_thermo_section_is_reported_in_the_payload_warnings():
    text = (
        "SPECIES\nHe\nEND\nTHERMO ALL\n   300.000  1000.000  5000.000\n############################\n"
        "He                      He  1               G   200.000  6000.000 1000.00      1\n"
        " 2.50000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00 0.00000000E+00    2\n"
        "-7.45375000E+02 9.28724000E-01 2.50000000E+00 0.00000000E+00 0.00000000E+00    3\n"
        " 0.00000000E+00 0.00000000E+00-7.45375000E+02 9.28724000E-01                   4\n"
        "END\n"
    )
    mech = parse_mechanism(text)
    built = build_all_payloads(mech, IdentityResolver(allow_pseudo=True), ImportConfig(scientific_origin="experimental"))
    (note,) = mech.parse_warnings
    assert note in built.warnings
    assert note == (
        "[thermo_rule_lines_skipped] Thermo section: 1 line made only of the characters # - = * ~ _ was skipped where a card's first line "
        "belongs (line 6)"
    )


# --- an import has no calculations behind it: TCKDB files each record as reference tier ---------------------


def _keys(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _keys(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _keys(inner)


def test_no_payload_names_a_calculation_so_every_record_is_reference_tier(built):
    """TCKDB's reference-tier wall reads a record's evidence from the calculations it names; none is named here.

    A thermo, transport or kinetics record of a mechanism import is stored as reference tier, so TCKDB's default
    reads and exports leave it out and it cannot be approved (README, "What TCKDB makes of an imported mechanism").
    A key that links a calculation (``*calculation*``, ``source_calculations``, ``*_calculation_key``) would
    change that, so it would have to change the README.
    """
    payloads = [*built.thermo, *built.transport, *built.kinetics]
    assert payloads
    assert [key for payload in payloads for key in _keys(payload) if "calculation" in key] == []
