"""The reaction-family fields of a reaction block, stated per name.

TCKDB lists the reaction families it knows (``tckdb_schemas.reaction_family``, served at
``GET /api/v1/scientific/meta/reaction-families``). A name the list holds, once case, spaces,
hyphens, underscores and full-width letters are ignored, is accepted; it is sent as the listed spelling. Any other name
is depositor text: it needs ``reaction_family_source_note``, and a name close to a listed one is
refused with ``reaction_family_near_match`` unless ``reaction_family_not_listed`` is ``true``.

That flag is a person's deliberate way out for a genuinely new family; it skips the near-match
check, so an adapter that sets it for every unlisted name would pass a misspelt name through.

:func:`classify_reaction_family` sorts a name the way TCKDB's own check does: listed, a near match
(TCKDB's suggestion function returns at least one name, the criterion of the refusal), or listed
nowhere and near nothing. :func:`reaction_family_fields` returns the fields for one name: a listed
name as its listed spelling, a name near nothing with the flag and its note, and nothing for a near match
(no name, no note, no flag). It reports nothing itself: a producer classifies first and reports the omission. The list is the one ``tckdb-schemas`` ships;
it is not copied here.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Any

from tckdb_schemas.reaction_family import find_canonical_reaction_family, suggest_reaction_families

__all__ = [
    "ReactionFamilyKind",
    "ReactionFamilyStatus",
    "classify_reaction_family",
    "is_listed_reaction_family",
    "reaction_family_fields",
    "suggested_reaction_families",
]


class ReactionFamilyKind(enum.Enum):
    """How TCKDB reads a reaction-family name."""

    ABSENT = "absent"  # no name (``None``, blank or not a string)
    LISTED = "listed"  # on TCKDB's list after its own normalisation
    NEAR_MATCH = "near_match"  # not listed, and TCKDB's suggestion function returns names
    NOT_LISTED = "not_listed"  # not listed and close to nothing


@dataclass(frozen=True)
class ReactionFamilyStatus:
    """The kind of a name; for a listed name its canonical (listed) spelling, for a near match the listed
    names TCKDB suggests (best first)."""

    kind: ReactionFamilyKind
    suggestions: tuple[str, ...] = ()
    canonical: str | None = None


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


def classify_reaction_family(name: Any) -> ReactionFamilyStatus:
    """Sort ``name`` as TCKDB does: absent, listed, a near match, or listed nowhere and near nothing.

    A near match is a name that is not listed and for which ``suggest_reaction_families`` returns
    at least one name, the same test ``reaction_family_near_match`` is raised on.
    """
    text = _text(name)
    if text is None:
        return ReactionFamilyStatus(ReactionFamilyKind.ABSENT)
    canonical = find_canonical_reaction_family(text)
    if canonical is not None:
        return ReactionFamilyStatus(ReactionFamilyKind.LISTED, canonical=canonical)
    suggestions = tuple(suggest_reaction_families(text))
    if suggestions:
        return ReactionFamilyStatus(ReactionFamilyKind.NEAR_MATCH, suggestions)
    return ReactionFamilyStatus(ReactionFamilyKind.NOT_LISTED)


def reaction_family_fields(family: Any, source_note: Any = None) -> dict[str, Any]:
    """The ``reaction_family`` fields of a reaction block for ``family``; empty when it states none.

    A listed name is sent as its listed spelling (a variant in case, spaces, hyphens or underscores
    that TCKDB reads as listed becomes the listed name), with the note when one is given. A name that is not listed and
    near nothing is sent with ``reaction_family_not_listed: true`` and its note. A near match
    states no field at all (a flag would skip the check meant to catch the misspelling, and no flag
    is a refusal); :func:`classify_reaction_family` says which names those are. This function does not
    report the omission: the caller classifies the name first and reports a near match (the ARC adapter
    emits ``reaction_family_near_match_omitted``). The flag is never set for a listed name or a near match.

    :raises ValueError: ``family`` is not listed and no ``source_note`` says where it came from
        (TCKDB refuses depositor text without one).
    """
    name = _text(family)
    status = classify_reaction_family(name)
    if status.kind in (ReactionFamilyKind.ABSENT, ReactionFamilyKind.NEAR_MATCH):
        return {}
    fields: dict[str, Any] = {"reaction_family": status.canonical or name}
    note = _text(source_note)
    if status.kind is ReactionFamilyKind.LISTED:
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
