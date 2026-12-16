"""The producer-agnostic pieces of a kinetics block: the rate fields, the source links, the marks.

A producer reads its own files, resolves its own unit strings and wording, and hands plain values to
these functions; nothing here reads a file or names a producer.

* :func:`arrhenius_fields` turns a rate's numbers and TCKDB unit enums into the Arrhenius and
  modified-Arrhenius fields of ``BundleKineticsIn``, and returns what it left out as structured
  :class:`ArrheniusFinding` values for the producer to word and report.
* :func:`source_calculation_links` builds the ``source_calculations`` list from calculation keys.
* :func:`mark_interpretation` marks a value the producer states as its own interpretation, in the
  block's ``note`` and in the sidecar.
* :func:`calculation_multiplicities` and :func:`reused_result_origin` are the two small helpers a
  reaction bundle's builders share.
* :func:`fit_modified_arrhenius` fits the modified Arrhenius form to a table of rates. It is arithmetic: a
  producer that sends the result states, in its payload and its sidecar, that the fit is its own.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field as _dataclass_field
from enum import Enum
from typing import Any, NamedTuple

import numpy as np
from tckdb_schemas.enums import KineticsCalculationRole
from tckdb_schemas.fragments.kinetics_arrhenius import arrhenius_a_refusal

from tckdb_core.adapter_warnings import AdapterWarning, WarningSink
from tckdb_core.warning_codes import CodedEnum

# ``BundleKineticsIn.t0_k``: 0 < t0_k <= 10000 K (tckdb-schemas 0.63).
MAX_ARRHENIUS_T0_K = 10000.0


class _T0NotStated:
    """The type of :data:`T0_NOT_STATED`."""

    def __repr__(self) -> str:
        return "T0_NOT_STATED"


#: ``t0_k`` when the source has no reference temperature at all. A source that predates the key is read
#: as the 1 K convention (no ``t0_k`` is sent: 1 K is TCKDB's default). ``None`` or an unusable number is
#: a stated-but-unknown T0, which is not evidence for 1 K, and drops ``a``.
T0_NOT_STATED: Any = _T0NotStated()


class ArrheniusFindingKind(str, Enum):
    """What :func:`arrhenius_fields` left out or changed, and why. Not a warning code: the producer maps it."""

    #: ``value`` is not a number; the field is left out. ``detail`` is the parse error text.
    MALFORMED = "malformed"
    #: ``a`` is zero, negative or not finite: the whole record is refused. ``detail`` is TCKDB's code for it and
    #: ``context`` its context.
    A_NOT_POSITIVE = "a_not_positive"
    #: ``a`` or ``ea`` has no TCKDB unit, so the magnitude and its unit are both left out. ``value`` is the number.
    UNIT_NOT_RECOGNIZED = "unit_not_recognized"
    #: ``t0_k`` is not a number in (0, 10000] K, so ``a`` and ``a_units`` are left out. ``detail`` says why.
    T0_UNUSABLE = "t0_unusable"
    #: ``tmin_k`` or ``tmax_k`` is zero or negative; the field is left out.
    NON_POSITIVE = "non_positive"
    #: ``d_ea`` has no unit that is the sent ``reported_ea_units``; ``d_reported_ea`` is left out.
    #: ``context["reported_ea_units_sent"]`` says whether the Ea pair was sent.
    D_EA_UNIT_AMBIGUOUS = "d_ea_unit_ambiguous"
    #: ``a_uncertainty`` is a multiplicative factor below 1; it is left out.
    A_UNCERTAINTY_BELOW_ONE = "a_uncertainty_below_one"


@dataclass(frozen=True)
class ArrheniusFinding:
    """One thing :func:`arrhenius_fields` left out, in the producer-neutral terms of the contract.

    ``quantity`` names the field in the contract's terms (``a``, ``n``, ``t0_k``, ``ea``, ``tmin_k``,
    ``tmax_k``, ``n_uncertainty``, ``d_ea``, ``a_uncertainty``), never the producer's key for it.
    """

    kind: ArrheniusFindingKind
    quantity: str
    value: Any = None
    detail: str | None = None
    context: Mapping[str, Any] = _dataclass_field(default_factory=dict)


class ArrheniusFields(NamedTuple):
    """The result of :func:`arrhenius_fields`.

    ``fields`` is the dict of fields to merge into the kinetics block, in the order they are sent, or ``None``
    when the record is refused (an A that is not a finite number above zero; ``findings`` then ends with the
    ``a_not_positive`` finding). ``findings`` is every omission, in the order it was decided.
    """

    fields: dict[str, Any] | None
    findings: tuple[ArrheniusFinding, ...]


def arrhenius_fields(
    *,
    a: Any = None,
    a_units: str | None = None,
    n: Any = None,
    t0_k: Any,
    ea: Any = None,
    ea_units: str | None = None,
    tmin_k: Any = None,
    tmax_k: Any = None,
    n_uncertainty: Any = None,
    d_ea: Any = None,
    d_ea_units: str | None = None,
    a_uncertainty: Any = None,
    field: str = "kinetics[0]",
) -> ArrheniusFields:
    """The rate fields of a ``BundleKineticsIn`` from a producer's plain values.

    ``a_units``, ``ea_units`` and ``d_ea_units`` are TCKDB enum values (``ArrheniusAUnits``,
    ``ActivationEnergyUnits``), already resolved by the producer; ``None`` means the producer has no unit for the
    magnitude. The numbers are the producer's raw values: a value ``float()`` rejects with ``TypeError``,
    ``ValueError`` or ``OverflowError`` (a string that is not a number, a list, an integer too large for a float) is
    left out and reported as ``MALFORMED``, not raised; the exception is an integer too large for a float given as ``a``,
    which refuses the record as an infinite ``a`` does. A magnitude is never sent without its unit: ``a`` and ``a_units`` go together, as do
    ``reported_ea`` and ``reported_ea_units``, and ``d_reported_ea`` only beside the unit it was stated in.

    * ``a`` follows the sign rule of TCKDB's own function (``arrhenius_a_refusal``): zero, a negative number or
      one that is not finite refuses the whole record (``fields`` is ``None``), whether or not ``a`` would be sent.
    * ``t0_k`` is required, so that no default applies to a producer that did not choose one: it is the reference
      temperature of ``k = a (T/t0_k)**n exp(-ea/RT)``, and ``a`` is sent unnormalised. 1 K is sent as nothing
      (TCKDB's default). :data:`T0_NOT_STATED`, which a producer passes when its source has no reference
      temperature at all, reads as 1 K (a producer decides that reading for its own source); ``None`` or a value
      outside (0, 10000] drops ``a`` and ``a_units``.
    * ``d_ea`` is sent only when ``d_ea_units`` equals ``ea_units`` and the Ea pair is sent (TCKDB has one Ea unit
      per record).
    * ``a_uncertainty`` is a multiplicative factor (the true A lies in [A/f, A*f]) and is sent verbatim with
      ``a_uncertainty_kind: multiplicative``; a factor below 1 is left out.

    The keys come back in the order a payload has always carried them: ``a``, ``a_units``, ``n``, ``t0_k``,
    ``reported_ea``, ``reported_ea_units``, ``tmin_k``, ``tmax_k``, ``n_uncertainty``, ``d_reported_ea``,
    ``a_uncertainty``, ``a_uncertainty_kind``.
    """
    block: dict[str, Any] = {}
    findings: list[ArrheniusFinding] = []

    if a is not None:
        try:
            a_value = float(a)
        except OverflowError:
            # An integer too large for a float is a number, not a malformed one: it is not finite as a float, and
            # TCKDB's own rule refuses a pre-exponential factor that is not finite, the sign of the integer given.
            a_value = math.inf if a > 0 else -math.inf
            refusal = arrhenius_a_refusal(a_value, field=f"{field}.a", alone=True)
            if refusal is None:  # pragma: no cover - the rule refuses every non-finite factor
                findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, "a", a, "too large for a float"))
            else:
                findings.append(ArrheniusFinding(
                    ArrheniusFindingKind.A_NOT_POSITIVE, "a", a_value, refusal.code, dict(refusal.context)))
                return ArrheniusFields(None, tuple(findings))
        except (TypeError, ValueError) as exc:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, "a", a, str(exc)))
        else:
            refusal = arrhenius_a_refusal(a_value, field=f"{field}.a", alone=True)
            if refusal is not None:
                findings.append(ArrheniusFinding(
                    ArrheniusFindingKind.A_NOT_POSITIVE, "a", a_value, refusal.code, dict(refusal.context)))
                return ArrheniusFields(None, tuple(findings))
            if a_units is None:
                findings.append(ArrheniusFinding(ArrheniusFindingKind.UNIT_NOT_RECOGNIZED, "a", a_value))
            else:
                block["a"] = a_value
                block["a_units"] = a_units

    if n is not None:
        try:
            block["n"] = float(n)
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, "n", n, str(exc)))

    if "a" in block and t0_k is not T0_NOT_STATED:
        try:
            if isinstance(t0_k, bool):
                raise ValueError("T0_k must be a number")
            t0 = float(t0_k)
            if not math.isfinite(t0) or not 0 < t0 <= MAX_ARRHENIUS_T0_K:
                raise ValueError(
                    f"T0_k must satisfy 0 < t0_k <= {MAX_ARRHENIUS_T0_K:g} K (tckdb-schemas 0.63)")
            if t0 != 1.0:
                block["t0_k"] = t0
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.T0_UNUSABLE, "t0_k", t0_k, str(exc)))
            block.pop("a", None)
            block.pop("a_units", None)

    if ea is not None:
        try:
            ea_value = float(ea)
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, "ea", ea, str(exc)))
        else:
            if ea_units is None:
                findings.append(ArrheniusFinding(ArrheniusFindingKind.UNIT_NOT_RECOGNIZED, "ea", ea_value))
            else:
                block["reported_ea"] = ea_value
                block["reported_ea_units"] = ea_units

    for quantity, value in (("tmin_k", tmin_k), ("tmax_k", tmax_k)):
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, quantity, value, str(exc)))
            continue
        if number <= 0:
            findings.append(ArrheniusFinding(ArrheniusFindingKind.NON_POSITIVE, quantity, value))
            continue
        block[quantity] = number

    if n_uncertainty is not None:
        try:
            block["n_uncertainty"] = float(n_uncertainty)
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(
                ArrheniusFindingKind.MALFORMED, "n_uncertainty", n_uncertainty, str(exc)))

    if d_ea is not None:
        if d_ea_units is not None and d_ea_units == ea_units and "reported_ea_units" in block:
            try:
                block["d_reported_ea"] = float(d_ea)
            except (TypeError, ValueError, OverflowError) as exc:
                findings.append(ArrheniusFinding(ArrheniusFindingKind.MALFORMED, "d_ea", d_ea, str(exc)))
        else:
            findings.append(ArrheniusFinding(
                ArrheniusFindingKind.D_EA_UNIT_AMBIGUOUS, "d_ea", d_ea,
                context={"reported_ea_units_sent": "reported_ea_units" in block}))

    if a_uncertainty is not None:
        try:
            factor = float(a_uncertainty)
        except (TypeError, ValueError, OverflowError) as exc:
            findings.append(ArrheniusFinding(
                ArrheniusFindingKind.MALFORMED, "a_uncertainty", a_uncertainty, str(exc)))
        else:
            if factor < 1.0:
                findings.append(ArrheniusFinding(
                    ArrheniusFindingKind.A_UNCERTAINTY_BELOW_ONE, "a_uncertainty", a_uncertainty))
            else:
                block["a_uncertainty"] = factor
                block["a_uncertainty_kind"] = "multiplicative"

    return ArrheniusFields(block, tuple(findings))


def source_calculation_links(
    *,
    reactant_energy_keys: Iterable[str | None] = (),
    product_energy_keys: Iterable[str | None] = (),
    ts_energy_key: str | None = None,
    ts_freq_key: str | None = None,
    ts_irc_key: str | None = None,
    path_points: Iterable[tuple[str, int, float]] = (),
) -> list[dict[str, Any]]:
    """The kinetics ``source_calculations`` list from calculation keys: the links the producer has evidence for.

    Each reactant and product contributes the key of its energy calculation under ``reactant_energy`` and
    ``product_energy``. A key that is ``None`` or empty is skipped, and a (key, role) pair that is already linked is
    not linked twice (a species on both sides keeps both its links; the schema refuses a repeated pair). The
    transition state contributes ``ts_energy``, ``freq`` (the TS frequency, in the kinetics roles) and ``irc``.
    ``path_points`` is a sequence of ``(calculation_key, path_ordinal, path_coordinate_angstrom)``, each a
    ``reaction_path_point`` link (``path_ordinal`` from 1, the coordinate in angstrom). A repeated reactant or product
    key is skipped, but a calculation given as a path point twice raises ``ValueError`` (one calculation is one point,
    and the contract refuses a repeated pair); the values are the producer's own to get right (the schema checks them).
    Order: reactants, products, ``ts_energy``, ``freq``, ``irc``, then the path points. Anything missing is omitted,
    never invented.
    """
    links: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    roles = KineticsCalculationRole
    for role, keys in ((roles.reactant_energy, reactant_energy_keys), (roles.product_energy, product_energy_keys)):
        for key in keys:
            if key and (key, role.value) not in seen:
                seen.add((key, role.value))
                links.append({"calculation_key": key, "role": role.value})
    for role, key in ((roles.ts_energy, ts_energy_key), (roles.freq, ts_freq_key), (roles.irc, ts_irc_key)):
        if key:
            links.append({"calculation_key": key, "role": role.value})
    for key, ordinal, coordinate in path_points:
        if (key, roles.reaction_path_point.value) in seen:
            raise ValueError(
                f"calculation {key!r} is linked as reaction_path_point twice; a calculation is one path point")
        seen.add((key, roles.reaction_path_point.value))
        links.append({
            "calculation_key": key, "role": roles.reaction_path_point.value,
            "path_ordinal": ordinal, "path_coordinate_angstrom": coordinate})
    return links


def mark_interpretation(
    block: dict[str, Any],
    sentence: str,
    code: str,
    sink: WarningSink | None,
    context: Mapping[str, Any],
    *,
    field: str | None = None,
) -> None:
    """Mark a value the producer states as its own interpretation, in the block's ``note`` and the sidecar.

    A field with no origin marker in the schema (a direction, a determination, a fit the producer made) is
    visibly an interpretation only if the payload says so. This appends ``sentence`` to the block's ``note``
    on a new line (never altering what is there) and, when ``sink`` is given, reports ``code`` with the same
    sentence as its message on ``field``, with ``context`` as the warning's context. The producer owns the
    sentence, the code and the context. ``sink`` must be a :class:`WarningSink` (a plain list has no producer tag to
    render the warning with) or ``None``; anything else raises ``TypeError`` before the note is touched.
    """
    if sink is not None and not isinstance(sink, WarningSink):
        raise TypeError(
            f"sink must be a WarningSink or None, not {type(sink).__name__}: only a sink knows the producer tag "
            "the warning is rendered with")
    existing = block.get("note")
    block["note"] = f"{existing}\n{sentence}" if existing else sentence
    if sink is not None:
        sink.append(AdapterWarning(code, sentence, field, dict(context)))


def calculation_multiplicities(
    species_blocks: Sequence[Mapping[str, Any]], ts_block: Mapping[str, Any] | None,
) -> dict[str, int]:
    """``{calculation key: multiplicity of the participant that owns it}`` for a reaction bundle."""
    out: dict[str, int] = {}
    for block in species_blocks:
        multiplicity = (block.get("species_entry") or {}).get("multiplicity")
        if multiplicity is None:
            continue
        for calc in [block["conformers"][0]["calculation"], *block.get("calculations", ())]:
            if calc.get("key"):
                out[calc["key"]] = multiplicity
    if ts_block is not None and ts_block.get("multiplicity") is not None:
        for calc in ts_block.get("calculations") or ():
            if calc.get("key"):
                out[calc["key"]] = ts_block["multiplicity"]
    return out


def reused_result_origin(calc_type: str, reason: str, producer: str) -> dict[str, Any]:
    """The ``tckdb_origin`` of a calculation whose result is reused from another calculation of the same record.

    Lives under ``parameters_json.tckdb_origin`` on the calculation row. The edge between calculations carries the
    relational link; this carries the qualifier (this row's energy is reused, not freshly computed), so a reader can
    tell it from an independently executed job. TCKDB has no composite calculation type: a composite job is filed as
    the record's ``opt`` calculation (it produced the geometry), so ``calc_type`` ``composite`` reads as reused from
    that ``opt`` row, with ``source_job`` naming the composite job. ``reason`` is the producer's own sentence for why
    the result is reused; ``producer`` names it.
    """
    reused_from = (
        {"calculation_type": "opt", "source_job": "composite"}
        if calc_type == "composite"
        else {"calculation_type": calc_type}
    )
    return {
        "origin_kind": "reused_result",
        "reused_from": reused_from,
        "reason": reason,
        "independent_ess_job": False,
        "producer": producer,
    }


#: The largest condition number of the fit's design matrix, measured where it does not depend on ``t0_k`` or on the
#: units: an intercept column and the ln T and 1/T columns, each centred and scaled to unit length (a different ``t0_k``
#: only adds a multiple of the intercept to the ln(T/t0) column). The three parameters of a modified Arrhenius form are
#: only separated by a temperature range wide enough that ln T and 1/T are not the same line. Measured: a table of
#: 200 to 3000 K gives 6, seven points over 300 to 2000 K 8, five points over 300 to 500 K 27, three points over 290 to
#: 310 K 208, over 1000 to 1050 K 284 and over 1500 to 1600 K 215; 298, 299 and 300 K give 2.1e3, 300, 301 and 302 K
#: 2.1e3, and 300, 300.0001 and 300.0002 K 2e7. The limit sits between the narrowest span that is kept and the
#: widest that is refused.
MAX_FIT_CONDITION_NUMBER = 1e3

#: ``ln`` of the largest float; ``exp`` of a larger ``ln a`` overflows.
_MAX_LN_FLOAT = math.log(sys.float_info.max)

#: The gas constant of the fit's activation energy, kJ/(mol K) (CODATA 2018: 8.314462618 J/(mol K)).
GAS_CONSTANT_KJ_MOL_K = 8.314462618e-3


class KineticsFitErrorCode(CodedEnum):
    """Why :func:`fit_modified_arrhenius` refused. These are errors of the input, not warnings."""

    LENGTHS_DIFFER = (
        "kinetics_fit_lengths_differ",
        "The temperatures and the rate values are not the same number of points.",
    )
    TOO_FEW_POINTS = (
        "kinetics_fit_too_few_points",
        "Fewer than three points: a modified Arrhenius fit has three parameters.",
    )
    TEMPERATURE_NOT_POSITIVE = (
        "kinetics_fit_temperature_not_positive",
        "A temperature is not a finite number above zero kelvin.",
    )
    RATE_NOT_POSITIVE = (
        "kinetics_fit_rate_not_positive",
        "A rate value is not a finite number above zero (the fit is on ln k). The producer drops a value its source "
        "does not state before fitting.",
    )
    T0_NOT_POSITIVE = (
        "kinetics_fit_t0_not_positive",
        "The reference temperature t0_k is not a finite number above zero kelvin.",
    )
    FIT_ILL_CONDITIONED = (
        "kinetics_fit_ill_conditioned",
        "The temperatures are too close together to determine three parameters: the condition number of the "
        "column-scaled design matrix is above the limit, so the fitted values would be set by rounding in the rates.",
    )
    FIT_NOT_FINITE = (
        "kinetics_fit_not_finite",
        "A fitted parameter or a fitted rate is not a finite number (the rates span more than a float holds).",
    )
    TEMPERATURES_DEGENERATE = (
        "kinetics_fit_temperatures_degenerate",
        "The points do not span three distinct temperatures, so the three parameters are not determined.",
    )


class KineticsFitError(ValueError):
    """The fit was refused. ``code`` is a :class:`KineticsFitErrorCode`; the text is ``[code] detail`` and ASCII."""

    def __init__(self, code: KineticsFitErrorCode, detail: str):
        detail = detail.encode("ascii", "replace").decode("ascii")   # a value in the text can carry any character
        self.code = code
        self.detail = detail
        super().__init__(f"[{code}] {detail}")


@dataclass(frozen=True)
class ModifiedArrheniusFit:
    """A fitted ``k = a (T/t0_k)**n exp(-ea_kj_mol / (R T))``.

    ``a`` has the unit of the rate values fitted; ``points`` are the ``(temperature_k, rate)`` pairs used, in the
    order given; ``max_relative_deviation`` is the largest ``|k_fit / k - 1|`` over them.
    """

    a: float
    n: float
    ea_kj_mol: float
    t0_k: float
    tmin_k: float
    tmax_k: float
    points: tuple[tuple[float, float], ...]
    max_relative_deviation: float


def fit_modified_arrhenius(
    temperatures_k: Sequence[float], rate_values: Sequence[float], *, t0_k: float = 1.0,
) -> ModifiedArrheniusFit:
    """Fit ``ln k = ln a + n ln(T/t0_k) - ea / (R T)`` to ``(temperatures_k, rate_values)`` by linear least squares.

    The fit is unweighted on ln k, over every point given, with ``R`` = 8.314462618e-3 kJ/(mol K), so ``ea_kj_mol`` is
    in kJ/mol. ``tmin_k`` and ``tmax_k`` are the lowest and highest temperature used. This does no marking: a
    producer that sends the result as its own interpretation says so (a note sentence and a warning of its own).

    :raises KineticsFitError: the lengths differ; fewer than three points; a temperature or ``t0_k`` that is not a
        finite number above zero; a rate value that is not a finite number above zero; fewer than three distinct
        temperatures.
    """
    if len(temperatures_k) != len(rate_values):
        raise KineticsFitError(
            KineticsFitErrorCode.LENGTHS_DIFFER,
            f"{len(temperatures_k)} temperatures and {len(rate_values)} rate values.")
    if len(temperatures_k) < 3:
        raise KineticsFitError(
            KineticsFitErrorCode.TOO_FEW_POINTS, f"{len(temperatures_k)} point(s); at least 3 are needed.")
    if not _is_positive_finite(t0_k):
        raise KineticsFitError(KineticsFitErrorCode.T0_NOT_POSITIVE, f"t0_k is {t0_k!r}.")
    for t in temperatures_k:
        if not _is_positive_finite(t):
            raise KineticsFitError(KineticsFitErrorCode.TEMPERATURE_NOT_POSITIVE, f"temperature {t!r} K.")
    for k in rate_values:
        if not _is_positive_finite(k):
            raise KineticsFitError(KineticsFitErrorCode.RATE_NOT_POSITIVE, f"rate value {k!r}.")
    temperatures = np.asarray(temperatures_k, dtype=float)
    rates = np.asarray(rate_values, dtype=float)
    if len(np.unique(temperatures)) < 3:
        raise KineticsFitError(
            KineticsFitErrorCode.TEMPERATURES_DEGENERATE,
            f"{len(np.unique(temperatures))} distinct temperature(s); at least 3 are needed.")
    design = np.column_stack([
        np.ones_like(temperatures), np.log(temperatures / t0_k), -1.0 / (GAS_CONSTANT_KJ_MOL_K * temperatures)])
    # Columns scaled to unit length so the three very different magnitudes do not decide the rank.
    scale = np.linalg.norm(design, axis=0)
    scaled = design / scale
    condition = _fit_condition_number(temperatures)
    if not math.isfinite(condition) or condition > MAX_FIT_CONDITION_NUMBER:
        raise KineticsFitError(
            KineticsFitErrorCode.FIT_ILL_CONDITIONED,
            f"the temperatures {temperatures.min():g} to {temperatures.max():g} K are too close together to "
            f"determine three parameters (condition number {condition:.3g}, limit {MAX_FIT_CONDITION_NUMBER:.0e}).")
    solution, _, rank, _ = np.linalg.lstsq(scaled, np.log(rates), rcond=None)
    if rank < 3:
        raise KineticsFitError(
            KineticsFitErrorCode.TEMPERATURES_DEGENERATE, "the temperatures do not determine three parameters.")
    ln_a, n, ea = solution / scale
    with np.errstate(over="ignore", invalid="ignore"):
        fitted = np.exp(design @ (solution / scale))
        deviation = float(np.max(np.abs(fitted / rates - 1.0)))
    if not (math.isfinite(ln_a) and ln_a < _MAX_LN_FLOAT and math.isfinite(n) and math.isfinite(ea)
            and np.all(np.isfinite(fitted)) and math.isfinite(deviation)):
        raise KineticsFitError(
            KineticsFitErrorCode.FIT_NOT_FINITE, "a fitted parameter or a fitted rate is not a finite number.")
    return ModifiedArrheniusFit(
        a=float(math.exp(ln_a)), n=float(n), ea_kj_mol=float(ea), t0_k=float(t0_k),
        tmin_k=float(temperatures.min()), tmax_k=float(temperatures.max()),
        points=tuple((float(t), float(k)) for t, k in zip(temperatures, rates)),
        max_relative_deviation=deviation)


def _fit_condition_number(temperatures: np.ndarray) -> float:
    """The condition number of the fit's design for these temperatures, independent of ``t0_k``.

    An intercept column and the centred, unit-length ln T and 1/T columns: the verdict is the same for every
    reference temperature and every unit of the rate.
    """
    columns = [np.full(len(temperatures), 1.0 / math.sqrt(len(temperatures)))]
    for column in (np.log(temperatures), -1.0 / (GAS_CONSTANT_KJ_MOL_K * temperatures)):
        centred = column - column.mean()
        norm = np.linalg.norm(centred)
        columns.append(centred / norm if norm > 0 else centred)
    return float(np.linalg.cond(np.column_stack(columns)))


def _is_positive_finite(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
        return False
    try:
        number = float(value)
    except OverflowError:
        return False
    return math.isfinite(number) and number > 0
