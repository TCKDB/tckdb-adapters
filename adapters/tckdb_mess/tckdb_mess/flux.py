"""Reader for a flux file: the two-column number-of-states file a MESS ``Core Rotd`` names.

Layout (``mc_flux.out`` of VaReCoF, edited or not; src/mc_flux.cc L279-363 writes it and MESS
``Model::Rotd::Rotd``, src/libmess/model.cc L13873-13890, reads it): one ``energy value`` pair per line,
two columns, no header, until the end of the file. Column 1 is an energy in the unit of the ``Core Rotd``
block's ``Units`` keyword (MESS's default is 1/cm); column 2 is a number of states, dimensionless, of the
transitional modes, relative to the fragment asymptote. The file states neither the unit nor that
the second column is a number of states: both are the MESS input's. MESS reads the second column as a number
of states because a barrier core is in NUMBER mode (L13886-13887).

The VaReCoF raw ``flux.dat`` is not this file and is not read here: it has no header and cannot be read without
``tst.inp`` and ``structure.inp``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ._text import read_text, to_float
from .errors import MessReadError
from .mess_input import Barrier
from .warning_codes import MessReadErrorCode as E

#: The energy unit of the first column when the ``Core Rotd`` block has no ``Units`` (MESS's default).
DEFAULT_ENERGY_UNIT = "1/cm"


@dataclass(frozen=True)
class FluxFile:
    """A flux file. ``energy_unit`` is the unit the MESS input states for it (the default when it states none)."""

    source: str
    energy_unit: str
    energies: tuple[float, ...]
    states: tuple[float, ...]


def read_flux_file(path: str | Path, *, units: str | None = None) -> FluxFile:
    """Read a flux file. ``units`` is the ``Units`` of its ``Core Rotd`` block (``None`` for the default)."""
    text, name = read_text(path)
    return parse_flux_file(text, source=name, units=units)


def parse_flux_file(text: str, *, source: str = "<string>", units: str | None = None) -> FluxFile:
    energies: list[float] = []
    states: list[float] = []
    for number, raw in enumerate(text.splitlines(), 1):
        tokens = raw.split()
        if not tokens:
            continue
        if len(tokens) != 2:
            raise MessReadError(E.FLUX_FILE_MALFORMED,
                                f"a flux line is 'energy value', two numbers; found {len(tokens)} fields",
                                path=source, line=number)
        energies.append(to_float(tokens[0], path=source, line=number, what="flux energy", code=E.FLUX_FILE_MALFORMED))
        value = to_float(tokens[1], path=source, line=number, what="flux value", code=E.FLUX_FILE_MALFORMED)
        if value < 0.0:
            raise MessReadError(E.FLUX_FILE_MALFORMED, f"a number of states cannot be negative, got {tokens[1]}",
                                path=source, line=number)
        states.append(value)
    if not energies:
        raise MessReadError(E.FLUX_FILE_MALFORMED, "the file holds no line", path=source)
    return FluxFile(source=source, energy_unit=units or DEFAULT_ENERGY_UNIT, energies=tuple(energies),
                    states=tuple(states))


def read_flux_for_barrier(mess_input_path: str | Path, barrier: Barrier, *, base_dir: str | Path | None = None) -> FluxFile:
    """Read the flux file a barrier's ``Core Rotd`` names, with that block's ``Units``.

    MESS resolves a relative ``File`` from its own working directory, which this reader cannot know; it
    resolves it from ``base_dir``, by default the directory of the MESS input. Raises ``ValueError`` for a
    barrier that is not a ``Core Rotd``.
    """
    core = barrier.species.core if barrier.species else None
    if core is None or core.rotd is None:
        raise ValueError(f"barrier {barrier.name} has no Core Rotd")
    base = Path(base_dir) if base_dir is not None else Path(mess_input_path).resolve().parent
    return read_flux_file(base / core.rotd.file, units=core.rotd.units)
