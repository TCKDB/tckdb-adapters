"""Stage 5: upload built payloads via the generic ``tckdb-client``.

This is the only stage that touches the network. ``tckdb-client`` is imported
lazily so that stages 1-4 (and their tests) never require it. Every logical
record gets a deterministic idempotency key so a re-import does not duplicate
result rows.

A key is built from the mechanism id, the record kind and a sha256 digest (the
first 32 hex characters) of what names the record. A species is named by TCKDB's
identity key (:mod:`tckdb_chemkin.identity_key`), so two drawings of one species
share a base key, together with its multiplicity and charge. A reaction is named
by the identity key, charge and multiplicity of each participant in the order
sent, and by ``reversible`` and ``model_kind``; reactions with one name are told
apart by an ordinal. Species records that still share a base key are told apart
by their CHEMKIN label.

Every key is computed before the first request. A key that two records share, or
one longer than the client's limit, stops the run with a ``ValueError`` that names
the records, a dry run included.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from .identity_key import key_basis
from .payloads import BuiltPayloads


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._:-]", "-", text)


def _digest(text: str) -> str:
    """The first 32 hex characters of the sha256 of ``text``."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _plain(text: str) -> str:
    """``text`` with any non-ASCII character escaped, and no quotes."""
    return ascii(text)[1:-1]


def _reaction_identity(payload: dict) -> str:
    """What names a reaction: each participant's (basis, charge, multiplicity) in the order sent, and the model.

    A species that takes part n times on a side counts n times. The text is JSON, so two different
    reactions cannot serialise alike.
    """

    def side(participants: list[dict]) -> list[list]:
        return [
            [key_basis(p["species_entry"]), p["species_entry"]["charge"], p["species_entry"]["multiplicity"]]
            for p in participants
        ]

    reaction = payload["reaction"]
    return json.dumps(
        {
            "reactants": side(reaction["reactants"]),
            "products": side(reaction["products"]),
            "reversible": bool(reaction.get("reversible")),
            "model_kind": payload.get("model_kind", ""),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _species_key_parts(kind: str, entry: dict) -> tuple:
    """Key parts naming a species by its TCKDB identity key and spin: a digest, the multiplicity, and the charge when not zero."""
    parts = [kind, _digest(key_basis(entry)), f"m{entry['multiplicity']}"]
    if entry.get("charge"):
        parts.append(f"q{entry['charge']}")
    return tuple(parts)


def _reaction_description(number: int, payload: dict) -> str:
    sides = [
        "+".join(p["species_entry"]["smiles"] for p in payload["reaction"][side])
        for side in ("reactants", "products")
    ]
    return f"kinetics record {number} ({_plain(sides[0])} -> {_plain(sides[1])})"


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

    report = UploadReport(warnings=list(payloads.warnings))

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

    # Species records are keyed by TCKDB's identity key, multiplicity and charge; species sharing all of them use
    # their CHEMKIN label.
    for kind, endpoint, items, names in (
        ("thermo", "/uploads/thermo", payloads.thermo, getattr(payloads, "thermo_names", [])),
        ("transport", "/uploads/transport", payloads.transport, getattr(payloads, "transport_names", [])),
    ):
        base_keys = [_species_key_parts(kind, payload["species_entry"]) for payload in items]
        shared = {key for key, n in Counter(base_keys).items() if n > 1}
        for index, (payload, base) in enumerate(zip(items, base_keys)):
            entry = payload["species_entry"]
            parts = list(base)
            description = f"{kind} record {index + 1}"
            if index < len(names):
                description += f" ({_plain(names[index])})"
            if base in shared:
                if index >= len(names):
                    raise ValueError(
                        f"two {kind} records share a TCKDB identity key and spin {base[2:]} and the CHEMKIN labels "
                        "needed to tell them apart were not supplied"
                    )
                parts.append(_slug(names[index]))
                report.warnings.append(
                    f"Species TCKDB stores as one species ({_plain(key_basis(entry))}, "
                    f"multiplicity {entry['multiplicity']}, charge {entry['charge']}) are keyed by their "
                    f"CHEMKIN label ({_plain(names[index])}) for {kind}."
                )
            _plan(kind, endpoint, payload, parts, description)

    seen: dict[str, int] = {}
    for number, payload in enumerate(payloads.kinetics, start=1):
        identity = _digest(_reaction_identity(payload))
        n = seen.get(identity, 0)
        seen[identity] = n + 1
        # Distinguish DUP result rows with a stable ordinal suffix.
        _plan(
            "kinetics", "/uploads/kinetics", payload, ["kinetics", identity, str(n)],
            _reaction_description(number, payload),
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
