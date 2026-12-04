"""Output 1.4 rotor and ring facts for test records that are given a thermo block by the test itself."""


def state_no_ring_no_rotor(record):
    """State on ``record`` that ARC searched its graph and found no ring and no rotor, and return it.

    The thermodynamic target of such a species is ``equilibrium_ensemble`` (see ``thermo_target``).
    """
    record["is_cyclic"] = False
    record["internal_rotors"] = {"searched": True, "identified": 0, "succeeded": 0, "failed": 0, "not_run": 0}
    return record
