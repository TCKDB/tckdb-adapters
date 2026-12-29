"""The ARC-free half of the ARC output.yml upgrader: the schema allowance, and the command without ARC.

The documents and the schema are fixtures: a real output 1.4 document and ARC's schema at 60d5df5b7, which defines
``upgraded_from`` and the null values of an upgraded document itself. ``_schema_of_a_run`` is that schema as ARC ships it
once it describes only the documents a run writes. ``test_output_upgrade.py`` checks against the schema of a real ARC.
"""

import copy
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from tckdb_arc import upgrade_cli
from tckdb_arc._arc_optional import OptionalArcUnavailable, require_arc_output_upgrade
from tckdb_arc.output_upgrade_schema import OutputUpgradeError, validate_document

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA_WITH_MARKER = json.loads((FIXTURES / "arc_output_yml_schema_60d5df5b7.json").read_text(encoding="utf-8"))
RUN_DOCUMENT = yaml.safe_load((FIXTURES / "arc_1_4_qchem_spin" / "output.yml").read_text(encoding="utf-8"))


def _schema_of_a_run() -> dict:
    """The schema without ``upgraded_from`` and without the values that are null only in an upgraded document."""
    schema = copy.deepcopy(SCHEMA_WITH_MARKER)
    del schema["properties"]["upgraded_from"]
    schema["required"].remove("upgraded_from")
    schema["allOf"] = [rule for rule in schema["allOf"] if "upgraded_from" not in json.dumps(rule)]
    del schema["$defs"]["run_written_statmech_sources"]
    for rule in schema["$defs"]["statmech"]["allOf"]:
        for source in rule.get("else", {}).get("properties", {}).values():
            source["enum"].remove(None)
    reaction = schema["$defs"]["reaction"]["properties"]
    reaction["ts_adapter_failures"]["type"] = "array"
    reaction["identity_reaction"]["type"] = "boolean"
    return schema


SCHEMAS = {"with the marker": SCHEMA_WITH_MARKER, "without the marker": _schema_of_a_run()}


@pytest.fixture(params=SCHEMAS.values(), ids=SCHEMAS.keys())
def schema(request):
    return request.param


@pytest.fixture
def document():
    """The document as completing it leaves it: no null ``upgraded_from``, and the native log keys its writer lacked."""
    doc = copy.deepcopy(RUN_DOCUMENT)
    assert doc.pop("upgraded_from") is None
    for record in doc["species"] + doc["transition_states"]:
        record["ess_native_logs"] = None
        if "conformers" in record:
            record["conformer_ess_native_log"] = [None] * len(record["conformers"])
    return doc


def _null_source(section, key):
    def change(doc):
        statmech = next(r["statmech"] for r in doc[section] if r["statmech"] and r["statmech"][key] is not None)
        statmech[f"{key}_source"] = None
    return change


def _null_in_reaction(key):
    def change(doc):
        doc["reactions"][0][key] = None
    return change


UNRECORDED = {
    "species optical_isomers_source": _null_source("species", "optical_isomers"),
    "species external_symmetry_source": _null_source("species", "external_symmetry"),
    "ts optical_isomers_source": _null_source("transition_states", "optical_isomers"),
    "ts external_symmetry_source": _null_source("transition_states", "external_symmetry"),
    "ts_adapter_failures": _null_in_reaction("ts_adapter_failures"),
    "identity_reaction": _null_in_reaction("identity_reaction"),
}


def test_the_derived_schema_rejects_the_marker(document):
    validator = Draft202012Validator(SCHEMAS["without the marker"])
    assert validator.is_valid(document)
    for value in (None, "1.3"):
        assert not validator.is_valid({**document, "upgraded_from": value})


def test_a_run_document_is_valid_with_either_schema(document, schema):
    validate_document(document, schema)


