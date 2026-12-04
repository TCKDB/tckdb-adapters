"""The reaction-family fields of a reaction block, stated per name.

TCKDB lists the reaction families it knows (``tckdb_schemas.reaction_family``, served at
``GET /api/v1/scientific/meta/reaction-families``). A name the list holds, once case, spaces,
hyphens, underscores and full-width letters are ignored, is accepted as it stands. Any other name
is depositor text: it needs ``reaction_family_source_note``, and a name close to a listed one is
refused with ``reaction_family_near_match`` unless ``reaction_family_not_listed`` is ``true``.

:func:`reaction_family_fields` returns the fields for one name and sets the flag only for a name
absent from the list. The list is the one ``tckdb-schemas`` ships; it is not copied here.
"""

from __future__ import annotations

from typing import Any

from tckdb_schemas.reaction_family import find_canonical_reaction_family, suggest_reaction_families

__all__ = ["is_listed_reaction_family", "reaction_family_fields", "suggested_reaction_families"]


def _text(value: Any) -> str | None:
    """The stripped text of ``value``, or ``None`` when it is not a string or is blank."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def is_listed_reaction_family(name: Any) -> bool:
    """Whether TCKDB's list of reaction families holds ``name`` (after its own normalisation)."""
    text = _text(name)
    return text is not None and find_canonical_reaction_family(text) is not None


def suggested_reaction_families(name: Any) -> list[str]:
    """The listed names TCKDB would suggest for ``name``: empty for a listed name or one close to none."""
    text = _text(name)
    return [] if text is None else suggest_reaction_families(text)


def reaction_family_fields(family: Any, source_note: Any = None) -> dict[str, Any]:
    """The ``reaction_family`` fields of a reaction block for ``family``; empty when it states none.

    A listed name is sent as given, with the note when one is given. A name absent from the list
    is sent with ``reaction_family_not_listed: true`` and its note; the flag is never set for a
    listed name.

    :raises ValueError: ``family`` is not listed and no ``source_note`` says where it came from
        (TCKDB refuses depositor text without one).
    """
    name = _text(family)
    if name is None:
        return {}
    fields: dict[str, Any] = {"reaction_family": name}
    note = _text(source_note)
    if is_listed_reaction_family(name):
        if note is not None:
            fields["reaction_family_source_note"] = note
        return fields
    if note is None:
        raise ValueError(
            f"reaction family {name!r} is not one of TCKDB's listed families, so it needs a source note"
        )
    fields["reaction_family_source_note"] = note
    fields["reaction_family_not_listed"] = True
    return fields
