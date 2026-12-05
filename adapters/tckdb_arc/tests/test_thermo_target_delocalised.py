"""The thermo target with rotor delocalisation (output 1.4 ``internal_rotors.delocalised``).

A single bond from a radical centre to a pi system is not a rotor of the species' thermodynamics. ARC counts
such bonds in ``internal_rotors.delocalised``. The order is TCKDB's: a rotor the statistical mechanics used
makes an ensemble (delocalised or not), otherwise a rotor that is not delocalised makes a single conformer,
otherwise the ring decides. Every value below is the literal one the rule must produce.
"""

import pytest

from tckdb_arc.thermo_target import attach_thermo_target
from tckdb_arc.thermo_target import decide_thermo_target as _decide

KEY = "c0"
ENSEMBLE = {"kind": "equilibrium_ensemble"}
SINGLE = {"kind": "single_conformer", "conformer_key": KEY}

#: statmech of a species whose scans did not run or failed, so Arkane used no rotor
NONE_USED = {"arkane_rotors_applied": 0, "arkane_treatment": "rrho", "torsions": []}


def decide(record):
    return _decide(record, conformer_key=KEY, schema_1_3=True, schema_1_4=True)


def species(label, *, ring, rotors, statmech):
    return {"label": label, "is_cyclic": ring, "internal_rotors": rotors, "statmech": statmech}


def counts(identified, delocalised, *, succeeded=0, failed=0, not_run=0):
    return {"searched": True, "identified": identified, "delocalised": delocalised,
            "succeeded": succeeded, "failed": failed, "not_run": not_run}


def used_torsion(*, delocalised):
    return {"treatment": "hindered_rotor", "atom_indices": [1, 2, 3, 4], "symmetry_number": 3,
            "delocalised": delocalised}


def used_statmech(*torsions):
    return {"arkane_rotors_applied": len(torsions), "arkane_treatment": "rrho_1d", "torsions": list(torsions)}


def refusal_text(label, why):
    return (f"[thermo_target_not_decidable] species '{label}': its thermodynamic_target cannot be decided: "
            f"{why}; the species is not uploaded.")


# ---------------------------------------------------------------------------
# the branches
# ---------------------------------------------------------------------------

BRANCHES = [
    pytest.param(
        species("allyl", ring=False, rotors=counts(1, 1, failed=1), statmech=NONE_USED),
        ENSEMBLE, "no_rotor_no_ring",
        id="allyl_one_rotor_delocalised_no_ring_is_an_ensemble"),
    pytest.param(
        species("benzyl", ring=True, rotors=counts(1, 1, failed=1), statmech=NONE_USED),
        SINGLE, "ring_no_rotor",
        id="benzyl_ring_one_rotor_delocalised_is_a_single_conformer"),
    pytest.param(
        species("ethane", ring=False, rotors=counts(1, 0, succeeded=1),
                statmech=used_statmech(used_torsion(delocalised=False))),
        ENSEMBLE, "rotor_used",
        id="ethane_rotor_used_is_an_ensemble"),
    pytest.param(
        species("butadiene", ring=False, rotors=counts(1, 0, failed=1), statmech=NONE_USED),
        SINGLE, "rotors_identified_none_used",
        id="butadiene_one_rotor_not_delocalised_unused_is_a_single_conformer"),
    pytest.param(
        species("allyl_in_a_ring", ring=True, rotors=counts(2, 1, succeeded=0, failed=2), statmech=NONE_USED),
        SINGLE, "rotors_identified_none_used",
        id="two_rotors_one_delocalised_leaves_one_so_single_conformer"),
    pytest.param(
        species("ion_without_rotors", ring=False, rotors=counts(0, None), statmech=NONE_USED),
        ENSEMBLE, "no_rotor_no_ring",
        id="a_null_delocalised_does_not_matter_when_no_rotor_was_identified"),
    pytest.param(
        species("ion_with_used_rotor", ring=False, rotors=counts(1, None, succeeded=1),
                statmech=used_statmech(used_torsion(delocalised=None))),
        ENSEMBLE, "rotor_used",
        id="a_null_delocalised_does_not_matter_when_a_rotor_was_used"),
    pytest.param(
        species("amide_like", ring=False, rotors=counts(1, 1, succeeded=1),
                statmech=used_statmech(used_torsion(delocalised=True))),
        ENSEMBLE, "rotor_used",
        id="a_used_rotor_counts_as_used_though_delocalised"),
    pytest.param(
        species("amide_plus_methyl", ring=False, rotors=counts(2, 1, succeeded=1, failed=1),
                statmech=used_statmech(used_torsion(delocalised=True))),
        ENSEMBLE, "rotor_used",
        id="a_used_delocalised_torsion_beside_an_unused_non_delocalised_rotor_is_an_ensemble"),
    pytest.param(
        species("amide_by_treatment_only", ring=False, rotors=counts(2, 1, succeeded=1, failed=1),
                statmech={"torsions": [used_torsion(delocalised=True)]}),
        ENSEMBLE, "rotor_used",
        id="a_delocalised_torsion_whose_treatment_alone_says_used_is_used"),
    pytest.param(
        species("used_torsion_flag_missing", ring=False, rotors=counts(2, 1, succeeded=1, failed=1),
                statmech=used_statmech({"treatment": "hindered_rotor", "atom_indices": [1, 2, 3, 4],
                                        "symmetry_number": 3})),
        ENSEMBLE, "rotor_used",
        id="a_used_torsion_with_no_flag_is_still_used"),
]


