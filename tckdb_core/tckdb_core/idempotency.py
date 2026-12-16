"""Idempotency-key generation for producer -> TCKDB uploads.

Wraps :func:`tckdb_client.make_idempotency_key`. The composition rules
(*which* producer-level facts go into the key) belong to the producer's
adapter, because they decide what "the same logical upload" means. Stable
across retries, distinct across logically-different inputs.
"""

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from tckdb_client import make_idempotency_key


#: What a file attached to a request is identified by in a key: not how it travels. ``mess_barrier_label`` is the
#: barrier a ``vrc_flux`` file of a barrierless rate belongs to (the contract's own field, which no other attached
#: file carries): a file under another label is another deposit.
_ARTIFACT_IDENTITY_FIELDS = ("kind", "filename", "sha256", "bytes", "mess_barrier_label")


def _raw_artifact(entry: dict[str, Any]) -> dict[str, Any]:
    """An attached file reduced to ``kind``, ``filename`` and the raw file's ``sha256`` and ``bytes``, and, where it
    states one, ``mess_barrier_label`` (a ``vrc_flux`` file's barrier).

    A ``zstd`` entry (and an ``identity`` one) states the raw digest and size beside ``content_base64``;
    an ``identity`` entry that states neither has them taken from its content, so a changed file still
    changes the key.
    """
    reduced = {name: entry[name] for name in _ARTIFACT_IDENTITY_FIELDS if name in entry}
    if ("sha256" not in reduced or "bytes" not in reduced) and entry.get("content_encoding", "identity") == "identity":
        try:
            raw = base64.b64decode(entry["content_base64"], validate=True)
        except (binascii.Error, ValueError):
            return reduced
        reduced.setdefault("sha256", hashlib.sha256(raw).hexdigest())
        reduced.setdefault("bytes", len(raw))
    return reduced


