"""Reader for a MESS main output file (``<name>.out``).

The layout is what ``src/mess_driver.cc`` and ``Model`` write (Auto-Mech/MESS at tag v2026.11.0,
commit ``006157e51940c8084e704f07aaa8b677d302ecb9``):

* a ``Wells``, a ``Bimolecular Products`` and a ``Well-to-Bimolecular Barriers`` table and the
  ``Bound Groups`` lines, energies in kcal/mol;
* ``Unimolecular Rate Units: 1/sec;  Bimolecular Rate Units: cm^3/sec`` (mess_driver.cc L1833);
* ``Species-Species Rate Tables`` (L1871-1977): per temperature a ``High Pressure Rate Coefficients``
  matrix, then one matrix per pressure, rows and columns the species labels (``From\\To``);
* ``High Pressure Rate Coefficients (Temperature-Species Rate Tables)`` and
  ``Capture/Escape Rate Coefficients`` (L1990-2048): ``T(K)`` rows;
* ``Pressure-Species Rate Tables`` (L2050-2165) per reactant and temperature, with a final ``O-O`` row
  that is the high-pressure limit, and ``Temperature-Species Rate Tables`` (L2166-2275) per reactant
  and pressure;
* ``Temperature-Pressure Rate Tables`` (L2276-2366): per channel (``W1->P1``, ``W1-> ``) a ``P\\T``
  matrix with an ``O-O`` row.

A cell is a number printed with ``OutPrecision`` significant digits (3 by default) or ``***``, which
means MESS has no value for it: the rate is absent from its rate map (L1893-1896). It is read as
``None``. A pressure is in the unit of the input's ``PressureList`` (``atm``, ``bar`` or ``torr``,
written after the number in the table title or in the first header cell). Species labels are the
names of the input (``W1``, ``P1``); what they are is in the input's comments, not here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from tckdb_core.adapter_warnings import AdapterWarning

from ._text import read_text, warn
from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W

#: Kinds of :attr:`RateTable.kind`.
SPECIES_SPECIES = "species_species"
HIGH_PRESSURE_BY_REACTANT = "high_pressure_by_reactant"
CAPTURE_ESCAPE = "capture_escape"
PRESSURE_SPECIES = "pressure_species"
TEMPERATURE_SPECIES = "temperature_species"
TEMPERATURE_PRESSURE = "temperature_pressure"

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_UNITS_LINE = re.compile(r"^Unimolecular Rate Units:\s*(\S+?);\s*Bimolecular Rate Units:\s*(\S+)\s*$")
_TEMPERATURE_TITLE = re.compile(rf"^Temperature = ({_NUMBER}) K(?:\s+Pressure = ({_NUMBER}) (\w+))?\s*$")
_REACTANT_TEMPERATURE = re.compile(rf"^Reactant = (\S+)\s+Temperature = ({_NUMBER}) K\s*$")
_REACTANT_PRESSURE = re.compile(rf"^Reactant = (\S+)\s+Pressure = ({_NUMBER}) (\w+)\s*$")
_REACTANT = re.compile(r"^Reactant = (\S+)\s*$")
_SEPARATOR = re.compile(r"^_{10,}$")
_ENERGY_UNIT = re.compile(r"(kcal/mol|kJ/mol|1/cm|eV)")

_SECTIONS = {
    "Species-Species Rate Tables:": "species_species",
    "High Pressure Rate Coefficients (Temperature-Species Rate Tables):": "high_pressure",
    "Capture/Escape Rate Coefficients:": "capture",
    "Pressure-Species Rate Tables:": "pressure_species",
    "Temperature-Species Rate Tables:": "temperature_species",
    "Temperature-Pressure Rate Tables:": "temperature_pressure",
}


@dataclass(frozen=True)
class WellRow:
    """A row of the ``Wells`` table: ground energy and dissociation limit, kcal/mol (``None`` for ``***``)."""

    name: str
    ground_energy: float | None
    dissociation_limit: float | None


@dataclass(frozen=True)
class BimolecularRow:
    name: str
    ground_energy: float | None


@dataclass(frozen=True)
class BarrierRow:
    """A row of ``Well-to-Bimolecular Barriers``: barrier height H and the well's ground energy G, kcal/mol."""

    name: str
    height: float | None
    well: str
    well_ground_energy: float | None
    bimolecular: str


