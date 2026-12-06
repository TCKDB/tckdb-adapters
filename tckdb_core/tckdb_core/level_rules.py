"""TCKDB's level-of-theory identity, replicated so the adapter can pre-check it.

TCKDB hashes a level of theory over normalised keys, not over the strings a
producer wrote. This module is a pure copy of those rules, so the adapter can
tell at build time whether two levels it is about to send are one level on the
server (the energy-level declaration rules compare hashes) without a round trip.
It sends nothing of its own: payloads keep every name verbatim.

Replicated from TCKDB ``main`` (checked against the backend by
``tests/test_energy_level_declaration.py::test_hash_matches_the_backend_payload_rules`` and ``test_hash_matches_the_real_backend_function`` when
``TCKDB_BACKEND_PATH`` points at its ``backend/``):

* ``app/services/calculation_resolution.py::_level_of_theory_hash`` (and
  ``_level_of_theory_payload``): method, basis, aux_basis, cabs_basis,
  dispersion, solvent, solvent_model and ``spin_treatment`` (NULL folds to
  ``"unknown"``, DR-0034), plus ``core_treatment`` (``frozen_core``,
  ``all_electron``, ``window``) and the typed method qualifiers
  ``relativistic_hamiltonian``, ``pno_truncation`` and ``ri_approximation``,
  each **only when stated** (ADR 0021 and 0024; never a null placeholder, which
  would re-key every row; an explicit ``none`` is a stated value). There is no
  ``keywords`` key: free-text keywords left the level of theory in tckdb-schemas
  0.158 (ADR 0024) and are calculation parameters.
* ``app/chemistry/basis_set_names.py::basis_identity_key``.
* ``app/chemistry/lot_component_names.py::component_identity_key``.
* ``method_identity_key``: NOT replicated since tckdb-schemas 0.174; it is
  ``tckdb_schemas.method_names.method_identity_key`` (the alias tables here are
  dicts derived from the shipped ``NAME_ALIASES`` / ``SUFFIX_ALIASES``).
* ``app/chemistry/dispersion_names.py``: the dispersion alias table with its
  Gaussian route forms (``EmpiricalDispersion=X``, ``=(X)``, ``(X)``), and the
  split of a recognised dispersion folded into the method name
  (``b3lyp-d3bj`` keys as ``("b3lyp", "d3bj")``) only off the listed stems and
  suffixes, and only when the dispersion column does not contradict it.

The replica is conservative in the same direction the server is: it only joins
what the server joins. A divergence would make the adapter's pre-check disagree
with the server, which is what the backend comparison test guards.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from tckdb_schemas import method_names as _shipped

# ---------------------------------------------------------------- basis / components

_HYPHEN_RULES = (
    (re.compile(r"(?<![^-])def2(?=[a-z])"), "def2-"),
    (re.compile(r"(?<![^-])ccp(?=(?:w?c)?v)"), "cc-p"),
)


def basis_identity_key(name: str | None) -> str | None:
    """Lower-cased basis name with the ``def2``/``cc-p`` family hyphens restored."""
    if name is None:
        return None
    key = name.strip().lower()
    if not key:
        return None
    for pattern, replacement in _HYPHEN_RULES:
        key = pattern.sub(replacement, key)
    return key


def component_identity_key(name: str | None) -> str | None:
    """Stripped, lower-cased dispersion / solvent / solvent-model name; blank is ``None``."""
    if name is None:
        return None
    return name.strip().lower() or None


# ---------------------------------------------------------------- method key

#: Whole-name aliases (alias -> key), derived from the shipped ``tckdb_schemas.method_names.NAME_ALIASES``.
NAME_ALIASES: dict[str, str] = {a.alias: a.canonical for a in _shipped.NAME_ALIASES}

#: Trailing ``-<alias>`` spellings of D3 with Becke-Johnson damping (alias -> key), from the shipped table.
SUFFIX_ALIASES: dict[str, str] = {a.alias: a.canonical for a in _shipped.SUFFIX_ALIASES}

#: Identity key of a method name (idempotent): TCKDB's own function, shipped in ``tckdb_schemas`` (0.174).
method_identity_key = _shipped.method_identity_key


# ---------------------------------------------------------------- dispersion key

#: Dispersion column aliases (alias -> key), each also recognised wrapped in
#: Gaussian's route forms.
DISPERSION_ALIASES: dict[str, str] = {
    "gd3bj": "d3bj",
    "d3(bj)": "d3bj",
    "gd3": "d3zero",
    "gd2": "d2",
    "d30": "d3zero",
}

_DISPERSION_COMPILED = tuple(
    (
        re.compile(
            "^(?:"
            + re.escape(alias)
            + r"|empiricaldispersion\s*(?:=\s*"
            + re.escape(alias)
            + r"|=\s*\(\s*"
            + re.escape(alias)
            + r"\s*\)|\(\s*"
            + re.escape(alias)
            + r"\s*\)))$"
        ),
        canonical,
    )
    for alias, canonical in DISPERSION_ALIASES.items()
)

#: Dispersion keys a method may carry as a trailing ``-<key>``.
FOLDED_SUFFIXES: tuple[str, ...] = ("d3bj", "d3zero", "d2")

#: Functionals published without a dispersion-specific refit, so the dispersion
#: is an add-on. ``wb97x-d3bj``, ``wb97m-d3bj``, ``b97-d3bj`` and the refit
#: double hybrids stay folded in their method key.
FOLDED_STEMS: tuple[str, ...] = (
    "b3lyp", "cam-b3lyp", "pbe", "pbe0", "tpss", "tpss0", "bp86", "blyp",
    "b2plyp", "revpbe", "b3pw91", "bhlyp", "hf", "m06-2x", "m062x",
)

_FOLDED_COMPILED = re.compile(
    "^("
    + "|".join(re.escape(s) for s in sorted(FOLDED_STEMS, key=len, reverse=True))
    + ")-("
    + "|".join(re.escape(s) for s in FOLDED_SUFFIXES)
    + ")$"
)


def dispersion_identity_key(name: str | None) -> str | None:
    """Identity key of the dispersion column (case rule, then the curated aliases)."""
    key = component_identity_key(name)
    if key is None:
        return None
    for pattern, replacement in _DISPERSION_COMPILED:
        key = pattern.sub(replacement, key)
    return key


def level_identity_keys(method: str, dispersion: str | None) -> tuple[str, str | None]:
    """The ``(method, dispersion)`` keys the hash is taken over.

    A recognised dispersion folded into the method moves to the dispersion key,
    unless the column states a different one (then the level contradicts itself
    and nothing is split).
    """
    method_key = method_identity_key(method)
    dispersion_key = dispersion_identity_key(dispersion)
    hit = _FOLDED_COMPILED.match(method_key)
    if hit is not None and dispersion_key in (None, hit.group(2)):
        return method_identity_key(hit.group(1)), hit.group(2)
    return method_key, dispersion_key


# ---------------------------------------------------------------- the hash


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def level_payload(ref: Mapping[str, Any]) -> dict[str, object]:
    """The canonical payload TCKDB hashes for a level of theory given as a mapping.

    :raises ValueError: for a level with no ``method`` (a ``composite_scheme``
        level hashes the scheme's definition on the server, which this replica
        does not model).
    """
    method = ref.get("method")
    if ref.get("composite_scheme") is not None or method is None:
        raise ValueError("a level of theory without a method has no method hash")
    method_key, dispersion_key = level_identity_keys(method, ref.get("dispersion"))
    payload: dict[str, object] = {
        "method": method_key,
        "basis": basis_identity_key(ref.get("basis")),
        "aux_basis": basis_identity_key(ref.get("aux_basis")),
        "cabs_basis": basis_identity_key(ref.get("cabs_basis")),
        "dispersion": dispersion_key,
        "solvent": component_identity_key(ref.get("solvent")),
        "solvent_model": component_identity_key(ref.get("solvent_model")),
        "spin_treatment": _enum_value(ref.get("spin_treatment")) or "unknown",
    }
    # Identity only when stated: a missing key is not a null placeholder.
    core_treatment = _enum_value(ref.get("core_treatment"))
    if core_treatment is not None:
        payload["core_treatment"] = core_treatment
    for name in METHOD_QUALIFIERS:
        value = _enum_value(ref.get(name))
        if value is not None:
            payload[name] = value
    return payload


#: Typed method qualifiers that join the hash only when stated (``core_treatment`` is handled beside them);
#: TCKDB's ``_METHOD_QUALIFIERS``.
METHOD_QUALIFIERS = ("relativistic_hamiltonian", "pno_truncation", "ri_approximation")


def level_hash(ref: Mapping[str, Any]) -> str:
    """SHA-256 of the level's canonical identity payload (TCKDB's ``lot_hash``)."""
    return hashlib.sha256(
        json.dumps(level_payload(ref), sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def same_level(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Whether the server resolves the two level dicts to one level of theory."""
    return level_hash(a) == level_hash(b)


