"""The SMILES text TCKDB refuses before RDKit reads it, copied from TCKDB.

RDKit drops text it cannot read (a non-ASCII character, anything after whitespace), wraps an out-of-range isotope,
charge or hydrogen count, and reads ``*`` and ``~`` as query features. None of that names a species, so TCKDB
refuses such text (``species_smiles_invalid``) before it computes anything from it. This module is the one copy of
that rule in this package: :mod:`tckdb_chemkin.identity` runs it on every SMILES a structure source states, and
:mod:`tckdb_chemkin.identity_key` runs it before it computes a species identity key, so a drawing TCKDB refuses
has no key. It mirrors ``tckdb_schemas.species_smiles`` of the TCKDB commit named in ``identity_key.TCKDB_COMMIT``
with its default flags (no wildcard, no label); the pinned ``tckdb-schemas`` does not ship that module yet, so it
is copied, not imported. ``tests/test_identity_key.py`` compares it with the backend's own check.

The module needs no RDKit: :func:`check_no_wildcard_atom` only asks a parsed molecule for its atoms.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

#: The SMILES symbols RDKit gives a species meaning (mirrors ``_ALPHABET``).
_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789[]()=#$:/\\.+-@%*<>")
#: No nuclide has a mass number above 300, and three digits cannot reach RDKit's 16-bit wrap.
_MAX_ISOTOPE_DIGITS = 3
#: No atom loses more electrons than its atomic number (118 at most).
_MAX_CHARGE = 118
#: A bracket atom holds at most a few hydrogens; three digits reach RDKit's 8-bit wrap.
_MAX_HYDROGEN_COUNT = 99
_HYDROGENS = re.compile(r"H(\d+)")
_ATOMIC_NUMBER_ZERO = re.compile(r"#0+(?!\d)")

#: What each problem is called in a report.
_REASONS = {
    "whitespace": "whitespace inside the SMILES",
    "outside_alphabet": "a character outside the SMILES alphabet",
    "wildcard_atom": "a wildcard atom",
    "isotope_out_of_range": "an isotope of more than three digits",
    "charge_out_of_range": "a charge beyond 118",
    "hydrogen_count_out_of_range": "a hydrogen count above 99",
}


class SpeciesSmilesError(ValueError):
    """SMILES text that cannot name a species.

    :ivar problem: ``whitespace``, ``outside_alphabet``, ``wildcard_atom``, ``isotope_out_of_range``,
        ``charge_out_of_range`` or ``hydrogen_count_out_of_range``.
    :ivar position: A 0-based index into the text (0 for a wildcard atom found in a parsed molecule).
    """

    def __init__(self, problem: str, position: int) -> None:
        self.problem = problem
        self.position = position
        super().__init__(f"{_REASONS[problem]} at position {position}")


def _bracket_bodies(value: str) -> Iterator[tuple[int, str]]:
    """Yield ``(offset, body)`` for each ``[...]`` atom in one left-to-right pass (mirrors ``_bracket_bodies``)."""
    position = 0
    while (opening := value.find("[", position)) >= 0:
        closing = value.find("]", opening + 1)
        if closing < 0:
            return
        yield opening + 1, value[opening + 1 : closing]
        position = closing + 1


def _written_charge(body: str) -> tuple[int, int] | None:
    """``(magnitude, offset)`` of the charge closing a bracket body (mirrors ``_written_charge``)."""
    head, colon, atom_class = body.rpartition(":")
    if colon and atom_class.isdigit():
        body = head
    end = len(body)
    digits = end
    while digits and body[digits - 1].isdigit():
        digits -= 1
    if digits < end:
        if digits and body[digits - 1] in "+-":
            return int(body[digits:]), digits - 1
        return None
    signs = end
    while signs and body[signs - 1] in "+-":
        signs -= 1
    return (end - signs, signs) if signs < end else None


def check_species_smiles(text: str) -> str:
    """Return ``text``, or raise :class:`SpeciesSmilesError` when TCKDB refuses it before RDKit reads it.

    Mirrors ``check_species_smiles`` of ``tckdb_schemas.species_smiles`` with its default flags: whitespace, a
    character outside the SMILES alphabet, a wildcard (``*`` or atomic number 0), an isotope of more than three
    digits, more than 99 hydrogens and a charge above 118 in magnitude.
    """
    for index, char in enumerate(text):
        if char.isspace():
            raise SpeciesSmilesError("whitespace", index)
        if char == "*":
            raise SpeciesSmilesError("wildcard_atom", index)
        if char not in _ALPHABET:
            raise SpeciesSmilesError("outside_alphabet", index)
    for start, body in _bracket_bodies(text):
        digits = len(body) - len(body.lstrip("0123456789"))
        if digits > _MAX_ISOTOPE_DIGITS:
            raise SpeciesSmilesError("isotope_out_of_range", start)
        zero = _ATOMIC_NUMBER_ZERO.search(body)
        if zero:
            raise SpeciesSmilesError("wildcard_atom", start + zero.start())
        for hydrogens in _HYDROGENS.finditer(body):
            if int(hydrogens.group(1)) > _MAX_HYDROGEN_COUNT:
                raise SpeciesSmilesError("hydrogen_count_out_of_range", start + hydrogens.start(1))
        charge = _written_charge(body)
        if charge and charge[0] > _MAX_CHARGE:
            raise SpeciesSmilesError("charge_out_of_range", start + charge[1])
    return text


def check_no_wildcard_atom(mol: object) -> None:
    """Refuse a parsed molecule holding an atom of atomic number 0, whatever spelling made it.

    Mirrors ``check_no_wildcard_atom`` of ``tckdb_schemas.species_smiles``. ``position`` is 0: the parsed molecule
    does not locate the text. The text check catches every spelling of a wildcard RDKit reads today; this one is the
    backstop for a spelling it does not know.
    """
    if any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms()):  # type: ignore[attr-defined]
        raise SpeciesSmilesError("wildcard_atom", 0)
