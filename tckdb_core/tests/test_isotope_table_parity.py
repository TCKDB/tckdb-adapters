"""``tckdb_core.isotopes.MOST_ABUNDANT_ISOTOPE`` is a replica of what TCKDB's ``most_common_isotope`` answers.

``tckdb_schemas.chemistry.isotopes`` (tckdb-schemas 0.215) ships the rule, but the package needs RDKit and the core
does not depend on it (``tckdb-schemas[chem]`` is the ARC adapter's dependency), so the core keeps its table of the
elements it can judge and this test compares it with the shipped function wherever RDKit is installed.
"""

from __future__ import annotations

import pytest

from tckdb_core.isotopes import MOST_ABUNDANT_ISOTOPE, smiles_isotope_multiset


@pytest.fixture(scope="module")
def shipped():
    return pytest.importorskip("tckdb_schemas.chemistry.isotopes", reason="needs tckdb-schemas[chem] (RDKit)", exc_type=ImportError)


def test_every_element_of_the_table_has_the_most_common_isotope_tckdb_gives(shipped):
    assert len(MOST_ABUNDANT_ISOTOPE) >= 36
    wrong = {el: (mass, shipped.most_common_isotope(el)) for el, mass in MOST_ABUNDANT_ISOTOPE.items()
             if shipped.most_common_isotope(el) != mass}
    assert wrong == {}


def test_a_declared_standard_isotope_is_dropped_as_tckdb_normalises_it(shipped):
    for element, mass in MOST_ABUNDANT_ISOTOPE.items():
        assert shipped.normalize_isotope(element, mass) is None
        assert smiles_isotope_multiset(f"[{mass}{element}]") == {}
        other = mass + 1
        if shipped.isotope_mass(element, other) is not None:
            assert shipped.normalize_isotope(element, other) == other
            assert smiles_isotope_multiset(f"[{other}{element}]") == {(element, other): 1}
