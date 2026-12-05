"""The Molpro method a single-point calculation declares: the one whose energy ARC took.

TCKDB reads a Molpro log in full and checks the single-point energy against the line the declared
method names: ``MRCI`` the MRCI energy, ``MRCI+Q`` the Davidson-corrected one (relaxed reference),
``MRCI-F12`` and ``MRCI-F12+Q`` likewise, ``CCSD(T)-F12a`` and ``CCSD(T)-F12b`` that convention, and
a bare ``CCSD(T)-F12`` the convention its basis names. ARC's level string states none of the
refinements, so the adapter names the method the energy ARC recorded belongs to. A rename is reported in
the sidecar as ``molpro_method_declared_as_taken``:

* ``mrci`` or ``mrci-f12``: ARC's parser takes the Davidson energy or the plain MRCI energy depending on
  which line it reaches first when it scans the log from the end, and that depends on the log's summary
  table, so neither the deck nor ARC's source decides it. The adapter decides it from the single-point
  energy ``output.yml`` records (``sp_energy_hartree``) and the log ARC exports for that calculation:

  - the energy equals the log's ``Cluster corrected energies ... (Davidson, relaxed reference)`` value and
    not its plain MRCI value: the method is declared ``mrci+q`` (``mrci-f12+q``);
  - it equals the plain MRCI value (``!MRCI STATE`` or the ``MRCI/<basis> energy=`` result line; for
    ``mrci-f12`` only the ``MRCI-F12/<basis> energy=`` line) and not the Davidson one: the recorded method is
    kept;
  - it equals both (the two energies coincide, as for a one-electron atom): the recorded method is kept, since
    the energy is the plain energy whichever line ARC took;
  - no log is attached, the log cannot be read, no energy is recorded, or the energy equals neither value
    within :data:`ENERGY_TOLERANCE_HARTREE`: the recorded method is kept, and the sidecar reports
    ``molpro_method_not_confirmed`` naming the reason.

  The tolerance, 1e-6 hartree, is TCKDB's own ``SP_ENERGY_ABS_TOL_HARTREE``
  (``backend/app/services/sp_energy_reconciliation.py`` at the pinned revision), so a match here is a match
  in the server's check of the energy against the declared method's line.

  For ``mrci-f12`` the plain branch of ARC's parser (a summary-table header with MRCI, MULTI and HF-SCF)
  takes the first column of the summary table, which is the MRCI-F12 energy without the singles correction
  (-55.80867173 in TCKDB's NH2 log), while the ``MRCI-F12/<basis> energy=`` line holds the corrected one
  (-55.809235529505). A plain ``mrci-f12`` energy therefore equals no line of the log the adapter compares
  against, and is always reported as ``molpro_method_not_confirmed``; no method is declared for that value.
* ``ccsd(t)-f12``: whatever the basis, the parser ends on the F12b energy. It searches the log from the
  end and reaches the summary line ``CCSD(T)-F12/<basis> energy= <E>`` first: through its ``vtz``/``vdz``
  branch (which accepts that line) or, for a larger basis, through its generic ``CCSD`` / ``energy=``
  fallback. Molpro fills the summary line with the F12b energy; the ``CCSD(T)-F12b`` total-energy line above
  it is never reached. The method is declared ``ccsd(t)-f12b`` for every Molpro single point of that method.

Only a single-point calculation run by Molpro is changed. Another method, or a multireference method
spelled with a reference stage (``casscf_mrci``), is not touched.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from tckdb_arc.warning_codes import ArcWarning

_W_MOLPRO_METHOD_DECLARED_AS_TAKEN = ArcWarning.MOLPRO_METHOD_DECLARED_AS_TAKEN.value
_W_MOLPRO_METHOD_NOT_CONFIRMED = ArcWarning.MOLPRO_METHOD_NOT_CONFIRMED.value

#: How far (hartree) the recorded energy may lie from a log line's value and still be that line's energy.
ENERGY_TOLERANCE_HARTREE = 1e-6

REASON_DAVIDSON = "davidson_energy_found_in_the_log"
REASON_F12B = "f12b_energy_taken_by_the_parser"

UNCONFIRMED_NO_LOG = "no log is attached to the calculation"
UNCONFIRMED_LOG_UNREADABLE = "the attached log cannot be read"
UNCONFIRMED_NO_PROJECT_DIRECTORY = "the project directory the attached log is resolved against is not known"
UNCONFIRMED_NO_ENERGY = "output.yml records no single-point energy for the calculation"
UNCONFIRMED_NO_MATCH = "the recorded energy equals no MRCI energy line of the attached log"

_NUMBER = r"([-+]?\d+\.\d+)"
_DAVIDSON_LINE = re.compile(
    rf"^\s*Cluster corrected energies\s+{_NUMBER}\s+\(Davidson,\s*relaxed reference\)\s*$", re.MULTILINE)
_PLAIN_LINES = {
    "mrci": (
        re.compile(rf"^\s*!MRCI STATE\s+\d+\.\d+\s+Energy\s+{_NUMBER}\s*$", re.MULTILINE),
        re.compile(rf"^\s*MRCI/\S+ energy=\s*{_NUMBER}\s*$", re.MULTILINE),
    ),
    "mrci-f12": (
        re.compile(rf"^\s*MRCI-F12/\S+ energy=\s*{_NUMBER}\s*$", re.MULTILINE),
    ),
}


@dataclass(frozen=True)
class MolproMethodReading:
    """What the rule says about a Molpro single point's method.

    ``declared`` is the method to declare when it differs from the recorded one (with ``reason``), else
    ``None``. ``unconfirmed`` is the reason the recorded method was kept without the log confirming it.
    """

    declared: str | None = None
    reason: str | None = None
    unconfirmed: str | None = None


def _last(pattern: re.Pattern[str], text: str) -> float | None:
    found = pattern.findall(text)
    return float(found[-1]) if found else None


def _same(a: float | None, b: float) -> bool:
    return a is not None and math.isfinite(a) and abs(a - b) <= ENERGY_TOLERANCE_HARTREE


def _mrci_reading(
    name: str, energy_hartree: object, read_log: Callable[[], str | None] | None,
) -> MolproMethodReading | None:
    if isinstance(energy_hartree, bool) or not isinstance(energy_hartree, (int, float)) \
            or not math.isfinite(energy_hartree):
        return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_ENERGY)
    if read_log is None:
        return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_LOG)
    try:
        text = read_log()
    except LookupError:
        return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_PROJECT_DIRECTORY)
    except (OSError, ValueError):
        return MolproMethodReading(unconfirmed=UNCONFIRMED_LOG_UNREADABLE)
    if text is None:
        return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_LOG)
    energy = float(energy_hartree)
    davidson = _same(_last(_DAVIDSON_LINE, text), energy)
    plain = any(_same(_last(pattern, text), energy) for pattern in _PLAIN_LINES[name])
    if davidson and not plain:
        return MolproMethodReading(declared=f"{name}+q", reason=REASON_DAVIDSON)
    if plain:
        return None  # the plain energy (also when the Davidson energy coincides with it): as recorded
    return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_MATCH)


def molpro_method_taken(
    *, method: str, program: str | None, calc_type: str, energy_hartree: object = None,
    read_log: Callable[[], str | None] | None = None,
) -> MolproMethodReading | None:
    """The reading of a Molpro single point's method, or ``None`` to leave the method as ARC recorded it.

    ``energy_hartree`` is the single-point energy ``output.yml`` records for the calculation. ``read_log``
    returns the text of the log ARC exports for it, ``None`` when none is attached, and raises ``OSError``
    when it cannot be read or ``LookupError`` when the project directory it resolves against is not known; it is called only for an ``mrci`` or ``mrci-f12`` single point.
    """
    if calc_type != "sp" or str(program or "").strip().lower() != "molpro":
        return None
    name = str(method).strip().lower()
    if name in ("mrci", "mrci-f12"):
        return _mrci_reading(name, energy_hartree, read_log)
    if name == "ccsd(t)-f12":
        return MolproMethodReading(declared="ccsd(t)-f12b", reason=REASON_F12B)
    return None
