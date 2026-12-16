"""Import TCKDB's backend identity rules for the replica comparison tests.

``TCKDB_BACKEND_PATH`` names a TCKDB ``backend/`` directory at the revision the
suites are pinned to (``tckdb-pin.toml``); CI clones it (see ``ci.yml``). The pure
``app.chemistry`` modules import without the backend's dependencies; the full
``app.services.calculation_resolution`` needs fastapi and sqlalchemy and is used
when available. ``TCKDB_REQUIRE_BACKEND=1`` turns "not available" into a failure
(CI sets it) so the comparison cannot silently stop running.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys

import pytest


def _unavailable(reason: str):
    if os.environ.get("TCKDB_REQUIRE_BACKEND") == "1":
        pytest.fail(f"TCKDB_REQUIRE_BACKEND=1 but {reason}")
    pytest.skip(reason)


def backend_modules():
    """Return the backend's pure identity-key modules (skip/fail when absent)."""
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to TCKDB's backend/ to compare against its hash")
    sys.path.insert(0, backend)
    try:
        from app.chemistry import basis_set_names, dispersion_names, lot_component_names, method_names
    except ImportError as exc:
        _unavailable(f"backend identity modules not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)
    return basis_set_names, dispersion_names, lot_component_names, method_names


def backend_method_families():
    """The backend's ``app.chemistry.method_families`` module (skip/fail when absent).

    Pure ``app.chemistry`` module, but it imports ``tckdb_schemas.fragments.version`` and
    ``app.versioning``; both must be importable from ``TCKDB_BACKEND_PATH`` / the environment.
    """
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to TCKDB's backend/ to compare against its method families")
    sys.path.insert(0, backend)
    try:
        from app.chemistry import method_families
    except ImportError as exc:
        _unavailable(f"backend method_families not importable from {backend}: {exc}")
    finally:
        sys.path.remove(backend)
    return method_families


def real_backend_level_hash():
    """The backend's real ``_level_of_theory_hash`` wrapped to take a level dict, or ``None`` with no fallback.

    Returns ``(function, None)`` when ``app.services.calculation_resolution`` (needs the backend's
    fastapi and sqlalchemy, and ``tckdb_schemas``) imports from ``TCKDB_BACKEND_PATH``; else
    ``(None, reason)``. Unlike :func:`backend_level_hash` it never substitutes the replica of the
    payload rules, so a test that uses it compares the adapter against the server's own function.
    """
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        return None, "TCKDB_BACKEND_PATH is not set"
    sys.path.insert(0, backend)
    try:
        from app.services.calculation_resolution import _level_of_theory_hash
        from tckdb_schemas.fragments.refs import LevelOfTheoryRef
    except ImportError as exc:
        return None, (
            f"the real backend _level_of_theory_hash is not importable from {backend} ({exc}); "
            "run it in an environment with the backend's dependencies (fastapi, sqlalchemy) and tckdb_schemas")
    finally:
        sys.path.remove(backend)
    return (lambda level: _level_of_theory_hash(LevelOfTheoryRef(**level))), None


#: The backend's canonical keys for the four typed level qualifiers, and the level field each one is.
_QUALIFIER_CANONICAL_KEYS = {
    "pno.truncation": "pno_truncation",
    "ri.approximation": "ri_approximation",
    "relativistic.hamiltonian": "relativistic_hamiltonian",
    "core.frozen": "core_treatment",
}


def backend_deck_qualifier_parsers():
    """The backend's ORCA and Gaussian deck readers as ``{program: text -> {field: {values}}}``, or ``None`` and a reason.

    Each function runs the backend's ``parse_qualifier_jobs`` on a deck and returns, per typed level qualifier
    field, the set of canonical values the backend reads across the deck's jobs. Returns ``(parsers, None)``
    when ``app.services.orca_parameter_parser`` and ``gaussian_parameter_parser`` import from
    ``TCKDB_BACKEND_PATH``; else ``(None, reason)``.
    """
    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        return None, "TCKDB_BACKEND_PATH is not set"
    sys.path.insert(0, backend)
    try:
        from app.services import gaussian_parameter_parser, orca_parameter_parser
    except ImportError as exc:
        return None, f"the backend deck parsers are not importable from {backend} ({exc})"
    finally:
        sys.path.remove(backend)

    def reader(module):
        def read(text: str) -> dict[str, set[str]]:
            found: dict[str, set[str]] = {}
            for job in module.parse_qualifier_jobs(text):
                for key, value in job["pairs"]:
                    if key in _QUALIFIER_CANONICAL_KEYS:
                        found.setdefault(_QUALIFIER_CANONICAL_KEYS[key], set()).add(value)
            return found

        return read

    return {"orca": reader(orca_parameter_parser), "gaussian": reader(gaussian_parameter_parser)}, None


def backend_level_rule_constants(*names: str) -> dict[str, tuple[str, ...]]:
    """The tuple constants ``names`` of the backend's ``app/services/calculation_levels.py``, read from its source.

    The module imports sqlalchemy, so it is parsed with ``ast`` and never imported: each name must be assigned
    a tuple of string literals at module level (``HF_OMISSIBLE_FIELDS = ("ri_approximation", ...)``). Skips (fails
    under ``TCKDB_REQUIRE_BACKEND=1``) when ``TCKDB_BACKEND_PATH`` or the file is missing, and fails when a name
    is not assigned such a tuple: the rule moved and the replica has to follow.
    """
    import ast

    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to TCKDB's backend/ to compare against its level rules")
    path = os.path.join(backend, "app", "services", "calculation_levels.py")
    if not os.path.isfile(path):
        _unavailable(f"the backend level rules are not at {path}")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    found: dict[str, tuple[str, ...]] = {}
    for node in tree.body:
        target = (node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1
                  else node.target if isinstance(node, ast.AnnAssign) else None)
        if isinstance(target, ast.Name) and target.id in names and getattr(node, "value", None) is not None:
            value = ast.literal_eval(node.value)
            if isinstance(value, tuple) and all(isinstance(item, str) for item in value):
                found[target.id] = value
    missing = [name for name in names if name not in found]
    assert not missing, f"{path} no longer assigns a tuple of strings to {missing}: the replica must follow it"
    return found


def backend_evidence_basis_roles() -> tuple[set[str], set[str]]:
    """The link roles that need an output log, and the artifact kinds that count, in the backend's evidence basis.

    Read from the source of ``app/services/evidence_basis.py`` with ``ast`` (it imports sqlalchemy, so it is never
    imported). The roles are those the two SQL statements that decide ``calculations_with_outputs`` compare a link
    with: the string assigned to ``_SPECIES_PRODUCT_SQL``, and the template of ``_KINETICS_SQL`` (a
    ``\"\"\"...\"\"\".format(...)``, so ``node.value.func.value``). A role is a ``l.role = 'x'`` or a
    ``l.role IN ('x', 'y')``; ``<>`` (the species statement's ``l.role <> 'imported'``) names no required role.
    The kinds are the members assigned to ``BASIS_ARTIFACT_KINDS``. Skips (fails under ``TCKDB_REQUIRE_BACKEND=1``)
    when ``TCKDB_BACKEND_PATH`` or the file is missing; fails when a statement or the kinds are no longer found
    in that shape, because then the replica has to follow the rule.
    """
    import ast
    import re

    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to TCKDB's backend/ to compare against its evidence basis")
    path = os.path.join(backend, "app", "services", "evidence_basis.py")
    if not os.path.isfile(path):
        _unavailable(f"the backend evidence basis is not at {path}")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())

    statements: dict[str, str] = {}
    kinds: set[str] | None = None
    for node in tree.body:
        target = (node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1
                  else node.target if isinstance(node, ast.AnnAssign) else None)
        value = getattr(node, "value", None)
        if not isinstance(target, ast.Name) or value is None:
            continue
        if target.id in ("_SPECIES_PRODUCT_SQL", "_KINETICS_SQL"):
            # ``"""...""".format(...)`` is a Call on the template string; a plain statement is the string itself.
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
                value = value.func.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                statements[target.id] = value.value
        elif target.id == "BASIS_ARTIFACT_KINDS":
            members = [n.attr for n in ast.walk(value) if isinstance(n, ast.Attribute)]
            kinds = set(members)
    missing = [name for name in ("_SPECIES_PRODUCT_SQL", "_KINETICS_SQL") if name not in statements]
    assert not missing, f"{path} no longer assigns a SQL string to {missing}: the replica must follow it"
    assert kinds is not None, f"{path} no longer assigns BASIS_ARTIFACT_KINDS: the replica must follow it"

    roles: set[str] = set()
    for text in statements.values():
        roles.update(re.findall(r"l\.role\s*=\s*'(\w+)'", text))
        for group in re.findall(r"l\.role\s+IN\s*\(([^)]*)\)", text):
            roles.update(re.findall(r"'(\w+)'", group))
    return roles, kinds