@dataclass(frozen=True)
class RateTable:
    """One table of rates.

    ``row_axis`` is the printed first header cell (``From\\To`` has the species as columns and rows;
    ``T(K)``, ``P(atm)`` and ``P\\T`` are numeric axes). ``row_labels`` and ``column_labels`` are the printed cells. A row label ``O-O`` is the high-pressure limit.
    ``values[i][j]`` is the cell at row ``i``, column ``j``, ``None`` for ``***``.

    ``temperature_k`` and ``pressure`` are the table's own condition when its title states one (``pressure`` is
    ``None`` for a high-pressure table and for a table whose title states no pressure); ``reactant`` is the
    species a ``Reactant = X`` title names; ``channel`` is the printed title of a ``Temperature-Pressure`` table
    (``W1->P1``, ``W1->``, as MESS writes them, trailing space removed).
    """

    kind: str
    row_axis: str
    row_labels: tuple[str, ...]
    column_labels: tuple[str, ...]
    values: tuple[tuple[float | None, ...], ...]
    temperature_k: float | None = None
    pressure: float | None = None
    pressure_unit: str | None = None
    high_pressure: bool = False
    reactant: str | None = None
    channel: str | None = None
    line: int = field(default=0, compare=False)

    def cell(self, row_label: str, column_label: str) -> float | None:
        """The cell at the named row and column, as printed labels; ``None`` for ``***``."""
        try:
            return self.values[self.row_labels.index(row_label)][self.column_labels.index(column_label)]
        except ValueError:
            raise KeyError((row_label, column_label)) from None

    @property
    def row_numbers(self) -> tuple[float | None, ...]:
        """The row labels as numbers (``None`` for ``O-O`` and any label that is not one)."""
        return tuple(_number_or_none(label) for label in self.row_labels)

    @property
    def column_numbers(self) -> tuple[float | None, ...]:
        return tuple(_number_or_none(label) for label in self.column_labels)


@dataclass(frozen=True)
class MessOutput:
    """A MESS ``.out`` file as read.

    The tables are in file order. ``energy_unit`` is the unit the header tables state (kcal/mol);
    ``bound_groups`` are the ``Bound Groups`` lines as written.
    """

    source: str
    unimolecular_rate_unit: str
    bimolecular_rate_unit: str
    energy_unit: str | None
    wells: tuple[WellRow, ...]
    bimolecular: tuple[BimolecularRow, ...]
    barriers: tuple[BarrierRow, ...]
    bound_groups: tuple[str, ...]
    tables: tuple[RateTable, ...]
    warnings: tuple[AdapterWarning, ...] = ()

    def tables_of(self, kind: str) -> tuple[RateTable, ...]:
        return tuple(t for t in self.tables if t.kind == kind)

    def high_pressure_rate(self, from_label: str, to_label: str, temperature_k: float) -> float | None:
        """k(infinity) from ``from_label`` to ``to_label`` at a temperature, from the
        ``High Pressure Rate Coefficients`` matrix of that temperature; ``None`` when MESS printed ``***``.

        The temperature is matched to the printed one (3 significant digits by default) within 0.5 %.
        Raises ``KeyError`` when no such table or cell exists.
        """
        for table in self.tables_of(SPECIES_SPECIES):
            if table.high_pressure and table.temperature_k is not None and _near(table.temperature_k, temperature_k):
                return table.cell(from_label, to_label)
        raise KeyError(f"no high-pressure table at {temperature_k} K")

    def rate(self, from_label: str, to_label: str, temperature_k: float, pressure: float) -> float | None:
        """k(T, P) from the ``Species-Species`` matrix at a temperature and a pressure (in the output's unit)."""
        for table in self.tables_of(SPECIES_SPECIES):
            if (not table.high_pressure and table.temperature_k is not None and table.pressure is not None
                    and _near(table.temperature_k, temperature_k) and _near(table.pressure, pressure)):
                return table.cell(from_label, to_label)
        raise KeyError(f"no table at {temperature_k} K and {pressure}")

    def temperature_pressure_table(self, channel: str) -> RateTable:
        """The ``Temperature-Pressure`` table of a channel, named as MESS writes it (``P1->W1``)."""
        for table in self.tables_of(TEMPERATURE_PRESSURE):
            if table.channel == channel.strip():
                return table
        raise KeyError(f"no Temperature-Pressure table for {channel!r}")


def _near(printed: float, wanted: float) -> bool:
    return abs(printed - wanted) <= 0.005 * max(abs(printed), abs(wanted))


