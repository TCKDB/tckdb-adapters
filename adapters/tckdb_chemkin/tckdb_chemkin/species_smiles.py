"""The SMILES text TCKDB refuses before RDKit reads it, as ``tckdb_schemas.species_smiles`` decides it.

RDKit drops text it cannot read (a non-ASCII character, anything after whitespace), wraps an out-of-range isotope,
charge or hydrogen count, and reads ``*`` and ``~`` as query features. None of that names a species, so TCKDB
refuses such text (``species_smiles_invalid``) before it computes anything from it. This module asks
``tckdb_schemas.species_smiles`` (default flags: no wildcard, no label) and reports its refusal as a
:class:`SpeciesSmilesError`, which is the form this package's callers and messages use.
:mod:`tckdb_chemkin.identity` runs it on every SMILES a structure source states. The rule itself is not copied:
``tests/test_identity_key.py`` compares the problems and positions this module reports with the shipped module's. (The
species identity key, ``tckdb_schemas.chemistry.species_identity.identity_key_of_smiles``, runs the same text check
before it reads the SMILES, so a drawing TCKDB refuses has no key.)

The module needs no RDKit: :func:`check_no_wildcard_atom` only asks a parsed molecule for its atoms.
"""

from __future__ import annotations

from tckdb_schemas.coded_error import CodedValidationError
from tckdb_schemas.species_smiles import check_no_wildcard_atom as _check_no_wildcard_atom
from tckdb_schemas.species_smiles import check_species_smiles as _check_species_smiles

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

    A problem name that ``tckdb_schemas`` adds later and this table does not list is reported by its own name.
    """

    def __init__(self, problem: str, position: int) -> None:
        self.problem = problem
        self.position = position
        reason = _REASONS.get(problem) or problem.replace("_", " ").encode("ascii", "replace").decode("ascii")
        super().__init__(f"{reason} at position {position}")


def _translated(exc: CodedValidationError) -> SpeciesSmilesError:
    """The :class:`SpeciesSmilesError` for a refusal of ``tckdb_schemas.species_smiles``."""
    return SpeciesSmilesError(exc.context["problem"], exc.context["position"])


def check_species_smiles(text: str) -> str:
    """Return ``text``, or raise :class:`SpeciesSmilesError` when TCKDB refuses it before RDKit reads it.

    Asks ``check_species_smiles`` of ``tckdb_schemas.species_smiles`` with its default flags: whitespace, a
    character outside the SMILES alphabet, a wildcard (``*`` or atomic number 0), an isotope of more than three
    digits, more than 99 hydrogens and a charge above 118 in magnitude.
    """
    try:
        return _check_species_smiles(text)
    except CodedValidationError as exc:
        raise _translated(exc) from None


def check_no_wildcard_atom(mol: object) -> None:
    """Refuse a parsed molecule holding an atom of atomic number 0, whatever spelling made it.

    ``position`` is 0: the parsed molecule does not locate the text. The text check catches every spelling of a
    wildcard RDKit reads today; this one is the backstop for a spelling it does not know.
    """
    try:
        _check_no_wildcard_atom(mol)
    except CodedValidationError as exc:
        raise _translated(exc) from None