def backend_method_keys():
    """The backend's ``_method_keys`` (``app/services/parameter_reconciliation.py``), run from its source, or fails/skips.

    The module imports sqlalchemy and the backend's models, so it is never imported: the constants and the three small
    functions ``_method_keys`` needs (``_strip_options``, ``_is_known_method``, ``_method_keys``) are taken from the
    parsed source and run in a namespace that holds only ``re``, ``method_identity_key`` and the shipped
    ``CLASSIFICATION``. Skips (fails under ``TCKDB_REQUIRE_BACKEND=1``) when ``TCKDB_BACKEND_PATH`` or the file is
    missing; fails when a needed name is no longer defined there, because then the replica has to follow it.
    Returns ``(method_keys, constants)``: the function, and the dict of ``_SPIN_PREFIXES`` and ``_NOT_SPIN_PREFIXED``.
    """
    import ast
    import re

    from tckdb_schemas.method_families import CLASSIFICATION
    from tckdb_schemas.method_names import method_identity_key

    backend = os.environ.get("TCKDB_BACKEND_PATH")
    if not backend:
        _unavailable("set TCKDB_BACKEND_PATH to TCKDB's backend/ to compare against its method keys")
    path = os.path.join(backend, "app", "services", "parameter_reconciliation.py")
    if not os.path.isfile(path):
        _unavailable(f"the backend parameter reconciliation is not at {path}")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    wanted = {"_SPIN_PREFIXES", "_NOT_SPIN_PREFIXED", "_DISPERSION_SUFFIX", "_SUFFIX_DISPERSION", "_METHOD_ALIASES",
              "_strip_options", "_is_known_method", "_method_keys"}
    kept, found = [], set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            name = node.name
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            name = target.id if isinstance(target, ast.Name) else None
        else:
            continue
        if name in wanted:
            kept.append(node)
            found.add(name)
    missing = sorted(wanted - found)
    assert not missing, f"{path} no longer defines {missing}: the replica of its method-key rule must follow it"
    module = ast.Module(body=kept, type_ignores=[])
    namespace = {"re": re, "method_identity_key": method_identity_key, "CLASSIFICATION": CLASSIFICATION,
                 "__builtins__": __builtins__}
    import __future__

    code = compile(ast.fix_missing_locations(module), path, "exec", flags=__future__.annotations.compiler_flag)
    exec(code, namespace)  # noqa: S102 - the source of the pinned backend, never user input
    constants = {name: namespace[name] for name in ("_SPIN_PREFIXES", "_NOT_SPIN_PREFIXED")}
    return namespace["_method_keys"], constants


