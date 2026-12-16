"""The rate of a barrierless deposit: the MESS k-infinity table, the depositor's fit and the adapter's own.

MESS states the high-pressure-limit rate coefficient of the bimolecular-to-well channel at each temperature of its
input, printed to three significant figures (``***`` where it could not compute one), and no fit. TCKDB's bundle takes
an Arrhenius or modified Arrhenius expression, so a fit has to come from somewhere:

* the depositor's (``rate.fit`` of the map): a statement, sent as stated and only compared with the table
  (:func:`compare_stated_fit`);
* the adapter's (:func:`fit_table`): an interpretation, sent only when the depositor states none, marked in the
  payload and the sidecar by the caller, and refused when a point of the table deviates from it by more than
  :data:`MAX_FIT_DEVIATION`.

Everything here is pure: plain numbers in, plain values out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from tckdb_core.physical_constants import Na
from tckdb_core.kinetics_block import GAS_CONSTANT_KJ_MOL_K, ModifiedArrheniusFit, fit_modified_arrhenius
from tckdb_core.rmg_units import a_units_to_tckdb, ea_units_to_tckdb
from tckdb_schemas.enums import ActivationEnergyUnits, ArrheniusAUnits

from .deposit import RateFit
from .mess_input import MessInput
from .mess_output import MessOutput

__all__ = [
    "FitComparison", "MAX_FIT_DEVIATION", "RATE_UNITS", "TablePoints", "a_unit_molecularity", "a_unit_to_per_molecule",
    "compare_stated_fit", "ea_to_kj_mol", "fit_table", "fit_units_to_tckdb", "rate_unit_to_tckdb", "table_points",
]

#: The largest relative deviation of a fit from a tabulated rate that the adapter's own fit may have, and the one
#: above which a stated fit is reported as differing from the table.
MAX_FIT_DEVIATION = 0.10

#: MESS's rate units (the ``.out`` header's wording) to TCKDB's ``ArrheniusAUnits``. The bimolecular rate is
#: ``cm^3/sec`` (per molecule); ``1/sec`` is a unimolecular one.
RATE_UNITS = {"cm^3/sec": "cm3_molecule_s", "1/sec": "per_s"}

#: The bimolecular units of ``ArrheniusAUnits`` as the factor that turns a prefactor in them into cm^3 per molecule per
#: second (the unit of the MESS rate): per mole divides by the Avogadro constant, m^3 is 1e6 cm^3. Only the comparison of
#: a stated fit with the table uses it; a stated fit is sent in the unit the depositor wrote.
_BIMOLECULAR_TO_CM3_MOLECULE_S = {"cm3_molecule_s": 1.0, "cm3_mol_s": 1.0 / Na, "m3_mol_s": 1e6 / Na}
_UNIMOLECULAR = ("per_s",)

_EA_TO_KJ_MOL = {
    ActivationEnergyUnits.j_mol.value: 1e-3, ActivationEnergyUnits.kj_mol.value: 1.0,
    ActivationEnergyUnits.cal_mol.value: 4.184e-3, ActivationEnergyUnits.kcal_mol.value: 4.184}


def rate_unit_to_tckdb(unit: str | None) -> str | None:
    """TCKDB's ``ArrheniusAUnits`` value of a MESS rate unit, or ``None`` when it has none (the caller refuses)."""
    return RATE_UNITS.get(str(unit).strip()) if unit is not None else None


def a_unit_molecularity(a_unit_enum: str) -> int | None:
    """1 for a first-order prefactor unit, 2 for a bimolecular one, ``None`` for any other (termolecular)."""
    if a_unit_enum in _UNIMOLECULAR:
        return 1
    return 2 if a_unit_enum in _BIMOLECULAR_TO_CM3_MOLECULE_S else None


def a_unit_to_per_molecule(a_unit_enum: str) -> float:
    """The factor that turns a prefactor in the TCKDB unit ``a_unit_enum`` (``per_s`` or a bimolecular one) into the
    unit of the MESS rate (``1/sec`` or ``cm^3/sec`` per molecule)."""
    return 1.0 if a_unit_enum in _UNIMOLECULAR else _BIMOLECULAR_TO_CM3_MOLECULE_S[a_unit_enum]