@pytest.mark.parametrize("record,target,branch", BRANCHES)
def test_the_branch_gets_the_literal_target(record, target, branch):
    decision = decide(record)
    assert decision.refusal is None
    assert decision.target == target
    assert decision.branch == branch


def test_the_allyl_reason_states_the_counts():
    decision = decide(species("allyl", ring=False, rotors=counts(1, 1, failed=1), statmech=NONE_USED))
    assert decision.reason == (
        "ARC identified 1 rotor(s), 1 of them delocalised (internal_rotors.delocalised), leaving 0, and "
        "statmech.arkane_rotors_applied is 0; statmech.arkane_treatment is rrho, so no rotor that is not "
        "delocalised is left, and is_cyclic is false")


def test_the_butadiene_reason_states_the_counts():
    decision = decide(species("butadiene", ring=False, rotors=counts(1, 0, failed=1), statmech=NONE_USED))
    assert decision.reason == (
        "ARC identified 1 rotor(s), none delocalised, and statmech.arkane_rotors_applied is 0; "
        "statmech.arkane_treatment is rrho")


# ---------------------------------------------------------------------------
# a document written before ARC stated delocalised
# ---------------------------------------------------------------------------

def test_a_document_without_the_delocalised_key_is_read_as_before_and_says_so():
    no_key = {"searched": True, "identified": 1, "succeeded": 0, "failed": 1, "not_run": 0}
    decision = decide(species("allyl", ring=False, rotors=no_key, statmech=NONE_USED))
    assert decision.refusal is None
    assert decision.target == SINGLE
    assert decision.branch == "rotors_identified_none_used"
    assert decision.reason == (
        "ARC identified 1 rotor(s), output.yml states no internal_rotors.delocalised so no rotor is excluded, "
        "and statmech.arkane_rotors_applied is 0; statmech.arkane_treatment is rrho")
    assert decision.facts["internal_rotors.delocalised_stated"] is False
    assert decision.facts["internal_rotors.delocalised"] is None
    assert decision.facts["internal_rotors.not_delocalised"] == 1


def test_a_document_without_the_key_and_no_rotor_found_follows_the_ring():
    no_key = {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}
    assert decide(species("m", ring=False, rotors=no_key, statmech=NONE_USED)).target == ENSEMBLE
    assert decide(species("m", ring=True, rotors=no_key, statmech=NONE_USED)).target == SINGLE