def _number_or_none(label: str) -> float | None:
    try:
        return float(label)
    except ValueError:
        return None


# ---------------------------------------------------------------------------

def read_mess_output(path: str | Path) -> MessOutput:
    """Read a MESS ``.out`` file; a malformed file raises :class:`~tckdb_mess.errors.MessReadError`."""
    text, name = read_text(path)
    return parse_mess_output(text, source=name)


def parse_mess_output(text: str, *, source: str = "<string>") -> MessOutput:
    """Read MESS output text. ``source`` names the file in errors and warnings."""
    return _Reader(text.splitlines(), source).read()


class _Reader:
    def __init__(self, lines: list[str], source: str):
        self.lines = lines
        self.source = source
        self.i = 0
        self.warnings: list[AdapterWarning] = []

    def malformed(self, detail: str, line: int | None = None) -> MessReadError:
        return MessReadError(E.OUTPUT_MALFORMED, detail, path=self.source, line=line)

    def number(self, token: str, line: int, what: str) -> float | None:
        if token == "***":
            return None
        try:
            return float(token)
        except ValueError:
            raise self.malformed(f"{what}: {token!r} is neither a number nor ***", line) from None

    def rows(self) -> list[tuple[int, list[str]]]:
        """Non-blank lines from the current one to the next blank line or the end."""
        found = []
        while self.i < len(self.lines) and self.lines[self.i].strip():
            found.append((self.i + 1, self.lines[self.i].split()))
            self.i += 1
        return found

    def skip_blank(self) -> None:
        while self.i < len(self.lines) and not self.lines[self.i].strip():
            self.i += 1

    def read(self) -> MessOutput:
        units: tuple[str, str] | None = None
        wells: list[WellRow] = []
        products: list[BimolecularRow] = []
        barriers: list[BarrierRow] = []
        groups: list[str] = []
        tables: list[RateTable] = []
        energy_unit: str | None = None
        section: str | None = None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            text = raw.strip()
            number = self.i + 1
            if not text or _SEPARATOR.match(text):
                self.i += 1
                continue
            match = _UNITS_LINE.match(text)
            if match:
                units = (match.group(1), match.group(2))
                self.i += 1
                continue
            if text in _SECTIONS:
                section = _SECTIONS[text]
                self.i += 1
                continue
            if text.startswith("Wells ("):
                energy_unit = energy_unit or _unit_of(text)
                self.i += 1
                wells.extend(self._header_table(("W", "G", "D"), lambda n, t: WellRow(
                    t[0], self.number(t[1], n, "well ground energy"), self.number(t[2], n, "dissociation limit"))))
                continue
            if text.startswith("Bimolecular Products ("):
                energy_unit = energy_unit or _unit_of(text)
                self.i += 1
                products.extend(self._header_table(("P", "G"), lambda n, t: BimolecularRow(
                    t[0], self.number(t[1], n, "product ground energy"))))
                continue
            if text.startswith("Well-to-Bimolecular Barriers"):
                energy_unit = energy_unit or _unit_of(text)
                self.i += 1
                barriers.extend(self._header_table(("B", "H", "W", "G", "P"), lambda n, t: BarrierRow(
                    t[0], self.number(t[1], n, "barrier height"), t[2], self.number(t[3], n, "well ground energy"),
                    t[4])))
                continue
            if text.startswith("Bound Groups:"):
                self.i += 1
                groups.extend(" ".join(t) for _, t in self.rows())
                continue
            table_list = self._table(section, text, number)
            if table_list is not None:
                tables.extend(table_list)
                continue
            warn(self.warnings, W.OUTPUT_TEXT_NOT_READ,
                 f"{self.source}:{number}: line is not part of a table this reader reads: {text[:60]!r}",
                 "output", path=self.source, line=number, action="skipped")
            self.i += 1
        if units is None:
            raise self.malformed("no 'Unimolecular Rate Units: ...; Bimolecular Rate Units: ...' line: not a MESS output")
        if not tables:
            raise self.malformed("the file holds no rate table")
        return MessOutput(
            source=self.source, unimolecular_rate_unit=units[0], bimolecular_rate_unit=units[1],
            energy_unit=energy_unit, wells=tuple(wells), bimolecular=tuple(products), barriers=tuple(barriers),
            bound_groups=tuple(groups), tables=tuple(tables), warnings=tuple(self.warnings))

    def _header_table(self, header: tuple[str, ...], make) -> list:
        rows = self.rows()
        if not rows or rows[0][1] != list(header):
            line = rows[0][0] if rows else None
            raise self.malformed(f"expected the table header {' '.join(header)!r}", line)
        built = []
        for number, tokens in rows[1:]:
            if len(tokens) != len(header):
                raise self.malformed(f"a row of {len(header)} cells is expected, found {len(tokens)}", number)
            built.append(make(number, tokens))
        return built

    def _matrix(self, first: str | None = None):
        """``(line, header_cells, rows)`` of the matrix at the current position (blank lines skipped)."""
        self.skip_blank()
        rows = self.rows()
        if not rows:
            raise self.malformed("a table title is not followed by a table", self.i)
        header_line, header = rows[0]
        if first is not None and header[0] != first:
            raise self.malformed(f"expected a table whose header starts with {first!r}, found {header[0]!r}", header_line)
        body = []
        for number, tokens in rows[1:]:
            if len(tokens) != len(header):
                raise self.malformed(
                    f"the header has {len(header) - 1} columns but this row has {len(tokens) - 1}", number)
            body.append((number, tokens))
        return header_line, header, body

    def _build(self, kind: str, line: int, header: list[str], body, **fields) -> RateTable:
        return RateTable(
            kind=kind, row_axis=header[0],
            row_labels=tuple(t[0] for _, t in body), column_labels=tuple(header[1:]),
            values=tuple(tuple(self.number(c, n, "cell") for c in t[1:]) for n, t in body),
            line=line, **fields)

    def _table(self, section: str | None, text: str, number: int) -> list[RateTable] | None:
        """Read the table whose title is at the current line, or ``None`` when this line is no table title."""
        if section == "species_species":
            match = _TEMPERATURE_TITLE.match(text)
            if not match:
                return None
            self.i += 1
            temperature = float(match.group(1))
            if match.group(2) is None:
                self.skip_blank()
                if self.i >= len(self.lines) or self.lines[self.i].strip() != "High Pressure Rate Coefficients:":
                    raise self.malformed("a temperature title without a pressure must be followed by "
                                    "'High Pressure Rate Coefficients:'", self.i + 1)
                self.i += 1
                line, header, body = self._matrix("From\\To")
                return [self._build(SPECIES_SPECIES, line, header, body, temperature_k=temperature,
                                    high_pressure=True)]
            line, header, body = self._matrix("From\\To")
            return [self._build(SPECIES_SPECIES, line, header, body, temperature_k=temperature,
                                pressure=float(match.group(2)), pressure_unit=match.group(3))]
        if section in ("high_pressure", "capture"):
            if section == "high_pressure":
                match = _REACTANT.match(text)
                if not match:
                    return None
                self.i += 1
                line, header, body = self._matrix("T(K)")
                return [self._build(HIGH_PRESSURE_BY_REACTANT, line, header, body, reactant=match.group(1),
                                    high_pressure=True)]
            if text.split()[0] != "T(K)":
                return None
            line, header, body = self._matrix("T(K)")
            return [self._build(CAPTURE_ESCAPE, line, header, body)]
        if section == "pressure_species":
            match = _REACTANT_TEMPERATURE.match(text)
            if not match:
                return None
            self.i += 1
            line, header, body = self._matrix()
            if not header[0].startswith("P("):
                raise self.malformed(f"expected a pressure axis 'P(unit)', found {header[0]!r}", line)
            return [self._build(PRESSURE_SPECIES, line, header, body, reactant=match.group(1),
                                temperature_k=float(match.group(2)), pressure_unit=header[0][2:-1])]
        if section == "temperature_species":
            match = _REACTANT_PRESSURE.match(text)
            if not match:
                return None
            self.i += 1
            line, header, body = self._matrix("T(K)")
            return [self._build(TEMPERATURE_SPECIES, line, header, body, reactant=match.group(1),
                                pressure=float(match.group(2)), pressure_unit=match.group(3))]
        if section == "temperature_pressure":
            if text.split()[0] == "P\\T":
                raise self.malformed("a Temperature-Pressure matrix has no channel title above it", number)
            self.i += 1
            line, header, body = self._matrix("P\\T")
            return [self._build(TEMPERATURE_PRESSURE, line, header, body, channel=text)]
        return None


def _unit_of(title: str) -> str | None:
    match = _ENERGY_UNIT.search(title)
    return match.group(1) if match else None