def fit_units_to_tckdb(a_units: str, ea_units: str) -> tuple[str | None, str | None]:
    """The enum values of a stated fit's two unit strings, or ``None`` for a unit TCKDB has no name for.

    A unit may be written as TCKDB's own enum value (``cm3_molecule_s``, ``kj_mol``), as MESS's wording (``cm^3/sec``,
    for ``a``) or as RMG's (``cm^3/(molecule*s)``, ``kJ/mol``).
    """
    a_text, ea_text = a_units.strip(), ea_units.strip()
    a_enum = a_text if a_text in {m.value for m in ArrheniusAUnits} else (
        rate_unit_to_tckdb(a_text) or a_units_to_tckdb(a_text))
    ea_enum = ea_text if ea_text in _EA_TO_KJ_MOL else ea_units_to_tckdb(ea_text)
    return a_enum, ea_enum


def ea_to_kj_mol(value: float, ea_unit_enum: str) -> float:
    """``value`` in the TCKDB unit ``ea_unit_enum`` as kJ/mol."""
    return value * _EA_TO_KJ_MOL[ea_unit_enum]


@dataclass(frozen=True)
class TablePoints:
    """The k-infinity table of one channel at the input's temperatures.

    ``points`` are ``(temperature_k, rate)`` for each temperature MESS printed a number for, ``left_out`` the
    temperatures it printed ``***`` for or has no table for.
    """

    points: tuple[tuple[float, float], ...]
    left_out: tuple[float, ...]


def table_points(mess: MessInput, output: MessOutput, from_label: str, to_label: str) -> TablePoints:
    """``output``'s high-pressure rate ``from_label`` -> ``to_label`` at each temperature MESS ran (ascending)."""
    points: list[tuple[float, float]] = []
    left_out: list[float] = []
    for temperature in mess.temperatures_as_run:
        try:
            value = output.high_pressure_rate(from_label, to_label, temperature)
        except KeyError:
            value = None
        if value is None or not (math.isfinite(value) and value > 0):
            left_out.append(temperature)
        else:
            points.append((temperature, value))
    return TablePoints(tuple(points), tuple(left_out))


def fit_table(table: TablePoints) -> ModifiedArrheniusFit:
    """The modified Arrhenius fit (t0 1 K, Ea in kJ/mol, least squares on ln k) of every printed point.

    :raises KineticsFitError: fewer than three points, or temperatures too close together.
    """
    return fit_modified_arrhenius([t for t, _ in table.points], [k for _, k in table.points], t0_k=1.0)


@dataclass(frozen=True)
class FitComparison:
    """A stated fit against the table: the temperatures compared, the largest relative deviation and where it is."""

    compared: int
    max_relative_deviation: float | None
    at_temperature_k: float | None


def compare_stated_fit(fit: RateFit, ea_unit_enum: str, table: TablePoints, *, a_scale: float = 1.0) -> FitComparison:
    """Evaluate the stated fit at each table temperature inside its own ``tmin_k``..``tmax_k`` and compare.

    ``k = a (T / t0_k) ** n exp(-Ea / (R T))`` with ``Ea`` in kJ/mol; ``a_scale`` turns the stated prefactor into the
    table's unit (:func:`a_unit_to_per_molecule`). ``compared`` is 0 (and the deviation ``None``)
    when no printed temperature lies in the fit's range.
    """
    ea_kj = ea_to_kj_mol(fit.ea, ea_unit_enum)
    worst: float | None = None
    where: float | None = None
    compared = 0
    for temperature, rate in table.points:
        if not (fit.tmin_k - 1e-9 <= temperature <= fit.tmax_k + 1e-9):
            continue
        try:
            fitted = fit.a * a_scale * (temperature / fit.t0_k) ** fit.n * math.exp(-ea_kj / (GAS_CONSTANT_KJ_MOL_K * temperature))
        except (OverflowError, ValueError, ZeroDivisionError):
            fitted = math.inf
        deviation = abs(fitted / rate - 1.0) if math.isfinite(fitted) else math.inf
        compared += 1
        if worst is None or deviation > worst:
            worst, where = deviation, temperature
    return FitComparison(compared, worst, where)
