"""``sum_check`` on every payload the adapter builds from a generated set of mechanisms.

``sum_check`` holds no rule of TCKDB's: ``judge_kinetics_payload`` is ``tckdb_schemas.fragments.kinetics_plog``'s
``kinetics_sum_refusal`` and, when that finds nothing, ``kinetics_sum_warnings`` on the payload this adapter built.
TCKDB's own parity tests check both shipped functions against the server.

These tests compare ``judge_kinetics_payload`` with the shipped functions on the same dict, so they cannot show that a
shipped function is right, and they would pass if the shipped functions changed their verdict. What they check is this
adapter's side of it:

* the payloads the builder makes from CHEMKIN text (every activation-energy header and both bases, DUPLICATE groups,
  PLOG pressures, fall-off and Chebyshev shapes) reach each refusal, each stored warning and each kind of sum field;
* ``KineticsVerdict`` is filled from the shipped refusal and warnings unchanged: nothing is added, dropped or re-ordered,
  and ``warning_fields`` pairs each warning with the field of its own sum. Some generated records have two or more stored
  warnings (a multi_plog record whose terms warn differently, a PLOG with two pressures that each warn), so the order and
  the pairing are exercised on more than one element.

The literal verdicts, taken from the TCKDB server and written out in the test, are in ``tests/test_sum_check.py``.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from tckdb_chemkin.identity import IdentityResolver, parse_species_dictionary, parse_species_map_csv
from tckdb_chemkin.normalizer import normalize_mechanism
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_kinetics_payload
from tckdb_schemas.fragments.kinetics_plog import kinetics_sum_refusal, kinetics_sum_warnings

from tckdb_chemkin.sum_check import judge_kinetics_payload

from test_payloads import _STRUCTURES

FIXTURES = Path(__file__).parent / "fixtures"


def _payloads(text: str, resolver: IdentityResolver | None = None) -> list[dict]:
    """Every kinetics payload of ``text``, as built, whether or not the pre-check would send it."""
    mech = parse_mechanism(text)
    resolver = resolver or IdentityResolver(csv_map=parse_species_map_csv(_STRUCTURES))
    resolved = resolver.resolve_mechanism(mech)
    config = ImportConfig(scientific_origin="experimental", mechanism_name="Mech", mechanism_version="1")
    return [build_kinetics_payload(r, resolved, config) for r in normalize_mechanism(mech).reactions]


def _mechanism(body: str, ea: str, basis: str) -> str:
    return (
        "ELEMENTS\nH O C AR\nEND\nSPECIES\nH H2 O O2 OH H2O H2O2 CH3 C2H6 HO2 AR\nEND\n"
        f"REACTIONS  {ea}  {basis}\n{body}END\n"
    )


_EA_HEADERS = ["CAL/MOLE", "KCAL/MOLE", "JOULES/MOLE", "KJOULES/MOLE", "KELVINS", "EVOLTS"]
_BASES = ["MOLES", "MOLECULES"]

_LOW = "    LOW / {a} -3.0 {ea} /\n"
_TROE = "    TROE / 0.6 100.0 1000.0 5000.0 /\n"
_SRI = "    SRI / 0.5 100.0 1000.0 /\n"
_CHEB = "    TCHEB / 300.0 2500.0 /\n    PCHEB / 0.1 100.0 /\n    CHEB / 1 1 1.0 /\n"


def _cases(ea_scale: float) -> list[str]:
    """Bodies covering the rules; ``ea_scale`` puts an activation energy of about 80 kJ/mol in each energy unit."""
    big = f"{20000.0 * ea_scale:.6g}"
    mid = f"{3000.0 * ea_scale:.6g}"
    dup = "OH+OH<=>H2O2  {a1} {n1} {e1}\nDUP\n2OH<=>H2O2  {a2} {n2} {e2}\nDUP\n"
    cases = [
        # multi-Arrhenius sums
        dup.format(a1="1.0E+12", n1="0.0", e1="0.0", a2="2.0E+11", n2="0.5", e2=mid),
        dup.format(a1="1.0E+12", n1="0.0", e1="0.0", a2="-4.0E+11", n2="0.0", e2="0.0"),
        dup.format(a1="1.0E+12", n1="0.0", e1="0.0", a2="-2.0E+12", n2="0.0", e2="0.0"),
        dup.format(a1="1.0E+12", n1="0.0", e1="0.0", a2="-9.995E+11", n2="0.0", e2="0.0"),  # near cancellation
        dup.format(a1="1.0E+10", n1="0.0", e1="0.0", a2="-1.0E+13", n2="0.0", e2=big),  # fails part of the window
        dup.format(a1="-1.0E+10", n1="0.0", e1="0.0", a2="1.0E+13", n2="0.0", e2=big),
        dup.format(a1="1.0E+12", n1="-2.0", e1=mid, a2="3.0E+13", n2="1.5", e2=big),
        # lone expressions
        "2OH=>H2O2  1.0E+12 0.0 0.0\n",
        "2OH=>H2O2  -1.0E+12 0.0 0.0\n",
        "2OH=>H2O2  0.0 0.0 0.0\n",
        "H+HO2=>H2+O2  2.0E+13 0.5 " + mid + "\n",
        "2O+M<=>O2+M  1.0E+17 -1.0 0.0\n    AR/0.83/\n",
        "2O+M<=>O2+M  -1.0E+17 -1.0 0.0\n",
        # fall-off, each shape, a negative and a positive limit
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW.format(a="1.0E+30", ea=mid),
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW.format(a="-1.0E+30", ea="0.0"),
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW.format(a="1.0E+30", ea="0.0") + _TROE,
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW.format(a="-1.0E+30", ea="0.0") + _TROE,
        "2CH3(+M)<=>C2H6(+M)  -1.0E+13 0.0 0.0\n" + _LOW.format(a="1.0E+30", ea="0.0") + _SRI,
        "2CH3(+M)<=>C2H6(+M)  1.0E+13 0.0 0.0\n" + _LOW.format(a="1.0E+30", ea="0.0") + _SRI,
        # Chebyshev (its main line is not sent)
        "2OH(+M)<=>H2O2(+M)  1.0 0.0 0.0\n" + _CHEB,
    ]
    # PLOG with one, two and three entries at a pressure, with every sign pattern of the entries at it
    for entries in (1, 2, 3):
        for signs in itertools.product((1, -1), repeat=entries):
            lines = "".join(
                f"    PLOG / 1.0 {s * (1.0 + i):.3g}E+12 {0.5 * i} {mid if i == 1 else '0.0'} /\n"
                for i, s in enumerate(signs)
            )
            cases.append("2OH=>H2O2  1.0E+12 0.0 0.0\n" + lines + "    PLOG / 10.0 2.0E+12 0.0 0.0 /\n")
    # records with two or more stored warnings: the order and the field of each are checked
    cases += _multi_warning_cases(big)
    # PLOG sums that fail only part of the window, near cancellation, and a lone negative pressure beside a sum
    cases.append(
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+10 0.0 0.0 /\n"
        f"    PLOG / 1.0 -1.0E+13 0.0 {big} /\n    PLOG / 10.0 -2.0E+12 0.0 0.0 /\n"
    )
    cases.append(
        "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -9.995E+11 0.0 0.0 /\n"
    )
    # multi_plog: every sign pattern of one pressure of the first term beside a lone entry of a second term at the same
    # pressure (two terms at one pressure are not a sum), a term that fails part of the window, and a lone negative
    # entry in either term
    for signs in itertools.product((1, -1), repeat=2):
        first = "".join(
            f"    PLOG / 1.0 {s * (1.0 + i):.3g}E+12 {0.5 * i} {mid if i == 1 else '0.0'} /\n" for i, s in enumerate(signs)
        )
        cases.append(_plog_dup(first + "    PLOG / 10.0 2.0E+12 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"))
    cases += [
        _plog_dup("    PLOG / 1.0 1.0E+12 0.0 0.0 /\n", "    PLOG / 1.0 -5.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 1.0 -1.0E+12 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 0.1 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 2.0E+12 0.0 0.0 /\n",
                  "    PLOG / 0.1 5.0E+11 0.0 0.0 /\n    PLOG / 10.0 -4.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 1.0 1.0E+10 0.0 0.0 /\n" + f"    PLOG / 1.0 -1.0E+13 0.0 {big} /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -9.995E+11 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -2.0E+12 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"),
        _plog_dup("    PLOG / 1.0 0.0 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n"),
        # each term is finite, the total at 1 atm is not (kinetics_arrhenius_sum_not_positive, field plog_terms)
        _plog_dup("    PLOG / 1.0 1.0E+308 0.0 0.0 /\n    PLOG / 10.0 2.0E+12 0.0 0.0 /\n",
                  "    PLOG / 1.0 1.0E+308 0.0 0.0 /\n    PLOG / 10.0 3.0E+12 0.0 0.0 /\n"),
    ]
    return cases


def _multi_warning_cases(big: str) -> list[str]:
    """Records whose stored warnings are two or more: each pressure of a PLOG, each term of a multi_plog record."""
    part = f"    PLOG / {{p}} 1.0E+10 0.0 0.0 /\n    PLOG / {{p}} -1.0E+13 0.0 {big} /\n"  # fails part of the window
    near = "    PLOG / {p} 1.0E+12 0.0 0.0 /\n    PLOG / {p} -9.995E+11 0.0 0.0 /\n"  # nearly cancels
    return [
        # two pressures that each fail part of the window
        "2OH=>H2O2  1.0E+12 0.0 0.0\n" + part.format(p="1.0") + part.format(p="10.0"),
        # the first pressure fails part of the window, the second nearly cancels
        "2OH=>H2O2  1.0E+12 0.0 0.0\n" + part.format(p="1.0") + near.format(p="10.0"),
        # and the other way round
        "2OH=>H2O2  1.0E+12 0.0 0.0\n" + near.format(p="1.0") + part.format(p="10.0"),
        # multi_plog: term 0 fails part of the window, term 1 nearly cancels
        _plog_dup(part.format(p="1.0"), near.format(p="1.0")),
        # multi_plog: term 0 nearly cancels, term 1 fails part of the window
        _plog_dup(near.format(p="1.0"), part.format(p="1.0")),
        # multi_plog: both terms warn at two pressures
        _plog_dup(part.format(p="1.0") + near.format(p="10.0"), near.format(p="1.0") + part.format(p="10.0")),
    ]


def _plog_dup(first: str, second: str) -> str:
    """A DUPLICATE group of two PLOG members (the main line is the reference expression and is not sent)."""
    return f"2OH=>H2O2  1.0E+12 0.0 0.0\n{first}DUP\n2OH=>H2O2  1.0E+12 0.0 0.0\n{second}DUP\n"


_EA_SCALE = {"CAL/MOLE": 1.0, "KCAL/MOLE": 1e-3, "JOULES/MOLE": 4.184, "KJOULES/MOLE": 4.184e-3,
             "KELVINS": 4.184 / 8.314462618, "EVOLTS": 4.184e-3 / 96.48533212331}


def _compare(payload) -> tuple[str | None, list[str]]:
    """Assert the verdict is the shipped functions' on ``payload``; return ``(refusal code, warning codes)``."""
    mine = judge_kinetics_payload(payload)
    refusal = kinetics_sum_refusal(payload)
    if refusal is not None:
        assert mine.refusal == (refusal.code, dict(refusal.context)), payload
        assert mine.warnings == [] and mine.warning_fields == [], payload  # TCKDB stores nothing for a refused record
        return refusal.code, []
    assert mine.refusal is None, (payload, mine.refusal)
    warnings = kinetics_sum_warnings(payload)
    assert mine.warnings == [(w.code, dict(w.context)) for w in warnings], payload
    assert mine.warning_fields == [w.field for w in warnings], payload  # the term of a multi_plog record, as shipped
    return None, [code for code, _ in mine.warnings]