# ---------------------------------------------------------------------------
# refusals
# ---------------------------------------------------------------------------

def test_an_ion_with_a_null_delocalised_and_a_rotor_none_used_is_refused():
    record = species("ion", ring=False, rotors=counts(1, None, failed=1), statmech=NONE_USED)
    decision = decide(record)
    assert decision.target is None
    assert decision.refusal == (
        "ARC identified 1 rotor(s) and output.yml states internal_rotors.delocalised as null (an ion, or "
        "resonance structures that could not be generated), so it does not say how many of them are not "
        "delocalised rotors")
    with pytest.raises(ValueError) as caught:
        attach_thermo_target({}, decision, warnings=[], warning_field="thermo")
    assert str(caught.value) == refusal_text("ion", decision.refusal)


@pytest.mark.parametrize("value,shown", [
    pytest.param(2, "2", id="above_identified"),
    pytest.param(-1, "-1", id="negative"),
    pytest.param(1.5, "1.5", id="not_an_integer"),
    pytest.param(True, "True", id="a_bool"),
    pytest.param("1", "'1'", id="a_string"),
])
def test_a_delocalised_that_contradicts_the_identified_count_is_refused(value, shown):
    record = species("x", ring=False, rotors=counts(1, value, failed=1), statmech=NONE_USED)
    decision = decide(record)
    assert decision.target is None
    assert decision.refusal == (
        "output.yml states an internal_rotors.delocalised that contradicts the rotor count "
        f"(internal_rotors.delocalised is {shown}, internal_rotors.identified is 1): it must be a "
        "non-negative integer not above the identified count")


def test_a_contradictory_delocalised_is_refused_even_when_a_rotor_was_used():
    record = species("x", ring=False, rotors=counts(1, 2, succeeded=1),
                     statmech=used_statmech(used_torsion(delocalised=True)))
    assert decide(record).target is None


def test_a_delocalised_without_a_stated_use_is_refused_as_before():
    """Delocalised says which rotors are rotors; it does not say whether Arkane used any."""
    record = species("x", ring=False, rotors=counts(1, 0, failed=1), statmech={"torsions": []})
    decision = decide(record)
    assert decision.target is None
    assert decision.refusal.startswith("ARC identified 1 rotor(s) but output.yml does not state whether")


def test_no_rotor_left_and_a_null_is_cyclic_is_refused():
    record = species("x", ring=None, rotors=counts(1, 1, failed=1), statmech=NONE_USED)
    assert decide(record).refusal == (
        "no rotor that is not delocalised is left but output.yml states no is_cyclic (null or absent), so it "
        "does not say whether the species has a ring")


# ---------------------------------------------------------------------------
# the sidecar
# ---------------------------------------------------------------------------

def test_the_sidecar_records_identified_delocalised_the_remainder_and_the_branch():
    warnings = []
    block = {}
    record = species("allyl", ring=False, rotors=counts(1, 1, failed=1), statmech=NONE_USED)
    attach_thermo_target(block, decide(record), warnings=warnings, warning_field="thermo")
    assert block["thermodynamic_target"] == ENSEMBLE
    (warning,) = warnings
    context = warning["context"]
    assert context["branch"] == "no_rotor_no_ring"
    assert context["internal_rotors.identified"] == 1
    assert context["internal_rotors.delocalised"] == 1
    assert context["internal_rotors.not_delocalised"] == 0
    assert context["internal_rotors.delocalised_stated"] is True


def test_the_delocalised_keys_are_not_read_from_a_document_older_than_1_4():
    record = species("x", ring=False, rotors=counts(1, 1, failed=1), statmech=NONE_USED)
    decision = _decide(record, conformer_key=KEY, schema_1_3=True, schema_1_4=False)
    assert decision.facts["internal_rotors.delocalised_stated"] is False
    assert decision.facts["internal_rotors.delocalised"] is None
