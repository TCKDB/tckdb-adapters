"""Pytest configuration for the tckdb_core test suite.

Puts the tests directory on ``sys.path`` so helper imports
resolve regardless of the invocation cwd, and registers the contract hook's marker.

Most of the artifact tests write a few bytes of placeholder text into a ``.log`` file: they test batching, keys,
budgets and sidecars, not TCKDB's banner check. ``_every_log_is_recognised`` makes the check pass for them. A test
that is about the check itself (``test_output_log_signature.py``) is marked ``real_signature`` and runs
TCKDB's own function.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

from tckdb_core.testing.contract_hook import register_markers  # noqa: E402


def pytest_configure(config):
    register_markers(config)
    config.addinivalue_line(
        "markers", "real_signature: run TCKDB's own output_log signature check instead of accepting every log")


@pytest.fixture(autouse=True)
def _every_log_is_recognised(request, monkeypatch):
    if request.node.get_closest_marker("real_signature"):
        return
    from tckdb_core import artifact_signature, uploader

    monkeypatch.setattr(artifact_signature, "output_log_program", lambda content: "gaussian")
    monkeypatch.setattr(uploader, "output_log_program", lambda content: "gaussian")
