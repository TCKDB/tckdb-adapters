"""The adapter surface agrees with TCKDB's shipped ``classify_method`` and the backend's dispatching one."""

import pytest

from tckdb_schemas.method_families import CLASSIFICATION, classify_method

from tckdb_core.method_families import Family, method_family
from tckdb_core.testing.backend_import import backend_method_families

NAMED = ["b3lyp", "b2plyp", "g4", "cbs-qb3", "ccsd(t)-f12/ri", "dlpno-ccsd(t)-f12", "ccsd(t)-f12a",
         "mp2-f12", "caspt2", "mrci+q"]
ARC_SPELLINGS = ["dlpno-ccsd(t)-f12", "ccsd(t)-f12", "ccsd(t)", "mp2", "b3lyp", "wb97xd", "wb97x-d3", "m062x",
                 "b2plyp", "cbs-qb3", "g4", "g3", "hf", "casscf", "caspt2", "nevpt2", "mrci+q", "ccsd(t)-f12/ri"]
VARIANTS = ["HF", " Hf ", "B3LYP-D3BJ", "wB97X-D", "M06-2X", "m06-2x-d3zero", "UHF", "ub3lyp", "uccsd(t)",
            "ro-b3lyp", "b97-d3", "b97-d3bj", "b97d3", "CBSQB3", "G4(MP2)", "g3(mp2)b3", "xyg3", "hf-3c", "ci",
            "casscf(2,2)", "", "   ", "unknownmethod", "pm6", "gfn2-xtb", "uff", "dsd-blyp-d3bj", "ωb97x-d"]
CORPUS = sorted(set(CLASSIFICATION) | set(NAMED) | set(ARC_SPELLINGS) | set(VARIANTS))


def test_the_corpus_is_large():
    assert len(CORPUS) >= 60


def test_a_blank_or_missing_method_is_unclassified():
    assert method_family(None) is Family.unclassified
    assert method_family("  ") is Family.unclassified


@pytest.mark.parametrize("name,family", [
    ("dlpno-ccsd(t)-f12", Family.wavefunction), ("ccsd(t)-f12a", Family.wavefunction),
    ("mp2-f12", Family.wavefunction), ("caspt2", Family.multireference), ("mrci+q", Family.multireference),
    ("b3lyp", Family.dft), ("b2plyp", Family.dft), ("g4", Family.composite), ("cbs-qb3", Family.composite),
    ("ccsd(t)-f12/ri", Family.unclassified)])
def test_the_families_the_exemption_turns_on(name, family):
    assert method_family(name) is family


def test_families_match_the_shipped_classifier_over_a_corpus():
    for name in CORPUS:
        assert method_family(name) is classify_method(name).family, name


def test_families_match_the_backend_over_a_corpus():
    # The backend's classify_method still dispatches through its version registry over the shipped table.
    backend = backend_method_families()
    for name in CORPUS:
        assert method_family(name).value == backend.classify_method(name).family.value, name


# ------------------------------------------------------------------------------------------------ the spin prefix

from tckdb_core.method_families import (  # noqa: E402
    BACKEND_NOT_SPIN_PREFIXED,
    BACKEND_SPIN_PREFIXES,
    spin_prefix_in_doubt,
    strip_spin_prefix,
)
from tckdb_core.testing.backend_import import backend_method_keys  # noqa: E402


@pytest.mark.parametrize("name,stripped", [
    ("ub3lyp", "b3lyp"), ("rb3lyp", "b3lyp"), ("b3lyp", "b3lyp"), ("uhf", "hf"), ("rhf", "hf"), ("rohf", "hf"),
    ("hf", "hf"), ("ub2plypd3", "b2plypd3"), ("uwb97xd", "wb97xd"), ("UB3LYP", "b3lyp"), (" ump2 ", "mp2"),
    ("uccsd(t)", "ccsd(t)"), ("rpbe", "rpbe"), ("r2scan", "r2scan"), ("rscan", "rscan"), ("revpbe", "revpbe"),
    ("uff", "uff"), ("qwertyzz", "qwertyzz"), ("uqwerty", "uqwerty")])
def test_the_spin_prefix_is_read_through_as_tckdb_reads_it(name, stripped):
    assert strip_spin_prefix(name) == stripped


@pytest.mark.parametrize("name,doubt", [("uqwerty", True), ("rqwerty", True), ("qwertyzz", False), ("ub3lyp", False),
                                        ("rpbe", False), ("uff", False), ("b3lyp", False)])
def test_a_prefix_is_in_doubt_only_for_an_unknown_name_that_starts_like_one(name, doubt):
    assert spin_prefix_in_doubt(name) is doubt


def test_the_replica_constants_match_the_backend_source():
    _, constants = backend_method_keys()
    assert tuple(constants["_SPIN_PREFIXES"]) == BACKEND_SPIN_PREFIXES
    assert frozenset(constants["_NOT_SPIN_PREFIXED"]) == BACKEND_NOT_SPIN_PREFIXED


def test_the_spin_prefix_rule_matches_the_backends_method_keys_over_a_corpus():
    """Run the backend's own ``_method_keys``: it adds a spelling that is the name minus a spin prefix exactly when
    the replica strips one, and that spelling is the replica's answer."""
    method_keys, _ = backend_method_keys()
    from tckdb_schemas.method_names import method_identity_key

    extra = ["rohf", "rhf", "uhf", "rpbe", "r2scan", "ub2plypd3", "uwb97xd", "uqwerty", "ro-b3lyp", "revpbe", "uff",
             "um06-2x", "rm06-2x", "rwb97x-d", "uwb97x-d", "um062x", "ub3lyp-d3", "ropbe", "uPBE1PBE", "ump2", "ccsd(t)"]
    for name in CORPUS + extra:
        if not name.strip():
            continue
        written = name.strip().lower()
        key = method_identity_key(written)
        keys = method_keys(name)
        own = {key, method_identity_key(written)}
        # The spelling the backend adds for a prefix is the identity key of the name minus that prefix.
        read_through = {method_identity_key(key[len(prefix):]) for prefix in BACKEND_SPIN_PREFIXES
                        if key.startswith(prefix)} & (keys - own)
        mine = strip_spin_prefix(name)
        assert bool(read_through) == (mine != written), (name, keys, mine)
        if read_through:
            assert method_identity_key(mine) in read_through, (name, keys, mine)
