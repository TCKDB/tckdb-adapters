"""The Molpro method a single-point calculation declares: the one whose energy ARC took.

TCKDB reads a Molpro log in full and checks the single-point energy against the line the declared
method names: ``MRCI`` the MRCI energy, ``MRCI+Q`` the Davidson-corrected one (relaxed reference),
``MRCI-F12`` and ``MRCI-F12+Q`` likewise, ``CCSD(T)-F12a`` and ``CCSD(T)-F12b`` that convention, and
a bare ``CCSD(T)-F12`` the convention its basis names. ARC's level string states none of the
refinements, so the adapter names the method ARC's parser took (``parse_e_elect`` of ARC's Molpro
parser). The adapter knows that rule from ARC's source; ``output.yml`` does not state it, and the
rename is reported in the sidecar as ``molpro_method_declared_as_taken``:

* ``mrci`` or ``mrci-f12``: ARC's Molpro MRCI job always requests ``E_mrci_Davidson=energd`` and the
  parser takes the Davidson-corrected energy before the plain one. The method is declared
  ``mrci+q`` (``mrci-f12+q``) when the job's recorded deck states that request and the MRCI command
  of the level; no deck, or a deck without them, leaves the method as recorded.
* ``ccsd(t)-f12``: whatever the basis, the parser ends on the F12b energy. Searching the log from the
  end it takes the summary line ``CCSD(T)-F12/<basis> energy= <E>`` (for a ``vtz`` or ``vdz`` basis; Molpro
  fills that line with the F12b energy) or the ``CCSD(T)-F12b`` total-energy line (for ``vqz`` and
  above, and as the generic fallback, which reads the same summary line). The method is declared
  ``ccsd(t)-f12b`` for every Molpro single point of that method.

Only a single-point calculation run by Molpro is changed. Another method, or a multireference method
spelled with a reference stage (``casscf_mrci``), is not touched.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from tckdb_arc.warning_codes import ArcWarning

_W_MOLPRO_METHOD_DECLARED_AS_TAKEN = ArcWarning.MOLPRO_METHOD_DECLARED_AS_TAKEN.value

_DAVIDSON_REQUEST = re.compile(r"\bE_mrci_Davidson\s*=\s*energd\b", re.IGNORECASE)

REASON_DAVIDSON = "davidson_energy_requested_by_the_deck"
REASON_F12B = "f12b_energy_taken_by_the_parser"


def _mrci_command(deck: str, method: str) -> bool:
    """Whether the deck runs the ``method`` command (``mrci`` or ``mrci-f12``) as a block of its own."""
    return re.search(r"\{\s*" + re.escape(method) + r"\s*;", deck, re.IGNORECASE) is not None


def molpro_method_taken(
    *, method: str, program: str | None, calc_type: str, decks: Sequence[object],
) -> tuple[str, str] | None:
    """``(declared method, reason)`` for a Molpro single point, naming the energy ARC's parser took.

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
        return "ccsd(t)-f12b", REASON_F12B
    return None
