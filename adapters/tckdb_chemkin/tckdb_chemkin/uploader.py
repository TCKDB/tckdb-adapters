"""Stage 5: upload built payloads via the generic ``tckdb-client``.

This is the only stage that touches the network. ``tckdb-client`` is imported
lazily so that stages 1-4 (and their tests) never require it. Every logical
record gets a deterministic idempotency key so a re-import does not duplicate
result rows.

A key is built from the mechanism id, the record kind and a sha256 digest (the
first 32 hex characters) of what names the record. A species is named by TCKDB's
identity key (:mod:`tckdb_chemkin.identity_key`), so two drawings of one species
share the identity part of a key, together with its multiplicity and charge, and
the key always ends in a digest of the record's own CHEMKIN label, so a species'
key depends only on the mechanism id, the record kind, its own identity and its
own label. A reaction is named by the identity key, charge and multiplicity of
each participant in the order sent, and by the record's own ``reversible`` (``true``, ``false``, or null when the
line states none) and ``model_kind``; reactions with one name are told apart by an ordinal.

Every key is computed before the first request. A key that two records share, or
one longer than the client's limit, stops the run with a ``ValueError`` that names
the records, a dry run included.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .identity import _plain
from .identity_key import key_basis
from .payloads import BuiltPayloads


def _digest(text: str) -> str:
    """The first 32 hex characters of the sha256 of ``text``."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _reaction_identity(payload: dict) -> str:
    """What names a reaction: each participant's (basis, charge, multiplicity) in the order sent, the record's own
    ``reversible`` and the model.

    The reaction block carries no ``reversible``; the kinetics record states it, or leaves it out (a line with its
    own ``REV/`` rate), which is null here. A species that takes part n times on a side counts n times. A reaction
    that sends third-body efficiencies also names each collider the same way, in the order sent (the efficiency
    values stay out, as the rates do). The text is JSON, so two different reactions cannot serialise alike.

    The ordinal that follows the text counts only the records with the same text. A line with ``REV/`` has the text
    with ``reversible`` null, so a later record of the same participants and model kind is counted without it.
    """

    def side(participants: list[dict]) -> list[list]:
        return [
            [key_basis(p["species_entry"]), p["species_entry"]["charge"], p["species_entry"]["multiplicity"]]
            for p in participants
        ]

    reaction = payload["reaction"]
    identity = {
        "reactants": side(reaction["reactants"]),
        "products": side(reaction["products"]),
        "reversible": payload.get("reversible"),
        "model_kind": payload.get("model_kind", ""),
    }
    efficiencies = payload.get("third_body_efficiencies")
    if efficiencies:
        identity["colliders"] = side([{"species_entry": e["collider"]} for e in efficiencies])
    return json.dumps(identity, sort_keys=True, separators=(",", ":"))


def _species_key_parts(kind: str, entry: dict, label: str) -> list[str]:
    """Key parts of a species record: a digest of its TCKDB identity key, the multiplicity, the charge when not
    zero, and a digest of its own CHEMKIN label."""
    parts = [kind, _digest(key_basis(entry)), f"m{entry['multiplicity']}"]
    if entry.get("charge"):
        parts.append(f"q{entry['charge']}")
    parts.append(_digest(label))
    return parts


def _reaction_description(number: int, payload: dict, where: str | None) -> str:
    sides = [
        " + ".join(p["species_entry"]["smiles"] for p in payload["reaction"][side])
        for side in ("reactants", "products")
    ]
    text = f"kinetics record {number} ({_plain(sides[0])} -> {_plain(sides[1])})"
    return f"{text}, {where}" if where else text


@dataclass
class RecordResult:
    kind: str
    key: str
    ok: bool
    replayed: bool = False
    error: str | None = None


