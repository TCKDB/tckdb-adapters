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


def route_method_basis(route: Any) -> tuple[str, str] | None:
    """The one ``method/basis`` token of a Gaussian-style route line, or ``None``.

    Only an unambiguous line counts: exactly one whitespace-delimited token of
    the form ``a/b`` with no ``=``, and the line is not a composite route
    (``#CBS-QB3 opt freq``). An Orca line is not supported: its auxiliary basis sets
    carry a slash (``def2/J``), so the caller must not pass one. A Gaussian
    density-fitting set written as a second ``a/b`` token (``b3lyp/def2tzvp def2tzvp/auto``)
    makes the line ambiguous, and ``b3lyp/def2tzvp/auto`` is one token with two slashes that
    the pair pattern does not match; both give ``None`` (no contradiction is reported).
    """
    if not isinstance(route, str):
        return None
    pairs = []
    for token in route.split():
        match = ROUTE_PAIR_RE.match(token)
        if match:
            pairs.append(match.groups())
    return pairs[0] if len(pairs) == 1 else None


def _folded_keys(method: str) -> set[str]:
    """TCKDB's comparison keys of ``method``, each folded by :func:`norm_method` (so a hyphen the route leaves out is no difference)."""
    return {norm_method(key) for key in method_comparison_keys(method)}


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
    if norm_method(route_method) == norm_method(level_method):
        return True
    if _folded_keys(route_method) & _folded_keys(level_method):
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
    r_basis, l_basis = norm_basis(pair[1]), norm_basis(str(basis))
    if not _same_method(pair[0], str(method)) or r_basis != l_basis:
        return f"route {pair[0]}/{pair[1]} vs level {method}/{basis}"
    return None
