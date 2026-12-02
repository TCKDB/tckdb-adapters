"""Read the reverse rate Arkane reports for a reaction from its kinetics ``output.py``.

ARC runs Arkane's kinetics job in ``<project>/calcs/statmech/kinetics`` (a fresh directory
each run). For each reaction Arkane appends to ``output.py`` a table of the forward rate, a
table of the equilibrium constant and the reverse rate, the Arrhenius fits of the reverse rate
as comment lines, and then the forward fit as a ``kinetics(label=..., kinetics=Arrhenius(...))``
block::

    # k_rev (TST) = Arrhenius(A=(827.503,'cm^3/(mol*s)'), n=3.26528, Ea=(16.7931,'kJ/mol'), ...
    # k_rev (TST+T) = Arrhenius(A=(0.862654,'cm^3/(mol*s)'), n=4.09154, Ea=(5.91515,'kJ/mol'), ...

    kinetics(
        label = 'CHO + CH4 <=> CH2O + CH3',
        kinetics = Arrhenius(...

The reverse fit that goes with the forward fit ARC reads (tunneling included) is the
``k_rev (TST+T)`` line. A reaction whose rate was supplied rather than computed has no tables
and no reverse lines.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

#: Where ARC's Arkane kinetics job writes ``output.py``, relative to the project directory.
ARKANE_KINETICS_OUTPUT = Path("calcs") / "statmech" / "kinetics" / "output.py"

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_KINETICS_BLOCK = re.compile(r"^kinetics\(\s*label\s*=\s*(['\"])(.*?)\1\s*,", re.MULTILINE)
_REVERSE_FIT = re.compile(
    rf"^#\s*k_rev \(TST\+T\)\s*=\s*Arrhenius\(\s*A=\(\s*({_NUMBER})\s*,\s*'([^']+)'\s*\)\s*,"
    rf"\s*n=({_NUMBER})\s*,\s*Ea=\(\s*({_NUMBER})\s*,\s*'([^']+)'\s*\)",
    re.MULTILINE,
)


@dataclass(frozen=True)
class ReverseRate:
    """The ``k_rev (TST+T)`` Arrhenius fit Arkane reports for one reaction."""

    a: float
    a_units: str
    n: float
    ea: float
    ea_units: str


def read_reverse_rates(project_directory: str | Path | None) -> Mapping[str, ReverseRate] | None:
    """``{reaction label: reverse fit}`` for the reactions Arkane reported a reverse fit for.

    ``None`` when there is no project directory or no readable ``output.py`` in it. A label
    that appears in several ``kinetics(...)`` blocks is read from the first, as ARC reads the
    forward fit. A reaction with a forward block and no reverse fit is absent from the result.
    """
    if project_directory is None:
        return None
    path = Path(project_directory) / ARKANE_KINETICS_OUTPUT
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    rates: dict[str, ReverseRate] = {}
    seen: set[str] = set()
    previous_start = 0
    for block in _KINETICS_BLOCK.finditer(text):
        label = block.group(2)
        # The reverse lines of a reaction sit between the previous reaction's block and its own.
        region = text[previous_start:block.start()]
        previous_start = block.start()
        if label in seen:
            continue
        seen.add(label)
        fits = list(_REVERSE_FIT.finditer(region))
        if fits:
            a, a_units, n, ea, ea_units = fits[-1].groups()
            rates[label] = ReverseRate(float(a), a_units, float(n), float(ea), ea_units)
    return rates
