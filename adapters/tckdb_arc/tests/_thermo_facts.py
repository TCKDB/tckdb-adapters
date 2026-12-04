"""Output 1.4 rotor and ring facts for test records that are given a thermo block by the test itself."""


def state_no_ring_no_rotor(record):
    """State on ``record`` that ARC searched its graph and found no ring and no rotor, and return it.

    The thermodynamic target of such a species is ``equilibrium_ensemble`` (see ``thermo_target``).
    """
    record["is_cyclic"] = False
    record["internal_rotors"] = {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}
    return record


#: How the refusal of a species whose document states no ``internal_rotors`` begins.
MISSING_ROTOR_FACTS = "output.yml states no internal_rotors"


def pre_1_4_target_stand_in(real):
    """A ``decide_thermo_target`` that decides what an older document cannot, and nothing else.

    A call for a document older than 1.4 (``schema_1_4`` false) whose refusal is the missing rotor facts
    becomes an ``equilibrium_ensemble`` decision; every other call, a 1.4 document's included, gets
    ``real``'s decision, a refusal for another reason included.
    """
    from tckdb_arc.thermo_target import ThermoTargetDecision

    def decide(species_record, **kwargs):
        decision = real(species_record, **kwargs)
        if (decision.target is None and not kwargs["schema_1_4"]
                and decision.refusal.startswith(MISSING_ROTOR_FACTS)):
            return ThermoTargetDecision(
                label=decision.label, facts=decision.facts,
                target={"kind": "equilibrium_ensemble"}, branch="test_stand_in",
                reason="stand-in for a target an older document cannot state")
        return decision

    return decide
