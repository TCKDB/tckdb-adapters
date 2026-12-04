"""Every rate a kinetics payload carries states its units: the Chebyshev fits and every A factor.

TCKDB's CHEMKIN export lists a ``kinetics_units_assumed`` gap for each record that leaves a unit out: a Chebyshev
record without a top-level ``a_units`` (the fit has no unit field of its own), a plain, third-body or PLOG record
without ``a_units``, a ``multi_arrhenius`` term or a PLOG entry with neither its own ``a_units`` nor the record's,
and a fall-off record without ``falloff.low_a_units``. :func:`missing_unit_fields` is that rule.
"""

from pathlib import Path

import pytest

from tckdb_chemkin.identity import IdentityResolver, parse_species_dictionary, parse_species_map_csv
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_all_payloads

FIXTURES = Path(__file__).parent / "fixtures"

_STRUCTURES = """name,smiles,charge,multiplicity
H,[H],0,2
H2,[H][H],0,1
O,[O],0,3
O2,[O][O],0,3
OH,[OH],0,2
H2O,O,0,1
H2O2,OO,0,1
CH3,[CH3],0,2
CH4,C,0,1
C2H6,CC,0,1
HO2,O[O],0,2
AR,[Ar],0,1
"""

_SPECIES = "H H2 O O2 OH H2O H2O2 CH3 CH4 C2H6 HO2 AR"
_CHEB = (
    "    TCHEB / 300.0 2500.0 /\n    PCHEB / 0.01 100.0 /\n    CHEB / 2 2 /\n"
    "    CHEB / 1.0 0.1 /\n    CHEB / 0.2 0.02 /\n"
)
_LOW = "    LOW / 1.0E+30 -3.0 0.0 /\n"


def _read(name):
    return (FIXTURES / name).read_text()


def _build_text(body, header="REACTIONS  CAL/MOLE  MOLES"):
    text = f"ELEMENTS\nH O C AR\nEND\nSPECIES\n{_SPECIES}\nEND\n{header}\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(_STRUCTURES))
    return build_all_payloads(parse_mechanism(text), resolver, ImportConfig())


def _build_file(name):
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(_read("species_dictionary.txt")))
    return build_all_payloads(parse_mechanism(_read(name)), resolver, ImportConfig())


def missing_unit_fields(payload):
    """The unit fields of ``payload`` TCKDB's CHEMKIN export would have to assume."""
    kind, record = payload["model_kind"], payload.get("a_units")
    missing = []
    if kind == "chebyshev":
        if record is None:
            missing.append("a_units")
    elif kind == "multi_arrhenius":
        for entry in payload["arrhenius_entries"]:
            if (entry.get("a_units") or record) is None:
                missing.append(f"arrhenius_entries[{entry['entry_index']}].a_units")
    else:
        if kind == "plog":
            for entry in payload["plog_entries"]:
                if (entry.get("a_units") or record) is None:
                    missing.append(f"plog_entries[{entry['entry_index']}].a_units")
        if payload.get("a") is not None and record is None:
            missing.append("a_units")
    if "falloff" in payload and payload["falloff"].get("low_a_units") is None:
        missing.append("falloff.low_a_units")
    return missing


def test_the_rule_names_a_missing_unit():
    """The rule itself, so a green scan below means the units are there and not that the scan sees nothing."""
    (cheb,) = _build_text("H2+O2<=>OH+OH  1.0 0.0 0.0\n" + _CHEB).kinetics
    assert missing_unit_fields(cheb) == []
    del cheb["a_units"]
    assert missing_unit_fields(cheb) == ["a_units"]
    (troe,) = _build_text("CH3+H(+M)<=>CH4(+M)  1.0E+16 0.0 0.0\n" + _LOW).kinetics
    assert missing_unit_fields(troe) == []
    del troe["falloff"]["low_a_units"]
    assert missing_unit_fields(troe) == ["falloff.low_a_units"]


# --- Chebyshev: the record's own a_units, from the REACTIONS header ----------------------------------------------


@pytest.mark.parametrize(
    ("header", "line", "units"),
    [
        ("REACTIONS  CAL/MOLE  MOLES", "H2O2<=>2OH", "per_s"),
        ("REACTIONS  CAL/MOLE  MOLES", "H2+O2<=>OH+OH", "cm3_mol_s"),
        ("REACTIONS  CAL/MOLE  MOLES", "H+O+O2<=>HO2+O", "cm6_mol2_s"),
        ("REACTIONS  CAL/MOLE  MOLECULES", "H2O2<=>2OH", "per_s"),
        ("REACTIONS  CAL/MOLE  MOLECULES", "H2+O2<=>OH+OH", "cm3_molecule_s"),
        ("REACTIONS  CAL/MOLE  MOLECULES", "H+O+O2<=>HO2+O", "cm6_molecule2_s"),
        ("REACTIONS", "H2+O2<=>OH+OH", "cm3_mol_s"),  # no UNITS words: CHEMKIN's default basis is MOLES
        ("REACTIONS  KCAL/MOLE", "H2+O2<=>OH+OH", "cm3_mol_s"),
        ("REACTIONS  MOLECULES", "H2+O2<=>OH+OH", "cm3_molecule_s"),
        ("REACTIONS  MOLES  JOULES/MOLE", "H2+O2<=>OH+OH", "cm3_mol_s"),
    ],
)
def test_a_chebyshev_record_states_its_units(header, line, units):
    (p,) = _build_text(f"{line}  1.0 0.0 0.0\n" + _CHEB, header=header).kinetics
    assert p["model_kind"] == "chebyshev"
    assert p["a_units"] == units
    # The placeholder main line is still not sent as a rate.
    assert "a" not in p and "n" not in p and "reported_ea" not in p