def backend_level_hash(level: dict) -> str:
    """The backend's hash of ``level``: the real function when importable, else the
    same payload built from the backend's own identity keys (a replica of the payload
    rules; use :func:`real_backend_level_hash` to require the real function)."""
    basis_set_names, dispersion_names, lot_component_names, _ = backend_modules()
    backend = os.environ["TCKDB_BACKEND_PATH"]
    sys.path.insert(0, backend)
    try:
        from app.services.calculation_resolution import _level_of_theory_hash
        from tckdb_schemas.fragments.refs import LevelOfTheoryRef

        return _level_of_theory_hash(LevelOfTheoryRef(**level))
    except ImportError:
        pass
    finally:
        sys.path.remove(backend)
    method_key, dispersion_key = dispersion_names.level_identity_keys(level["method"], level.get("dispersion"))
    payload = {
        "method": method_key,
        "basis": basis_set_names.basis_identity_key(level.get("basis")),
        "aux_basis": basis_set_names.basis_identity_key(level.get("aux_basis")),
        "cabs_basis": basis_set_names.basis_identity_key(level.get("cabs_basis")),
        "dispersion": dispersion_key,
        "solvent": lot_component_names.component_identity_key(level.get("solvent")),
        "solvent_model": lot_component_names.component_identity_key(level.get("solvent_model")),
        "spin_treatment": level.get("spin_treatment") or "unknown",
    }
    for name in ("core_treatment", "relativistic_hamiltonian", "pno_truncation", "ri_approximation"):
        if level.get(name) is not None:
            payload[name] = level[name]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
