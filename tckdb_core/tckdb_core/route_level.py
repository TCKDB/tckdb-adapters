"""Compare an ESS route line with the level of theory a calculation claims.

The route is what ran (observed); the level is what was requested. TCKDB
refuses nothing here, but a producer that states both can notice that they name
different methods or bases and report it instead of filing the request's level for
a job that ran at another one.

The parser is Gaussian-only. Callers must compare a route only when the record states
the job ran in Gaussian (``ess_software[<job>]``). An ORCA keyword line carries slash
tokens that are not a ``method/basis`` pair (auxiliary basis sets such as
``aug-cc-pvtz/c``, ``def2/J``, ``def2-TZVP/C``, ``def2/JK``), and ARC exports ORCA routes
without the leading ``!``, so the text alone cannot tell the programs apart.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tckdb_schemas.method_families import SPIN_PREFIXES
from tckdb_schemas.method_keys import method_comparison_keys

from tckdb_core.method_families import spin_prefix_in_doubt

ROUTE_PAIR_RE = re.compile(r"^([^/=\s]+)/([^/=\s]+)$")


def norm_method(text: str) -> str:
    return text.lower().replace("-", "").replace("_", "").replace(" ", "")


def norm_basis(text: str) -> str:
    out = text.lower().replace("(d,p)", "**").replace("(d)", "*")
    return out.replace("-", "").replace("_", "").replace(" ", "")


#: The print-level letters a Gaussian route may carry after the ``#`` (``#N`` normal, ``#P`` additional, ``#T``
#: terse; the Gaussian manual, keyword "#", "Alternate Forms").
_PRINT_LEVELS = "PNTpnt"


@dataclass(frozen=True)
class RouteHead:
    """A Gaussian route with its ``#`` and print-level letter taken off, in every way the manual lets it be read.

    The manual gives ``#N``, ``#P`` and ``#T`` as print levels and the route as free-field text after the ``#``; it
    does not say whether a blank must follow the letter. So a ``#`` followed by one of those letters and a blank (or
    nothing) is a print level, and a ``#`` followed by no letter, or by a blank, has none. A ``#`` followed by one of
    those letters and then more text (``#PBE1PBE/6-31G(d)``, ``#TPSSTPSS/def2tzvp``, ``#NoSymm``) is read both ways:
    the letter is part of the first token, or the letter is a print level and the first token is what follows it.
    The manual does not settle which Gaussian reads, and this class does not pick one: it holds both.

    ``print_level`` is the letter (upper case) when a blank follows it, else ``None``. ``readings`` are the route
    texts left after the head, the one that keeps the letter first (``#PBE1PBE`` reads ``PBE1PBE``), then, only when
    the head is ambiguous, the one that takes the letter off (``BE1PBE``). A caller that has a method to compare
    with (the level's) uses the reading whose first token is that method; one that has none uses ``readings[0]``.
    """

    print_level: str | None
    readings: tuple[str, ...]

    @property
    def ambiguous(self) -> bool:
        return len(self.readings) > 1

    @property
    def text(self) -> str:
        """The reading that keeps a letter written against the first token."""
        return self.readings[0]


def route_head(route: Any) -> RouteHead:
    """Split the route's ``#`` head off (see :class:`RouteHead`). A text with no ``#`` is returned as it is."""
    text = route.strip() if isinstance(route, str) else ""
    if not text.startswith("#"):
        return RouteHead(None, (text,))
    rest = text[1:]
    if rest[:1] and rest[0] in _PRINT_LEVELS:
        if len(rest) == 1 or rest[1].isspace():
            return RouteHead(rest[0].upper(), (rest[1:].lstrip(),))
        return RouteHead(None, (rest, rest[1:]))
    return RouteHead(None, (rest.lstrip(),))


def _pairs(text: str) -> list[tuple[str, str]]:
    pairs = []
    for token in text.split():
        match = ROUTE_PAIR_RE.match(token)
        if match:
            pairs.append(match.groups())
    return pairs


def route_method_basis_readings(route: Any) -> list[tuple[str, str]]:
    """The ``method/basis`` pair of each reading of the route head (:class:`RouteHead`) that has exactly one."""
    if not isinstance(route, str):
        return []
    found = []
    for reading in route_head(route).readings:
        pairs = _pairs(reading)
        if len(pairs) == 1:
            found.append(pairs[0])
    return found


def route_method_basis(route: Any) -> tuple[str, str] | None:
    """The one ``method/basis`` token of a Gaussian-style route line, or ``None``.

    Only an unambiguous line counts: exactly one whitespace-delimited token of
    the form ``a/b`` with no ``=``, and the line is not a composite route
    (``#CBS-QB3 opt freq``). The ``#`` and a print-level letter are taken off first, the way
    :func:`route_head` reads the head: ``#B3LYP/6-31G(d)`` names ``B3LYP``, ``#P B3LYP/6-31G(d)`` names ``B3LYP``.
    A ``#`` followed by ``N``, ``P`` or ``T`` and more text is read with the letter in the method
    (``#PBE1PBE/6-31G(d)`` names ``PBE1PBE``): without a level to compare with there is nothing that shows the letter
    is a print level, and :func:`route_contradicts_level` does try the other reading. An Orca line is not supported: its
    auxiliary basis sets carry a slash (``def2/J``), so the caller must not pass one. A Gaussian
    density-fitting set written as a second ``a/b`` token (``b3lyp/def2tzvp def2tzvp/auto``)
    makes the line ambiguous, and ``b3lyp/def2tzvp/auto`` is one token with two slashes that
    the pair pattern does not match; both give ``None`` (no contradiction is reported).
    """
    if not isinstance(route, str):
        return None
    pairs = _pairs(route_head(route).text)
    return pairs[0] if len(pairs) == 1 else None


def _folded_keys(method: str) -> set[str]:
    """TCKDB's comparison keys of ``method``, each folded by :func:`norm_method` (so a hyphen the route leaves out is no difference)."""
    return {norm_method(key) for key in method_comparison_keys(method)}


def share_method_key(a: str, b: str) -> bool:
    """Whether two method names share a spelling: they fold to one (:func:`norm_method`) or their TCKDB comparison keys,
    folded the same way, intersect. A spin prefix is read only where TCKDB reads it (``method_comparison_keys``), so
    ``camb3lyp`` and ``cam-b3lyp``, or ``pbe0`` and ``pbe1pbe``, share a key and ``ub3lyp`` and ``b3lyp`` do too, while
    ``rpbe`` and ``pbe`` do not. :func:`_same_method` and ``deck_spin`` both ask this."""
    return norm_method(a) == norm_method(b) or bool(_folded_keys(a) & _folded_keys(b))


def _same_method(route_method: str, level_method: str) -> bool:
    """Whether a route's method and a level's method are one method, read as TCKDB reads two method names.

    One when their spellings fold to one (:func:`norm_method`) or the keys of
    :func:`tckdb_schemas.method_keys.method_comparison_keys` (no dispersion stated apart), folded the same way, intersect. TCKDB reads a spin
    prefix off a name only when what is left is a method in its table, so a route at a method that table lacks
    (``upw6b95d3``) shares no key with the level's own name (``pw6b95d3``). Whether that ``u`` is a reference or a letter
    of the name is then in doubt (:func:`tckdb_core.method_families.spin_prefix_in_doubt`), and a prefix in doubt is
    not a contradiction: the route method minus a prefix that folds to the level's method agrees. A name that
    TCKDB lists as not prefixed (``rpbe``, ``r2scan``, ``rscan``, ``rocbs-qb3``) is never in doubt, so it stays
    another method than the one after its first letters.
    """
    if share_method_key(route_method, level_method):
        return True
    if spin_prefix_in_doubt(route_method):
        name = route_method.strip().lower()
        return any(name.startswith(prefix) and norm_method(name[len(prefix):]) == norm_method(level_method)
                   for prefix in SPIN_PREFIXES)
    return False


def route_contradicts_level(route: Any, level: Mapping[str, Any] | None) -> str | None:
    """A description when ``route`` clearly names another method or basis than ``level``, else ``None``.

    The route is what ran (observed); the level is what was requested. The two methods are compared by
    :func:`_same_method`: a Gaussian ``u`` or ``ro`` prefix on the route's method is the spin treatment, not the method
    (``ub3lyp`` is ``b3lyp``), where TCKDB reads it so, and also where TCKDB's table does not know the method and the
    prefix is only in doubt (``upw6b95d3`` against ``pw6b95d3``); ``rpbe`` is not ``pbe``, ``rscan`` is not ``scan``
    and ``rocbs-qb3`` is not ``cbs-qb3``. Only a level with a method and a basis is compared; a route that could
    not be read is never flagged.
    """
    pair = route_method_basis(route)
    if pair is None or not isinstance(level, Mapping):
        return None
    method, basis = level.get("method"), level.get("basis")
    if not method or not basis:
        return None
    l_basis = norm_basis(str(basis))
    # A head that is ambiguous (``#PBE1PBE``) is read both ways, and the route contradicts the level only when
    # neither reading agrees with it.
    for r_method, r_basis in route_method_basis_readings(route):
        if _same_method(r_method, str(method)) and norm_basis(r_basis) == l_basis:
            return None
    return f"route {pair[0]}/{pair[1]} vs level {method}/{basis}"
