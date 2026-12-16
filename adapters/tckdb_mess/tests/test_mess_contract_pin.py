"""Pin the tckdb-schemas contract this suite runs against.

The assertions are :mod:`tckdb_core.testing.contract_pin`. The package posts to one route, the computed-reaction
upload.
"""

from pathlib import Path

from tckdb_core.constants import COMPUTED_REACTION_ENDPOINT
from tckdb_core.testing import contract_pin

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_installed_tckdb_schemas_is_the_targeted_line():
    contract_pin.assert_installed_schemas_is_the_targeted_line()


def test_pyproject_bounds_tckdb_schemas_to_the_targeted_line():
    contract_pin.assert_pyproject_bounds_schemas_to_the_targeted_line(PYPROJECT)


def test_contract_document_is_the_installed_version():
    contract_pin.assert_contract_document_is_the_installed_version()


def test_every_route_has_a_shipped_schema():
    contract_pin.assert_routes_have_shipped_schemas({COMPUTED_REACTION_ENDPOINT})
