"""Pin the tckdb-schemas contract this suite runs against.

The assertions are :mod:`tckdb_core.testing.contract_pin`. Part 1 of this package posts to no route (it only
reads files), so ``assert_routes_have_shipped_schemas``, which demands a non-empty set of endpoints, is not
called: it joins this file with the upload step, when there is an endpoint to name.
"""

from pathlib import Path

from tckdb_core.testing import contract_pin

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_installed_tckdb_schemas_is_the_targeted_line():
    contract_pin.assert_installed_schemas_is_the_targeted_line()


def test_pyproject_bounds_tckdb_schemas_to_the_targeted_line():
    contract_pin.assert_pyproject_bounds_schemas_to_the_targeted_line(PYPROJECT)


def test_contract_document_is_the_installed_version():
    contract_pin.assert_contract_document_is_the_installed_version()