#: The four typed qualifiers of a level of theory, each identity only when stated.
LEVEL_QUALIFIERS = (*METHOD_QUALIFIERS, "core_treatment")

#: Qualifiers that act only on the correlation step; a Hartree-Fock energy does not depend on them.
CORRELATION_ONLY_QUALIFIERS = ("pno_truncation", "core_treatment")

#: Level fields an exact-integral Hartree-Fock energy does not use; TCKDB's ``HF_OMISSIBLE_FIELDS``
#: (``app.services.calculation_levels``, not shipped in ``tckdb-schemas``; ``test_hf_omissible_fields_match_the_backend``
#: compares it with the backend's). The Hartree-Fock level of a one-electron participant may leave them
#: unstated where the declared correlated level states them, never the other way round.
HF_OMISSIBLE_FIELDS = ("ri_approximation", "aux_basis", "cabs_basis")


def _states(field: str, value: Any) -> bool:
    """Whether ``value`` states ``field``: not ``None``, and for ``ri_approximation`` not the token ``none``."""
    value = getattr(value, "value", value)
    if value is None:
        return False
    return not (field == "ri_approximation" and str(value).strip().lower() == "none")


def hf_omitted_fields(hf: Mapping[str, Any], declared: Mapping[str, Any]) -> tuple[str, ...]:
    """The :data:`HF_OMISSIBLE_FIELDS` the Hartree-Fock level ``hf`` leaves unstated and ``declared`` states."""
    return tuple(
        field for field in HF_OMISSIBLE_FIELDS
        if not _states(field, hf.get(field)) and _states(field, declared.get(field)))


