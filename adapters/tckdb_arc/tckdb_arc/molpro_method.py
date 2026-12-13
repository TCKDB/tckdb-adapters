"""The Molpro method a single-point calculation declares: the one whose energy ARC took.

TCKDB reads a Molpro log in full and checks the single-point energy against the line the declared
method names: ``MRCI`` the MRCI energy, ``MRCI+Q`` the Davidson-corrected one (relaxed reference),
``MRCI-F12`` and ``MRCI-F12+Q`` likewise, ``CCSD(T)-F12a`` and ``CCSD(T)-F12b`` that convention, and
a bare ``CCSD(T)-F12`` the convention its basis names. ARC's level string states none of the
refinements, so the method the energy ARC recorded belongs to is named from what ``output.yml`` states or, when
it states nothing, from the adapter's reading of the log. A rename is reported in the sidecar as
``molpro_method_declared_as_taken``:

* A method ``output.yml`` states for the single-point energy (``sp_energy_method_taken``: ``ccsd(t)-f12a``,
  ``ccsd(t)-f12b``, ``mrci+q`` or ``mrci``) is declared as stated, with the reason ``stated_by_output_yml``. ARC
  writes it from the code path that picked the energy, so neither the log nor the basis is consulted. It is declared
  only where it fits the recorded method (``ccsd(t)-f12a`` or ``ccsd(t)-f12b`` for a recorded ``ccsd(t)-f12``,
  ``mrci+q`` or ``mrci`` for a recorded ``mrci``, the recorded method itself for a method already refined); a value
  that does not fit, or is none of the four, is not sent: the recorded method is kept and
  ``molpro_method_not_confirmed`` names the reason. A stated ``mrci`` is a plain MRCI energy and is kept as recorded
  whatever the log shows. ARC states no method for a log that names MRCI-F12 (the key is null), so an ``mrci-f12``
  single point is never declared from the statement. A recorded method for which the adapter has no refinement
  (``uccsd(t)-f12``, ``casscf_mrci``, ``ccsd(t)``, ...) is kept as recorded and reported, with the message saying so
  and not that the value does not fit.
* A key that is present and null states no method for the energy. For a recorded ``ccsd(t)-f12`` the method is kept
  as recorded and ``molpro_method_not_confirmed`` says so; TCKDB then takes the F12 convention from the basis. For a
  recorded ``mrci`` or ``mrci-f12`` the rules below apply, since they rest on the log. Any other method is left as
  recorded.
* A 1.4 or later document with no statement for this energy (the key missing from the record, a screened conformer's
  single point, a monoatomic's energy taken from ``opt_final_energy_hartree``) is treated like a null key: a recorded
  ``ccsd(t)-f12`` is kept and ``molpro_method_not_confirmed`` says the document states no method for this energy, and
  an ``mrci`` or ``mrci-f12`` is read against the log. The F12b inference below applies only to a document of schema
  below 1.4, which has no such key.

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
* ``ccsd(t)-f12`` in a document of schema below 1.4: the adapter takes the F12b energy, because the ARC parser that wrote such output ends on it whatever the basis. It searches the log from the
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
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from tckdb_arc.provenance import _output_schema_at_least
from tckdb_arc.warning_codes import ArcWarning

_W_MOLPRO_METHOD_DECLARED_AS_TAKEN = ArcWarning.MOLPRO_METHOD_DECLARED_AS_TAKEN.value
_W_MOLPRO_METHOD_NOT_CONFIRMED = ArcWarning.MOLPRO_METHOD_NOT_CONFIRMED.value

#: How far (hartree) the recorded energy may lie from a log line's value and still be that line's energy.
ENERGY_TOLERANCE_HARTREE = 1e-6

REASON_DAVIDSON = "davidson_energy_found_in_the_log"
REASON_F12B = "f12b_energy_taken_by_the_parser"
REASON_STATED = "stated_by_output_yml"

#: The methods ``output.yml`` states (``sp_energy_method_taken``) that fit each recorded method.
#: A recorded method that is a key here has a refinement the adapter knows (an empty one for ``mrci-f12``, for which
#: ARC states none); a stated value outside it contradicts the recorded method. A recorded method that is no key
#: (``uccsd(t)-f12``, ``casscf_mrci``, ``ccsd(t)``, ...) has no refinement the adapter declares.
STATED_METHODS_BY_RECORDED = {
    "ccsd(t)-f12": ("ccsd(t)-f12a", "ccsd(t)-f12b"),
    "ccsd(t)-f12a": ("ccsd(t)-f12a",),
    "ccsd(t)-f12b": ("ccsd(t)-f12b",),
    "mrci": ("mrci", "mrci+q"),
    "mrci+q": ("mrci+q",),
    "mrci-f12": (),
    "mrci-f12+q": (),
}
#: Every method ``output.yml`` can state.
STATED_METHODS = ("ccsd(t)-f12a", "ccsd(t)-f12b", "mrci+q", "mrci")

UNCONFIRMED_NO_LOG = "no log is attached to the calculation"
UNCONFIRMED_LOG_UNREADABLE = "the attached log cannot be read"
UNCONFIRMED_NO_PROJECT_DIRECTORY = "the project directory the attached log is resolved against is not known"
UNCONFIRMED_NO_ENERGY = "output.yml records no single-point energy for the calculation"
UNCONFIRMED_NO_MATCH = "the recorded energy equals no MRCI energy line of the attached log"
UNCONFIRMED_STATED_NULL = (
    "output.yml states no method for the single-point energy (sp_energy_method_taken is null)")

UNCONFIRMED_NO_STATEMENT = "output.yml states no method for this single-point energy"

#: ``stated`` of :func:`molpro_method_taken` for a document older than the one that carries
#: ``sp_energy_method_taken`` (schema below 1.4): the key does not exist there, so the adapter infers the method. (A
#: present key with a null value is ``None``.)
STATED_ABSENT = object()
#: ``stated`` for a document that carries the key (schema 1.4 or later) but states nothing for this energy: the key is
#: missing from the record, or the calculation's energy is not the one the key describes (a screened conformer's
#: single point, a monoatomic's ``opt_final_energy_hartree``). The writer may take F12a for a vdz or vtz basis, so a
#: ``ccsd(t)-f12`` method is not inferred.
STATED_UNAVAILABLE = object()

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


def _stated_reading(name: str, stated: object) -> MolproMethodReading | None:
    """The reading of a method ``output.yml`` states for the energy, against the recorded method ``name``."""
    value = stated.strip().lower() if isinstance(stated, str) else None
    if value not in STATED_METHODS:
        return MolproMethodReading(unconfirmed=(
            f"output.yml states the single-point method {ascii(stated)}, which the adapter does not know"))
    if name not in STATED_METHODS_BY_RECORDED:
        return MolproMethodReading(unconfirmed=(
            f"output.yml states the single-point method {ascii(value)}; the adapter declares no refinement of "
            f"{ascii(name)} and keeps it as recorded"))
    if value not in STATED_METHODS_BY_RECORDED[name]:
        return MolproMethodReading(unconfirmed=(
            f"output.yml states the single-point method {ascii(value)}, which does not fit the recorded "
            f"method {ascii(name)}"))
    if value == name:
        return None  # the recorded method is the stated one
    return MolproMethodReading(declared=value, reason=REASON_STATED)


def _stated_sp_energy_method(
    output_doc: Mapping[str, Any], record: Mapping[str, Any], ess_job_key: str, energy_hartree: object,
) -> object:
    """What ``output.yml`` states for the single-point energy's method (``sp_energy_method_taken``).

    The method string when the key is present; ``None`` when it is present and null (ARC states no method for the
    energy); :data:`STATED_ABSENT` for a document of schema below 1.4, which has no such key;
    :data:`STATED_UNAVAILABLE` for a 1.4 or later document that states nothing for this energy. The key describes
    ``sp_energy_hartree`` and nothing else, so it applies only to the record's own ``sp`` job (not a screened
    conformer's) and only when the energy the calculation carries is that recorded energy (a monoatomic's single
    point may carry ``opt_final_energy_hartree`` instead).
    """
    if not _output_schema_at_least(output_doc, (1, 4)):
        return STATED_ABSENT
    if ess_job_key != "sp":
        return STATED_UNAVAILABLE
    recorded = record.get("sp_energy_hartree")
    for value in (energy_hartree, recorded):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return STATED_UNAVAILABLE
    if not math.isclose(energy_hartree, recorded, rel_tol=1e-12, abs_tol=0.0):
        return STATED_UNAVAILABLE
    return record.get("sp_energy_method_taken", STATED_UNAVAILABLE)


def molpro_method_taken(
    *, method: str, program: str | None, calc_type: str, energy_hartree: object = None,
    read_log: Callable[[], str | None] | None = None, stated: object = STATED_ABSENT,
) -> MolproMethodReading | None:
    """The reading of a Molpro single point's method, or ``None`` to leave the method as ARC recorded it.

    ``energy_hartree`` is the single-point energy ``output.yml`` records for the calculation. ``read_log``
    returns the text of the log ARC exports for it, ``None`` when none is attached, and raises ``OSError``
    when it cannot be read or ``LookupError`` when the project directory it resolves against is not known; it is called only for an ``mrci`` or ``mrci-f12`` single point with no ``stated`` method.

    ``stated`` is the method ``output.yml`` states for this energy (``sp_energy_method_taken``): a string, ``None``
    for a key that is present and null, :data:`STATED_UNAVAILABLE` for a document that carries the key and states
    nothing for this energy, :data:`STATED_ABSENT` (the default) for a document that has no such key. A stated method is declared
    as stated where it fits the recorded one, and the log and the basis are not consulted; any other value is not
    sent and is reported as unconfirmed. A null key states no method: a recorded ``ccsd(t)-f12`` is kept and reported
    as unconfirmed (TCKDB then picks the F12 convention from the basis), a recorded ``mrci`` or ``mrci-f12`` is read
    against the log as when no key is present, and any other method is left as recorded. A recorded ``ccsd(t)-f12``
    with nothing stated for the energy in a document that carries the key is kept and reported the same way. Only a
    document without the key (``STATED_ABSENT``) leaves ``ccsd(t)-f12`` to the F12b inference.
    """
    if calc_type != "sp" or str(program or "").strip().lower() != "molpro":
        return None
    name = str(method).strip().lower()
    if name == "ccsd(t)-f12" and stated is None:
        return MolproMethodReading(unconfirmed=UNCONFIRMED_STATED_NULL)
    if name == "ccsd(t)-f12" and stated is STATED_UNAVAILABLE:
        return MolproMethodReading(unconfirmed=UNCONFIRMED_NO_STATEMENT)
    if stated is not STATED_ABSENT and stated is not STATED_UNAVAILABLE and stated is not None:
        return _stated_reading(name, stated)
    if name in ("mrci", "mrci-f12"):
        return _mrci_reading(name, energy_hartree, read_log)
    if name == "ccsd(t)-f12":
        return MolproMethodReading(declared="ccsd(t)-f12b", reason=REASON_F12B)
    return None
