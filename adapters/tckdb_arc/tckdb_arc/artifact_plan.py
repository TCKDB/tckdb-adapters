"""The files a bundle's calculations get once the bundle is accepted, and the calculations that need one.

A computed-species or computed-reaction bundle carries the output log of its ``freq`` calculations
inline (TCKDB checks the recorded Hessian method against it at deposit) and no other log: the builders
register each other calculation's log here while they build, the bundle is posted without them, and
:meth:`tckdb_core.uploader.TCKDBUploaderBase._post_planned_artifacts` posts each calculation's files to
``/calculations/{calculation_ref}/artifacts`` by the ``calc_`` ref the bundle response returns.

TCKDB files a thermo, statmech or kinetics record as reference tier (left out of default reads,
not approvable) unless every calculation it cites for a required role has an output log. The roles
below are those of ``backend/app/services/evidence_basis.py`` (its "Required roles": an energy, role
``sp`` or ``composite``, and a ``freq`` for a species; ``ts_energy``, ``freq``, ``reactant_energy`` and
``product_energy`` for kinetics). The rule exists only in TCKDB's backend, in SQL, so this is a replica;
``tests/test_required_roles_parity.py`` compares it with the backend source.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tckdb_core.outcomes import ArtifactPlanItem

#: The roles of a ``source_calculations`` link that need the cited calculation to carry an output log.
REQUIRED_LOG_ROLES: frozenset[str] = frozenset({
    "sp", "composite", "freq", "ts_energy", "reactant_energy", "product_energy",
})

#: The blocks whose ``source_calculations`` TCKDB reads for the basis of a product record.
PRODUCT_BLOCKS: frozenset[str] = frozenset({"thermo", "statmech", "kinetics"})


@dataclass
class ArtifactCollector:
    """What the builders register while one bundle is built.

    ``items`` are the files to post, in the order the calculations were built. ``unattachable`` holds
    the keys of calculations that name a file which could not be attached (not on disk, over the cap):
    that case already has its own finding, so it is not reported again as "no log recorded".
    ``inline_logged`` holds the keys of the calculations whose output log travels inside the bundle (a
    ``freq`` calculation's), which are not in ``items`` because nothing is posted for them.
    """

    items: list[ArtifactPlanItem] = field(default_factory=list)
    unattachable: set[str] = field(default_factory=set)
    inline_logged: set[str] = field(default_factory=set)
    _seen: set[tuple[str, str, str]] = field(default_factory=set)

    def add(self, calculation_key: str, label: str, kind: str, path: Path) -> None:
        marker = (calculation_key, kind, str(path))
        if marker in self._seen:
            return
        self._seen.add(marker)
        self.items.append(ArtifactPlanItem(calculation_key, label, kind, path))

    def logged_keys(self) -> set[str]:
        """The calculations that will get an output log: the posted ones and the inline ones."""
        return {item.calculation_key for item in self.items if item.kind == "output_log"} | self.inline_logged


@dataclass(frozen=True)
class CitedCalculation:
    """A calculation a product record cites for a role that needs an output log."""

    key: str
    roles: tuple[str, ...]
    cited_by: tuple[str, ...]
    calculation_type: str | None


def cited_calculations(payload: Mapping[str, Any]) -> list[CitedCalculation]:
    """The calculations of a bundle that thermo, statmech or kinetics cite for a required role.

    Read from the payload's ``source_calculations`` links (any depth), keyed by the bundle-local
    ``calculation_key``; a link of any other role cites nothing that needs a log.
    """
    roles: dict[str, set[str]] = {}
    owners: dict[str, set[str]] = {}
    types: dict[str, str] = {}

    def walk(value: Any, owner: str | None) -> None:
        if isinstance(value, Mapping):
            key, kind = value.get("key"), value.get("type")
            if isinstance(key, str) and isinstance(kind, str) and ("level_of_theory" in value or "software_release" in value):
                types.setdefault(key, kind)
            for name, child in value.items():
                if name == "source_calculations" and isinstance(child, list) and owner in PRODUCT_BLOCKS:
                    for link in child:
                        if not isinstance(link, Mapping):
                            continue
                        target, role = link.get("calculation_key"), link.get("role")
                        if isinstance(target, str) and role in REQUIRED_LOG_ROLES:
                            roles.setdefault(target, set()).add(str(role))
                            owners.setdefault(target, set()).add(f"{owner}:{role}")
                    continue
                walk(child, name if name in PRODUCT_BLOCKS else owner)
        elif isinstance(value, list):
            for item in value:
                walk(item, owner)

    walk(payload, None)
    return [
        CitedCalculation(key, tuple(sorted(roles[key])), tuple(sorted(owners[key])), types.get(key))
        for key in sorted(roles)
    ]