def drop_hf_unstated(hf: Mapping[str, Any], declared: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``hf`` and ``declared`` without every omissible field ``hf`` leaves unstated (or states ``none`` for RI).

    TCKDB's one-electron rule (``is_one_electron_hf_substitute``) removes such a field from both levels
    before comparing them, so a field the Hartree-Fock level states is still compared and must equal the
    declared one. The inputs are not changed.
    """
    left_out = {field for field in HF_OMISSIBLE_FIELDS if not _states(field, hf.get(field))}
    return ({k: v for k, v in hf.items() if k not in left_out},
            {k: v for k, v in declared.items() if k not in left_out})


#: A Molpro single point's method spelled for the energy line TCKDB reads, and the method a producer
#: states for it before naming that line (the Davidson correction, or the F12 convention).
METHOD_REFINEMENTS = {
    "mrci+q": "mrci",
    "mrci-f12+q": "mrci-f12",
    "ccsd(t)-f12a": "ccsd(t)-f12",
    "ccsd(t)-f12b": "ccsd(t)-f12",
}


def _refines(refined: Any, stated: Any) -> bool:
    """Whether ``refined`` is a :data:`METHOD_REFINEMENTS` spelling of the method ``stated``."""
    if not isinstance(refined, str) or not isinstance(stated, str):
        return False
    return METHOD_REFINEMENTS.get(refined.strip().lower()) == stated.strip().lower()


def levels_agree(
    a: Mapping[str, Any],
    b: Mapping[str, Any],
    *,
    ignore: tuple[str, ...] = ("spin_treatment",),
) -> bool:
    """Whether two level dicts are one level when a typed qualifier stated on one side only is not a difference.

    The fields outside :data:`LEVEL_QUALIFIERS` and ``ignore`` must be equal. Each qualifier agrees when either
    side does not state it (a missing key or ``None``) or both state the same value; two different stated values
    are two levels. Use it to compare a level a job ran at (which carries the qualifiers its deck states) with a
    level a producer only requested; two levels that both come from jobs are compared strictly, because TCKDB
    resolves a level to a row by every field it states.

    ``a`` may also name its ``method`` more closely than ``b`` does, in one of the :data:`METHOD_REFINEMENTS`
    (``mrci+q`` where ``b`` states ``mrci``): the level a calculation is sent at names the energy line it was
    read from, and the level the producer stated before the line was named is still that level. It does not
    hold the other way round: a stated level that is the refined spelling is not the plain method.
    """
    skip = {*ignore, *LEVEL_QUALIFIERS}
    a_rest = {k: v for k, v in a.items() if k not in skip}
    b_rest = {k: v for k, v in b.items() if k not in skip}
    if a_rest != b_rest:
        if not (_refines(a_rest.get("method"), b_rest.get("method"))
                and {**a_rest, "method": None} == {**b_rest, "method": None}):
            return False
    for name in LEVEL_QUALIFIERS:
        left, right = _enum_value(a.get(name)), _enum_value(b.get(name))
        if left is not None and right is not None and left != right:
            return False
    return True
