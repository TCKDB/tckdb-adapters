"""``exporter._HYDROGEN_ISOTOPE_SYMBOLS`` mirrors ``HYDROGEN_ISOTOPE_SYMBOLS`` of TCKDB's isotopes module.

tckdb-schemas 0.215 ships that module (``tckdb_schemas.chemistry.isotopes``), but the package needs RDKit and this
adapter does not depend on it, so the two-entry table stays here and is compared with the shipped one wherever RDKit
is installed. The qcschema job of the pull-request CI has no RDKit, so the test always skips there; it runs in the
drift workflow, which installs all four packages into one environment (RDKit comes with tckdb-arc), and locally where
RDKit is installed.
"""

from __future__ import annotations

import pytest

from tckdb_qcschema import exporter


def test_the_nuclide_symbols_are_the_ones_tckdb_names():
    shipped = pytest.importorskip("tckdb_schemas.chemistry.isotopes", reason="needs tckdb-schemas[chem] (RDKit)", exc_type=ImportError)
    assert exporter._HYDROGEN_ISOTOPE_SYMBOLS == shipped.HYDROGEN_ISOTOPE_SYMBOLS
    for symbol, mass_number in exporter._HYDROGEN_ISOTOPE_SYMBOLS.items():
        assert shipped.implied_isotope_mass_number(symbol) == mass_number
    assert shipped.implied_isotope_mass_number("H") is None