def test_sum_check_gives_the_shipped_verdict_on_every_payload_of_a_generated_set():
    seen_refusals: set[str] = set()
    seen_warnings: set[str] = set()
    seen_warning_fields: set[str] = set()
    seen_units: set[str] = set()
    seen_kinds: set[str] = set()
    count = 0
    many: list[list[str]] = []  # the warning fields of each record that has two or more stored warnings
    for ea, basis in itertools.product(_EA_HEADERS, _BASES):
        for body in _cases(_EA_SCALE[ea]):
            for payload in _payloads(_mechanism(body, ea, basis)):
                code, warnings = _compare(payload)
                count += 1
                if code:
                    seen_refusals.add(code)
                seen_warnings.update(warnings)
                fields = judge_kinetics_payload(payload).warning_fields
                seen_warning_fields.update(fields)
                if len(fields) > 1:
                    many.append(fields)
                for entry in payload.get("arrhenius_entries", []):
                    seen_units.add(entry["reported_ea_units"])
                seen_kinds.add(payload["model_kind"])
    assert count > 400
    # the set exercises each rule, and every energy unit the adapter sends
    assert seen_refusals == {"kinetics_arrhenius_a_not_positive", "kinetics_arrhenius_sum_not_positive"}
    assert seen_warnings == {"kinetics_arrhenius_sum_not_positive_in_window", "kinetics_arrhenius_sum_near_cancellation"}
    assert {"arrhenius_entries", "plog_entries"} <= {f.split("[")[0] for f in seen_warning_fields}
    assert any(f.startswith("plog_terms[") for f in seen_warning_fields)
    # records with several stored warnings: of a multi_plog record (one per term, in term order) and of a PLOG
    assert any(f[0].startswith("plog_terms[") for f in many) and any(f[0] == "plog_entries" for f in many)
    for fields in many:
        if fields[0].startswith("plog_terms["):
            terms = [int(f.split("[")[1].split("]")[0]) for f in fields]
            assert terms == sorted(terms), fields
    assert seen_units == {"cal_mol", "kcal_mol", "j_mol", "kj_mol"}
    assert {"multi_arrhenius", "plog", "multi_plog"} <= seen_kinds


