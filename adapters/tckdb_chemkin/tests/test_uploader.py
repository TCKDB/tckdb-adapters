"""M4: uploader against a stub client (no network) + opt-in live smoke test.

The live path is skipped unless ``TCKDB_CHEMKIN_LIVE=1`` and the standard
``TCKDB_BASE_URL`` / ``TCKDB_API_KEY`` env vars are set, so unit runs never
touch a database another agent may be using.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tckdb_chemkin.identity import IdentityResolver, parse_species_dictionary
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_all_payloads
from tckdb_chemkin.transport import parse_transport_file
from tckdb_chemkin.uploader import upload_payloads

FIXTURES = Path(__file__).parent / "fixtures"


def read(name):
    return (FIXTURES / name).read_text()


@pytest.fixture
def built():
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    mech.transport = parse_transport_file(read("tran.dat"))
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    return build_all_payloads(mech, resolver, ImportConfig(mechanism_name="MiniMech"))


class _StubResponse:
    def __init__(self, replayed=False):
        self.idempotency_replayed = replayed


class _StubClient:
    """Records every request; never contacts the network."""

    def __init__(self):
        self.calls = []

    def request_json(self, method, path, json=None, idempotency_key=None):
        self.calls.append((method, path, idempotency_key, json))
        return _StubResponse()


def test_uploads_thermo_transport_before_kinetics(built):
    client = _StubClient()
    report = upload_payloads(built, client=client, mechanism_id="mech-1")
    paths = [c[1] for c in client.calls]
    # thermo + transport must precede kinetics (species resolved first, §9)
    first_kin = paths.index("/uploads/kinetics")
    assert all(p != "/uploads/kinetics" for p in paths[:first_kin])
    assert "/uploads/thermo" in paths[:first_kin]
    assert report.summary()["errored_total"] == 0


def test_idempotency_keys_are_deterministic_and_unique(built):
    c1, c2 = _StubClient(), _StubClient()
    upload_payloads(built, client=c1, mechanism_id="mech-1")
    upload_payloads(built, client=c2, mechanism_id="mech-1")
    keys1 = [c[2] for c in c1.calls]
    keys2 = [c[2] for c in c2.calls]
    assert keys1 == keys2  # deterministic across runs
    assert len(set(keys1)) == len(keys1)  # unique per record (DUP disambiguated)


def _thermo_run(thermo, names):
    payloads = SimpleNamespace(
        thermo=thermo, transport=[], kinetics=[], warnings=[], thermo_names=names, transport_names=[]
    )
    client = _StubClient()
    report = upload_payloads(payloads, client=client, mechanism_id="mech-1")
    return [c[2] for c in client.calls], report


def test_species_sharing_a_smiles_are_keyed_by_spin_not_by_file_order(built):
    """Singlet and triplet CH2 share a SMILES; the key carries the multiplicity, so file order does not matter."""
    import copy

    singlet = copy.deepcopy(built.thermo[0])
    triplet = copy.deepcopy(built.thermo[0])
    triplet["species_entry"] = {**triplet["species_entry"], "multiplicity": 3}
    forward, _ = _thermo_run([singlet, triplet], ["A", "B"])
    backward, _ = _thermo_run([triplet, singlet], ["B", "A"])
    assert len(set(forward)) == 2
    assert dict(zip(["singlet", "triplet"], forward)) == dict(zip(["singlet", "triplet"], backward[::-1]))


def test_species_sharing_smiles_and_spin_are_told_apart_by_their_label_with_no_notice(built):
    """The label is always part of a species key, so sharing a structure needs no fallback and no notice."""
    import copy

    one, two = copy.deepcopy(built.thermo[0]), copy.deepcopy(built.thermo[0])
    keys, report = _thermo_run([one, two], ["CO2(12)", "CO2(99)"])
    assert len(set(keys)) == 2
    assert not any("keyed by their CHEMKIN label" in w for w in report.warnings)


_STRUCTURES = "name,smiles,charge,multiplicity\nH2,[H][H],0,1\nO2,[O][O],0,3\nH2O,O,0,1\n"


_PSEUDO_ROWS = "A,,0,2\nB,,1,1\n"


def _built_from(body, species="H2 O2 H2O", rows=_STRUCTURES):
    from tckdb_chemkin.identity import parse_species_map_csv

    text = f"SPECIES\n{species}\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(rows), allow_pseudo=True)
    return build_all_payloads(parse_mechanism(text), resolver, ImportConfig())


def test_the_reaction_key_counts_each_occurrence():
    coefficient = _built_from("2H2+O2=>2H2O  1.0E+10 0.0 0.0\n")
    repeated = _built_from("H2+H2+O2=>H2O+H2O  1.0E+10 0.0 0.0\n")
    keys = [r.key for r in upload_payloads(coefficient, client=None, mechanism_id="m", dry_run=True).results]
    again = [r.key for r in upload_payloads(repeated, client=None, mechanism_id="m", dry_run=True).results]
    assert len(keys) == 1
    assert keys == again


def test_reactions_that_differ_only_in_a_coefficient_get_their_own_keys():
    from tckdb_client import make_idempotency_key

    from tckdb_chemkin.uploader import _digest, _reaction_identity

    built = _built_from("2A=>B  1.0 0.0 0.0\nA=>B  5.0 0.0 0.0\n", species="A B", rows=_PSEUDO_ROWS)
    first, second = built.kinetics
    assert _reaction_identity(first) != _reaction_identity(second)
    results = upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results
    # Each reaction is the first of its own identity: ordinal 0.
    assert [r.key for r in results] == [
        make_idempotency_key("m", "kinetics", _digest(_reaction_identity(p)), "0") for p in (first, second)
    ]


def test_the_key_of_a_pseudo_species_carries_the_stated_multiplicity_and_charge():
    from tckdb_chemkin.identity import IdentityResolver, parse_species_map_csv
    from tckdb_chemkin.uploader import _digest

    mech = parse_mechanism("SPECIES\nLUMP CAT\nEND\n")
    resolver = IdentityResolver(csv_map=parse_species_map_csv("LUMP,,0,2\nCAT,,1,1\n"), allow_pseudo=True)
    thermo = [
        {"species_entry": resolver.resolve_one(decl).identity_payload(), "points": []} for decl in mech.species
    ]
    keys, _report = _thermo_run(thermo, ["LUMP", "CAT"])
    assert keys[0] == f"mech-1:thermo:{_digest('pseudo:LUMP')}:m2:{_digest('LUMP')}"
    assert keys[1] == f"mech-1:thermo:{_digest('pseudo:CAT')}:m1:q1:{_digest('CAT')}"


def test_the_reaction_identity_of_a_pseudo_participant_carries_the_stated_values():
    import json

    from tckdb_chemkin.uploader import _reaction_identity

    built = _built_from("A=>B  1.0 0.0 0.0\n", species="A B", rows=_PSEUDO_ROWS)
    (payload,) = built.kinetics
    identity = json.loads(_reaction_identity(payload))
    assert identity["reactants"] == [["pseudo:A", 0, 2]]
    assert identity["products"] == [["pseudo:B", 1, 1]]


_COLLIDER_BODY = "H+H+M<=>H2+M  1.0E+17 -1.0 0.0\n    LUMP/2.0/\n"
_COLLIDER_ROWS = "name,smiles,charge,multiplicity\nH,[H],0,2\nH2,[H][H],0,1\n"


def _collider_keys(lump_row):
    built = _built_from(_COLLIDER_BODY, species="H H2 LUMP", rows=_COLLIDER_ROWS + lump_row)
    keys = [r.key for r in upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results]
    return built, keys


def test_a_pseudo_collider_changes_the_payload_and_the_key_with_its_stated_values():
    one, keys_one = _collider_keys("LUMP,,0,1\n")
    two, keys_two = _collider_keys("LUMP,,1,2\n")
    (p_one,), (p_two,) = one.kinetics, two.kinetics
    assert p_one["third_body_efficiencies"][0]["collider"]["multiplicity"] == 1
    assert p_two["third_body_efficiencies"][0]["collider"] == {
        "molecule_kind": "pseudo", "smiles": "LUMP", "charge": 1, "multiplicity": 2,
    }
    assert p_one != p_two
    assert keys_one != keys_two  # a collider is part of the reaction key


def test_a_collider_mapped_to_another_species_changes_the_key():
    body = "H+H+M<=>H2+M  1.0E+17 -1.0 0.0\n    X/2.0/\n"
    keys = []
    for smiles in ("[Ar]", "[He]"):
        rows = _COLLIDER_ROWS + f"X,{smiles},0,1\n"
        built = _built_from(body, species="H H2 X", rows=rows)
        keys.append([r.key for r in upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results])
    assert keys[0] != keys[1]


def test_the_collider_identity_is_stated_in_the_order_sent_and_leaves_efficiencies_out():
    import json

    from tckdb_chemkin.uploader import _reaction_identity

    built, _keys = _collider_keys("LUMP,,0,1\n")
    (payload,) = built.kinetics
    identity = json.loads(_reaction_identity(payload))
    assert identity["colliders"] == [["pseudo:LUMP", 0, 1]]
    other = _built_from(
        _COLLIDER_BODY.replace("2.0", "5.0"), species="H H2 LUMP", rows=_COLLIDER_ROWS + "LUMP,,0,1\n"
    )
    assert _reaction_identity(other.kinetics[0]) == _reaction_identity(payload)


def test_a_reaction_without_efficiencies_keeps_its_key():
    from tckdb_client import make_idempotency_key

    from tckdb_chemkin.uploader import _digest

    built = _built_from("A=>B  1.0 0.0 0.0\n", species="A B", rows=_PSEUDO_ROWS)
    (payload,) = built.kinetics
    assert "third_body_efficiencies" not in payload
    # The identity text as it was written before colliders were added.
    old_identity = (
        '{"model_kind":"arrhenius","products":[["pseudo:B",1,1]],"reactants":[["pseudo:A",0,2]],'
        '"reversible":false}'
    )
    (result,) = upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results
    assert result.key == make_idempotency_key("m", "kinetics", _digest(old_identity), "0")


_ONE_PLAIN = '{"model_kind":"arrhenius","products":[["pseudo:B",1,1]],"reactants":[["pseudo:A",0,2]],"reversible":%s}'


def _arrow_keys(body):
    from tckdb_client import make_idempotency_key

    from tckdb_chemkin.uploader import _digest

    built = _built_from(body, species="A B", rows=_PSEUDO_ROWS)
    return built, make_idempotency_key, _digest


def test_the_key_of_a_line_that_states_its_arrow_is_built_from_the_kinetics_level_reversible():
    """The reaction block carries no ``reversible``, so the key reads the kinetics record's own.

    The identity text of a line without ``REV/`` is the text tckdb-chemkin 0.7.22 built from the reaction-level
    flag (which equalled the arrow). Its key is the 0.7.22 key when no earlier record of the same participants
    and model kind has ``REV/``; otherwise the ordinal moves (see the next test).
    """
    for arrow, literal in (("=>", "false"), ("<=>", "true"), ("=", "true")):
        built, make_key, digest = _arrow_keys(f"A{arrow}B  1.0 0.0 0.0\n")
        (payload,) = built.kinetics
        assert "reversible" not in payload["reaction"]
        (result,) = upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results
        assert result.key == make_key("m", "kinetics", digest(_ONE_PLAIN % literal), "0")


def test_a_line_with_its_own_reverse_rate_is_keyed_as_not_stated_and_apart_from_the_plain_line():
    from tckdb_chemkin.uploader import _reaction_identity

    body = "A<=>B  1.0 0.0 0.0\n    REV / 2.0 0.0 0.0 /\nA<=>B  1.0 0.0 0.0\n"
    built, make_key, digest = _arrow_keys(body)
    with_rev, plain = built.kinetics
    assert "reversible" not in with_rev and plain["reversible"] is True
    assert _reaction_identity(with_rev) == _ONE_PLAIN % "null"
    results = upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results
    # Two records of one reaction, told apart by the stated value, so each is the first of its own identity.
    assert [r.key for r in results] == [
        make_key("m", "kinetics", digest(_ONE_PLAIN % "null"), "0"),
        make_key("m", "kinetics", digest(_ONE_PLAIN % "true"), "0"),
    ]


def test_a_line_after_a_rev_line_takes_the_key_0_7_22_gave_the_rev_line():
    """Counted on the record's own ``reversible``, the plain line after a ``REV/`` line is the first of its text.

    0.7.22 keyed the two lines ``...:0`` (the ``REV/`` line) and ``...:1``. Now the ``REV/`` line has its own text
    and the plain line is ``...:0`` of the 0.7.22 text, the key 0.7.22 gave the ``REV/`` line.
    """
    body = "A<=>B  1.0 0.0 0.0\n    REV / 2.0 0.0 0.0 /\nA<=>B  3.0 0.0 0.0\n"
    built, make_key, digest = _arrow_keys(body)
    results = upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results
    assert results[1].key == make_key("m", "kinetics", digest(_ONE_PLAIN % "true"), "0")
    assert results[0].key == make_key("m", "kinetics", digest(_ONE_PLAIN % "null"), "0")


def test_a_pseudo_participant_changes_the_key_with_its_stated_values():
    keys = []
    for rows in ("A,,0,1\nB,,0,1\n", "A,,0,2\nB,,0,1\n"):
        built = _built_from("A=>B  1.0 0.0 0.0\n", species="A B", rows=rows)
        keys.append([r.key for r in upload_payloads(built, client=None, mechanism_id="m", dry_run=True).results])
    assert keys[0] != keys[1]


# --- two drawings of one species, and keys that must not collide ------------------------------------------------


def _species_payload(built, smiles, multiplicity=2, charge=0):
    import copy

    payload = copy.deepcopy(built.thermo[0])
    payload["species_entry"] = {
        "molecule_kind": "molecule",
        "smiles": smiles,
        "charge": charge,
        "multiplicity": multiplicity,
    }
    return payload


def test_two_drawings_of_one_species_share_the_identity_part_of_the_key_and_differ_in_the_label_part(built):
    one, _ = _thermo_run([_species_payload(built, "C=C(C)[O]")], ["A"])
    other, _ = _thermo_run([_species_payload(built, "[CH2]C(C)=O")], ["B"])
    assert one[0].split(":")[:-1] == other[0].split(":")[:-1]
    assert one[0] != other[0]


def test_two_names_for_one_species_have_different_keys_in_one_run(built):
    payloads = [_species_payload(built, "C=C(C)[O]"), _species_payload(built, "[CH2]C(C)=O")]
    keys, report = _thermo_run(payloads, ["A", "B"])
    assert len(set(keys)) == 2
    assert not any("keyed by their CHEMKIN label" in w for w in report.warnings)


def test_a_species_key_is_the_same_whether_or_not_another_drawing_of_it_is_in_the_run(built):
    alone, _ = _thermo_run([_species_payload(built, "C=C(C)[O]")], ["A"])
    with_other, _ = _thermo_run(
        [_species_payload(built, "C=C(C)[O]"), _species_payload(built, "[CH2]C(C)=O")], ["A", "B"]
    )
    reversed_run, _ = _thermo_run(
        [_species_payload(built, "[CH2]C(C)=O"), _species_payload(built, "C=C(C)[O]")], ["B", "A"]
    )
    assert alone[0] == with_other[0] == reversed_run[1]


def test_the_species_key_format(built):
    from tckdb_chemkin.uploader import _digest

    (key,), _ = _thermo_run([_species_payload(built, "[CH2]C=C")], ["ALLYL"])
    assert key == f"mech-1:thermo:{_digest('InChI=1/C3H5/c1-3-2/h3H,1-2H2')}:m2:{_digest('ALLYL')}"
    (charged,), _ = _thermo_run([_species_payload(built, "C=C[CH2+]", 1, 1)], ["CAT"])
    assert charged == f"mech-1:thermo:{_digest('InChI=1/C3H5/c1-3-2/h3H,1-2H2')}:m1:q1:{_digest('CAT')}"


_COLLIDING_LABELS = [
    ("X(1)", "X[1]"),
    ("X-1", "X+1"),
    ("A B", "A-B"),
    ("X" + chr(233), "X" + chr(232)),
    ("X" + chr(233), "Xe"),
]


@pytest.mark.parametrize(("one", "two"), _COLLIDING_LABELS)
def test_labels_that_a_slug_would_merge_get_different_keys(built, one, two):
    payloads = [_species_payload(built, "[CH2]C=C"), _species_payload(built, "[CH2]C=C")]
    keys, _ = _thermo_run(payloads, [one, two])
    assert len(set(keys)) == 2
    assert all(len(k) < 200 for k in keys)


def test_the_charge_is_part_of_a_species_key(built):
    """Same identity key, same multiplicity, same label: only the charge differs."""
    anion, _ = _thermo_run([_species_payload(built, "[CH2-]C=C", 1, -1)], ["X"])
    cation, _ = _thermo_run([_species_payload(built, "C=C[CH2+]", 1, 1)], ["X"])
    assert anion != cation


def test_species_keys_fit_the_limit_with_a_long_mechanism_id(built):
    from types import SimpleNamespace

    payloads = SimpleNamespace(
        thermo=[_species_payload(built, "[CH2-]C=C", 2, -1)], transport=[_species_payload(built, "[CH2-]C=C", 2, -1)],
        kinetics=[], warnings=[], thermo_names=["L" * 40], transport_names=["L" * 40],
    )
    keys = [r.key for r in upload_payloads(payloads, client=None, mechanism_id="m" * 110, dry_run=True).results]
    assert len(keys) == 2 and max(len(k) for k in keys) <= 200


_REACTION_STRUCTURES = (
    "name,smiles,charge,multiplicity\n"
    "H,[H],0,2\nCH3,[CH3],0,2\nC3H4,C#CC,0,1\nC2H2,C#C,0,1\nC3H6,C=CC,0,1\nC2H4,C=C,0,1\n"
    "O2,[O][O],0,3\nCH2,[CH2],0,3\nCH2O,C=O,0,1\nO,[O],0,3\n"
    "CH2S,[CH2],0,1\nCH2T,[CH2],0,3\nH2,[H][H],0,1\nCH4,C,0,1\n"
)


def _reactions(body, species):
    from tckdb_chemkin.identity import parse_species_map_csv

    text = f"SPECIES\n{species}\nEND\nREACTIONS  CAL/MOLE  MOLES\n{body}END\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(_REACTION_STRUCTURES))
    return build_all_payloads(parse_mechanism(text), resolver, ImportConfig())


def _dry_keys(built, mechanism_id="m"):
    return [r.key for r in upload_payloads(built, client=None, mechanism_id=mechanism_id, dry_run=True).results]


def test_reaction_keys_do_not_collide_when_slugs_would():
    built = _reactions(
        "H+C3H4=CH3+C2H2  1.0E+10 0.0 0.0\nH+C3H6=CH3+C2H4  1.0E+10 0.0 0.0\n", "H C3H4 CH3 C2H2 C3H6 C2H4"
    )
    keys = _dry_keys(built)
    assert len(keys) == 2 and len(set(keys)) == 2


def test_reversible_and_irreversible_get_different_keys():
    built = _reactions("O2+CH2=CH2O+O  1.0E+10 0.0 0.0\nO2+CH2=>CH2O+O  1.0E+10 0.0 0.0\n", "O2 CH2 CH2O O")
    keys = _dry_keys(built)
    assert len(set(keys)) == 2
    # Both are the first record of their own identity, so the digests themselves differ.
    assert [k.rsplit(":", 1)[1] for k in keys] == ["0", "0"]


def test_reactions_that_differ_only_in_a_participants_charge_get_different_keys():
    rows = _REACTION_STRUCTURES + "ANION,[CH2-]C=C,-1,1\nCATION,C=C[CH2+],1,1\n"
    from tckdb_chemkin.identity import parse_species_map_csv

    text = "SPECIES\nANION CATION H C3H6\nEND\nREACTIONS  CAL/MOLE  MOLES\nANION+H=>C3H6  1.0E+10 0.0 0.0\n"
    text += "CATION+H=>C3H6  1.0E+10 0.0 0.0\nEND\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(rows))
    built = build_all_payloads(parse_mechanism(text), resolver, ImportConfig())
    keys = _dry_keys(built)
    assert len(set(keys)) == 2
    assert [k.rsplit(":", 1)[1] for k in keys] == ["0", "0"]


def test_a_shared_key_stops_the_run_before_any_request(built):
    one = _species_payload(built, "[CH2]C=C")
    two = _species_payload(built, "[CH2]C=C")
    payloads = SimpleNamespace(
        thermo=[one, two], transport=[], kinetics=[], warnings=[], thermo_names=["X", "X"], transport_names=[]
    )
    client = _StubClient()
    with pytest.raises(ValueError) as caught:
        upload_payloads(payloads, client=client, mechanism_id="m")
    assert str(caught.value).count("'X'") == 2 and "thermo record 1" in str(caught.value) and "thermo record 2" in str(caught.value)
    assert client.calls == []
    with pytest.raises(ValueError):
        upload_payloads(payloads, client=None, mechanism_id="m", dry_run=True)


def test_a_key_over_the_limit_stops_the_run_before_any_request(built):
    # A thermo record, then a transport record whose key is three characters longer: a run that sends as it goes
    # has sent the thermo record when the transport key fails.
    payloads = SimpleNamespace(
        thermo=[_species_payload(built, "[CH2]C=C")], transport=[_species_payload(built, "[CH2]C=C")],
        kinetics=[], warnings=[], thermo_names=["ALLYL"], transport_names=["ALLYL"],
    )
    short = upload_payloads(payloads, client=None, mechanism_id="m", dry_run=True).results
    thermo_len, transport_len = len(short[0].key), len(short[1].key)
    assert short[0].kind == "thermo" and short[1].kind == "transport" and transport_len > thermo_len
    mechanism_id = "m" * (200 - (thermo_len - 1))  # the thermo key then fits exactly; the transport key does not
    client = _StubClient()
    with pytest.raises(ValueError) as caught:
        upload_payloads(payloads, client=client, mechanism_id=mechanism_id)
    assert "transport record 1" in str(caught.value) and "ALLYL" in str(caught.value)
    assert client.calls == []


def test_a_kinetics_key_error_names_the_line_and_the_equation():
    built = _reactions("H+C3H4=CH3+C2H2  1.0E+10 0.0 0.0\n", "H C3H4 CH3 C2H2")
    with pytest.raises(ValueError) as caught:
        upload_payloads(built, client=None, mechanism_id="m" * 190, dry_run=True)
    message = str(caught.value)
    assert "kinetics record 1" in message and "line 5" in message and "H + C3H4 <=> CH3 + C2H2" in message


def test_long_reaction_keys_fit_the_limit():
    from tckdb_chemkin.identity import parse_species_map_csv

    chains = {name: "C" * n for name, n in (("P", 60), ("Q", 61), ("R", 62), ("S", 63))}
    csv = "name,smiles,charge,multiplicity\n" + "".join(f"{k},{v},0,1\n" for k, v in chains.items())
    text = "SPECIES\nP Q R S\nEND\nREACTIONS  CAL/MOLE  MOLES\nP+Q=R+S  1.0E+10 0.0 0.0\nP+R=Q+S  1.0E+10 0.0 0.0\n"
    text += "P+S=Q+R  1.0E+10 0.0 0.0\nQ+S=P+R  1.0E+10 0.0 0.0\nEND\n"
    resolver = IdentityResolver(csv_map=parse_species_map_csv(csv))
    built = build_all_payloads(parse_mechanism(text), resolver, ImportConfig())
    keys = _dry_keys(built, "a-mechanism-id")
    assert len(keys) == 4 and len(set(keys)) == 4
    assert max(len(k) for k in keys) <= 200


def test_reaction_key_includes_multiplicity():
    forward = _reactions("CH2S+H2=>CH4  1.0E+10 0.0 0.0\nCH2T+H2=>CH4  1.0E+10 0.0 0.0\n", "CH2S CH2T H2 CH4")
    backward = _reactions("CH2T+H2=>CH4  1.0E+10 0.0 0.0\nCH2S+H2=>CH4  1.0E+10 0.0 0.0\n", "CH2S CH2T H2 CH4")
    singlet, triplet = _dry_keys(forward)
    triplet_again, singlet_again = _dry_keys(backward)
    assert singlet != triplet
    assert (singlet, triplet) == (singlet_again, triplet_again)


def test_dry_run_builds_keys_without_client(built):
    report = upload_payloads(built, client=None, mechanism_id="mech-1", dry_run=True)
    assert report.summary()["errored_total"] == 0
    assert sum(v["ok"] for v in report.summary()["by_kind"].values()) == sum(
        built.counts().values()
    )


def test_per_record_error_is_collected_not_raised(built):
    class _Boom(_StubClient):
        def request_json(self, *a, **k):
            raise RuntimeError("boom")

    report = upload_payloads(built, client=_Boom(), mechanism_id="mech-1")
    assert report.summary()["errored_total"] == sum(built.counts().values())


@pytest.mark.skipif(
    os.environ.get("TCKDB_CHEMKIN_LIVE") != "1"
    or not os.environ.get("TCKDB_BASE_URL"),
    reason="opt-in live upload (set TCKDB_CHEMKIN_LIVE=1 + TCKDB_BASE_URL/API_KEY)",
)
def test_live_upload_smoke(built):  # pragma: no cover - opt-in only
    from tckdb_client import TCKDBClient

    base_url = os.environ["TCKDB_BASE_URL"]
    api_key = os.environ.get("TCKDB_API_KEY")
    with TCKDBClient(base_url, api_key=api_key) as client:
        report = upload_payloads(built, client=client, mechanism_id="chemkin-mini-smoke")
    assert report.summary()["errored_total"] == 0
