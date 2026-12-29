"""Check an upgraded or completed ``output.yml`` against ARC's schema, without importing ARC.

ARC's ``output.yml`` schema describes the documents an ARC run writes. A document :mod:`tckdb_arc.output_upgrade`
upgraded from schema 1.3 differs from those in two ways, and only in these:

* its header states ``upgraded_from: "1.3"``, which :mod:`tckdb_arc.evidence` reads to accept the 1.3 sidecar;
* four values a run always states can be ``null``, because neither the 1.3 document nor ``restart.yml`` records them:
  the source of a stated ``statmech.optical_isomers`` or ``statmech.external_symmetry``, a reaction's
  ``ts_adapter_failures`` and its ``identity_reaction``.

:func:`validate_document` allows these in a document that states ``upgraded_from: "1.3"``, and nothing in any other.
"""

import copy

from jsonschema import Draft202012Validator

SOURCE_SCHEMA_VERSION = '1.3'
TARGET_SCHEMA_VERSION = '1.4'
UPGRADE_MARKER = 'upgraded_from'

#: The ``statmech`` values whose source is null in an upgraded document, with a source a run states.
UNRECORDED_SOURCES = {'optical_isomers': 'derived', 'external_symmetry': 'derived'}
#: The reaction values that are null in an upgraded document when unrecorded, with a value a run states.
UNRECORDED_REACTION_VALUES = {'ts_adapter_failures': [], 'identity_reaction': False}


class OutputUpgradeError(Exception):
    """The document cannot be upgraded; nothing was written."""


def validate_document(document: dict, schema: dict) -> None:
    """
    Validate a document against ARC's ``output.yml`` JSON schema, with the allowance for an upgraded document.

    Args:
        document (dict): The document. It is not changed.
        schema (dict): ARC's schema, which may or may not define ``upgraded_from``.

    Raises:
        OutputUpgradeError: If the document does not satisfy the schema, listing every violation.
    """
    errors = sorted({f'{"/".join(str(part) for part in error.absolute_path) or "<root>"}: {error.message}'
                     for error in Draft202012Validator(schema).iter_errors(_as_a_run_states_it(document, schema))})
    if errors:
        raise OutputUpgradeError('The upgraded document does not satisfy the output.yml schema:\n'
                                 + '\n'.join(f'  {error}' for error in errors))


def _as_a_run_states_it(document: dict, schema: dict) -> dict:
    """
    The document to validate in place of ``document``: a copy in which what only an upgraded document may hold is
    replaced by what a run writes there. Without the marker ``upgraded_from: "1.3"`` no value is replaced.

    A schema that defines ``upgraded_from`` requires it, null in a document a run writes, so the copy states it null
    for such a schema when the document holds no marker or the allowed one.
    """
    stated = copy.deepcopy(document)
    if stated.get(UPGRADE_MARKER) == SOURCE_SCHEMA_VERSION:
        del stated[UPGRADE_MARKER]
        for record in _records(stated, 'species') + _records(stated, 'transition_states'):
            statmech = record.get('statmech')
            if isinstance(statmech, dict):
                for key, source in UNRECORDED_SOURCES.items():
                    if statmech.get(key) is not None:
                        _replace_null(statmech, f'{key}_source', source)
        for record in _records(stated, 'reactions'):
            for key, value in UNRECORDED_REACTION_VALUES.items():
                _replace_null(record, key, value)
    if UPGRADE_MARKER in schema.get('properties', dict()):
        stated.setdefault(UPGRADE_MARKER, None)
    return stated


def _records(document: dict, key: str) -> list:
    """The records of a list of the document that are mappings; none when it is not a list."""
    records = document.get(key)
    return [record for record in records if isinstance(record, dict)] if isinstance(records, list) else list()


def _replace_null(holder: dict, key: str, value) -> None:
    """Set ``key`` to ``value`` if ``holder`` states it as null; an absent key stays absent."""
    if key in holder and holder[key] is None:
        holder[key] = copy.copy(value)