@pytest.mark.parametrize("name", ["mini.inp", "directions.inp", "units_kcal.inp"])
def test_sum_check_gives_the_shipped_verdict_on_the_fixture_mechanisms(name):
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary((FIXTURES / "species_dictionary.txt").read_text()))
    payloads = _payloads((FIXTURES / name).read_text(), resolver)
    assert payloads
    for payload in payloads:
        _compare(payload)


def test_a_mixed_unit_sum_is_refused():
    (payload,) = _payloads(_mechanism("OH+OH<=>H2O2  1.0E+12 0.0 0.0\nDUP\n2OH<=>H2O2  2.0E+11 0.0 0.0\nDUP\n", "CAL/MOLE", "MOLES"))
    payload["arrhenius_entries"][1]["a_units"] = "m3_mol_s"
    code, _ = _compare(payload)
    assert code == "kinetics_arrhenius_sum_units_differ"


_TERMS = _plog_dup("    PLOG / 1.0 1.0E+12 0.0 0.0 /\n    PLOG / 1.0 -2.0E+11 0.0 0.0 /\n", "    PLOG / 1.0 5.0E+11 0.0 0.0 /\n")


def test_a_multi_plog_record_is_judged_in_every_unit_arrangement():
    (payload,) = _payloads(_mechanism(_TERMS, "CAL/MOLE", "MOLES"))
    assert payload["model_kind"] == "multi_plog" and "a" not in payload and "plog_entries" not in payload
    assert _compare(payload) == (None, [])
    # one entry of the second term states another unit: the units of the terms differ across the record
    mixed = _payloads(_mechanism(_TERMS, "CAL/MOLE", "MOLES"))[0]
    mixed["plog_terms"][1][0]["a_units"] = "m3_mol_s"
    assert _compare(mixed)[0] == "kinetics_arrhenius_sum_units_differ"
    # the units of one sum differ inside a term: the sum's own refusal comes first
    inside = _payloads(_mechanism(_TERMS, "CAL/MOLE", "MOLES"))[0]
    inside["plog_terms"][0][1]["a_units"] = "m3_mol_s"
    assert _compare(inside)[0] == "kinetics_arrhenius_sum_units_differ"
    # an entry that states no unit takes the record's, which a multi_plog record states none of: not a unit of its own
    bare = _payloads(_mechanism(_TERMS, "CAL/MOLE", "MOLES"))[0]
    del bare["plog_terms"][1][0]["a_units"]
    assert _compare(bare)[0] == "kinetics_arrhenius_sum_units_differ"


