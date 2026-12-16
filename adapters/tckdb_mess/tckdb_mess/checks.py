"""Checks of a deposit against the MESS files and the ESS logs it names.

A MESS input states a model (geometries, frequencies, energies, symmetry numbers) and the deposit map names the ESS
calculations that model came from. These functions compare the two and nothing else: they read the logs through
the core's Gaussian reader, build no payload, upload nothing and decide no rule of TCKDB's. What they return is a
:class:`CheckReport`:

* ``refusals``: reasons the deposit cannot go on (each a :class:`Refusal` with a code from
  :class:`~tckdb_mess.warning_codes.MessReadErrorCode`): a species or path point not mapped, a log that is not
  usable, a geometry or frequencies that differ from the log's, an imaginary frequency, an inconsistent model, no
  usable rate, an unsupported method, a species with no usable reused energy;
* ``findings``: observations that do not stop the deposit (each an :class:`~tckdb_core.adapter_warnings.AdapterWarning`
  with a code from :class:`~tckdb_mess.warning_codes.MessWarning`): frequencies scaled from the log, a zero energy that
  differs from the logs', a symmetry number that differs, an electronic degeneracy that differs from the multiplicity,
  identical fragments that disagree, a ``structure.inp`` geometry that differs, and the fields of the barrierless
  block that no file states (``barrierless_field_not_stated``).

``check_deposit`` is pure: it takes a :class:`~tckdb_mess.deposit.Deposit`, the parsed MESS input and output, the
:class:`DepositLogs` and the VaReCoF files, and reads nothing. ``check_deposit_files`` reads all of them from the paths
the deposit holds and calls it; a malformed MESS or VaReCoF file raises its own coded
:class:`~tckdb_mess.errors.MessReadError`, as the readers do.

Conventions, each a reading of what the files state:

* Geometry. A MESS ``Geometry`` and a log's final geometry agree when the element sequences are equal and every
  pairwise distance differs by at most 1e-3 Angstrom (rotation and translation do not matter; the atom order is not
  searched). ``au`` is bohr.
* Frequencies. Sorted, they agree when every value differs by at most 0.01 cm-1. Otherwise they are the log's times one
  common factor when a least-squares factor leaves every value within 0.01 cm-1 (a finding, with the factor): only with
  three or more values (one or two always fit some factor, so a real scaling of a fragment with one or two
  frequencies cannot be told from a coincidence and is refused as "differ") and only for a factor between 0.8 and 1.1 (a scale factor of
  a real level is near 1; another factor is refused as ``scale_factor_implausible``). A log that prints 3N-6 values where
  a path point of MESS has 3N-7 was not projected, and so is a path point log where the step that printed the
  frequencies has a route with no ``Freq=Projected`` (``freq(projected)`` and a ``projected`` among several options
  count, any case; in an ``opt=modredundant freq=projected`` log the generated frequency step is the one that counts,
  not the first). The values a Gaussian log prints
  are the harmonic ones unless the route scales them; the reader does not undo a ``Scale`` keyword.
* Zero energy. In MESS the energy of a bimolecular is its ``GroundEnergy`` plus the ground of each fragment, and the
  ``ZeroEnergy`` of a well, and of a path point of a ``Variational`` barrier, is on that same scale. A fragment's ground
  is its ``ZeroEnergy`` (an RRHO), or the energy of its lowest ``ElectronicLevels`` level (an ``Atom``; 0 when it lists
  none). An RRHO fragment with an ``ElectronicEnergy`` and no ``ZeroEnergy`` has a ground this module does not
  recompute (the electronic energy plus the lowest level, the zero-point energy and the core's ground): the comparison
  is skipped (``mess_zero_energy_not_checked``, reason ``fragment_electronic_energy``). An RRHO fragment with neither
  keyword is a model MESS refuses to run, and is refused here (``fragment_energy_not_stated``). So ``ZeroEnergy(W) -
  (GroundEnergy(P) + sum of the fragments' grounds)`` is compared with ``E(SCF) + ZPE`` of the well less the sum over the fragments, from the logs (the path
  points likewise). ZPE is the log's ``Zero-point correction``, except for a path point, where it is half the sum of the
  projected frequencies (what Gaussian prints for a projected job is the same number), and for a single atom, which
  has none. The threshold is 0.05 kcal/mol.
* Symmetry number and electronic degeneracy. The symmetry number is compared for the well and the fragments only: a
  path point's log is a projected ``nosymm`` calculation of a constrained geometry, which Gaussian reports as C1
  (number 1), where MESS states the physical number of the point, so the two differ by construction. The lowest
  ``ElectronicLevels`` degeneracy is compared with the log's multiplicity; for a species with a spin-orbit split or an
  orbitally degenerate ground state (O 3P, a 2Pi radical) the two can differ without a real mismatch. That is a finding
  only, and nothing is inferred from it.
* Reused energy. The reused single point is a log's ``electronic_energy_hartree``; a species whose log gives ``None``
  (a correlated method, a double hybrid, ONIOM) is refused, and ``CheckReport.energy_usable`` names those that pass.
* Path points. Each point of a ``Variational`` barrier needs a projected-frequency log and a constrained optimisation
  log in the map (``constrained_opt_not_in_map`` names the ordinal); the frequency log's geometry must be the
  optimisation log's final geometry (the frequency job reads its structure from that job's checkpoint) and the
  optimisation log must be of the adduct's composition. The minimum rule (no imaginary frequency) covers the well and the
  fragments; a constrained optimisation log's own unprojected frequency step has an imaginary mode along the frozen bond
  and is not read for it, and only an imaginary value among a point's projected frequencies is refused (whatever
  its size: TCKDB's soft-mode tolerance is not copied).
* Not checked here: TCKDB's symmetry-factor rule (the core wraps it; the builder wires it), the sampling level against
  ``run.tml``, the rate fit against the k-infinity table.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import Counter
from dataclasses import dataclass
from dataclasses import field as _field
from typing import Any, Mapping, Sequence

from tckdb_core.adapter_warnings import AdapterWarning
from tckdb_core.ess_logs import EssLogReadError, GaussianLog, read_gaussian_log

from ._text import read_text
from .deposit import SUPPORTED_METHODS, Deposit
from .errors import MessReadError
from .mess_input import Barrier, MessInput, Species, read_mess_input
from .mess_output import MessOutput, read_mess_output
from .symmetry import _own_symmetry, identical_fragment_groups
from .varecof import (
    DivsurInput,
    McFluxInput,
    StructureInput,
    TstInput,
    facets_covered,
    read_divsur_input,
    read_mc_flux_input,
    read_structure_input,
    read_tst_input,
)
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

__all__ = [
    "CheckReport", "DepositFiles", "DepositLogs", "GEOMETRY_TOLERANCE_ANGSTROM", "FREQUENCY_TOLERANCE_CM1", "Refusal",
    "SCALE_FACTOR_RANGE", "ZERO_ENERGY_THRESHOLD_KCAL_MOL", "barrier_method", "check_deposit", "check_deposit_files", "compare_frequencies",
    "read_deposit_files", "read_deposit_logs", "reused_energy_usable", "tst_level_from_mess_log",
]

GEOMETRY_TOLERANCE_ANGSTROM = 1e-3
FREQUENCY_TOLERANCE_CM1 = 0.01
ZERO_ENERGY_THRESHOLD_KCAL_MOL = 0.05
#: The factors a common frequency scaling may be (published scale factors of the usual levels lie inside it).
SCALE_FACTOR_RANGE = (0.8, 1.1)
_MIN_VALUES_FOR_SCALE = 3

_KCAL_PER_HARTREE = 627.509474
_CM1_PER_HARTREE = 219474.6313632
_EV_PER_HARTREE = 27.211386245988
_ANGSTROM_PER_BOHR = 0.529177210903
_RATE_UNIT = "cm^3/sec"
_TO_KCAL = {"kcal/mol": 1.0, "kJ/mol": 1 / 4.184, "1/cm": _KCAL_PER_HARTREE / _CM1_PER_HARTREE,
            "eV": _KCAL_PER_HARTREE / _EV_PER_HARTREE, "au": _KCAL_PER_HARTREE}
_CORE_METHOD = {"Rotd": "vrc_tst", "PhaseSpaceTheory": "phase_space_theory"}
_MESS_LOG_TST_LEVEL = re.compile(r"^\s*TST level:\s*(\S+)\s*$", re.MULTILINE)
_FORMULA = re.compile(r"([A-Z][a-z]?)(\d*)")
_FREQ_OPTIONS = re.compile(r"\bfreq(?:uency)?\s*(?:=\s*(?:\(([^)]*)\)|(\S+))|\(([^)]*)\))", re.IGNORECASE)


# ------------------------------------------------------------------------------------------------ result types


@dataclass(frozen=True)
class Refusal:
    """A reason the deposit cannot go on. ``code`` is a :class:`~tckdb_mess.warning_codes.MessReadErrorCode`;
    ``field`` names the part of the map or input it concerns; ``context`` holds its details (ASCII, plain values)."""

    code: E
    message: str
    field: str | None = None
    context: Mapping[str, Any] = _field(default_factory=dict)

    def to_error(self, path: str) -> MessReadError:
        """The refusal as the coded exception the readers raise (``path`` is the deposit map)."""
        return MessReadError(self.code, self.message, path=path)


@dataclass(frozen=True)
class DepositLogs:
    """The Gaussian logs of a deposit, by MESS species name, by path point ordinal and (the constrained
    optimisations) by path point ordinal. A log that could not be read is absent."""

    species: Mapping[str, GaussianLog] = _field(default_factory=dict)
    points: Mapping[int, GaussianLog] = _field(default_factory=dict)
    constrained: Mapping[int, GaussianLog] = _field(default_factory=dict)


@dataclass(frozen=True)
class CheckReport:
    """What the checks found. ``barrier`` and ``method`` (``vrc_tst``, ``phase_space_theory`` or
    ``variational_tst_scan``, from the barrier's core) are ``None`` when they could not be decided.
    ``energy_usable`` are the species whose log states an electronic energy the adapter can reuse as a single point."""

    source: str
    barrier: str | None
    method: str | None
    refusals: tuple[Refusal, ...] = ()
    findings: tuple[AdapterWarning, ...] = ()
    energy_usable: frozenset[str] = frozenset()

    @property
    def refused(self) -> bool:
        return bool(self.refusals)

    @property
    def refusal_codes(self) -> tuple[str, ...]:
        return tuple(str(r.code) for r in self.refusals)

    @property
    def finding_codes(self) -> tuple[str, ...]:
        return tuple(str(f.code) for f in self.findings)

    def raise_if_refused(self) -> None:
        """Raise the first refusal as a :class:`~tckdb_mess.errors.MessReadError`."""
        if self.refusals:
            raise self.refusals[0].to_error(self.source)


class _Sink:
    """Collects the refusals and findings of one run."""

    def __init__(self) -> None:
        self.refusals: list[Refusal] = []
        self.findings: list[AdapterWarning] = []

    def reject(self, code: E, message: str, where: str | None = None, **context: Any) -> None:
        self.refusals.append(Refusal(code, message, where, context))

    def find(self, code: W, message: str, where: str | None = None, **context: Any) -> None:
        self.findings.append(AdapterWarning(code=str(code), message=message, field=where, context=dict(context)))


# ------------------------------------------------------------------------------------------------ small pure helpers


def barrier_method(barrier: Barrier) -> str | None:
    """The barrierless method a barrier's core states: ``vrc_tst`` for ``Core Rotd``, ``phase_space_theory`` for
    ``Core PhaseSpaceTheory`` and ``variational_tst_scan`` for a ``Variational`` barrier; ``None`` for any other."""
    if barrier.variational is not None:
        return "variational_tst_scan"
    if barrier.species is not None and barrier.species.core is not None:
        return _CORE_METHOD.get(barrier.species.core.kind)
    return None


def reused_energy_usable(log: GaussianLog) -> bool:
    """Whether the log states an electronic energy that can be reused as a single point
    (``GaussianLog.electronic_energy_hartree`` is not ``None``)."""
    return log.electronic_energy_hartree is not None


def tst_level_from_mess_log(text: str) -> str | None:
    """The ``TST level: EJ`` line of a MESS log (the only place a PST run that relies on the default states it), as
    written; ``None`` when the text has none."""
    match = _MESS_LOG_TST_LEVEL.search(text)
    return match.group(1) if match else None


def compare_frequencies(mess: Sequence[float], log: Sequence[float], *,
                        tolerance: float = FREQUENCY_TOLERANCE_CM1) -> tuple[str, float | None]:
    """Compare MESS frequencies with a log's, sorted.

    Returns ``("equal", None)`` when every value agrees within ``tolerance``; ``("scaled", factor)`` when they agree
    after one common factor other than 1 (the least-squares factor, rounded to 6 places in the result), with three or
    more values and a factor in [0.8, 1.1]; ``("implausible", factor)`` for such a fit with a factor outside that range;
    ``("count", None)`` when the numbers of values differ; ``("differ", None)`` otherwise (with fewer than three values
    a common factor always exists, so none is accepted).
    """
    if len(mess) != len(log):
        return "count", None
    ours, theirs = sorted(mess), sorted(log)
    if all(abs(a - b) <= tolerance for a, b in zip(ours, theirs)):
        return "equal", None
    denominator = sum(b * b for b in theirs)
    if denominator > 0:
        factor = sum(a * b for a, b in zip(ours, theirs)) / denominator
        if len(ours) >= _MIN_VALUES_FOR_SCALE and all(abs(a - factor * b) <= tolerance for a, b in zip(ours, theirs)):
            factor = round(factor, 6)  # so a factor written as exactly 1.1 or 0.8 is inside the range, whatever the rounding
            if SCALE_FACTOR_RANGE[0] <= factor <= SCALE_FACTOR_RANGE[1]:
                return "scaled", factor
            return "implausible", factor
    return "differ", None


def _to_angstrom(unit: str | None) -> float:
    return _ANGSTROM_PER_BOHR if unit == "au" else 1.0


def _symbol(text: str) -> str:
    return text.strip().capitalize()


def _distances(coords: Sequence[Sequence[float]]) -> list[float]:
    return [math.dist(a, b) for a, b in itertools.combinations(coords, 2)]


def _geometry_mismatch(symbols_a: Sequence[str], coords_a: Sequence[Sequence[float]], symbols_b: Sequence[str],
                       coords_b: Sequence[Sequence[float]]) -> str | None:
    """Why two geometries differ (element sequence, or a pairwise distance beyond 1e-3 Angstrom), or ``None``."""
    first, second = [_symbol(s) for s in symbols_a], [_symbol(s) for s in symbols_b]
    if first != second:
        return f"element sequence {' '.join(first)} against {' '.join(second)}"
    worst = max((abs(x - y) for x, y in zip(_distances(coords_a), _distances(coords_b))), default=0.0)
    if worst > GEOMETRY_TOLERANCE_ANGSTROM:
        return f"largest pairwise distance difference {worst:.4f} Angstrom (limit {GEOMETRY_TOLERANCE_ANGSTROM})"
    return None


def _composition(symbols: Sequence[str]) -> Counter:
    return Counter(_symbol(s) for s in symbols)


def _formula(composition: Mapping[str, int]) -> str:
    order = sorted(composition, key=lambda s: (s not in ("C", "H"), "CH".index(s) if s in ("C", "H") else 0, s))
    return "".join(f"{s}{composition[s]}" for s in order)


def _parse_formula(text: str) -> Counter | None:
    """``C1H4`` or ``CH4`` as element counts; ``None`` when the text is not a formula."""
    text = text.strip()
    if not text or "".join(m.group(0) for m in _FORMULA.finditer(text)) != text:
        return None
    counts: Counter = Counter()
    for match in _FORMULA.finditer(text):
        counts[match.group(1)] += int(match.group(2) or 1)
    return counts


def _kcal(value: float, unit: str) -> float | None:
    factor = _TO_KCAL.get(unit)
    return None if factor is None else value * factor


def _ground_degeneracy(species: Species) -> int | None:
    levels = species.electronic_levels.levels if species.electronic_levels is not None else ()
    if not levels:
        return None
    lowest = min(level.energy for level in levels)
    return sum(level.degeneracy for level in levels if level.energy == lowest)


# ------------------------------------------------------------------------------------------------ reading the logs


def read_deposit_logs(deposit: Deposit) -> tuple[DepositLogs, tuple[Refusal, ...]]:
    """Read every log the map names with the core's Gaussian reader, asking for a normal termination of every job
    step and a geometry. A log that cannot be used is left out and refused as ``ess_log_not_usable``, with the core's
    own code as ``context.reader_code``."""
    cache: dict = {}
    refusals: list[Refusal] = []

    def load(path, what: str, field_name: str) -> GaussianLog | None:
        if path not in cache:
            try:
                cache[path] = read_gaussian_log(path, require_normal_termination=True, require_geometry=True)
            except EssLogReadError as exc:
                cache[path] = None
                refusals.append(Refusal(E.LOG_NOT_USABLE, f"{what}: the log {path.name} cannot be used: {exc.detail}",
                                        field_name, {"reader_code": str(exc.code), "log": path.name, "what": what}))
        return cache[path]

    species: dict[str, GaussianLog] = {}
    for entry in deposit.species:
        log = load(entry.log, f"species {entry.name}", f"species.{entry.name}.log")
        if log is not None:
            species[entry.name] = log
    points: dict[int, GaussianLog] = {}
    constrained: dict[int, GaussianLog] = {}
    block = deposit.variational_tst_scan
    if block is not None:
        for point in block.points:
            log = load(point.log, f"path point {point.ordinal}", f"variational_tst_scan.points.{point.ordinal}")
            if log is not None:
                points[point.ordinal] = log
        for point in block.constrained_opt_logs:
            log = load(point.log, f"constrained optimisation {point.ordinal}",
                       f"variational_tst_scan.constrained_opt_logs.{point.ordinal}")
            if log is not None:
                constrained[point.ordinal] = log
    return DepositLogs(species, points, constrained), tuple(refusals)


# ------------------------------------------------------------------------------------------------ the checks


@dataclass(frozen=True)
class DepositFiles:
    """Every file a deposit names, read: the MESS input and output, the Gaussian logs and the VaReCoF files.

    ``output`` is ``None`` when the MESS output could not be used (``output_refusals`` says why) and
    ``log_refusals`` are the logs that could not. ``mess_log_tst_level`` is :func:`tst_level_from_mess_log` of the
    MESS log (``None`` when none was given or it states none). The readers' own findings are on each parsed file.
    """

    mess: MessInput
    output: MessOutput | None
    output_refusals: tuple[Refusal, ...]
    logs: DepositLogs
    log_refusals: tuple[Refusal, ...]
    tst: TstInput | None = None
    mc_flux: McFluxInput | None = None
    divsur: DivsurInput | None = None
    structure: StructureInput | None = None
    mess_log_tst_level: str | None = None


def read_deposit_files(deposit: Deposit) -> DepositFiles:
    """Read the MESS input and output, the logs and the VaReCoF files the deposit names.

    A MESS input or a VaReCoF file that is malformed raises its :class:`~tckdb_mess.errors.MessReadError`; a MESS
    output that cannot be read or does not belong to the input is a refusal (``mess_no_usable_rate``); a log that
    cannot be used is a refusal (``ess_log_not_usable``).
    """
    mess = read_mess_input(deposit.mess_input)
    extra: list[Refusal] = []
    output: MessOutput | None = None
    try:
        output = read_mess_output(deposit.mess_output, mess_input=mess)
    except MessReadError as exc:
        extra.append(Refusal(E.NO_USABLE_RATE, f"the MESS output cannot be used: {exc.detail}", "mess_output",
                             {"reason": "output_not_usable", "reader_code": str(exc.code)}))
    logs, log_refusals = read_deposit_logs(deposit)
    block = deposit.vrc_tst
    tst = read_tst_input(block.tst_input) if block is not None and block.tst_input is not None else None
    mc_flux = read_mc_flux_input(block.mc_flux_input) if block is not None and block.mc_flux_input is not None else None
    divsur = read_divsur_input(block.dividing_surfaces) if block is not None and block.dividing_surfaces is not None else None
    structure = read_structure_input(block.structure_input) if block is not None and block.structure_input is not None else None
    tst_level = None
    if deposit.mess_log is not None:
        tst_level = tst_level_from_mess_log(read_text(deposit.mess_log)[0])
    return DepositFiles(mess, output, tuple(extra), logs, log_refusals, tst, mc_flux, divsur, structure, tst_level)


def check_deposit_files(deposit: Deposit, files: DepositFiles | None = None) -> CheckReport:
    """Read the files the deposit names (:func:`read_deposit_files`) and run :func:`check_deposit`.

    Pass ``files`` when they are read already: the check then reads nothing.
    """
    files = files if files is not None else read_deposit_files(deposit)
    report = check_deposit(deposit, files.mess, files.output, files.logs, tst=files.tst, mc_flux=files.mc_flux,
                           divsur=files.divsur, structure=files.structure, mess_log_tst_level=files.mess_log_tst_level,
                           mess_log_given=deposit.mess_log is not None)
    return CheckReport(report.source, report.barrier, report.method,
                       (*files.log_refusals, *files.output_refusals, *report.refusals),
                       report.findings, report.energy_usable)


def check_deposit(deposit: Deposit, mess: MessInput, output: MessOutput | None, logs: DepositLogs, *,
                  tst: TstInput | None = None, mc_flux: McFluxInput | None = None, divsur: DivsurInput | None = None,
                  structure: StructureInput | None = None, mess_log_tst_level: str | None = None,
                  mess_log_given: bool = False) -> CheckReport:
    """Check a deposit against the parsed MESS input and output, the logs and the VaReCoF files (see the module
    docstring). Pure: nothing is read. ``output`` is ``None`` when the MESS output could not be read (the caller has
    refused it); ``mess_log_tst_level`` is :func:`tst_level_from_mess_log` of the MESS log, ``None`` when none was
    given or it states none."""
    sink = _Sink()
    source = str(deposit.source)
    barrier = _select_barrier(deposit, mess, sink)
    if barrier is None:
        return _report(source, None, None, sink, set())
    method = _check_method(deposit, barrier, sink)
    if method is None:
        return _report(source, barrier.name, None, sink, set())
    if len(barrier.well_partners) != 1 or len(barrier.bimolecular_partners) != 1:
        sink.reject(E.MODEL_INCONSISTENT,
                    f"barrier {barrier.name} must join one well and one bimolecular product; it joins "
                    f"{', '.join(p.name for p in barrier.partners)}", f"barrier.{barrier.name}", reason="barrier_sides")
        return _report(source, barrier.name, method, sink, set())
    well_name, product_name = barrier.well_partners[0], barrier.bimolecular_partners[0]
    well = mess.well(well_name)
    product = mess.bimolecular_named(product_name)
    _check_mapping(deposit, barrier, well_name, product, sink)

    energy_usable: set[str] = set()
    _check_species_set(logs, well_name, well.species, product, sink, energy_usable)
    _check_composition(logs, barrier, well_name, product, sink)
    _check_identical_fragments(deposit, product, sink)
    if method == "phase_space_theory":
        _check_phase_space(barrier, product, logs, sink)
    if method == "variational_tst_scan":
        _check_points(deposit, barrier, well_name, well.species, logs, sink)
    if output is not None:
        _check_rate(mess, output, product_name, well_name, sink)
    _check_zero_energy(logs, barrier, well_name, well.species, product, sink)
    if structure is not None:
        _check_structure(structure, product, logs, sink)
    _unstated_fields(deposit, method, barrier, logs, tst, mc_flux, divsur, mess_log_tst_level, mess_log_given, sink)
    return _report(source, barrier.name, method, sink, energy_usable)


def _report(source: str, barrier: str | None, method: str | None, sink: _Sink, energy_usable: set[str]) -> CheckReport:
    return CheckReport(source, barrier, method, tuple(sink.refusals), tuple(sink.findings), frozenset(energy_usable))


def _select_barrier(deposit: Deposit, mess: MessInput, sink: _Sink) -> Barrier | None:
    if deposit.barrier is not None:
        try:
            return mess.barrier(deposit.barrier)
        except MessReadError as exc:
            sink.reject(E.BARRIER_NOT_FOUND, exc.detail, "barrier", barrier=deposit.barrier)
            return None
    if len(mess.barriers) == 1:
        return mess.barriers[0]
    sink.reject(E.MODEL_INCONSISTENT,
                f"the deposit names no barrier and the MESS input has {len(mess.barriers)} "
                f"({', '.join(b.name for b in mess.barriers) or 'none'})", "barrier", reason="barrier_not_stated")
    return None


def _check_method(deposit: Deposit, barrier: Barrier, sink: _Sink) -> str | None:
    """The barrier's method, or ``None`` after a refusal."""
    declared = deposit.method or deposit.method_block
    if deposit.method is not None and deposit.method not in SUPPORTED_METHODS:
        sink.reject(E.METHOD_NOT_SUPPORTED, f"the method {deposit.method} is not deposited by this version: no MESS "
                    "file states its fields", "method", method=deposit.method)
        return None
    found = barrier_method(barrier)
    if found is None:
        sink.reject(E.METHOD_NOT_SUPPORTED,
                    f"barrier {barrier.name} has none of the cores Rotd, PhaseSpaceTheory and Variational, so it states "
                    "no barrierless method this version deposits", f"barrier.{barrier.name}", reason="barrier_core")
        return None
    if declared is not None and declared != found:
        sink.reject(E.MODEL_INCONSISTENT, f"the map states method {declared} but barrier {barrier.name} is a {found} "
                    "barrier", "method", reason="method_contradicts_core", declared=declared, barrier_method=found)
        return None
    return found


def _check_mapping(deposit: Deposit, barrier: Barrier, well_name: str, product, sink: _Sink) -> None:
    expected = [well_name, *(fragment.name for fragment in product.fragments)]
    for name in expected:
        if deposit.species_named(name) is None:
            sink.reject(E.SPECIES_NOT_MAPPED, f"MESS species {name} has no entry in the deposit map",
                        f"species.{name}", reason="not_in_map", species=name)
    for entry in deposit.species:
        if entry.name not in expected:
            sink.reject(E.SPECIES_NOT_MAPPED, f"the map names {entry.name}, which is not a species of barrier "
                        f"{barrier.name} (well {well_name}; fragments {', '.join(expected[1:])})",
                        f"species.{entry.name}", reason="not_on_barrier", species=entry.name)
    if barrier.variational is not None:
        wanted = range(1, len(barrier.variational.points) + 1)
        given = {point.ordinal for point in (deposit.variational_tst_scan.points if deposit.variational_tst_scan else ())}
        for ordinal in wanted:
            if ordinal not in given:
                sink.reject(E.SPECIES_NOT_MAPPED, f"path point {ordinal} of barrier {barrier.name} has no log in the map",
                            f"variational_tst_scan.points.{ordinal}", reason="path_point_not_in_map", ordinal=ordinal)
        for ordinal in sorted(given - set(wanted)):
            sink.reject(E.SPECIES_NOT_MAPPED, f"the map gives a log for path point {ordinal}, but barrier {barrier.name} "
                        f"has {len(wanted)} points", f"variational_tst_scan.points.{ordinal}",
                        reason="path_point_not_in_input", ordinal=ordinal)
        constrained = {point.ordinal for point in
                       (deposit.variational_tst_scan.constrained_opt_logs if deposit.variational_tst_scan else ())}
        for ordinal in wanted:
            if ordinal not in constrained:
                sink.reject(E.SPECIES_NOT_MAPPED, f"path point {ordinal} of barrier {barrier.name} has no constrained "
                            "optimisation log in the map; the point's opt calculation is declared from its own log "
                            "only", f"variational_tst_scan.constrained_opt_logs.{ordinal}",
                            reason="constrained_opt_not_in_map", ordinal=ordinal)


def _check_species_set(logs: DepositLogs, well_name: str, well: Species, product, sink: _Sink,
                       energy_usable: set[str]) -> None:
    pairs = [(well_name, "well", well)] + [(f.name, "fragment", f.species) for f in product.fragments]
    for name, role, species in pairs:
        log = logs.species.get(name)
        if log is None:
            continue
        where = f"species.{name}"
        _check_geometry(species, log, f"{role} {name}", where, sink)
        imaginary = [f for f in log.frequencies_cm1 if f < 0]
        if imaginary:
            sink.reject(E.IMAGINARY_FREQUENCY, f"{role} {name}: the log states {len(imaginary)} imaginary "
                        f"frequencies (lowest {min(imaginary):.1f} cm-1); a minimum has none", where,
                        species=name, frequencies_cm1=[round(f, 4) for f in imaginary])
        else:
            _check_frequencies(species, log, f"{role} {name}", where, sink, point=False)
        _check_symmetry(species, log, name, where, sink)
        _check_degeneracy(species, log, name, where, sink)
        if reused_energy_usable(log):
            energy_usable.add(name)
        else:
            sink.reject(E.LOG_ENERGY_NOT_USABLE,
                        f"{role} {name}: the log states no usable electronic energy (the last step printed a "
                        "correlation energy, is an ONIOM job or printed no SCF Done line)", where, species=name)


def _check_geometry(species: Species, log: GaussianLog, what: str, where: str, sink: _Sink) -> None:
    if species.geometry is None or log.geometry is None:
        return
    unit = _to_angstrom(species.geometry.unit)
    coords = [(a.x * unit, a.y * unit, a.z * unit) for a in species.geometry.atoms]
    why = _geometry_mismatch([a.symbol for a in species.geometry.atoms], coords, log.geometry.symbols,
                             log.geometry.coordinates_angstrom)
    if why is not None:
        sink.reject(E.GEOMETRY_DIFFERS, f"{what}: the MESS geometry differs from the log's: {why}", f"{where}.Geometry",
                    species=what, detail=why)


def _check_frequencies(species: Species, log: GaussianLog, what: str, where: str, sink: _Sink, *, point: bool) -> None:
    if species.frequencies is None:
        return
    given = species.frequencies
    if given.unit != "1/cm":
        sink.reject(E.FREQUENCIES_DIFFER, f"{what}: the MESS frequencies are in {given.unit}, not 1/cm", f"{where}.Frequencies",
                    species=what, reason="unit")
        return
    verdict, factor = compare_frequencies(given.values, log.frequencies_cm1)
    if verdict == "equal":
        return
    if verdict == "scaled":
        sink.find(W.FREQUENCIES_SCALED_FROM_LOG, f"{what}: the MESS frequencies are the log's times {factor}",
                  f"{where}.Frequencies", species=what, factor=factor)
        return
    if verdict == "implausible":
        sink.reject(E.FREQUENCIES_DIFFER, f"{what}: the MESS frequencies are the log's times {factor}, a factor outside "
                    f"{SCALE_FACTOR_RANGE[0]} to {SCALE_FACTOR_RANGE[1]}; they are not a scaling of the log's", f"{where}.Frequencies",
                    species=what, reason="scale_factor_implausible", factor=factor, mess_count=len(given.values),
                    log_count=len(log.frequencies_cm1))
        return
    reason = "differ"
    if verdict == "count":
        reason = "count"
        if point and len(log.frequencies_cm1) == len(given.values) + 1:
            reason = "log_not_projected"
    text = {"count": f"{len(given.values)} in MESS, {len(log.frequencies_cm1)} in the log",
            "log_not_projected": f"MESS has {len(given.values)} (3N-7) and the log prints {len(log.frequencies_cm1)}: the "
                                 "log was not projected (a frequency calculation of the constrained geometry with "
                                 "freq=projected)",
            "differ": "the values differ by more than 0.01 cm-1 and are not the log's times one factor"}[reason]
    sink.reject(E.FREQUENCIES_DIFFER, f"{what}: the MESS frequencies differ from the log's: {text}", f"{where}.Frequencies",
                species=what, reason=reason, mess_count=len(given.values), log_count=len(log.frequencies_cm1))


def _check_symmetry(species: Species, log: GaussianLog, name: str, where: str, sink: _Sink) -> None:
    stated, _ = _own_symmetry(species)
    if stated is None or log.rotational_symmetry_number is None:
        return
    if abs(stated - log.rotational_symmetry_number) > 1e-9:
        sink.find(W.SYMMETRY_NUMBER_DIFFERS_FROM_LOG,
                  f"{name}: MESS states SymmetryFactor {stated:g}, the log's Rotational symmetry number is "
                  f"{log.rotational_symmetry_number}", f"{where}.SymmetryFactor", species=name, mess=stated,
                  log=log.rotational_symmetry_number, point_group=log.point_group)


def _check_degeneracy(species: Species, log: GaussianLog, name: str, where: str, sink: _Sink) -> None:
    ground = _ground_degeneracy(species)
    if ground is None or log.multiplicity is None:
        return
    if ground != log.multiplicity:
        sink.find(W.ELECTRONIC_DEGENERACY_DIFFERS_FROM_LOG,
                  f"{name}: the lowest ElectronicLevels degeneracy is {ground}, the log's multiplicity is "
                  f"{log.multiplicity}", f"{where}.ElectronicLevels", species=name, mess=ground, multiplicity=log.multiplicity)


def _check_composition(logs: DepositLogs, barrier: Barrier, well_name: str, product, sink: _Sink) -> None:
    fragment_logs = [logs.species.get(f.name) for f in product.fragments]
    well_log = logs.species.get(well_name)
    if well_log is None or well_log.geometry is None or any(l is None or l.geometry is None for l in fragment_logs):
        return
    well_comp = _composition(well_log.geometry.symbols)
    total: Counter = Counter()
    for log in fragment_logs:
        total += _composition(log.geometry.symbols)
    if total != well_comp:
        sink.reject(E.MODEL_INCONSISTENT, f"the fragments of {product.name} add up to {_formula(total)} but the well "
                    f"{well_name} is {_formula(well_comp)}", f"barrier.{barrier.name}", reason="stoichiometry",
                    fragments=_formula(total), well=_formula(well_comp))
    if barrier.species is not None and barrier.species.stoichiometry is not None:
        stated = _parse_formula(barrier.species.stoichiometry)
        if stated is None:
            sink.reject(E.MODEL_INCONSISTENT, f"barrier {barrier.name}: Stoichiometry {barrier.species.stoichiometry!r} "
                        "is not a formula", f"barrier.{barrier.name}.Stoichiometry", reason="stoichiometry_unreadable")
        elif stated != well_comp:
            sink.reject(E.MODEL_INCONSISTENT, f"barrier {barrier.name}: Stoichiometry {barrier.species.stoichiometry} "
                        f"differs from the well's {_formula(well_comp)}", f"barrier.{barrier.name}.Stoichiometry",
                        reason="stoichiometry", barrier=barrier.species.stoichiometry, well=_formula(well_comp))


def _check_identical_fragments(deposit: Deposit, product, sink: _Sink) -> None:
    mess_groups = {frozenset(group) for group in identical_fragment_groups(product)}
    by_identity: dict[tuple, list[str]] = {}
    for fragment in product.fragments:
        entry = deposit.species_named(fragment.name)
        if entry is not None:
            by_identity.setdefault((entry.smiles, entry.log), []).append(fragment.name)
    map_groups = {frozenset(names) for names in by_identity.values() if len(names) > 1}
    if mess_groups != map_groups:
        show = lambda groups: sorted(sorted(g) for g in groups)  # noqa: E731
        sink.find(W.IDENTICAL_FRAGMENTS_DISAGREE,
                  f"the map and the MESS input disagree on identical fragments of {product.name}: MESS blocks equal in "
                  f"content {show(mess_groups)}, map entries of one species and log {show(map_groups)}",
                  f"bimolecular.{product.name}", mess_groups=show(mess_groups), map_groups=show(map_groups))


def _check_phase_space(barrier: Barrier, product, logs: DepositLogs, sink: _Sink) -> None:
    core = barrier.species.core.phase_space if barrier.species and barrier.species.core else None
    if core is None:
        return
    where = f"barrier.{barrier.name}"
    exponent = core.potential_power_exponent
    if exponent != int(exponent):
        sink.reject(E.MODEL_INCONSISTENT, f"barrier {barrier.name}: PotentialPowerExponent {exponent:g} is not an integer",
                    f"{where}.PotentialPowerExponent", reason="pst_exponent_not_integer", exponent=exponent)
    geometries = core.fragment_geometries
    if not geometries:
        return
    if len(geometries) != len(product.fragments):
        sink.reject(E.GEOMETRY_DIFFERS, f"barrier {barrier.name}: {len(geometries)} FragmentGeometry blocks for "
                    f"{len(product.fragments)} fragments", f"{where}.FragmentGeometry", reason="fragment_count")
        return
    for geometry, fragment in zip(geometries, product.fragments):
        log = logs.species.get(fragment.name)
        if log is None or log.geometry is None:
            continue
        unit = _to_angstrom(geometry.unit)
        coords = [(a.x * unit, a.y * unit, a.z * unit) for a in geometry.atoms]
        why = _geometry_mismatch([a.symbol for a in geometry.atoms], coords, log.geometry.symbols,
                                 log.geometry.coordinates_angstrom)
        if why is not None:
            sink.reject(E.GEOMETRY_DIFFERS, f"PST FragmentGeometry of {fragment.name} differs from its log: {why}",
                        f"{where}.FragmentGeometry", species=fragment.name, detail=why)


def route_projects(route: str | None) -> bool | None:
    """Whether a Gaussian route asks for projected frequencies (``Freq=Projected``, ``Freq(Projected)``,
    ``Freq=(NoRaman,Projected)``, any case); ``None`` when there is no route to read. The spelled-out option is the
    one Gaussian documents (its Freq page lists ``Projected``)."""
    if route is None:
        return None
    for match in _FREQ_OPTIONS.finditer(route):
        options = next(group for group in match.groups() if group is not None)
        if "projected" in {token.lower() for token in re.split(r"[,\s]+", options) if token}:
            return True
    return False


def _frequency_step_route(log: GaussianLog) -> tuple[bool, str | None]:
    """``(found, route)``: the route of the last step that printed ``Frequencies --`` lines (what the log's frequencies
    are), and whether there is such a step. A log with no job steps is read through its own route."""
    steps = [step for step in log.job_steps if step.printed_frequencies]
    if steps:
        return True, steps[-1].route
    return False, None


def _log_projects(log: GaussianLog) -> bool | None:
    """Whether the step that printed the log's frequencies asked for projected ones; ``None`` when no step printed
    any or that step's route is unknown. In an ``opt=modredundant freq=projected`` log the route of step 1 says
    ``projected`` but the generated frequency step (``Geom=AllCheck ... Freq``) does not, so only the latter counts."""
    found, route = _frequency_step_route(log)
    return route_projects(route) if found else None


def _ascii(text: str | None) -> str:
    return "" if text is None else text.encode("ascii", "replace").decode("ascii")


def _check_points(deposit: Deposit, barrier: Barrier, well_name: str, well: Species, logs: DepositLogs,
                  sink: _Sink) -> None:
    well_log = logs.species.get(well_name)
    if well_log is not None and well_log.geometry is not None:
        well_atoms = _composition(well_log.geometry.symbols)
    elif well.geometry is not None:
        well_atoms = _composition([a.symbol for a in well.geometry.atoms])
    else:
        well_atoms = None
    for ordinal, species in enumerate(barrier.variational.points, 1):
        log = logs.points.get(ordinal)
        if log is None:
            continue
        what, where = f"path point {ordinal}", f"barrier.{barrier.name}.points.{ordinal}"
        if well_atoms is not None and log.geometry is not None and _composition(log.geometry.symbols) != well_atoms:
            sink.reject(E.MODEL_INCONSISTENT, f"{what}: the log is {_formula(_composition(log.geometry.symbols))} but the "
                        f"well {well_name} is {_formula(well_atoms)}", where, reason="path_point_composition",
                        ordinal=ordinal)
        _check_geometry(species, log, what, where, sink)
        _check_point_against_constrained(log, logs.constrained.get(ordinal), well_atoms, what, where, ordinal, sink)
        imaginary = [f for f in log.frequencies_cm1 if f < 0]
        if imaginary and _log_projects(log) is not False:
            sink.reject(E.IMAGINARY_FREQUENCY, f"{what}: the projected frequencies of the log include {len(imaginary)} "
                        f"imaginary one(s) (lowest {min(imaginary):.1f} cm-1); the freq calculation of a point is filed "
                        "on the adduct, a minimum, and the reaction coordinate is projected out of it", f"{where}.Frequencies",
                        species=what, reason="path_point_imaginary_frequency",
                        frequencies_cm1=[round(f, 4) for f in imaginary])
        if _log_projects(log) is False:
            route = _ascii(_frequency_step_route(log)[1]).strip()
            mess_count = len(species.frequencies.values) if species.frequencies else None
            sink.reject(E.FREQUENCIES_DIFFER, f"{what}: the route of the step that printed the log's "
                        f"{len(log.frequencies_cm1)} frequencies has no Freq=Projected ({route}), so they are not the "
                        f"projected ones MESS states ({mess_count} values)", f"{where}.Frequencies", species=what,
                        reason="log_not_projected", mess_count=mess_count, log_count=len(log.frequencies_cm1))
        else:
            _check_frequencies(species, log, what, where, sink, point=True)
        _check_degeneracy(species, log, what, where, sink)
    _check_path_coordinate(deposit, barrier, well_name, well_log, well, logs, sink)


def _check_point_against_constrained(log: GaussianLog, constrained: GaussianLog | None, well_atoms: Counter | None,
                                     what: str, where: str, ordinal: int, sink: _Sink) -> None:
    """The point's constrained optimisation log is the adduct's and its final geometry is the point's (the projected
    frequency job reads its structure from that job's checkpoint, so the two agree)."""
    if constrained is None or constrained.geometry is None or log.geometry is None:
        return
    if well_atoms is not None and _composition(constrained.geometry.symbols) != well_atoms:
        sink.reject(E.MODEL_INCONSISTENT, f"{what}: the constrained optimisation log is "
                    f"{_formula(_composition(constrained.geometry.symbols))} but the well is {_formula(well_atoms)}",
                    f"variational_tst_scan.constrained_opt_logs.{ordinal}", reason="constrained_log_composition",
                    ordinal=ordinal)
        return
    why = _geometry_mismatch(log.geometry.symbols, log.geometry.coordinates_angstrom, constrained.geometry.symbols,
                             constrained.geometry.coordinates_angstrom)
    if why is not None:
        sink.reject(E.GEOMETRY_DIFFERS, f"{what}: the geometry of the projected frequency log differs from the final "
                    f"geometry of the constrained optimisation log: {why}", f"{where}.Geometry", species=what,
                    reason="point_differs_from_constrained_opt", ordinal=ordinal, detail=why)


def _bond(pair: Sequence[int]) -> tuple[int, int]:
    return (min(pair), max(pair))


def _check_path_coordinate(deposit: Deposit, barrier: Barrier, well_name: str, well_log: GaussianLog | None,
                           well: Species, logs: DepositLogs, sink: _Sink) -> None:
    """The frozen bond of the constrained optimisation logs against the map's ``path_coordinate``, and the atoms it
    names against the adduct's."""
    block = deposit.variational_tst_scan
    if block is None:
        return
    points = len(barrier.variational.points)
    where = "variational_tst_scan.constrained_opt_logs"
    for entry in block.constrained_opt_logs:
        if entry.ordinal > points:
            sink.reject(E.MODEL_INCONSISTENT, f"constrained optimisation {entry.ordinal}: barrier {barrier.name} has "
                        f"{points} path points", f"{where}.{entry.ordinal}", reason="constrained_ordinal_not_a_point",
                        ordinal=entry.ordinal)
    bonds: set[tuple[int, int]] = set()
    for ordinal, log in sorted(logs.constrained.items()):
        if not log.frozen_bonds:
            sink.reject(E.MODEL_INCONSISTENT, f"constrained optimisation {ordinal}: the log states no frozen bond (no "
                        "'B i j F' line in its ModRedundant input)", f"{where}.{ordinal}",
                        reason="constrained_log_no_frozen_bond", ordinal=ordinal)
        elif len(log.frozen_bonds) == 1:
            bonds.add(_bond(log.frozen_bonds[0]))
    stated = block.path_coordinate
    if stated is None:
        return
    atoms = None
    if well_log is not None and well_log.geometry is not None:
        atoms = len(well_log.geometry.symbols)
    elif well.geometry is not None:
        atoms = len(well.geometry.atoms)
    if atoms is not None and max(stated) > atoms:
        sink.reject(E.MODEL_INCONSISTENT, f"path_coordinate {list(stated)} names an atom beyond the {atoms} atoms of "
                    f"the adduct {well_name}", "variational_tst_scan.path_coordinate",
                    reason="path_coordinate_out_of_range", path_coordinate=list(stated), atoms=atoms)
    if len(bonds) == 1 and _bond(stated) not in bonds:
        (bond,) = bonds
        sink.reject(E.MODEL_INCONSISTENT, f"path_coordinate {list(stated)} contradicts the frozen bond {list(bond)} the "
                    "constrained optimisation logs state", "variational_tst_scan.path_coordinate",
                    reason="path_coordinate_contradicts_logs", path_coordinate=list(stated), frozen_bond=list(bond))


def _check_rate(mess: MessInput, output: MessOutput, product_name: str, well_name: str, sink: _Sink) -> None:
    where = f"output.{product_name}->{well_name}"
    if output.bimolecular_rate_unit != _RATE_UNIT:
        sink.reject(E.NO_USABLE_RATE, f"the output states the bimolecular rate in {output.bimolecular_rate_unit}, not "
                    f"{_RATE_UNIT}", where, reason="unit", unit=output.bimolecular_rate_unit)
        return
    values: list[float | None] = []
    for temperature in mess.temperatures_as_run:
        try:
            values.append(output.high_pressure_rate(product_name, well_name, temperature))
        except KeyError:
            values.append(None)
    if not any(v is not None for v in values):
        sink.reject(E.NO_USABLE_RATE, f"the output has no k-infinity for {product_name} -> {well_name} at any of "
                    f"{len(values)} temperatures (a missing table, or *** everywhere)", where, reason="all_missing")


def _total_energy(log: GaussianLog, *, point: bool) -> tuple[float | None, str | None]:
    """``(E(SCF) + ZPE in Hartree, None)`` or ``(None, reason)``."""
    if log.electronic_energy_hartree is None:
        return None, "electronic_energy_none"
    if point:
        return log.electronic_energy_hartree + 0.5 * sum(log.frequencies_cm1) / _CM1_PER_HARTREE, None
    if log.zero_point_correction_hartree is not None:
        return log.electronic_energy_hartree + log.zero_point_correction_hartree, None
    if log.geometry is not None and len(log.geometry.symbols) == 1:
        return log.electronic_energy_hartree, None  # a single atom has no vibration
    return None, "zero_point_not_printed"


def _check_zero_energy(logs: DepositLogs, barrier: Barrier, well_name: str, well: Species, product, sink: _Sink) -> None:
    ground = product.ground_energy

    def skip(what: str, where: str, reason: str, detail: str) -> None:
        sink.find(W.ZERO_ENERGY_NOT_CHECKED, f"{what}: ZeroEnergy not compared with the logs: {detail}", where,
                  species=what, reason=reason)

    for fragment in product.fragments:
        if fragment.species.kind == "Atom":
            continue
        if fragment.species.zero_energy is None and fragment.species.electronic_energy is None:
            sink.reject(E.MODEL_INCONSISTENT, f"fragment {fragment.name} of {product.name} states neither ZeroEnergy nor "
                        "ElectronicEnergy; MESS stops on it", f"bimolecular.{product.name}.{fragment.name}",
                        reason="fragment_energy_not_stated", fragment=fragment.name)
            return
        if fragment.species.zero_energy is None:
            skip(f"well {well_name}", f"species.{well_name}.ZeroEnergy", "fragment_electronic_energy",
                 f"fragment {fragment.name} states an ElectronicEnergy and no ZeroEnergy, so its ground (the electronic "
                 "energy plus the lowest level, the zero-point energy and the core's ground) is not recomputed here")
            return
    fragments = 0.0
    for fragment in product.fragments:
        log = logs.species.get(fragment.name)
        if log is None:
            return  # the log is refused already
        energy, reason = _total_energy(log, point=False)
        if energy is None:
            skip(f"well {well_name}", f"species.{well_name}.ZeroEnergy", f"fragment_{reason}",
                 f"fragment {fragment.name}: {reason.replace('_', ' ')}")
            return
        fragments += energy
    ground_kcal = _kcal(ground.value, ground.unit)
    if ground_kcal is None:
        skip(f"well {well_name}", f"bimolecular.{product.name}.GroundEnergy", "energy_unit_unknown",
             f"GroundEnergy unit {ground.unit} is unknown")
        return
    fragment_zero = 0.0
    for fragment in product.fragments:
        value = _fragment_ground_kcal(fragment.species)
        if value is None:
            skip(f"well {well_name}", f"species.{well_name}.ZeroEnergy", "energy_unit_unknown",
                 f"an energy unit of fragment {fragment.name} is unknown")
            return
        fragment_zero += value
    reference = ground_kcal + fragment_zero  # MESS: the bimolecular's energy, on the scale of the wells' ZeroEnergy
    _compare_energy(f"well {well_name}", f"species.{well_name}.ZeroEnergy", well, logs.species.get(well_name), False,
                    fragments, reference, sink, skip)
    if barrier.variational is not None:
        for ordinal, species in enumerate(barrier.variational.points, 1):
            _compare_energy(f"path point {ordinal}", f"barrier.{barrier.name}.points.{ordinal}.ZeroEnergy", species,
                            logs.points.get(ordinal), True, fragments, reference, sink, skip)


def _fragment_ground_kcal(species: Species) -> float | None:
    """What MESS adds to a bimolecular's ``GroundEnergy`` for one fragment, in kcal/mol: an RRHO's ``ZeroEnergy``; an
    ``Atom``'s lowest ``ElectronicLevels`` energy (0 when it lists none; the levels' own unit, 1/cm when none is
    written). ``None`` when a unit is unknown. The caller has dealt with an RRHO that states no ``ZeroEnergy``."""
    if species.kind == "Atom":
        levels = species.electronic_levels
        if levels is None or not levels.levels:
            return 0.0
        return _kcal(min(level.energy for level in levels.levels), levels.unit or "1/cm")
    return _kcal(species.zero_energy.value, species.zero_energy.unit)


def _compare_energy(what, where, species: Species, log: GaussianLog | None, point: bool, fragments: float,
                    reference_kcal: float, sink: _Sink, skip) -> None:
    """``reference_kcal`` is GroundEnergy plus the fragments' grounds (an RRHO's ZeroEnergy, an Atom's lowest level): the
    energy MESS gives the separated fragments, which the logs' ``fragments`` sum (Hartree) stands for."""
    if log is None:
        return
    if species.zero_energy is None:
        skip(what, where, "zero_energy_not_stated", "the input states no ZeroEnergy")
        return
    stated = _kcal(species.zero_energy.value, species.zero_energy.unit)
    if stated is None:
        skip(what, where, "energy_unit_unknown", f"ZeroEnergy unit {species.zero_energy.unit} is unknown")
        return
    energy, reason = _total_energy(log, point=point)
    if energy is None:
        skip(what, where, reason, reason.replace("_", " "))
        return
    from_logs = (energy - fragments) * _KCAL_PER_HARTREE
    relative = stated - reference_kcal
    difference = relative - from_logs
    if abs(difference) > ZERO_ENERGY_THRESHOLD_KCAL_MOL:
        sink.find(W.ZERO_ENERGY_DIFFERS_FROM_LOGS,
                  f"{what}: MESS ZeroEnergy less the bimolecular's GroundEnergy and its fragments' ZeroEnergy is "
                  f"{relative:.3f} kcal/mol, the logs give {from_logs:.3f} (difference {difference:.3f}; threshold "
                  f"{ZERO_ENERGY_THRESHOLD_KCAL_MOL})", where,
                  species=what, mess_kcal_mol=round(relative, 4), logs_kcal_mol=round(from_logs, 4),
                  difference_kcal_mol=round(difference, 4), threshold_kcal_mol=ZERO_ENERGY_THRESHOLD_KCAL_MOL)


def _check_structure(structure: StructureInput, product, logs: DepositLogs, sink: _Sink) -> None:
    where = "vrc_tst.structure_input"
    if len(structure.fragments) != len(product.fragments):
        sink.find(W.STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG,
                  f"structure.inp holds {len(structure.fragments)} fragments, the bimolecular {product.name} has "
                  f"{len(product.fragments)}", where, reason="fragment_count")
        return
    for block, fragment in zip(structure.fragments, product.fragments):
        log = logs.species.get(fragment.name)
        if log is None or log.geometry is None:
            continue
        coords = [(a.x, a.y, a.z) if a.x is not None else None for a in block.atoms]
        if any(c is None for c in coords):  # Monoatomic: no coordinates, the element and the count only
            symbols_ok = [_symbol(a.symbol) for a in block.atoms] == [_symbol(s) for s in log.geometry.symbols]
            why = None if symbols_ok else (f"element sequence {' '.join(a.symbol for a in block.atoms)} against "
                                           f"{' '.join(log.geometry.symbols)}")
        else:
            why = _geometry_mismatch([a.symbol for a in block.atoms], coords, log.geometry.symbols,
                                     log.geometry.coordinates_angstrom)
        if why is not None:
            sink.find(W.STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG,
                      f"structure.inp fragment {fragment.name} differs from its log: {why}", where,
                      species=fragment.name, detail=why)


def _unstated_fields(deposit: Deposit, method: str, barrier: Barrier, logs: DepositLogs, tst: TstInput | None,
                     mc_flux: McFluxInput | None, divsur: DivsurInput | None, mess_log_tst_level: str | None,
                     mess_log_given: bool, sink: _Sink) -> None:
    def missing(name: str, why: str) -> None:
        sink.find(W.BARRIERLESS_FIELD_NOT_STATED, f"{method}: {name} is not stated ({why}); it will be left out",
                  name, field=name, method=method, why=why)

    if method == "vrc_tst":
        block = deposit.vrc_tst
        if block is None or block.sampling_level is None:
            missing("sampling_level_of_theory", "the map gives no sampling_level")
        if block is None or block.correction_level is None:
            missing("correction_level", "the map gives no correction_level (no file states it)")
        if block is None or block.dynamical_correction_factor is None:
            missing("dynamical_correction_factor", "the map gives none; no VaReCoF or MESS keyword carries it")
        if tst is None or mc_flux is None or tst.face_weights is None:
            missing("facets_sampled", "needs tst.inp with a face list and the mc_flux.inp that made the flux file")
        else:
            try:
                facets_covered(tst, mc_flux)
            except MessReadError as exc:
                missing("facets_sampled", f"mc_flux.inp and tst.inp disagree ({exc.code})")
        if divsur is None or divsur.facets_total is None:
            missing("facets_total", "needs a divsur.inp with one face total")
    elif method == "phase_space_theory":
        core = barrier.species.core.phase_space if barrier.species and barrier.species.core else None
        if (core is None or core.tst_level is None) and mess_log_tst_level is None:
            missing("tst_level", "no TSTLevel in the input" + ("" if mess_log_given else " and no MESS log given")
                    + (" and none in the MESS log" if mess_log_given else ""))
        block = deposit.phase_space_theory
        if block is None or block.prefactor_source is None:
            missing("prefactor_source", "the map gives none; the prefactor in the input is not stated to be computed")
    else:
        block = deposit.variational_tst_scan
        bonds = {tuple(_bond(b) for b in log.frozen_bonds) for log in logs.constrained.values()}
        from_logs = len(bonds) == 1 and len(next(iter(bonds))) == 1
        if not from_logs and (block is None or block.path_coordinate is None):
            missing("path_coordinate", "the constrained optimisation logs state no single agreed frozen bond and the "
                    "map gives none")