@pytest.mark.parametrize(
    ("header", "units"),
    [("REACTIONS  CAL/MOLE  MOLES", "cm3_mol_s"), ("REACTIONS  CAL/MOLE  MOLECULES", "cm3_molecule_s")],
)
def test_a_fall_off_form_chebyshev_record_takes_the_units_of_its_reactants_alone(header, units):
    """RMG writes ``R(+M)<=>P(+M)`` with a Chebyshev block: the third body adds no order."""
    (p,) = _build_text("CH3+H(+M)<=>CH4(+M)  1.0 0.0 0.0\n" + _CHEB, header=header).kinetics
    assert p["model_kind"] == "chebyshev"
    assert "is_third_body" not in p
    assert p["a_units"] == units


# --- the other forms ---------------------------------------------------------------------------------------------

_ALL_FORMS = (
    "H+O2<=>O+OH  2.0E+14 0.0 16800.0\n"
    "O+H2<=>H+OH  5.0E+04 2.67 6290.0\n"
    "H2O2<=>2OH  1.0E+14 0.0 100.0\n"
    "O+O+M=>O2+M  1.2E+17 -1.0 0.0\n    AR/0.83/\n"
    "CH3+H(+M)<=>CH4(+M)  1.27E+16 -0.63 383.0\n" + _LOW + "    TROE / 0.783 74.0 2941.0 6964.0 /\n    H2/2.0/ AR/0.7/\n"
    "CH3+CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW + "    SRI / 0.5 100.0 1000.0 /\n"
    "H2O2(+M)<=>2OH(+M)  1.0E+13 0.0 0.0\n" + _LOW
    + "CH4+OH=>CH3+H2O  1.0E+13 0.0 500.0\n    DUP\nCH4+OH=>CH3+H2O  3.0E+12 0.0 700.0\n    DUP\n"
    "H+CH4=>CH3+H2  6.6E+08 1.62 10840.0\n    PLOG / 0.1 6.0E+08 1.6 10800.0 /\n    PLOG / 1.0 6.6E+08 1.62 10840.0 /\n"
    "H2+O2=OH+OH  1.0 0.0 0.0\n" + _CHEB
    + "H2O2(+M)=OH+OH(+M)  1.0 0.0 0.0\n" + _CHEB
)


def test_every_form_carries_its_units_from_the_moles_header():
    built = _build_text(_ALL_FORMS)
    kinds = [p["model_kind"] for p in built.kinetics]
    assert {"arrhenius", "modified_arrhenius", "lindemann", "sri", "troe", "multi_arrhenius", "plog", "chebyshev"} <= set(
        kinds
    )
    for p in built.kinetics:
        assert missing_unit_fields(p) == [], p["model_kind"]


def test_every_form_carries_its_units_from_the_molecules_header():
    built = _build_text(_ALL_FORMS, header="REACTIONS  CAL/MOLE  MOLECULES")
    for p in built.kinetics:
        assert missing_unit_fields(p) == [], p["model_kind"]
    assert {p["a_units"] for p in built.kinetics if "a_units" in p} <= {
        "per_s", "cm3_molecule_s", "cm6_molecule2_s",
    }
    for p in built.kinetics:
        if "falloff" in p:
            assert p["falloff"]["low_a_units"] in {"cm3_molecule_s", "cm6_molecule2_s"}


def test_each_form_states_these_exact_units():
    by_kind = {}
    for p in _build_text(_ALL_FORMS).kinetics:
        by_kind.setdefault(p["model_kind"], []).append(p)
    (third,) = [p for p in by_kind["modified_arrhenius"] if p.get("is_third_body")]
    assert third["a_units"] == "cm6_mol2_s"
    (troe,) = by_kind["troe"]
    assert (troe["a_units"], troe["falloff"]["low_a_units"]) == ("cm3_mol_s", "cm6_mol2_s")
    (sri,) = by_kind["sri"]
    assert (sri["a_units"], sri["falloff"]["low_a_units"]) == ("cm3_mol_s", "cm6_mol2_s")
    (lindemann,) = by_kind["lindemann"]
    assert (lindemann["a_units"], lindemann["falloff"]["low_a_units"]) == ("per_s", "cm3_mol_s")
    (multi,) = by_kind["multi_arrhenius"]
    assert [e["a_units"] for e in multi["arrhenius_entries"]] == ["cm3_mol_s", "cm3_mol_s"]
    (plog,) = by_kind["plog"]
    assert plog["a_units"] == "cm3_mol_s"
    assert [e["a_units"] for e in plog["plog_entries"]] == ["cm3_mol_s", "cm3_mol_s"]
    assert [p["a_units"] for p in by_kind["chebyshev"]] == ["cm3_mol_s", "per_s"]


@pytest.mark.parametrize("name", ["mini.inp", "directions.inp", "units_kcal.inp"])
def test_no_fixture_record_leaves_a_unit_out(name):
    built = _build_file(name)
    assert built.kinetics
    assert [missing_unit_fields(p) for p in built.kinetics] == [[]] * len(built.kinetics)