def raw_content_view(payload: Any) -> Any:
    """``payload`` with every attached file reduced to what it is, not how it is sent.

    Any mapping that holds a ``content_base64`` string is an attached file (an inline ``ArtifactIn`` of
    a bundle). It becomes ``{kind, filename, sha256, bytes}`` (and ``mess_barrier_label`` where the file states
    one): the raw file's digest and size, whether the
    file travels as it is or as a zstd frame, so the key of a request does not depend on the encoding or the
    level of a frame, or on the ``zstandard`` build that made it. A changed file, a renamed one or a file of
    another kind is another key. The payload itself is not changed; this is the copy that is hashed.
    """
    if isinstance(payload, dict):
        if isinstance(payload.get("content_base64"), str):
            return _raw_artifact(payload)
        return {key: raw_content_view(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [raw_content_view(value) for value in payload]
    return payload


def carries_files(payload: Any) -> bool:
    """Whether ``payload`` holds an attached file anywhere (a mapping with a ``content_base64`` string).

    The same test :func:`raw_content_view` reduces by: a request with such an entry has a key over the
    files' raw content, a request without one has a key over its whole body.
    """
    if isinstance(payload, dict):
        return isinstance(payload.get("content_base64"), str) or any(carries_files(v) for v in payload.values())
    if isinstance(payload, (list, tuple)):
        return any(carries_files(v) for v in payload)
    return False


@dataclass(frozen=True)
class IdempotencyInputs:
    """Stable inputs that identify one logical conformer/calculation upload.

    Every field here MUST be deterministic for the same producer output —
    no timestamps, no PIDs, no random suffixes. The combination is what
    the TCKDB server uses to deduplicate replays.
    """

    project_label: str | None
    species_label: str
    conformer_label: str
    payload_kind: str
    payload_hash: str

    @classmethod
    def from_payload(
        cls,
        *,
        project_label: str | None,
        species_label: str,
        conformer_label: str,
        payload_kind: str,
        payload: Any,
    ) -> "IdempotencyInputs":
        """Hash the canonical-JSON payload to produce a stable identity tail.

        Sorted-key JSON is used so dict ordering does not change the
        hash; this lets a re-built payload with the same content produce
        the same key on retry. An attached file is hashed as its raw
        ``sha256`` and size (:func:`raw_content_view`), not as the bytes of
        its transport form, so the encoding of an inline file is not part of
        the key.
        """
        canonical = json.dumps(raw_content_view(payload), sort_keys=True, default=str).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()[:16]
        return cls(
            project_label=project_label,
            species_label=species_label,
            conformer_label=conformer_label,
            payload_kind=payload_kind,
            payload_hash=digest,
        )


def build_idempotency_key(inputs: IdempotencyInputs, *, namespace: str) -> str:
    """Compose a stable idempotency key from :class:`IdempotencyInputs`.

    Shape: ``<namespace>:<project>:<species>:<conformer>:<kind>:<payload-hash>``.

    - ``namespace`` (the producer's tag, required) separates its keys from
      those of other producers.
    - ``project_label`` keeps two runs of the same species under
      different projects from replaying each other.
    - The trailing ``payload_hash`` makes content-changes produce a
      *different* key, so edited geometries do not silently replay the
      old upload.

    ``make_idempotency_key`` sanitizes illegal characters and validates
    the result against the server constraint
    ``^[A-Za-z0-9._:-]{16,200}$``; callers don't need to pre-clean parts.
    """
    parts: list[str] = [namespace]
    if inputs.project_label:
        parts.append(inputs.project_label)
    parts.extend(
        [
            inputs.species_label,
            inputs.conformer_label,
            inputs.payload_kind,
            inputs.payload_hash,
        ]
    )
    return make_idempotency_key(*parts)


@dataclass(frozen=True)
class ArtifactIdempotencyInputs:
    """Stable inputs that identify one logical artifact upload event.

    Distinct from :class:`IdempotencyInputs`: the chemistry-upload key
    is scoped to a (species, conformer) — but artifact uploads target a
    concrete TCKDB calculation row, and the same calculation can carry
    multiple artifacts of different kinds. So the artifact key tail is
    ``(calculation_ref, artifact_kind, artifact_sha256)``: the calculation's
    ``calc_`` ref (TCKDB public refs, #599), with the integer id only as a
    fallback for a response that carried no ref. A key built from a pre-0.10
    sidecar's integer id differs and would not replay (the server keeps one
    artifact row per upload), so the adapter checks for a pre-0.10 sidecar of
    the same artifact first and skips an artifact it records as uploaded
    (``TCKDBAdapter._legacy_uploaded_artifact``).

    The artifact's bytes-hash is part of the key so that re-uploading
    different content for the same kind under the same calculation
    produces a different key (i.e. a new upload event), while a literal
    retry of the same bytes replays.
    """

    project_label: str | None
    species_label: str
    calculation_id: int | None
    artifact_kind: str
    artifact_sha256: str
    calculation_ref: str | None = None

    @property
    def calculation_handle(self) -> int | str:
        """The ``calc_`` ref when the response gave one, else the integer id (fallback)."""
        handle = self.calculation_ref or self.calculation_id
        if handle is None:
            raise ValueError("an artifact idempotency key needs a calculation_ref or calculation_id")
        return handle


def build_artifact_idempotency_key(
    inputs: ArtifactIdempotencyInputs, *, namespace: str
) -> str:
    """Compose a stable per-artifact idempotency key.

    Shape:
        ``<namespace>:<project>:<species>:artifact:<calc_ref>:<kind>:<sha-prefix>``

    The artifact sha256 is truncated to 16 hex chars to keep the key
    well under the 200-char server cap while preserving collision
    resistance for any plausible run.
    """
    parts: list[str] = [namespace]
    if inputs.project_label:
        parts.append(inputs.project_label)
    parts.extend(
        [
            inputs.species_label,
            "artifact",
            str(inputs.calculation_handle),
            inputs.artifact_kind,
            inputs.artifact_sha256[:16],
        ]
    )
    return make_idempotency_key(*parts)


__all__ = [
    "ArtifactIdempotencyInputs",
    "IdempotencyInputs",
    "build_artifact_idempotency_key",
    "build_idempotency_key",
    "carries_files",
    "raw_content_view",
]