@pytest.mark.parametrize("change", UNRECORDED.values(), ids=UNRECORDED.keys())
def test_an_unrecorded_value_is_null_only_in_an_upgraded_document(document, schema, change):
    change(document)
    with pytest.raises(OutputUpgradeError, match="does not satisfy the output.yml schema"):
        validate_document(document, schema)
    upgraded = {**document, "upgraded_from": "1.3"}
    before = copy.deepcopy(upgraded)
    validate_document(upgraded, schema)
    assert upgraded == before


@pytest.mark.parametrize("marker", ["1.2", "1.4", 1.3, ""])
def test_another_marker_is_refused_and_allows_nothing(document, schema, marker):
    UNRECORDED["identity_reaction"](document)
    with pytest.raises(OutputUpgradeError) as caught:
        validate_document({**document, "upgraded_from": marker}, schema)
    assert "upgraded_from" in str(caught.value)
    if schema is SCHEMAS["without the marker"]:
        assert "reactions/0/identity_reaction" in str(caught.value)


def _source_beside_a_null_value(doc):
    doc["species"][0]["statmech"].update(optical_isomers=None, optical_isomers_source="user")


def _missing_source(doc):
    del next(r for r in doc["species"] if r["statmech"])["statmech"]["optical_isomers_source"]


OTHER_VIOLATIONS = {
    "a source beside a null value": _source_beside_a_null_value,
    "an absent source": _missing_source,
    "an absent ts_adapter_failures": lambda doc: doc["reactions"][0].pop("ts_adapter_failures"),
    "an absent identity_reaction": lambda doc: doc["reactions"][0].pop("identity_reaction"),
    "an identity_reaction of another type": lambda doc: doc["reactions"][0].update(identity_reaction="unknown"),
    "another null": lambda doc: doc["species"][0].update(converged=None),
    "an unknown header key": lambda doc: doc.update(an_unknown_key=1),
    "a species list that is no list": lambda doc: doc.update(species=None),
}


@pytest.mark.parametrize("change", OTHER_VIOLATIONS.values(), ids=OTHER_VIOLATIONS.keys())
def test_an_upgraded_document_is_allowed_nothing_else(document, schema, change):
    document["upgraded_from"] = "1.3"
    validate_document(document, schema)
    change(document)
    with pytest.raises(OutputUpgradeError):
        validate_document(document, schema)


def test_the_package_and_the_command_import_without_arc():
    """Importing the package and the command's module loads neither ARC nor the module that needs it."""
    code = ("import sys\nsys.modules['arc'] = None\nimport tckdb_arc, tckdb_arc.upgrade_cli, tckdb_arc.output_upgrade_schema\n"
            "assert 'tckdb_arc.output_upgrade' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_the_command_says_what_it_needs_without_arc(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "arc", None)
    monkeypatch.delitem(sys.modules, "arc.parser_evidence", raising=False)
    with pytest.raises(SystemExit) as caught:
        upgrade_cli.main([str(tmp_path), str(tmp_path / "upgraded.yml")])
    assert caught.value.code.startswith(
        "Not upgraded: The output.yml upgrader needs an importable ARC that writes output schema 1.4")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("version,message", [("1.1", "the importable ARC writes schema 1.1"),
                                             ("1.4", "the importable ARC lacks what it uses")])
def test_an_arc_that_cannot_be_used_is_named(monkeypatch, version, message):
    """An ARC of another output schema, and a 1.4 one without the functions the upgrader imports, are refused."""
    evidence = types.ModuleType("arc.parser_evidence")
    evidence.OUTPUT_SCHEMA_VERSION = version
    monkeypatch.setitem(sys.modules, "arc", types.ModuleType("arc"))
    monkeypatch.setitem(sys.modules, "arc.parser_evidence", evidence)
    monkeypatch.setitem(sys.modules, "arc.checks", None)
    monkeypatch.delitem(sys.modules, "arc.checks.common", raising=False)
    monkeypatch.delitem(sys.modules, "tckdb_arc.output_upgrade", raising=False)
    monkeypatch.delattr("tckdb_arc.output_upgrade", raising=False)
    with pytest.raises(OptionalArcUnavailable, match=message):
        require_arc_output_upgrade()
