"""Read the reverse rate Arkane reports for a reaction in its kinetics ``output.py``.

ARC runs the Arkane kinetics job in ``<project>/calcs/statmech/kinetics``. Before each reaction's
``kinetics(label=..., ...)`` block Arkane writes the comment lines
``# k_rev (TST+T) = Arrhenius(A=(...), n=..., Ea=(...), ...)``: the reverse-rate fit that goes with the
forward fit ARC reads. A reaction whose rate was supplied has no such line.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

#: Where ARC's Arkane kinetics job writes ``output.py``, relative to the project directory.
ARKANE_KINETICS_OUTPUT = Path("calcs") / "statmech" / "kinetics" / "output.py"

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_BLOCK_START = re.compile(r"^kinetics\(", re.MULTILINE)
_BLOCK_LABEL = re.compile(r"kinetics\(\s*label\s*=\s*(['\"])(.*?)\1\s*,")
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
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rates: dict[str, ReverseRate] = {}
    seen: set[str] = set()
    previous_start = 0
    for start in _BLOCK_START.finditer(text):
        # A reaction's reverse lines sit between the previous block of any label and its own block.
        region = text[previous_start:start.start()]
        previous_start = start.start()
        block = _BLOCK_LABEL.match(text, start.start())
        if block is None or block.group(2) in seen:
            continue
        label = block.group(2)
        seen.add(label)
        fits = list(_REVERSE_FIT.finditer(region))
        if fits:
            a, a_units, n, ea, ea_units = fits[-1].groups()
            rates[label] = ReverseRate(float(a), a_units, float(n), float(ea), ea_units)
    return rates
