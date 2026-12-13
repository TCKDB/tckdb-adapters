"""``REQUIRED_LOG_ROLES`` is the set of link roles TCKDB's evidence basis checks for an output log.

TCKDB decides which calculations a thermo, statmech or kinetics record must back with an output log to reach
``calculations_with_outputs``, in SQL (``backend/app/services/evidence_basis.py``); the adapter keeps a replica of
the roles (``tckdb_arc.artifact_plan``). The replica is compared with the backend's source, read with ``ast`` (the
module imports sqlalchemy, so it is never imported). Set ``TCKDB_BACKEND_PATH`` to a backend directory; the test
skips without it and fails when ``TCKDB_REQUIRE_BACKEND=1`` (CI).
"""

import pytest

from tckdb_arc.artifact_plan import REQUIRED_LOG_ROLES
from tckdb_core.testing.backend_import import backend_evidence_basis_roles


def test_the_required_roles_are_the_backends():
    roles, _ = backend_evidence_basis_roles()
    assert roles == set(REQUIRED_LOG_ROLES), (
        f"TCKDB's evidence basis checks {sorted(roles)} for an output log; artifact_plan.REQUIRED_LOG_ROLES is "
        f"{sorted(REQUIRED_LOG_ROLES)}")


def test_only_an_output_log_counts_toward_the_basis():
    _, kinds = backend_evidence_basis_roles()
    assert kinds == {"output_log"}


def test_the_reader_takes_equality_and_in_lists_and_not_the_not_equal_operator(tmp_path, monkeypatch):
    app = tmp_path / "app" / "services"
    app.mkdir(parents=True)
    (app / "evidence_basis.py").write_text(
        '_SPECIES_PRODUCT_SQL = """\n'
        "SELECT bool_or(l.role <> 'imported'), l.role IN ('sp', 'composite'), l.role = 'freq' FROM t\n"
        '"""\n'
        '_KINETICS_SQL = """\n'
        "SELECT l.role = 'ts_energy' AND l.type IN ('sp'), l.role  IN  ('reactant_energy') FROM {t}\n"
        '""".format(t=1)\n'
        "BASIS_ARTIFACT_KINDS = frozenset({ArtifactKind.output_log})\n")
    monkeypatch.setenv("TCKDB_BACKEND_PATH", str(tmp_path))
    roles, kinds = backend_evidence_basis_roles()
    assert roles == {"sp", "composite", "freq", "ts_energy", "reactant_energy"}
    assert kinds == {"output_log"}


def test_a_backend_that_moved_the_statement_fails_instead_of_passing_empty(tmp_path, monkeypatch):
    app = tmp_path / "app" / "services"
    app.mkdir(parents=True)
    (app / "evidence_basis.py").write_text("BASIS_ARTIFACT_KINDS = frozenset()\n")
    monkeypatch.setenv("TCKDB_BACKEND_PATH", str(tmp_path))
    with pytest.raises(AssertionError, match="no longer assigns"):
        backend_evidence_basis_roles()


def test_the_test_skips_without_a_backend_and_fails_when_one_is_required(monkeypatch):
    monkeypatch.delenv("TCKDB_BACKEND_PATH", raising=False)
    monkeypatch.setenv("TCKDB_REQUIRE_BACKEND", "1")
    with pytest.raises(pytest.fail.Exception):
        backend_evidence_basis_roles()
    monkeypatch.delenv("TCKDB_REQUIRE_BACKEND")
    with pytest.raises(pytest.skip.Exception):
        backend_evidence_basis_roles()
