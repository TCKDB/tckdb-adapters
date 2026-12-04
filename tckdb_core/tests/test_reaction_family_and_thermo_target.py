"""The reaction-family fields and the thermodynamic-target block, checked against tckdb-schemas' own rules."""

import jsonschema
import pytest
from pydantic import ValidationError
from tckdb_schemas import contract
from tckdb_schemas.reaction_family import CANONICAL_REACTION_FAMILIES, check_reaction_family_statement
from tckdb_schemas.thermo_declarations import ThermoTargetDeclaration

from tckdb_core import reaction_family, thermo_target

NEAR_UNLISTED = "radical recombination"  # close to R_Recombination, which is listed
FAR_UNLISTED = "an adapter invented family"


def _accepted(fields):
    """TCKDB's statement rule, as the upload models run it; raises when the fields are refused."""
    check_reaction_family_statement(
        fields.get("reaction_family"),
        fields.get("reaction_family_source_note"),
        fields.get("reaction_family_not_listed", False),
    )


# --- reaction family ------------------------------------------------------------------------

def test_the_shipped_list_is_the_134_families_the_server_lists():
    assert len(CANONICAL_REACTION_FAMILIES) == 134


def test_a_listed_name_is_sent_as_given_and_never_flagged():
    for name in CANONICAL_REACTION_FAMILIES:
        fields = reaction_family.reaction_family_fields(name, "from the producer")
        assert fields == {"reaction_family": name, "reaction_family_source_note": "from the producer"}
        assert reaction_family.is_listed_reaction_family(name)
        _accepted(fields)


@pytest.mark.parametrize("spelling", ["h_abstraction", "H Abstraction", "H-Abstraction", "  H_Abstraction  "])
def test_a_spelling_the_server_reads_as_listed_is_not_flagged(spelling):
    fields = reaction_family.reaction_family_fields(spelling, "note")
    assert "reaction_family_not_listed" not in fields
    assert fields["reaction_family"] == spelling.strip()
    _accepted(fields)


@pytest.mark.parametrize("name", [NEAR_UNLISTED, FAR_UNLISTED])
def test_an_unlisted_name_is_sent_flagged_with_its_note(name):
    fields = reaction_family.reaction_family_fields(name, "reported by the producer")
    assert fields == {
        "reaction_family": name,
        "reaction_family_source_note": "reported by the producer",
        "reaction_family_not_listed": True,
    }
    assert not reaction_family.is_listed_reaction_family(name)
    _accepted(fields)


def test_the_flag_is_what_lets_a_near_name_through():
    fields = reaction_family.reaction_family_fields(NEAR_UNLISTED, "note")
    assert reaction_family.suggested_reaction_families(NEAR_UNLISTED)[0] == "R_Recombination"
    without_flag = {k: v for k, v in fields.items() if k != "reaction_family_not_listed"}
    with pytest.raises(ValidationError, match="but is close to: R_Recombination"):
        _accepted(without_flag)


def test_an_unlisted_name_without_a_note_is_refused_here_as_the_server_refuses_it():
    with pytest.raises(ValueError, match="needs a source note"):
        reaction_family.reaction_family_fields(FAR_UNLISTED)
    with pytest.raises(ValueError):
        _accepted({"reaction_family": FAR_UNLISTED})


@pytest.mark.parametrize("family", [None, "", "   ", 3])
def test_no_family_states_no_field(family):
    assert reaction_family.reaction_family_fields(family, "a note") == {}


def test_a_listed_name_without_a_note_states_none():
    assert reaction_family.reaction_family_fields("H_Abstraction") == {"reaction_family": "H_Abstraction"}


# --- thermodynamic target -------------------------------------------------------------------

def _schema_accepts(block):
    schema = contract.json_schema("ThermoUploadRequest")
    wrapped = {"$ref": "#/$defs/ThermoTargetDeclaration", "$defs": schema["$defs"]}
    jsonschema.Draft202012Validator(wrapped).validate(block)
    ThermoTargetDeclaration(**block)


def test_an_equilibrium_ensemble_names_no_conformer():
    block = thermo_target.thermodynamic_target(thermo_target.EQUILIBRIUM_ENSEMBLE)
    assert block == {"kind": "equilibrium_ensemble"}
    _schema_accepts(block)


def test_a_single_conformer_names_its_conformer_key():
    block = thermo_target.thermodynamic_target(thermo_target.SINGLE_CONFORMER, conformer_key="conf_0")
    assert block == {"kind": "single_conformer", "conformer_key": "conf_0"}
    _schema_accepts(block)


def test_a_single_conformer_may_name_a_stored_group_instead():
    block = thermo_target.thermodynamic_target("single_conformer", conformer_group_ref="cg_abc")
    assert block == {"kind": "single_conformer", "conformer_group_ref": "cg_abc"}
    _schema_accepts(block)


def test_declared_by_is_sent_only_when_given():
    assert "declared_by" not in thermo_target.thermodynamic_target("equilibrium_ensemble")
    block = thermo_target.thermodynamic_target("equilibrium_ensemble", declared_by="depositor")
    assert block["declared_by"] == "depositor"
    _schema_accepts(block)


@pytest.mark.parametrize("kwargs,code", [
    ({"kind": "single_conformer"}, "thermo_target_group_required"),
    ({"kind": "single_conformer", "conformer_key": "a", "conformer_group_ref": "cg_b"}, "thermo_target_group_required"),
    ({"kind": "equilibrium_ensemble", "conformer_key": "a"}, "thermo_target_group_not_allowed"),
    ({"kind": "boltzmann"}, "thermo_declaration_invalid"),
])
def test_a_contradictory_target_is_refused_with_tckdbs_code(kwargs, code):
    kind = kwargs.pop("kind")
    with pytest.raises(ValueError) as caught:
        thermo_target.thermodynamic_target(kind, **kwargs)
    assert str(caught.value).startswith(code + ":")


def test_a_thermo_payload_without_a_target_is_refused_by_the_shipped_contract():
    """What the block is for: the route's own contract refuses its absence."""
    schema = contract.json_schema("ThermoUploadRequest")
    assert "thermodynamic_target" in schema["required"]
