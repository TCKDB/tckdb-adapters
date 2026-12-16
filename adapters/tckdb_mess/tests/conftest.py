"""Pytest configuration for the tckdb_mess test suite.

Provides the path of the sanitised fixtures and checks every request the bundle builder returns with the route's
published pydantic model and the producer contract's JSON Schema
(:func:`tckdb_core.testing.contract.assert_request_is_accepted`, the check
:mod:`tckdb_core.testing.contract_hook` applies to the ARC adapter's builders). The builder here is a function, not a
method of an uploader class, so the check wraps :func:`tckdb_mess.bundle.build_barrierless_request` instead of
patching a class; the effect is the same: a test cannot build a payload TCKDB's contract refuses and go unnoticed.
"""

from pathlib import Path

import pytest

from tckdb_core.testing.contract import assert_request_is_accepted
from tckdb_core.testing.contract_hook import register_markers
from tckdb_core.constants import COMPUTED_REACTION_ENDPOINT
from tckdb_core.validation import ROUTE_SCHEMAS

FIXTURES = Path(__file__).resolve().parent / "fixtures"
_ROUTE = ROUTE_SCHEMAS[COMPUTED_REACTION_ENDPOINT]


def pytest_configure(config):
    register_markers(config)


@pytest.fixture(scope="session")
def fx() -> Path:
    return FIXTURES


@pytest.fixture(autouse=True)
def _contract_checks_every_built_payload(monkeypatch):
    from tckdb_mess import bundle

    build = bundle.build_barrierless_request

    def checked(*args, **kwargs):
        built = build(*args, **kwargs)
        assert_request_is_accepted(built.payload, _ROUTE)
        return built

    monkeypatch.setattr(bundle, "build_barrierless_request", checked)
    yield