_PLOG_SUM = (
    "2OH=>H2O2  1.0E+12 0.0 0.0\n    PLOG / 1.0 {a1} 0.0 0.0 /\n    PLOG / 1.0 {a2} 0.0 0.0 /\n"
    "    PLOG / 10.0 2.0E+12 0.0 0.0 /\n"
)


def _plog_payload(a1: str, a2: str) -> dict:
    (payload,) = _payloads(_mechanism(_PLOG_SUM.format(a1=a1, a2=a2), "CAL/MOLE", "MOLES"))
    assert payload["model_kind"] == "plog" and payload["a_units"] == "cm3_mol_s"
    return payload


def _first_pressure(payload: dict) -> list[dict]:
    """The entries at the lowest pressure of a PLOG payload (the two lines written at 1 atm)."""
    low = min(e["pressure_bar"] for e in payload["plog_entries"])
    entries = [e for e in payload["plog_entries"] if e["pressure_bar"] == low]
    assert len(entries) == 2
    return entries


def test_a_plog_entry_unit_beside_the_records_unit_is_read_as_the_shipped_rule_reads_it():
    """An entry that states its own unit uses it (not the record's); one that states none uses the record's."""
    # 1. the two entries of one pressure state different units: the sum is refused as mixed, whatever the signs
    for a1, a2 in (("1.0E+12", "-4.0E+11"), ("1.0E+12", "2.0E+11"), ("1.0E+12", "-2.0E+12")):
        payload = _plog_payload(a1, a2)
        entries = _first_pressure(payload)
        entries[1]["a_units"] = "m3_mol_s"
        code, _ = _compare(payload)
        assert code == "kinetics_arrhenius_sum_units_differ"
    # 2. both entries of the pressure state a unit other than the record's: the same verdicts as with the record's
    for a1, a2 in (("1.0E+12", "-4.0E+11"), ("1.0E+12", "-2.0E+12"), ("1.0E+12", "-9.995E+11")):
        stated = _plog_payload(a1, a2)
        for entry in stated["plog_entries"]:
            entry["a_units"] = "m3_mol_s"
        recorded = _plog_payload(a1, a2)
        assert _compare(stated) == _compare(recorded)
    # 3. entries that state no unit take the record's: an entry's own unit and the record's agree
    for a1, a2 in (("1.0E+12", "-4.0E+11"), ("1.0E+12", "-2.0E+12")):
        payload = _plog_payload(a1, a2)
        for entry in payload["plog_entries"]:
            del entry["a_units"]
        reference = _plog_payload(a1, a2)
        assert _compare(payload) == _compare(reference)
    # 4. one entry states the record's unit and the other states none: the same unit, so the sum is judged
    payload = _plog_payload("1.0E+12", "-2.0E+12")
    entries = _first_pressure(payload)
    del entries[1]["a_units"]
    code, _ = _compare(payload)
    assert code == "kinetics_arrhenius_sum_not_positive"
