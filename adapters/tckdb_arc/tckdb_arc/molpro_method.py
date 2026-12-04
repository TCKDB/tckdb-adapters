"""The Molpro method a single-point calculation declares: the one whose energy ARC took.

TCKDB reads a Molpro log in full and checks the single-point energy against the line the declared
method names: ``MRCI`` the MRCI energy, ``MRCI+Q`` the Davidson-corrected one (relaxed reference),
``MRCI-F12`` and ``MRCI-F12+Q`` likewise, ``CCSD(T)-F12a`` and ``CCSD(T)-F12b`` that convention, and
a bare ``CCSD(T)-F12`` the convention its basis names. ARC's level string states none of the
refinements, so the adapter names the method ARC's parser took (``parse_e_elect`` of ARC's Molpro
parser) when ``output.yml`` states what that rule reads, and leaves the level as ARC recorded it
otherwise:

* ``mrci`` or ``mrci-f12``: ARC's Molpro MRCI job always requests ``E_mrci_Davidson=energd`` and the
  parser takes the Davidson-corrected energy before the plain one. The method is declared
  ``mrci+q`` (``mrci-f12+q``) when the job's recorded deck states that request and the MRCI command
  of the level; no deck, or a deck without them, leaves the method as recorded.
* ``ccsd(t)-f12``: the parser reads the ``CCSD(T)-F12a`` line when the basis names ``vtz`` or ``vdz``
  and the ``CCSD(T)-F12b`` line when it names ``vqz``, ``v5z``, ``v6z``, ``v7z`` or ``v8z``. The
  method is declared ``ccsd(t)-f12a`` or ``ccsd(t)-f12b`` from the level's stated basis; any other
  basis leaves the method as recorded.

Only a single-point calculation run by Molpro is changed. Another method, or a multireference method
spelled with a reference stage (``casscf_mrci``), is not touched.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from tckdb_arc.warning_codes import ArcWarning

_W_MOLPRO_METHOD_DECLARED_AS_TAKEN = ArcWarning.MOLPRO_METHOD_DECLARED_AS_TAKEN.value

_DAVIDSON_REQUEST = re.compile(r"\bE_mrci_Davidson\s*=\s*energd\b", re.IGNORECASE)
_F12A_BASES = ("vtz", "vdz")
_F12B_BASES = ("vqz", "v5z", "v6z", "v7z", "v8z")

REASON_DAVIDSON = "davidson_energy_requested_by_the_deck"
REASON_F12_BASIS = "f12_convention_from_the_stated_basis"


def _mrci_command(deck: str, method: str) -> bool:
    """Whether the deck runs the ``method`` command (``mrci`` or ``mrci-f12``) as a block of its own."""
    return re.search(r"\{\s*" + re.escape(method) + r"\s*;", deck, re.IGNORECASE) is not None


def molpro_method_taken(
    *, method: str, basis: str | None, program: str | None, calc_type: str, decks: Sequence[object],
) -> tuple[str, str] | None:
    """``(declared method, reason)`` for a Molpro single point whose recorded facts name the energy ARC took.

    ``None`` leaves the method as ARC recorded it.
    """
    if calc_type != "sp" or str(program or "").strip().lower() != "molpro":
        return None
    name = str(method).strip().lower()
    if name in ("mrci", "mrci-f12"):
        if decks and all(
                isinstance(d, str) and _DAVIDSON_REQUEST.search(d) and _mrci_command(d, name) for d in decks):
            return f"{name}+q", REASON_DAVIDSON
        return None
    if name == "ccsd(t)-f12":
        stated = str(basis or "").strip().lower()
        if any(token in stated for token in _F12A_BASES):
            return "ccsd(t)-f12a", REASON_F12_BASIS
        if any(token in stated for token in _F12B_BASES):
            return "ccsd(t)-f12b", REASON_F12_BASIS
    return None
