"""The reaction-family fields and the thermodynamic-target block, checked against tckdb-schemas' own rules."""

import jsonschema
import pytest
from pydantic import ValidationError
from tckdb_schemas import contract
from tckdb_schemas.reaction_family import (
    CANONICAL_REACTION_FAMILIES,
    TCKDB_REACTION_FAMILIES,
    check_reaction_family_statement,
)
from tckdb_schemas.thermo_declarations import ThermoTargetDeclaration

from tckdb_core import reaction_family, thermo_target

NEAR_UNLISTED = "radical recombination"  # close to R_Recombination, which is listed
FAR_UNLISTED = "an adapter invented family"
TCKDB_OWN = {"TCKDB_1,1_H2_elimination", "TCKDB_1,2_H2_elimination", "TCKDB_1,2_H_shift"}


def _accepted(fields):
    """TCKDB's statement rule, as the upload models run it; raises when the fields are refused."""
    check_reaction_family_statement(
        fields.get("reaction_family"),
        fields.get("reaction_family_source_note"),
        fields.get("reaction_family_not_listed", False),
    )


# --- reaction family ------------------------------------------------------------------------

def test_the_shipped_list_is_134_rmg_families_and_the_three_tckdb_defines():
    """Either part of TCKDB's list changing fails here, so the change is read before the pin moves."""
    assert TCKDB_REACTION_FAMILIES == TCKDB_OWN
    assert TCKDB_REACTION_FAMILIES <= CANONICAL_REACTION_FAMILIES
    assert len(CANONICAL_REACTION_FAMILIES - TCKDB_REACTION_FAMILIES) == 134


@pytest.mark.parametrize("name", sorted(TCKDB_OWN))
def test_a_family_tckdb_defines_is_sent_as_listed_and_its_bare_name_is_a_near_match(name):
    assert reaction_family.reaction_family_fields(name) == {"reaction_family": name}
    assert reaction_family.reaction_family_fields(name.lower().replace("_", " ")) == {"reaction_family": name}
    bare = name.removeprefix("TCKDB_")
    status = reaction_family.classify_reaction_family(bare)
    assert status.kind is reaction_family.ReactionFamilyKind.NEAR_MATCH
    assert name in status.suggestions
    assert reaction_family.reaction_family_fields(bare, "reported by the producer") == {}


def test_a_listed_name_is_sent_as_given_and_never_flagged():
    for name in CANONICAL_REACTION_FAMILIES:
        fields = reaction_family.reaction_family_fields(name, "from the producer")
        assert fields == {"reaction_family": name, "reaction_family_source_note": "from the producer"}
        assert reaction_family.is_listed_reaction_family(name)
        _accepted(fields)


@pytest.mark.parametrize("spelling,listed", [
    ("h_abstraction", "H_Abstraction"), ("H Abstraction", "H_Abstraction"),
    ("H-Abstraction", "H_Abstraction"), ("  H_Abstraction  ", "H_Abstraction"),
    ("INTRA H MIGRATION", "intra_H_migration"),
    ("Surface_Proton_Reduction_Beta", "Surface_Proton_Electron_Reduction_Beta"),
])
def test_a_spelling_the_server_reads_as_listed_is_sent_as_the_listed_name_without_the_flag(spelling, listed):
    fields = reaction_family.reaction_family_fields(spelling, "note")
    assert fields == {"reaction_family": listed, "reaction_family_source_note": "note"}
    _accepted(fields)
    assert reaction_family.classify_reaction_family(spelling).canonical == listed


def test_a_name_near_nothing_is_sent_flagged_with_its_note():
    fields = reaction_family.reaction_family_fields(FAR_UNLISTED, "reported by the producer")
    assert fields == {
        "reaction_family": FAR_UNLISTED,
        "reaction_family_source_note": "reported by the producer",
        "reaction_family_not_listed": True,
    }
    assert not reaction_family.is_listed_reaction_family(FAR_UNLISTED)
    _accepted(fields)


@pytest.mark.parametrize("name", [NEAR_UNLISTED, "H_Abstract", "H_Abstracton"])
def test_a_near_match_states_no_family_field_at_all(name):
    """No name, no note and no flag: the flag would skip TCKDB's near-match check, and without it the name is a 422."""
    assert reaction_family.reaction_family_fields(name, "reported by the producer") == {}


def test_the_flag_is_what_lets_a_near_name_through():
    assert reaction_family.suggested_reaction_families(NEAR_UNLISTED)[0] == "R_Recombination"
    with pytest.raises(ValidationError, match="but is close to: R_Recombination"):
        _accepted({"reaction_family": NEAR_UNLISTED, "reaction_family_source_note": "note"})


def test_a_listed_name_classifies_as_listed_with_no_suggestions():
    for name in ("H_Abstraction", "h abstraction", "  intra_H_migration "):
        status = reaction_family.classify_reaction_family(name)
        assert status.kind is reaction_family.ReactionFamilyKind.LISTED
        assert status.suggestions == ()


def test_a_near_match_classifies_with_the_names_tckdb_suggests():
    status = reaction_family.classify_reaction_family("H_Abstract")
    assert status.kind is reaction_family.ReactionFamilyKind.NEAR_MATCH
    assert status.suggestions == ("H_Abstraction", "F_Abstraction")


def test_a_name_near_nothing_classifies_as_not_listed():
    status = reaction_family.classify_reaction_family(FAR_UNLISTED)
    assert status.kind is reaction_family.ReactionFamilyKind.NOT_LISTED
    assert status.suggestions == ()


@pytest.mark.parametrize("name", [None, "", "   ", 3])
def test_no_name_classifies_as_absent(name):
    assert reaction_family.classify_reaction_family(name).kind is reaction_family.ReactionFamilyKind.ABSENT


@pytest.mark.parametrize("name", [
    "H_Abstraction", "h abstraction", "H_Abstract", "H_Abstracton", "Disproportionaton", NEAR_UNLISTED,
    FAR_UNLISTED, "Made_Up_Family", "Radical_Addition", "intra_H_migratoin", "1,2_Insertion", "zzz",
    "1,2_H_shift", "1,1_H2_elimination", "1,2_H2_elimination",
])
def test_a_near_match_is_exactly_what_the_server_refuses_without_the_flag(name):
    """The criterion is TCKDB's: refused with reaction_family_near_match when not listed and suggestions exist."""
    status = reaction_family.classify_reaction_family(name)
    try:
        check_reaction_family_statement(name, "a note", False)
    except ValidationError as error:
        (detail,) = error.errors()
        assert detail["ctx"]["error"].code == "reaction_family_near_match"
        assert status.kind is reaction_family.ReactionFamilyKind.NEAR_MATCH
        assert list(status.suggestions) == detail["ctx"]["error"].context["suggested_families"]
    else:
        assert status.kind in (reaction_family.ReactionFamilyKind.LISTED, reaction_family.ReactionFamilyKind.NOT_LISTED)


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


def test_the_shipped_contract_takes_a_thermo_payload_without_a_target():
    """TCKDB accepts the record without a target (and cannot approve it), so the route does not require one."""
    schema = contract.json_schema("ThermoUploadRequest")
    assert "thermodynamic_target" not in schema["required"]
    assert "thermodynamic_target" in schema["properties"]
