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


def _files_under(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() or p.is_dir()}


@pytest.fixture(autouse=True)
def _a_test_leaves_the_fixtures_as_it_found_them():
    """Nothing a test runs may write into the shared fixtures: a run whose ``payload_dir`` is unset writes
    ``tckdb_payloads/`` beside the deposit map it was given, so a test that uses a fixture map passes a ``payload_dir``
    under ``tmp_path`` (or copies the fixtures first). Checked after every test, so the one that wrote is named."""
    before = _files_under(FIXTURES)
    yield
    after = _files_under(FIXTURES)
    if after != before:
        written = sorted(after - before)
        for name in written:  # leave the tree as it was, so one offender is not reported by every later test
            target = FIXTURES / name
            if target.is_file():
                target.unlink()
        for name in sorted(written, reverse=True):
            target = FIXTURES / name
            if target.is_dir():
                target.rmdir()
        pytest.fail(f"the test wrote under tests/fixtures: {written}; give the run a payload_dir under tmp_path", pytrace=False)
