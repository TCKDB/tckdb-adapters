"""Pytest configuration for the tckdb_mess test suite.

Part 1 of this package reads files and builds no upload request, so there is no builder for the contract
hook (:mod:`tckdb_core.testing.contract_hook`) to check; the hook is registered here when the upload step
arrives. What this file provides is the path of the sanitised fixtures.
"""

from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def fx() -> Path:
    return FIXTURES