@dataclass
class UploadReport:
    """Machine-readable per-record import summary (spec §10)."""

    results: list[RecordResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: How many DUPLICATE groups were left out whole (none of their members is a record).
    duplicate_groups_skipped: int = 0
    #: How many kinetics records were not sent because TCKDB would refuse them.
    kinetics_withheld: int = 0

    def add(self, result: RecordResult) -> None:
        self.results.append(result)

    def summary(self) -> dict:
        by_kind: dict[str, dict[str, int]] = {}
        for r in self.results:
            bucket = by_kind.setdefault(
                r.kind, {"ok": 0, "replayed": 0, "errored": 0}
            )
            if not r.ok:
                bucket["errored"] += 1
            else:
                bucket["ok"] += 1
                if r.replayed:
                    bucket["replayed"] += 1
        return {
            "by_kind": by_kind,
            "errored_total": sum(1 for r in self.results if not r.ok),
            "warnings": len(self.warnings),
            "duplicate_groups_skipped": self.duplicate_groups_skipped,
            "kinetics_withheld": self.kinetics_withheld,
        }


def upload_payloads(
    payloads: BuiltPayloads,
    client,
    mechanism_id: str,
    *,
    dry_run: bool = False,
) -> UploadReport:
    """Upload thermo, transport, then kinetics via ``client.upload(...)``.

    Species-carrying records (thermo/transport) go first so that reaction
    uploads find their species already resolved (spec §9). Per-record errors
    are collected and reported rather than aborting the whole mechanism —
    identity has already been validated all-or-nothing upstream.

    Every idempotency key is computed before the first request. A key that two
    records would share, or one over the client's length limit, raises
    ``ValueError`` naming the records, and nothing is sent (a dry run included).

    :param client: An object exposing ``request_json(method, path, json=,
        idempotency_key=)`` and/or ``upload(kind, payload, idempotency_key=)``
        (the real ``TCKDBClient``, or a stub in tests).
    :param mechanism_id: Stable identifier for this mechanism (idempotency).
    :param dry_run: When True, build keys and record intent without sending.
    :raises ValueError: When two records share a key or a key is too long.
    """
    from tckdb_client import make_idempotency_key  # lazy: M1-M3 stay client-free

    report = UploadReport(
        warnings=list(payloads.warnings),
        duplicate_groups_skipped=len(getattr(payloads, "duplicate_groups_skipped", [])),
        kinetics_withheld=len(getattr(payloads, "kinetics_withheld", [])),
    )

    # Phase 1: plan every record and its key.
    planned: list[tuple[str, str, dict, str]] = []
    described: dict[str, str] = {}

    def _plan(kind: str, endpoint: str, payload: dict, key_parts: list[str], description: str) -> None:
        try:
            key = make_idempotency_key(mechanism_id, *key_parts)
        except ValueError as exc:
            raise ValueError(f"{description}: {exc}") from None
        if key in described:
            raise ValueError(
                f"{described[key]} and {description} would share the idempotency key {key}; "
                "TCKDB would refuse the second. Nothing was sent."
            )
        described[key] = description
        planned.append((kind, endpoint, payload, key))

    # A species record is keyed by TCKDB's identity key, multiplicity, charge and its own CHEMKIN label.
    for kind, endpoint, items, names in (
        ("thermo", "/uploads/thermo", payloads.thermo, getattr(payloads, "thermo_names", [])),
        ("transport", "/uploads/transport", payloads.transport, getattr(payloads, "transport_names", [])),
    ):
        for index, payload in enumerate(items):
            if index >= len(names):
                raise ValueError(
                    f"{kind} record {index + 1} has no CHEMKIN label, which its idempotency key needs"
                )
            description = f"{kind} record {index + 1} ({ascii(names[index])})"
            _plan(kind, endpoint, payload, _species_key_parts(kind, payload["species_entry"], names[index]), description)

    seen: dict[str, int] = {}
    where = getattr(payloads, "kinetics_where", [])
    for number, payload in enumerate(payloads.kinetics, start=1):
        identity = _digest(_reaction_identity(payload))
        n = seen.get(identity, 0)
        seen[identity] = n + 1
        # Distinguish DUP result rows with a stable ordinal suffix.
        _plan(
            "kinetics", "/uploads/kinetics", payload, ["kinetics", identity, str(n)],
            _reaction_description(number, payload, where[number - 1] if number <= len(where) else None),
        )

    # Phase 2: send.
    for kind, endpoint, payload, key in planned:
        if dry_run:
            report.add(RecordResult(kind=kind, key=key, ok=True))
            continue
        try:
            resp = client.request_json("POST", endpoint, json=payload, idempotency_key=key)
            replayed = bool(getattr(resp, "idempotency_replayed", False))
            report.add(RecordResult(kind=kind, key=key, ok=True, replayed=replayed))
        except Exception as exc:  # noqa: BLE001 - collect and continue
            report.add(RecordResult(kind=kind, key=key, ok=False, error=str(exc)))

    return report
