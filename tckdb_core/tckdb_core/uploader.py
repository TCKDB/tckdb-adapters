"""The producer-agnostic upload pipeline: POST, sidecar bookkeeping, readiness, artifacts.

Everything here happens *after* a producer has built a payload and written it to
disk with :class:`~tckdb_core.payload_writer.PayloadWriter`: the readiness probe
with exponential backoff, the POST through ``tckdb-client``, the sidecar's
status, response summary, server warnings and request ids, strict-mode raising,
calculation-scoped artifact batches with their idempotency keys, and the outcome
objects. :class:`TCKDBUploaderBase` is the class a producer adapter inherits.

Nothing in this module reads a producer's output format.
"""

import base64
import dataclasses
import hashlib
import os
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from tckdb_client import TCKDBClient
from tckdb_client.builders import artifact as client_artifact
from tckdb_client.errors import TCKDBError
from tckdb_client.retry import RetryPolicy

from tckdb_core import artifact_wire
from tckdb_core.artifact_signature import (
    OUTPUT_LOG_SIGNATURE_WINDOW,
    output_log_program,
    output_log_program_of_file,
)
from tckdb_core._logging import CORE_LOGGER_NAME, get_logger, resolve_log
from tckdb_core.config import (
    IMPLEMENTED_ARTIFACT_KINDS,
    TCKDBConfig,
    artifact_kind_enabled,
)
from tckdb_core.constants import (
    ARTIFACTS_ENDPOINT_TEMPLATE,
    CONFORMER_UPLOAD_ENDPOINT,
    PREFLIGHT_BASE_DELAY_SECONDS,
    PREFLIGHT_MAX_ATTEMPTS,
    PREFLIGHT_MAX_DELAY_SECONDS,
    ANCILLARY_ALLOWED_EXTS,
    OUTPUT_LOG_ALLOWED_EXTS,
)
from tckdb_core.idempotency import (
    ArtifactIdempotencyInputs,
    IdempotencyInputs,
    build_artifact_idempotency_key,
    build_idempotency_key,
    carries_files,
)
from tckdb_core.outcomes import (
    ArtifactPlanItem,
    ArtifactUploadOutcome,
    TCKDBReadinessError,
    UploadOutcome,
    ArtifactBatchResult,
    PreparedArtifactUpload,
)
from tckdb_core.payload_writer import (
    PayloadWriter,
    WrittenArtifact,
    WrittenPayload,
    utcnow_iso,
)
from tckdb_core.adapter_warnings import AdapterWarning
from tckdb_core.standalone import StandaloneSubmitMixin
from tckdb_core.validation import CHECK_SOURCE, PreUploadValidationMixin
from tckdb_core.warning_codes import CoreWarning

# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _escape_percent(text: str) -> str:
    """``text`` safe to build into a ``logging`` format string (``%`` doubled)."""
    return text.replace("%", "%%")


def coerce_artifact_filename(name: str, kind: str) -> str:
    """Adapt an artifact ``filename`` to satisfy the backend's per-kind
    extension allowlist. Only ``output_log`` and ``ancillary`` are coerced;
    other kinds either match upstream (``input``, ``checkpoint``) or
    aren't emitted by ARC.

    For ``output_log`` files whose extension is already permitted
    (``.log`` / ``.out`` / ``.orca``), the name is returned verbatim.
    For non-conforming names (e.g. GSM ``stringfile.xyz0000``), a
    ``.log`` suffix is appended so the original basename is preserved
    as the prefix (``stringfile.xyz0000.log``).

    An ``ancillary`` name with a permitted extension (``.txt``, ``.csv``, ``.yml``,
    ``.yaml``, ``.json``, ``.dat``) is returned verbatim; any other gets a ``.txt``
    suffix the same way (``pyscf.log`` -> ``pyscf.log.txt``): a log that TCKDB does not
    recognise as an ``output_log`` is sent as ``ancillary`` under such a name, the file's
    content unchanged. The coercion is a no-op for any other kind.
    """
    if kind == "ancillary":
        return name if os.path.splitext(name)[1].lower() in ANCILLARY_ALLOWED_EXTS else f"{name}.txt"
    if kind != "output_log":
        return name
    ext = os.path.splitext(name)[1].lower()
    if ext in OUTPUT_LOG_ALLOWED_EXTS:
        return name
    return f"{name}.log"


_coerce_artifact_filename = coerce_artifact_filename  # earlier name


def artifact_batch_digest(items: list[PreparedArtifactUpload]) -> str:
    """Content digest for a calculation-scoped artifact batch idempotency key.

    It is over each file's calculation, kind, name, raw sha256 and raw size, and not over the body that is sent,
    so it does not depend on the encoding, the level or the ``zstandard`` release that made a frame. TCKDB hashes a
    request as sent: the same key with the same files in the other encoding is 409 ``idempotency_conflict``.
    """
    h = hashlib.sha256()
    for item in items:
        h.update(str(item.handle).encode("utf-8"))
        h.update(b"\0")
        h.update(item.kind.encode("utf-8"))
        h.update(b"\0")
        h.update(item.filename.encode("utf-8"))
        h.update(b"\0")
        h.update(item.sha256.encode("ascii"))
        h.update(b"\0")
        h.update(str(item.bytes).encode("ascii"))
        h.update(b"\0")
    return h.hexdigest()[:16]


_artifact_batch_digest = artifact_batch_digest  # earlier name


def artifact_batch_idempotency_prefix(
    project_label: Any,
    species_label: Any,
    *,
    namespace: str,
) -> str:
    """Stable prefix consumed by ``client.upload_artifacts`` batch mode."""
    def clean(value: Any, *, limit: int) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9._:-]+", "-", str(value or "unknown"))
        cleaned = cleaned.strip(":-.") or "unknown"
        return cleaned[:limit]

    return f"{namespace}:{clean(project_label, limit=48)}:{clean(species_label, limit=64)}:artifact"


_artifact_batch_idempotency_prefix = artifact_batch_idempotency_prefix  # earlier name


def _summarize_artifact_batch_results(batch_results: Any) -> Any:
    """Make tckdb-client ``ArtifactUploadBatchResult`` objects JSON-shaped."""
    if isinstance(batch_results, list):
        summarized = []
        for result in batch_results:
            response = getattr(result, "response", result)
            response_data = getattr(response, "data", response)
            handle = getattr(result, "handle", None)
            summarized.append({
                "calculation_id": handle if isinstance(handle, int) else None,
                "calculation_ref": handle if isinstance(handle, str) else None,
                "calculation_keys": list(getattr(result, "calculation_keys", ()) or ()),
                "artifact_count": getattr(result, "artifact_count", None),
                "response": response_data,
            })
        return summarized
    return batch_results


class _ArtifactPlanError(Exception):
    """A file of a plan could not be sized or read; ``items`` are the items of the request it belongs to."""

    def __init__(self, items: list[PreparedArtifactUpload]):
        super().__init__("an artifact file could not be sized or read")
        self.items = items


def _artifact_batch_requests(
    prepared: list[PreparedArtifactUpload],
    frames: dict[int, dict[str, Any]] | None = None,
) -> Iterator[tuple[int | str, list[PreparedArtifactUpload]]]:
    """The artifact requests a plan becomes: one per calculation, more when its files are large.

    Items are grouped by calculation (first-seen order) and each group is cut into requests the
    way ``TCKDBClient.upload_artifacts(batch_by_calculation=True)`` cuts it: a request starts
    again when adding the next file would take the group's running total past the client's inline
    budget (``tckdb_client.builders.artifact.INLINE_TOTAL_BUDGET_BYTES``, read at call time) or past
    the API's cap on the raw files of one request (``MAX_TOTAL_UPLOAD_BYTES``, 200 MiB, also read at call
    time). A file sent as it is counts as its size on disk (``stat().st_size``, not the encoded size or the
    prepared ``bytes``) against both. A file sent as a zstd frame counts as the frame's bytes against the
    wire budget (what the request carries, before base64) and as its size on disk against the API's cap (the
    server counts raw bytes). A file over a limit on its own is sent alone. Item order is kept.

    A zstd file has to be compressed to be counted; its fields are put in ``frames`` (item id to the fields
    of :func:`tckdb_core.artifact_wire.item_zstd_fields`) for the body to use, so a file is compressed once
    here. The caller takes an item's entry when it builds that item's body.

    Requests are produced one at a time, and a file is sized (and, as a frame, made) when its turn comes,
    so the requests that closed before a file that has gone missing are already out. Such a file raises
    :class:`_ArtifactPlanError` carrying the items of the request it would have joined: that
    request's cut is not known without the file's size, and a request sent without it would carry
    a different set of files under the key the complete plan uses. So does a zstd file that no longer is
    the file that was planned (a changed digest or size).
    """
    groups: dict[int | str, list[PreparedArtifactUpload]] = {}
    for item in prepared:
        groups.setdefault(item.handle, []).append(item)
    for handle, items in groups.items():
        current: list[PreparedArtifactUpload] = []
        used_wire = used_raw = 0
        for item in items:
            try:
                raw = item.path.stat().st_size
                wire = raw
                if artifact_wire.is_zstd(item):
                    fields = artifact_wire.item_zstd_fields(item)
                    if frames is not None:
                        frames[id(item)] = fields
                    wire = artifact_wire.frame_bytes(fields["content_base64"])
            except Exception as exc:
                raise _ArtifactPlanError([*current, item]) from exc
            if current and (
                used_wire + wire > client_artifact.INLINE_TOTAL_BUDGET_BYTES
                or used_raw + raw > client_artifact.MAX_TOTAL_UPLOAD_BYTES
            ):
                yield handle, current
                current, used_wire, used_raw = [], 0, 0
            current.append(item)
            used_wire += wire
            used_raw += raw
        yield handle, current


def _artifact_batch_bodies(
    prepared: list[PreparedArtifactUpload],
) -> Iterator[tuple[int | str, list[PreparedArtifactUpload], dict[str, Any]]]:
    """Each request of a plan with its ``ArtifactsUploadRequest`` body, built one at a time.

    Requests are those of :func:`_artifact_batch_requests`; each artifact carries its kind,
    filename, content and the declared sha256 and byte count (the content base64 of the file,
    or, under ``content_encoding: "zstd"``, of one zstd frame of it with the raw file's sha256
    and byte count). A body is read and encoded only when it is asked for, so one calculation's
    several requests are not all in memory together. A file that cannot be read raises
    :class:`_ArtifactPlanError` for its request.
    """
    frames: dict[int, dict[str, Any]] = {}
    for handle, group in _artifact_batch_requests(prepared, frames):
        try:
            artifacts = [artifact_wire.artifact_body(item, frames.pop(id(item), None)) for item in group]
        except Exception as exc:
            raise _ArtifactPlanError(group) from exc
        yield handle, group, {"artifacts": artifacts}
        del artifacts  # this frame holds no encoded request while the next one is read and encoded


@dataclasses.dataclass(frozen=True)
class _ArtifactPostFailure:
    """Where a plan's requests stopped: the error, the items it hit, and the items never sent."""

    raised: BaseException
    failed: list[PreparedArtifactUpload]
    not_sent: list[PreparedArtifactUpload]


def _server_warnings(response_data: Any) -> list[dict[str, Any]]:
    """The structured ``warnings`` list of an upload response body."""
    warnings = response_data.get("warnings", []) if isinstance(response_data, dict) else []
    if not isinstance(warnings, list):
        return []
    return [dict(item) for item in warnings if isinstance(item, dict)]


def _headers_from(obj: Any) -> Mapping[str, str] | None:
    headers = getattr(obj, "headers", None)
    if headers is None:
        response = getattr(obj, "response", None)
        headers = getattr(response, "headers", None)
    return headers if isinstance(headers, Mapping) else None


def _request_id_from(obj: Any) -> str | None:
    headers = _headers_from(obj)
    if not headers:
        return None
    for name, value in headers.items():
        if str(name).lower() == "x-request-id" and value:
            return str(value)
    return None


def _append_request_id(sidecar: Any, operation: str, obj: Any) -> None:
    request_id = _request_id_from(obj)
    if not request_id:
        return
    entry = {
        "operation": operation,
        "request_id": request_id,
        "status_code": getattr(obj, "status_code", None),
    }
    if entry["status_code"] is None:
        response = getattr(obj, "response", None)
        entry["status_code"] = getattr(response, "status_code", None)
    sidecar.request_ids.append(entry)


def _attach_preflight(sidecar: Any, metadata: dict[str, Any] | None) -> None:
    if metadata is None:
        return
    sidecar.preflight = dict(metadata)
    request_id = metadata.get("request_id")
    if request_id:
        sidecar.request_ids.append({
            "operation": "readyz",
            "request_id": request_id,
            "status_code": metadata.get("status_code"),
        })


def preflight_sleep(seconds: float) -> None:
    """Sleep between readiness-probe retries.

    Thin indirection over :func:`time.sleep` so tests can patch out the
    real backoff wait (a producer rebinds ``TCKDBUploaderBase._sleep_between_probes`` to its own module's name)
    and run instantly without changing the retry logic.
    """
    time.sleep(seconds)


_preflight_sleep = preflight_sleep  # earlier name


def retry_sleep(seconds: float) -> None:
    """Sleep between the client's replays of a transient failure.

    The same indirection as :func:`preflight_sleep`: tests patch it, or rebind
    ``TCKDBUploaderBase._sleep_between_retries``, and no replay waits in real time.
    """
    time.sleep(seconds)


def _server_error_code(raised: BaseException) -> str | None:
    """The error ``code`` TCKDB sent with ``raised`` (``TCKDBHTTPError.code``), or ``None``.

    Only a non-empty string counts. A local refusal, a connection failure and a readiness
    error carry none.
    """
    code = getattr(raised, "code", None)
    return code if isinstance(code, str) and code else None


#: What a 409 ``idempotency_conflict`` says, by what the request carried. TCKDB holds a request under the key
#: that does not match this one (another body, or the hash an older server stored for the same body); which
#: request it was is not something the 409 tells, so the text names the causes that
#: can apply to this kind of request and no single one.
_CONFLICT_HEAD = (
    "TCKDB answered 409 idempotency_conflict{subject}: it already holds {a_request} under this key that does not "
    "match this one; it kept that one and stored nothing from this request. ")
_CONFLICT_FILES = (
    "The key covers the files' raw sha256 and size, not how they travelled, so either an earlier run sent the same "
    "files in another artifacts.content_encoding or as another zstd frame (a server that hashes the body as sent), "
    "or a client timeout let this request race its own replay and the other attempt was stored, or the key was "
    "stored by a TCKDB older than df7b28e4, which hashed the files as sent (any request carrying a file stored "
    "before that deploy answers every retry under its key with this 409, even a byte-identical one, until the key "
    "expires after 30 days). Run the upload again (with the earlier artifacts.content_encoding if you changed it): "
    "it replays the stored response, except for a key of that last kind, which needs a new key (a new deposit) or "
    "the 30 days to pass")
_CONFLICT_NO_FILES = (
    "The key covers the whole request, so the other body is this request's own other attempt after a client "
    "timeout, which was stored. Run the upload again: it replays the stored response")

#: ``scope`` of :func:`_idempotency_conflict_finding`.
_SCOPE_BUNDLE_FILES = "request_with_files"
_SCOPE_NO_FILES = "request_without_files"
_SCOPE_POSTED_FILES = "posted_files"


def _idempotency_conflict_finding(
    server_error_code: str | None, context: dict[str, Any], *, scope: str,
) -> dict[str, Any] | None:
    """The ``upload_idempotency_conflict`` finding for a 409 ``idempotency_conflict``, else ``None``.

    ``scope`` is what the refused request carried: ``request_with_files`` (a bundle or record with an inline
    file), ``request_without_files`` (the key covers the whole body) or ``posted_files`` (the files of one
    calculation, posted on their own after a bundle or in conformer mode).
    """
    if server_error_code != _IDEMPOTENCY_CONFLICT:
        return None
    if scope == _SCOPE_NO_FILES:
        message = _CONFLICT_HEAD.format(subject="", a_request="a request") + _CONFLICT_NO_FILES + (
            " (and, for a bundle, posts its logs).")
    elif scope == _SCOPE_POSTED_FILES:
        message = _CONFLICT_HEAD.format(
            subject=" for the files posted to this calculation", a_request="an earlier request") + (
            _CONFLICT_FILES + ".")
    else:
        message = _CONFLICT_HEAD.format(subject="", a_request="a request") + _CONFLICT_FILES + (
            ", and for a bundle it then posts the logs this run did not.")
    return AdapterWarning(
        _W_UPLOAD_IDEMPOTENCY_CONFLICT, message, None,
        {"action": "upload_idempotency_conflict", "server_error_code": server_error_code,
         "carried_files": scope != _SCOPE_NO_FILES, **context},
    ).to_dict(CHECK_SOURCE)


def _readyz_body_is_ready(body: Any) -> bool:
    if not isinstance(body, Mapping):
        return False
    if body.get("ready") is True:
        return True
    status = body.get("status")
    return isinstance(status, str) and status.lower() in {"ready", "ok"}


def _build_readiness_error(
    exc: BaseException,
    *,
    base_url: str | None = None,
    timeout_seconds: float | None = None,
) -> TCKDBReadinessError:
    """Wrap a failed ``/readyz`` request in a :class:`TCKDBReadinessError`.

    An HTTP failure is described by its status code, response body and
    request id. A failure with none of those (a timeout or connection
    error that never produced a response) is described by
    :func:`_describe_transport_failure` instead, so the message always
    carries a reason.
    """
    response_json = getattr(exc, "response_json", None)
    response_text = getattr(exc, "response_text", None)
    status_code = getattr(exc, "status_code", None)
    headers = getattr(exc, "headers", None)
    return TCKDBReadinessError(
        _format_readiness_message(
            status_code=status_code,
            body=response_json if response_json is not None else response_text,
            request_id=_request_id_from(exc),
            fallback_reason=_describe_transport_failure(
                exc, base_url=base_url, timeout_seconds=timeout_seconds,
            ),
        ),
        status_code=status_code,
        response_json=response_json,
        response_text=response_text,
        headers=headers,
    )


def _describe_transport_failure(
    exc: BaseException,
    *,
    base_url: str | None,
    timeout_seconds: float | None,
) -> str:
    """Describe a request failure that produced no HTTP response.

    The result names the exception text (when it has any), the exception
    type chain walked through ``__cause__`` / ``__context__`` with
    consecutive duplicate names collapsed (``TCKDBConnectionError caused
    by ConnectTimeout``), the host (and port, when given) of ``base_url`` and
    the per-request timeout. It is never empty and never raises.
    """
    names: list[str] = []
    seen: set[int] = set()
    link: BaseException | None = exc
    while link is not None and id(link) not in seen:
        seen.add(id(link))
        name = type(link).__name__
        if not names or names[-1] != name:
            names.append(name)
        link = link.__cause__ or (
            None if link.__suppress_context__ else link.__context__
        )
    chain = " caused by ".join(names)
    try:
        text = str(exc).strip()
    except Exception:
        text = ""
    parts = [f"{text} ({chain})" if text else chain]
    # The host and timeout are best-effort context: a malformed base_url
    # or a non-numeric timeout must never turn a readiness failure into a
    # different exception (which would leave the preflight silently off).
    try:
        parsed = urlsplit(base_url) if base_url else None
        host = parsed.hostname if parsed else None
        if host:
            port = parsed.port
            parts.append(f"host={host}:{port}" if port else f"host={host}")
    except Exception:
        pass
    try:
        if timeout_seconds is not None:
            parts.append(f"timeout={timeout_seconds:g}s")
    except Exception:
        pass
    return " ".join(parts)


def _format_readiness_message(
    *,
    status_code: Any,
    body: Any,
    request_id: Any,
    fallback_reason: str | None = None,
) -> str:
    status = None
    code = None
    if isinstance(body, Mapping):
        status = body.get("status")
        code = body.get("code")
    parts = ["TCKDB readiness check failed before upload:"]
    if status_code is not None:
        parts.append(f"status_code={status_code}")
    if status is not None:
        parts.append(f"status={status}")
    if code is not None:
        parts.append(f"code={code}")
    if request_id is not None:
        parts.append(f"request_id={request_id}")
    if len(parts) == 1 and body:
        parts.append(str(body))
    if len(parts) == 1 and fallback_reason:
        parts.append(fallback_reason)
    return " ".join(parts)


def _summarize_response_body(body: Any, *, max_chars: int = 2000) -> Any:
    """Truncate huge bodies so the sidecar stays small and grep-friendly."""
    if body is None:
        return None
    if isinstance(body, (dict, list)):
        return body
    text = str(body)
    if len(text) > max_chars:
        return text[:max_chars] + "...<truncated>"
    return text


_PUBLIC_REF_ECHO_KEYS = frozenset({"request", "requests", "payload", "payloads"})


def _extract_tckdb_public_refs(obj: Any) -> dict[str, list[str]]:
    """Collect returned TCKDB ``*_ref`` strings from a nested response body.

    The helper stores all returned refs it sees outside obvious echoed
    request/payload blocks. Values are grouped by pluralized key name and
    deduped in first-seen order, e.g. ``species_entry_ref`` becomes
    ``species_entry_refs``.
    """
    refs: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}

    def bucket_for(key: str) -> str:
        return key[:-4] + "_refs"

    def add(key: str, value: str) -> None:
        bucket = bucket_for(key)
        bucket_seen = seen.setdefault(bucket, set())
        if value in bucket_seen:
            return
        bucket_seen.add(value)
        refs.setdefault(bucket, []).append(value)

    def walk(value: Any) -> None:
        if isinstance(value, Mapping):
            for key, child in value.items():
                key_str = str(key)
                if key_str in _PUBLIC_REF_ECHO_KEYS:
                    continue
                if key_str.endswith("_ref") and isinstance(child, str):
                    add(key_str, child)
                    continue
                if key_str == "calculation_key_refs" and isinstance(child, Mapping):
                    # computed-reaction: bundle-local key -> ``calc_`` ref
                    for ref_value in child.values():
                        if isinstance(ref_value, str):
                            add("calculation_ref", ref_value)
                    continue
                if child is None:
                    continue
                walk(child)
            return
        if isinstance(value, list):
            for item in value:
                walk(item)

    walk(obj)
    return refs


def _extract_calc_refs(
    response_data: Any,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Pull primary/additional CalculationUploadRef dicts from a server response.

    Two response shapes are recognized:

    1. **Conformer upload** (``/uploads/conformers``): ``primary_calculation``
       and ``additional_calculations`` sit at the top level::

           {"primary_calculation": {"calculation_id": ..., "type": ...},
            "additional_calculations": [...]}

    2. **Computed-species bundle** (``/uploads/computed-species``): the
       same fields are nested under ``conformers[0]``::

           {"species_entry_id": ..., "conformers": [
              {"key": "...", "primary_calculation": {...},
               "additional_calculations": [...]}, ...]}

       Only the first conformer's refs are surfaced — today's ARC bundles
       carry exactly one conformer per species, so multi-conformer
       responses would need a richer outcome shape, which we'd add when
       the producer side starts emitting them.

    Older server builds omit these fields entirely; the caller treats
    their absence as "no artifact targets known".
    """
    if not isinstance(response_data, Mapping):
        return None, []
    if "conformers" in response_data and isinstance(response_data["conformers"], list):
        confs = response_data["conformers"]
        if confs and isinstance(confs[0], Mapping):
            return _extract_calc_refs(confs[0])
        return None, []
    primary = response_data.get("primary_calculation")
    if not isinstance(primary, Mapping):
        primary = None
    else:
        primary = dict(primary)
    additional_raw = response_data.get("additional_calculations") or []
    additional = [dict(ref) for ref in additional_raw if isinstance(ref, Mapping)]
    return primary, additional


_W_CALCULATION_REF_NOT_RETURNED = CoreWarning.CALCULATION_REF_NOT_RETURNED.value
_W_ARTIFACT_FILE_MISSING = CoreWarning.ARTIFACT_FILE_MISSING.value
_W_ARTIFACT_OVER_SIZE_CAP = CoreWarning.ARTIFACT_OVER_SIZE_CAP.value
_W_ARTIFACT_NOT_ATTACHED = CoreWarning.ARTIFACT_NOT_ATTACHED.value
_W_UPLOAD_IDEMPOTENCY_CONFLICT = CoreWarning.UPLOAD_IDEMPOTENCY_CONFLICT.value
_W_OUTPUT_LOG_SIGNATURE_UNRECOGNIZED = CoreWarning.OUTPUT_LOG_SIGNATURE_UNRECOGNIZED.value
#: The server code of a request whose key was seen with another body.
_IDEMPOTENCY_CONFLICT = "idempotency_conflict"

#: Skip reasons that start with this name a file (missing, or over the cap): a planned file that is no longer
#: postable is not attached. The other skip reasons are the configuration's or a pre-0.10 run's.
_FILE_SKIP = "file "


def _pair_artifact_results(
    items: list[ArtifactPlanItem],
    batch: list[ArtifactUploadOutcome],
    calculation_ref: str,
) -> list[tuple[ArtifactPlanItem, ArtifactUploadOutcome]]:
    """Give each planned file the outcome made for it; a file with none gets a failed outcome.

    A batch answers in the order of the files it was given, but a position is not an identity: an override,
    a batch that is shorter than its plan (``None`` when the configuration is disabled) or one that returns
    skipped files first would pair a result with another file. Each item takes the first unclaimed outcome of
    its own kind, in order, so the pairing is by what the file is, and no item is dropped.
    """
    claimed = [False] * len(batch)
    pairs: list[tuple[ArtifactPlanItem, ArtifactUploadOutcome]] = []
    for item in items:
        match = next((i for i, outcome in enumerate(batch) if not claimed[i] and outcome.kind == item.kind), None)
        if match is None:
            pairs.append((item, ArtifactUploadOutcome(
                status="failed", sidecar_path=None, idempotency_key=None, calculation_id=None,
                kind=item.kind, calculation_ref=calculation_ref,
                error=f"no result was returned for {item.path.name}; it was not posted")))
        else:
            claimed[match] = True
            pairs.append((item, batch[match]))
    return pairs


#: What a re-run does about a log that was not attached (ASCII: it reaches sidecars, logs and the sweep summary).
RERUN_NOTE = (
    "Re-running the upload retries it only within TCKDB's 30-day idempotency window and only when the failure "
    "was not a refusal; a 409 on an approved calculation and a 403 are permanent.")


def _extract_submission_refs(response_data: Any) -> tuple[str | None, dict[str, str]]:
    """The response's ``submission_ref`` (``sub_...``) and ``calculation_key_refs`` map.

    Both are optional (an older server omits them); a value that is not a string is ignored.
    """
    if not isinstance(response_data, Mapping):
        return None, {}
    submission_ref = response_data.get("submission_ref")
    raw = response_data.get("calculation_key_refs")
    key_refs = (
        {str(k): v for k, v in raw.items() if isinstance(v, str)} if isinstance(raw, Mapping) else {}
    )
    return (submission_ref if isinstance(submission_ref, str) else None), key_refs


def extract_bundle_calculation_refs(response_data: Any) -> dict[str, str]:
    """Bundle-local calculation key -> ``calc_`` ref, from a bundle upload's response.

    Two shapes: a computed-reaction response names every calculation in ``calculation_key_refs``; a
    computed-species response lists each conformer's ``primary_calculation`` and
    ``additional_calculations`` with their ``key`` and ``calculation_ref``. A calculation that carries
    no string ref (an older server) is absent from the map.
    """
    if not isinstance(response_data, Mapping):
        return {}
    refs: dict[str, str] = {}
    _, key_refs = _extract_submission_refs(response_data)
    refs.update(key_refs)
    conformers = response_data.get("conformers")
    if isinstance(conformers, list):
        for conformer in conformers:
            if not isinstance(conformer, Mapping):
                continue
            calculations = [conformer.get("primary_calculation"), *(conformer.get("additional_calculations") or [])]
            for calculation in calculations:
                if isinstance(calculation, Mapping):
                    key, ref = calculation.get("key"), calculation.get("calculation_ref")
                    if isinstance(key, str) and isinstance(ref, str) and ref:
                        refs[key] = ref
    return refs


def _skip(
    calculation_id: int | None, kind: str, reason: str, calculation_ref: str | None = None,
    log: Any = None,
) -> "ArtifactUploadOutcome":
    """Build a skipped outcome and log the reason once (to ``log``, else the package logger)."""
    resolve_log(log).info(
        "TCKDB artifact upload skipped: calc=%s kind=%s reason=%s",
        calculation_ref or calculation_id, kind, reason,
    )
    return ArtifactUploadOutcome(
        status="skipped",
        sidecar_path=None,
        idempotency_key=None,
        calculation_id=calculation_id,
        calculation_ref=calculation_ref,
        kind=kind,
        skip_reason=reason,
    )


def _close_quietly(client: Any, context: str, log: Any = None) -> None:
    """Close a TCKDB client and swallow close errors with a debug log."""
    close = getattr(client, "close", None)
    if not callable(close):
        return
    try:
        close()
    except Exception:  # pragma: no cover - close errors swallowed
        resolve_log(log).debug("TCKDB client close errored %s", context, exc_info=True)


class TCKDBUploaderBase(StandaloneSubmitMixin, PreUploadValidationMixin):
    """The producer-agnostic upload, sidecar and readiness pipeline.

    A producer adapter subclasses this, builds its payload, writes it with
    ``self._writer`` and hands it to :meth:`_upload` (or the artifact methods).
    The base owns what happens after a payload is on disk: the readiness probe
    with backoff, the POST, the sidecar status/response/warning/request-id
    bookkeeping, strict-mode raising, artifact batching and idempotency, and the
    outcome objects. It reads nothing from the producer's output format.
    :meth:`submit_standalone` (from :class:`~tckdb_core.standalone.StandaloneSubmitMixin`)
    posts an already-built thermo, kinetics, statmech, transport, reaction or network request.

    A subclass sets the three class attributes below and may override the hooks.
    """

    #: Machine tag for the producer; pass it to ``WarningSink`` so the adapter's own
    #: self-check warnings carry ``context.source == f"{PRODUCER_TAG}_self_check"`` (the
    #: core's pre-POST check uses ``tckdb_core_self_check``).
    PRODUCER_TAG: str = "producer"
    #: Display name used in skip reasons and messages.
    PRODUCER_NAME: str = "the producer"
    #: Namespace of the producer's idempotency keys (``<namespace>:<project>:...``).
    IDEMPOTENCY_NAMESPACE: str = "producer"
    #: Name of the logger the pipeline writes to (``logging.getLogger(LOGGER_NAME)``).
    #: Per producer, not process-global: two producers in one process log under
    #: their own names. A producer may instead override :attr:`_log` to return a
    #: logger object of its own (e.g. a module-level one tests patch).
    LOGGER_NAME: str = CORE_LOGGER_NAME

    def __init__(
        self,
        config: TCKDBConfig,
        *,
        project_directory: str | Path | None = None,
        client_factory=None,
    ):
        self._config = config
        self._project_directory = (
            Path(project_directory) if project_directory is not None else None
        )
        # Resolve payload_dir against the project directory if it's relative,
        # so payloads land under the active project rather than CWD.
        payload_root = Path(config.payload_dir)
        if not payload_root.is_absolute() and project_directory is not None:
            payload_root = Path(project_directory) / payload_root
        self._writer = PayloadWriter(payload_root)
        self._client_factory = client_factory
        self._preflight_checked = False
        self._preflight_metadata: dict[str, Any] | None = None
        self._preflight_error: TCKDBReadinessError | None = None

    # ------------------------------------------------------------------
    # Hooks a producer may override
    # ------------------------------------------------------------------

    @property
    def _log(self):
        """The logger the pipeline writes to (a producer may return its own module's)."""
        return get_logger(self.LOGGER_NAME)

    def _sleep_between_probes(self, seconds: float) -> None:
        """Wait between readiness-probe retries (a producer may rebind this for tests)."""
        preflight_sleep(seconds)

    def _sleep_between_retries(self, seconds: float) -> None:
        """Wait between the client's replays of a transient failure (a producer or a test may rebind this)."""
        retry_sleep(seconds)

    def _project_label_for(self, output_doc: Mapping[str, Any]) -> Any:
        """The project label to key artifact uploads on when the config names none."""
        return None

    def _log_readiness_recovery(self) -> None:
        """Tell the user the payloads are on disk once the server was never ready."""
        self._log.warning(
            "TCKDB server was not ready after %d attempts; payloads were "
            "written to %s. Re-run the upload once it is up.",
            PREFLIGHT_MAX_ATTEMPTS, self._writer.root,
        )

    # ------------------------------------------------------------------
    # Local files
    # ------------------------------------------------------------------

    def _resolve_local_path(self, file_path: str | Path) -> Path | None:
        """Resolve a local file path against project_directory if it's relative."""
        if file_path is None:
            return None
        path = Path(file_path)
        if path.is_absolute():
            return path
        if self._project_directory is not None:
            return Path(self._project_directory) / path
        return path.resolve()

    def _resolve_artifact_file(
        self,
        path_value: str | Path,
        *,
        calc_role: str,
        kind: str,
        label: Any,
        warnings: list[dict[str, Any]] | None = None,
    ) -> Path | None:
        """The local file of a calculation's artifact, or ``None`` when it cannot be attached.

        ``None`` means the file is not on disk or is larger than ``max_size_mb``. Each of the two is
        a logged warning and, when ``warnings`` is given, a sidecar finding (``artifact_file_missing``,
        ``artifact_over_size_cap``). The calculation is then deposited without that file; when it is
        cited for an energy or frequency role, the record that cites it stays reference tier at TCKDB.
        """
        resolved = self._resolve_local_path(path_value)
        if resolved is None or not resolved.is_file():
            message = (
                f"the {calc_role} {kind} of {label} is not on disk ({path_value}), so it is not attached to "
                "its calculation")
            self._log.warning("TCKDB %s: %s", _W_ARTIFACT_FILE_MISSING, message)
            if warnings is not None:
                warnings.append(AdapterWarning(
                    _W_ARTIFACT_FILE_MISSING, message[:1].upper() + message[1:], None,
                    {"action": "artifact_omitted", "calc_role": calc_role, "kind": kind,
                     "label": str(label), "path": str(path_value)},
                ).to_dict(CHECK_SOURCE))
            return None
        size_bytes = resolved.stat().st_size
        max_bytes = self._config.artifacts.max_size_mb * 1024 * 1024
        if size_bytes > max_bytes:
            message = (
                f"the {calc_role} {kind} {resolved.name} of {label} is {size_bytes} bytes, over the "
                f"{self._config.artifacts.max_size_mb} MB cap (artifacts.max_size_mb), so it is not attached to "
                "its calculation")
            self._log.warning("TCKDB %s: %s", _W_ARTIFACT_OVER_SIZE_CAP, message)
            if warnings is not None:
                warnings.append(AdapterWarning(
                    _W_ARTIFACT_OVER_SIZE_CAP, message[:1].upper() + message[1:], None,
                    {"action": "artifact_omitted", "calc_role": calc_role, "kind": kind,
                     "label": str(label), "filename": resolved.name, "bytes": size_bytes,
                     "max_size_mb": self._config.artifacts.max_size_mb},
                ).to_dict(CHECK_SOURCE))
            return None
        return resolved

    def _screen_output_log(
        self,
        resolved: Path,
        *,
        calc_role: str,
        label: Any,
        program: str | None = None,
        warnings: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Whether TCKDB will take ``resolved`` as an ``output_log``; when it will not, report it.

        TCKDB checks the first ``OUTPUT_LOG_SIGNATURE_WINDOW`` bytes of an ``output_log`` for the banner of a program
        it knows (``tckdb_schemas.output_log_signature.output_log_program``, the shipped function) and refuses the
        file otherwise. ``False`` means the caller sends the file as an ``ancillary`` artifact instead (never
        inline), and the finding ``output_log_signature_unrecognized`` is a logged warning and, when ``warnings``
        is given, a sidecar finding. ``program`` is the program the calculation is sent as, for the message.
        """
        if output_log_program_of_file(resolved) is not None:
            return True
        finding = self._unrecognized_log_finding(
            resolved.name, calc_role=calc_role, label=label, program=program)
        if warnings is not None:
            warnings.append(finding)
        return False

    def _unrecognized_log_finding(
        self, filename: str, *, calc_role: str | None, label: Any, program: str | None,
    ) -> dict[str, Any]:
        """The ``output_log_signature_unrecognized`` finding for a log sent as ``ancillary``, logged.

        ``calc_role`` is the calculation's role (``opt``, ``freq``, ...) when the caller knows it; without it the
        message and the ``field`` name the calculation alone.
        """
        sent_as = coerce_artifact_filename(filename, "ancillary")
        message = (
            f"The {calc_role + ' ' if calc_role else ''}log {filename} of {label} (sent as {program or 'its recorded program'}) does not open "
            "with a program banner TCKDB recognises in its first "
            f"{OUTPUT_LOG_SIGNATURE_WINDOW} bytes, so TCKDB would refuse it as an output_log. It is sent as an "
            f"ancillary artifact named {sent_as} instead, its content unchanged, so the calculation gets no "
            "output_log from it. TCKDB reads nothing from an ancillary file. A record that cites the calculation "
            "for an energy or frequency role has no output log for it and is reference tier (left out of TCKDB's "
            "default reads, not approvable).")
        self._log.warning("TCKDB %s: %s", _W_OUTPUT_LOG_SIGNATURE_UNRECOGNIZED, message)
        return AdapterWarning(
            _W_OUTPUT_LOG_SIGNATURE_UNRECOGNIZED, message,
            f"calculation.{calc_role}.artifacts" if calc_role else "calculation.artifacts",
            {"action": "sent_as_ancillary", "calc_role": calc_role, "label": str(label), "program": program,
             "filename": filename, "sent_as": sent_as, "kind": "ancillary"},
        ).to_dict(CHECK_SOURCE)

    def _read_artifact_file(
        self,
        path_value: str | Path,
        *,
        calc_role: str,
        kind: str,
        label: Any,
        warnings: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Resolve, read and encode one file for a bundle's inline ``artifacts``.

        The file is base64-encoded as it is, or, when ``artifacts.content_encoding`` is ``zstd`` (the
        default), as one zstd frame of it; ``sha256`` and ``bytes`` are the raw file's either way, and
        ``artifacts.max_size_mb`` is a limit on the raw file.

        For a file that travels inside the bundle (an input deck, or a ``freq`` calculation's output log: small, and
        the published request model reads it to check the recorded Hessian method). The caller has screened an
        output log with :meth:`_screen_output_log` first: a log TCKDB does not recognise inside a bundle would refuse
        the whole deposit. Every other calculation's log is posted after the bundle
        (:meth:`_post_planned_artifacts`). Returns ``None`` when
        :meth:`_resolve_artifact_file` finds the file missing or over the cap.
        """
        resolved = self._resolve_artifact_file(
            path_value, calc_role=calc_role, kind=kind, label=label, warnings=warnings)
        if resolved is None:
            return None
        return self._encode_artifact_file(resolved, kind)

    def _encode_artifact_file(self, resolved: Path, kind: str) -> dict[str, Any]:
        """The inline ``artifacts`` entry of a file already resolved (present, under the cap)."""
        content = resolved.read_bytes()
        entry = {"kind": kind, "filename": coerce_artifact_filename(resolved.name, kind)}
        if self._config.artifacts.content_encoding == artifact_wire.ZSTD:
            # One frame of the file, with the raw file's digest and size beside it.
            entry.update(client_artifact.zstd_wire_fields(content, client_artifact.DEFAULT_ZSTD_LEVEL))
            return entry
        entry.update({
            "content_base64": base64.b64encode(content).decode("ascii"),
            "sha256": hashlib.sha256(content).hexdigest(),
            "bytes": len(content),
        })
        return entry

    # ------------------------------------------------------------------
    # Upload + sidecar finalization
    # ------------------------------------------------------------------

    def _finalize_skipped(self, written: WrittenPayload) -> UploadOutcome:
        sc = written.sidecar
        sc.status = "skipped"
        self._writer.update_sidecar(written.sidecar_path, sc)
        # Two distinct reasons land here: (a) ``upload=false`` for a
        # complete bundle, and (b) phase-1 partial sidecars that are
        # intentionally never live-POSTed. Pick the right log line so
        # operators reading logs don't have to grep ``is_partial`` to
        # reverse-engineer the cause.
        if sc.is_partial:
            self._log.info(
                "TCKDB partial sidecar finalized (status=skipped, is_partial=true; "
                "phase-1 policy: partial bundles are sidecar-only, never POSTed): %s",
                written.payload_path,
            )
        else:
            self._log.info(
                "TCKDB upload skipped (upload=false): %s", written.payload_path,
            )
        return UploadOutcome(
            status="skipped",
            payload_path=written.payload_path,
            sidecar_path=written.sidecar_path,
            idempotency_key=sc.idempotency_key,
            warnings=list(sc.warnings),
        )

    def _upload(
        self,
        written: WrittenPayload,
        payload: dict[str, Any],
        *,
        endpoint: str = CONFORMER_UPLOAD_ENDPOINT,
    ) -> UploadOutcome:
        sc = written.sidecar
        refused = self._refuse_invalid_payload(written, endpoint, payload)
        if refused is not None:
            return refused
        api_key = self._config.resolve_api_key()
        if not api_key:
            msg = (
                f"TCKDB API key not configured (tried: "
                f"{self._config.describe_api_key_sources()}); "
                "skipping network call and recording sidecar as failed."
            )
            return self._record_failure(written, msg, raised=ValueError(msg))

        try:
            client = self._make_client(api_key)
        except Exception as exc:  # pragma: no cover - defensive
            return self._record_failure(written, f"client init failed: {exc}", exc)

        try:
            self._ensure_ready(client, api_key=api_key)
            _attach_preflight(sc, self._preflight_metadata)
            response = client.request_json(
                "POST",
                endpoint,
                json=payload,
                idempotency_key=sc.idempotency_key,
            )
        except Exception as exc:
            _close_quietly(client, "after upload failure", self._log)
            return self._record_failure(written, str(exc), exc, carried_files=carries_files(payload))
        else:
            _close_quietly(client, "after upload success", self._log)

        sc.status = "uploaded"
        sc.uploaded_at = utcnow_iso()
        sc.response_status_code = getattr(response, "status_code", None)
        response_data = getattr(response, "data", None)
        sc.response_body = _summarize_response_body(response_data)
        # Keep the server's structured scientific findings independently of
        # the response summary so callers need not inspect an HTTP envelope.
        # They follow any producer-side warnings recorded at write time.
        server_warnings = _server_warnings(response_data)
        for warning in server_warnings:
            self._log.warning("TCKDB upload warning: %s", warning)
        sc.warnings = [*sc.warnings, *server_warnings]
        sc.public_refs = _extract_tckdb_public_refs(response_data)
        _append_request_id(sc, "upload", response)
        sc.idempotency_replayed = bool(getattr(response, "idempotency_replayed", False))
        sc.last_error = None
        sc.server_error_code = None
        self._writer.update_sidecar(written.sidecar_path, sc)
        if sc.idempotency_replayed:
            self._log.info(
                "TCKDB upload replayed (idempotent): %s key=%s",
                written.payload_path,
                sc.idempotency_key,
            )
        else:
            self._log.info(
                "TCKDB upload succeeded: %s key=%s",
                written.payload_path,
                sc.idempotency_key,
            )
        primary, additional = _extract_calc_refs(response_data)
        submission_ref, _ = _extract_submission_refs(response_data)
        key_refs = extract_bundle_calculation_refs(response_data)
        return UploadOutcome(
            status="uploaded",
            payload_path=written.payload_path,
            sidecar_path=written.sidecar_path,
            idempotency_key=sc.idempotency_key,
            response=sc.response_body,
            primary_calculation=primary,
            additional_calculations=additional,
            warnings=sc.warnings,
            submission_ref=submission_ref,
            calculation_key_refs=key_refs,
        )

    def _record_failure(
        self, written: WrittenPayload, message: str, raised: BaseException, *, carried_files: bool = False,
    ) -> UploadOutcome:
        """Record a failed request on the sidecar; raise ``raised`` in strict mode.

        ``carried_files`` says whether the request held an attached file: a 409 ``idempotency_conflict``
        is reported with the text that fits (see :func:`_idempotency_conflict_finding`).
        """
        sc = written.sidecar
        sc.status = "failed"
        # Pull structured HTTP details off the exception when present
        # (TCKDBClient attaches ``status_code``, ``response_json``, and
        # ``response_text`` on its HTTP-error subclasses). FastAPI 422
        # bodies otherwise collapse to "HTTP 422" via the exception's
        # default message, hiding the field-level rejection reason.
        # Non-HTTP failures (timeouts, connection errors, etc.) lack
        # these attrs and fall back to the original ``message`` —
        # preserving the prior log shape for those paths.
        status_code = getattr(raised, "status_code", None)
        response_json = getattr(raised, "response_json", None)
        response_text = getattr(raised, "response_text", None)
        if response_json is not None:
            sc.response_body = _summarize_response_body(response_json)
        elif response_text:
            sc.response_body = _summarize_response_body(response_text)
        if status_code is not None:
            sc.response_status_code = status_code
        if isinstance(raised, TCKDBReadinessError):
            sc.preflight = {
                "ready": False,
                "status_code": status_code,
                "request_id": _request_id_from(raised),
            }
            _append_request_id(sc, "readyz", raised)
        else:
            _append_request_id(sc, "upload", raised)
        detail_for_message: Any = (
            response_json
            if response_json is not None
            else (response_text or message)
        )
        sc.last_error = (
            f"HTTP {status_code}: {detail_for_message}"
            if status_code is not None
            else message
        )
        sc.server_error_code = _server_error_code(raised)
        conflict = _idempotency_conflict_finding(
            sc.server_error_code, {"endpoint": sc.endpoint},
            scope=_SCOPE_BUNDLE_FILES if carried_files else _SCOPE_NO_FILES)
        if conflict is not None:
            sc.warnings.append(conflict)
            self._log.warning("TCKDB %s: %s", _W_UPLOAD_IDEMPOTENCY_CONFLICT, conflict["message"])
        self._writer.update_sidecar(written.sidecar_path, sc)
        self._log.warning(
            "TCKDB upload failed (strict=%s): %s key=%s err=%s",
            self._config.strict,
            written.payload_path,
            sc.idempotency_key,
            sc.last_error,
        )
        if isinstance(raised, TCKDBReadinessError):
            self._log_readiness_recovery()
        if self._config.strict:
            raise raised
        return UploadOutcome(
            status="failed",
            payload_path=written.payload_path,
            sidecar_path=written.sidecar_path,
            idempotency_key=sc.idempotency_key,
            error=sc.last_error,
            warnings=list(sc.warnings),
            server_error_code=sc.server_error_code,
        )

    def _retry_policy(self) -> RetryPolicy | None:
        """The client's retry policy from the config, or ``None`` when ``retry_max_attempts`` is 1.

        Only the attempt count and the first backoff come from the config. Which statuses and
        error codes are replayed, which methods may be, the jitter, the cap and the ``Retry-After``
        handling are the client's own defaults.
        """
        attempts = self._config.retry_max_attempts
        if attempts <= 1:
            return None
        return RetryPolicy(
            max_attempts=attempts,
            backoff_base=float(self._config.retry_backoff_seconds),
            sleep=lambda seconds: self._sleep_between_retries(seconds),
        )

    def _make_client(self, api_key: str):
        # A ``client_factory`` builds the whole client, retry policy included.
        if self._client_factory is not None:
            return self._client_factory(self._config, api_key)
        return TCKDBClient(
            self._config.base_url,
            api_key=api_key,
            timeout=self._config.timeout_seconds,
            retry=self._retry_policy(),
        )

    def _ensure_ready(self, client: Any, *, api_key: str | None = None) -> None:
        """Run the optional TCKDB readyz preflight once per adapter instance.

        The probe is retried up to :data:`PREFLIGHT_MAX_ATTEMPTS` times
        with exponential backoff (see the module constants) so a transient
        not-ready blip mid-run doesn't drop an upload. Both failure modes
        are retried: a request exception (server unreachable / 5xx) and a
        200 body that reports not-ready. The first attempt that reports
        ready wins; only after all attempts are exhausted is
        ``self._preflight_error`` set and raised. The single-check-per-
        instance semantics are preserved — the whole retry loop runs once,
        and the final error is cached so later calls re-raise it cheaply.

        ``api_key`` is the key the upload already resolved; it is used only to build the probe's
        own client (see :meth:`_make_probe_client`), so the key is looked up once per upload.
        """
        if not self._config.preflight:
            return
        if self._preflight_error is not None:
            raise self._preflight_error
        if self._preflight_checked:
            return
        probe_client = self._make_probe_client(client, api_key)
        self._preflight_checked = True
        try:
            self._probe_until_ready(probe_client)
        finally:
            if probe_client is not client:
                _close_quietly(probe_client, "after readiness probe", self._log)

    def _make_probe_client(self, client: Any, api_key: str | None = None) -> Any:
        """The client the readiness probe goes through.

        The probe loop owns its attempts and its sleeps, so a client that also replays a ``GET``
        would multiply them. When the core built ``client`` with a retry policy, the probe gets a
        second client without one (same URL, the given key and the same timeout); the caller
        closes it. The probe uses ``client`` itself when a ``client_factory`` built it, when a
        subclass overrides ``_make_client`` (that client is the subclass's to build), when
        ``retry_max_attempts`` is 1, and when no key was passed.
        """
        if (
            self._client_factory is not None
            or type(self)._make_client is not TCKDBUploaderBase._make_client
            or self._retry_policy() is None
            or api_key is None
        ):
            return client
        return TCKDBClient(
            self._config.base_url,
            api_key=api_key,
            timeout=self._config.timeout_seconds,
            retry=None,
        )

    def _probe_until_ready(self, client: Any) -> None:
        """The probe's attempts loop; sets and raises ``self._preflight_error`` when none is ready."""
        last_error: TCKDBReadinessError | None = None
        for attempt in range(PREFLIGHT_MAX_ATTEMPTS):
            try:
                response = client.request_json("GET", "/readyz", authenticated=False)
            except TCKDBError as exc:
                # Server unreachable / timeout / 5xx during a blip. Build
                # the readiness error now so, if this is the last attempt,
                # we raise a message consistent with the not-ready path.
                last_error = _build_readiness_error(
                    exc,
                    base_url=self._config.base_url,
                    timeout_seconds=self._config.timeout_seconds,
                )
            else:
                data = getattr(response, "data", None)
                ready = _readyz_body_is_ready(data)
                metadata = {
                    "ready": ready,
                    "status_code": getattr(response, "status_code", None),
                    "request_id": _request_id_from(response),
                }
                if isinstance(data, Mapping):
                    for key in ("status", "code", "alembic_revision"):
                        if data.get(key) is not None:
                            metadata[key] = data.get(key)
                self._preflight_metadata = metadata
                if ready:
                    return
                last_error = TCKDBReadinessError(
                    _format_readiness_message(
                        status_code=metadata.get("status_code"),
                        body=data,
                        request_id=metadata.get("request_id"),
                    ),
                    status_code=metadata.get("status_code"),
                    response_json=data if isinstance(data, Mapping) else None,
                    response_text=None if isinstance(data, Mapping) else str(data),
                    headers=getattr(response, "headers", None),
                )

            # Not ready (error or not-ready body). Back off before the
            # next attempt unless this was the final one.
            if attempt < PREFLIGHT_MAX_ATTEMPTS - 1:
                delay = min(
                    PREFLIGHT_BASE_DELAY_SECONDS * (2 ** attempt),
                    PREFLIGHT_MAX_DELAY_SECONDS,
                )
                self._log.info(
                    "TCKDB /readyz not ready (attempt %d/%d); retrying in %.1fs.",
                    attempt + 1, PREFLIGHT_MAX_ATTEMPTS, delay,
                )
                self._sleep_between_probes(delay)

        # All attempts exhausted. ``last_error`` is always set here because
        # every loop iteration that reaches this point set it.
        self._preflight_error = last_error
        raise self._preflight_error

    def _legacy_uploaded_artifact(
        self, species_label: str, calculation_id: int | None, kind: str, sha256: str,
    ) -> Path | None:
        """Path of the pre-0.10 (``calc{int}``) sidecar when it records this artifact as uploaded.

        It counts only when its status is ``uploaded``, its sha256 is this artifact's, and, when
        both state one, it was posted to the same server (an integer id means nothing on another).
        """
        found = self._writer.read_legacy_artifact_sidecar(
            species_label=species_label, calculation_id=calculation_id, kind=kind)
        if found is None:
            return None
        path, data = found
        if data.get("status") != "uploaded" or data.get("sha256") != sha256:
            return None
        old_url, new_url = data.get("base_url"), self._config.base_url
        if old_url and new_url and str(old_url).rstrip("/") != str(new_url).rstrip("/"):
            return None
        return path

    def _prepare_artifact_upload(
        self,
        *,
        output_doc: Mapping[str, Any],
        species_label: str,
        calculation_id: int | None,
        kind: str,
        file_path: str | Path,
        artifact_cfg: Any,
        calculation_ref: str | None = None,
        calc_role: str | None = None,
    ) -> PreparedArtifactUpload | ArtifactUploadOutcome:
        if not calculation_ref:
            # TCKDB 0.116: a calculation is addressed by its ``calc_`` ref only; an integer id is
            # refused (422 ``invalid_handle``), so nothing is posted for a response without a ref.
            return _skip(
                calculation_id, kind,
                f"{_W_CALCULATION_REF_NOT_RETURNED}: the upload response carried no calculation_ref; "
                "TCKDB addresses a calculation's artifacts by its calc_ ref only (0.116)",
                None, log=self._log)
        if not artifact_cfg.upload:
            return _skip(calculation_id, kind, "artifacts.upload is False", calculation_ref, log=self._log)
        if not self._config.upload:
            # Offline: the default now uploads artifacts, so the top-level switch is checked here too.
            return _skip(calculation_id, kind, "config.upload is False", calculation_ref, log=self._log)
        if not artifact_kind_enabled(artifact_cfg.kinds, kind):
            return _skip(calculation_id, kind, f"kind {kind!r} not in config.kinds", calculation_ref, log=self._log)
        if kind not in IMPLEMENTED_ARTIFACT_KINDS:
            return _skip(
                calculation_id, kind,
                f"kind {kind!r} is server-accepted but {self.PRODUCER_NAME} has no upload path yet", log=self._log)

        resolved = self._resolve_local_path(file_path)
        if resolved is None or not resolved.is_file():
            return _skip(calculation_id, kind, f"file missing: {file_path!r}", calculation_ref, log=self._log)

        size_bytes = resolved.stat().st_size
        max_bytes = artifact_cfg.max_size_mb * 1024 * 1024
        if size_bytes > max_bytes:
            return _skip(
                calculation_id,
                kind,
                f"file {resolved.name} is {size_bytes} bytes "
                f"(>{artifact_cfg.max_size_mb} MB cap)",
                calculation_ref, log=self._log)

        with resolved.open("rb") as fh:
            content = fh.read()
        sha256 = hashlib.sha256(content).hexdigest()

        # Last gate for every caller (the planned posts are screened earlier, with the program they are sent as): a
        # log TCKDB would refuse as an ``output_log`` goes up as ``ancillary``, under a name that kind takes.
        unrecognized: dict[str, Any] | None = None
        if kind == "output_log" and output_log_program(content) is None:
            unrecognized = self._unrecognized_log_finding(
                resolved.name, calc_role=calc_role, label=species_label, program=None)
            kind = "ancillary"
        # An ancillary file takes a name its kind accepts: a diverted log is ``<name>.txt``, and the planned ones
        # (screened by the producer) reach this point already ancillary.
        filename = coerce_artifact_filename(resolved.name, kind) if kind == "ancillary" else resolved.name

        if calculation_ref:
            # A project uploaded before 0.10 keyed (and named the sidecar of) each artifact by the
            # calculation's integer id. TCKDB keeps one calculation_artifact row per upload, even for
            # identical bytes, so re-posting under the ref-keyed key would duplicate the row: an
            # artifact the old sidecar records as uploaded, with the same bytes, is done.
            done = self._legacy_uploaded_artifact(species_label, calculation_id, kind, sha256)
            if done is not None:
                return _skip(
                    calculation_id, kind,
                    f"already uploaded by a pre-0.10 run (sidecar {done.name}, same sha256); "
                    "re-posting would add a second calculation_artifact row",
                    calculation_ref, log=self._log)

        project_label = self._config.project_label or self._project_label_for(output_doc)
        idempotency_key = build_artifact_idempotency_key(ArtifactIdempotencyInputs(
            project_label=project_label,
            species_label=species_label,
            calculation_id=calculation_id,
            calculation_ref=calculation_ref,
            artifact_kind=kind,
            artifact_sha256=sha256,
        ), namespace=self.IDEMPOTENCY_NAMESPACE)
        endpoint = ARTIFACTS_ENDPOINT_TEMPLATE.format(calculation_id=calculation_ref)
        written_artifact = self._writer.write_artifact_sidecar(
            species_label=species_label,
            calculation_id=calculation_id,
            calculation_ref=calculation_ref,
            kind=kind,
            filename=filename,
            sha256=sha256,
            bytes_=size_bytes,
            endpoint=endpoint,
            idempotency_key=idempotency_key,
            source_path=str(resolved),
            base_url=self._config.base_url,
        )
        if unrecognized is not None:
            written_artifact.sidecar.warnings.append(unrecognized)
        return PreparedArtifactUpload(
            written=written_artifact,
            calculation_key=f"{kind}-{sha256[:16]}",
            calculation_id=calculation_id,
            path=resolved,
            kind=kind,
            label=species_label,
            sha256=sha256,
            bytes=size_bytes,
            filename=filename,
            calculation_ref=calculation_ref,
            content_encoding=artifact_cfg.content_encoding,
            zstd_level=client_artifact.DEFAULT_ZSTD_LEVEL,
        )

    def submit_artifacts_for_calculation(
        self,
        *,
        species_label: str,
        calculation_id: int | None = None,
        calculation_ref: str | None = None,
        file_path: str | Path,
        kind: str = "output_log",
        output_doc: Mapping[str, Any] | None = None,
        calc_role: str | None = None,
    ) -> ArtifactUploadOutcome | None:
        """Upload one local file as an artifact attached to a TCKDB calculation.

        A one-artifact call of :meth:`submit_artifact_batch_for_calculation`;
        see it for the arguments and the skip rules. Returns ``None`` only when
        the config is disabled, else an :class:`ArtifactUploadOutcome` whose
        ``status`` is ``uploaded``, ``failed`` or ``skipped``.
        """
        outcomes = self._submit_artifact_batch(
            species_label=species_label,
            calculation_id=calculation_id,
            calculation_ref=calculation_ref,
            artifacts=[(kind, file_path)],
            output_doc=output_doc,
            calc_role=calc_role,
        )
        if outcomes is None:
            return None
        return outcomes[0] if outcomes else None

    def submit_artifact_batch_for_calculation(
        self,
        *,
        species_label: str,
        calculation_id: int | None = None,
        calculation_ref: str | None = None,
        artifacts: list[tuple[str, str | Path]],
        output_doc: Mapping[str, Any] | None = None,
        calc_role: str | None = None,
    ) -> list[ArtifactUploadOutcome] | None:
        """Upload artifacts for one calculation with client-side batch grouping.

        ``artifacts`` is a list of ``(kind, file_path)``; a relative path is
        resolved against ``project_directory``. The calculation is named by
        ``calculation_ref`` (the ``calc_...`` ref from the upload response); the
        integer ``calculation_id`` is a fallback for a response that returned no
        ref and is warned about, never used to address the calculation.
        ``species_label`` names the sidecars and keys the idempotency prefix.
        ``output_doc`` is the producer's own document, handed only to
        :meth:`_project_label_for` for the project label when the config names none.
        ``calc_role`` is the calculation's role (``opt``, ``freq``, ...) when the caller knows it; it only names the
        calculation in the finding ``output_log_signature_unrecognized`` of a log sent as ``ancillary``.

        Returns ``None`` when the config is disabled. Otherwise returns one
        :class:`ArtifactUploadOutcome` per artifact (skipped ones first, then the
        batch's). Skip reasons: no ``calculation_ref``, artifact upload disabled, kind not in
        ``config.kinds`` or not
        implemented, file missing, file over ``max_size_mb``, or already uploaded
        by a pre-0.10 run.
        """
        return self._submit_artifact_batch(
            species_label=species_label,
            calculation_id=calculation_id,
            calculation_ref=calculation_ref,
            artifacts=artifacts,
            output_doc=output_doc,
            calc_role=calc_role,
        )

    def _submit_artifact_batch(
        self,
        *,
        species_label: str,
        calculation_id: int | None = None,
        calculation_ref: str | None = None,
        artifacts: list[tuple[str, str | Path]],
        output_doc: Mapping[str, Any] | None = None,
        in_input_order: bool = False,
        calc_role: str | None = None,
    ) -> list[ArtifactUploadOutcome] | None:
        """The artifact batch logic; both public submit methods call it.

        A producer may override the public methods with its own signatures, so
        the base's single-file method does not go through them. The outcomes list the files skipped in
        preparation first and then the ones posted (the public batch method's documented order);
        ``in_input_order`` returns one outcome per entry of ``artifacts``, in that order, which is what
        :meth:`_post_planned_artifacts` pairs with its plan.
        """
        if not self._config.enabled:
            return None
        output_doc = output_doc if output_doc is not None else {}
        calculation_ref = calculation_ref or None
        if calculation_ref is None:
            if calculation_id is None:
                raise ValueError("an artifact upload needs a calculation_ref")
            # tckdb-schemas 0.116: ``POST /calculations/{calculation_ref}/artifacts`` takes the
            # ``calc_`` ref only; an integer id in any spelling is refused (422 ``invalid_handle``)
            # and ``tckdb-client`` raises before posting. Nothing is sent, and the integer id is
            # not turned into a ref: a handle is the server's to mint.
            reason = (
                f"the upload response carried no calculation_ref for calculation {calculation_id}; "
                "TCKDB addresses a calculation's artifacts by its calc_ ref only (0.116)")
            self._log.warning("TCKDB %s: %s; its artifacts were not uploaded.",
                              _W_CALCULATION_REF_NOT_RETURNED, reason)
            return [
                ArtifactUploadOutcome(
                    status="skipped", sidecar_path=None, idempotency_key=None,
                    calculation_id=calculation_id, calculation_ref=None, kind=kind,
                    skip_reason=f"{_W_CALCULATION_REF_NOT_RETURNED}: {reason}")
                for kind, _ in artifacts
            ]
        handle = calculation_ref

        artifact_cfg = self._config.artifacts
        slots: list[ArtifactUploadOutcome | None] = [None] * len(artifacts)
        prepared: list[PreparedArtifactUpload] = []
        prepared_slots: list[int] = []

        for slot, (kind, file_path) in enumerate(artifacts):
            prepared_item = self._prepare_artifact_upload(
                output_doc=output_doc,
                species_label=species_label,
                calculation_id=calculation_id,
                calculation_ref=calculation_ref,
                kind=kind,
                file_path=file_path,
                artifact_cfg=artifact_cfg,
                calc_role=calc_role,
            )
            if isinstance(prepared_item, ArtifactUploadOutcome):
                slots[slot] = prepared_item
            else:
                prepared.append(prepared_item)
                prepared_slots.append(slot)

        if not prepared:
            return [outcome for outcome in slots if outcome is not None]  # all skipped: no order to choose

        batch_digest = artifact_batch_digest(prepared)
        prepared[0] = dataclasses.replace(
            prepared[0], calculation_key=f"{handle}-{batch_digest}")

        batch_outcomes = self._upload_artifact_batch(
            prepared=prepared,
            idempotency_key_prefix=artifact_batch_idempotency_prefix(
                self._config.project_label or self._project_label_for(output_doc),
                species_label,
                namespace=self.IDEMPOTENCY_NAMESPACE,
            ),
        )
        if not in_input_order:
            return [outcome for outcome in slots if outcome is not None] + batch_outcomes
        for slot, outcome in zip(prepared_slots, batch_outcomes):
            slots[slot] = outcome
        return [outcome for outcome in slots if outcome is not None]

    # ------------------------------------------------------------------
    # The submit sequence every route shares
    # ------------------------------------------------------------------

    def _attach_rights(self, payload: dict[str, Any]) -> None:
        """Set the upload's ``rights`` fragment from the configuration, when it states one.

        Overwrites a ``rights`` the payload already has.
        """
        if self._config.rights is not None:
            payload["rights"] = dict(self._config.rights)

    def _idempotency_key(
        self,
        payload: Mapping[str, Any],
        *,
        kind: str,
        project_label: str | None,
        species_label: str,
        conformer_label: str,
    ) -> str:
        """The producer's idempotency key for ``payload``: its namespace, the labels, the kind and the payload hash.

        Raises ``ValueError`` when the key would break the server's constraint (200 characters).
        """
        return build_idempotency_key(
            IdempotencyInputs.from_payload(
                project_label=project_label,
                species_label=species_label,
                conformer_label=conformer_label,
                payload_kind=kind,
                payload=payload,
            ),
            namespace=self.IDEMPOTENCY_NAMESPACE,
        )

    def _write_and_upload(
        self,
        *,
        payload: dict[str, Any],
        kind: str,
        endpoint: str,
        label: str,
        project_label: str | None,
        species_label: str,
        conformer_label: str,
        log_name: str = "",
        subdir: str | None = None,
        warnings: list[dict[str, Any]] | None = None,
        is_partial: bool = False,
        attach_rights: bool = True,
        artifacts: Sequence[ArtifactPlanItem] | None = None,
        output_doc: Mapping[str, Any] | None = None,
    ) -> UploadOutcome:
        """The tail of every submit method, once the producer has built and checked the payload.

        In order: set ``config.rights`` on ``payload`` (overwriting; ``attach_rights=False`` when
        the caller already reconciled them), build the idempotency key from the finished payload,
        write the payload and a ``pending`` sidecar (``label`` is the file name, ``subdir`` the
        directory, ``warnings`` the producer's findings), log the write, then finish as
        ``skipped`` when ``config.upload`` is off or upload through :meth:`_upload`.

        ``kind`` is the sidecar's ``payload_kind`` and the key's kind part; ``project_label``,
        ``species_label`` and ``conformer_label`` are the key's other parts. ``log_name`` words
        the log line (``"TCKDB <log_name> payload written"``). ``is_partial`` writes a deliberately
        incomplete record: the files gain the partial infix and the record is never posted.

        ``artifacts`` is the plan of files to post to the bundle's calculations once the bundle is
        accepted (:meth:`_post_planned_artifacts`); they are not part of ``payload`` (what a producer
        puts inline is), so the payload and its idempotency key do not depend on them. ``output_doc`` reaches
        :meth:`_project_label_for` for their idempotency keys. Nothing is posted when the config is
        offline (``upload`` false), the bundle is partial or its upload did not succeed.

        ``payload`` is modified (``rights``). Raises ``ValueError`` before anything is written
        when the key is too long; the outcome is otherwise that of :meth:`_upload` or
        :meth:`_finalize_skipped`, strict mode included.
        """
        if attach_rights:
            self._attach_rights(payload)
        key = self._idempotency_key(
            payload,
            kind=kind,
            project_label=project_label,
            species_label=species_label,
            conformer_label=conformer_label,
        )
        written = self._writer.write(
            label=label,
            payload=payload,
            endpoint=endpoint,
            idempotency_key=key,
            payload_kind=kind,
            base_url=self._config.base_url,
            subdir=subdir,
            is_partial=is_partial,
            warnings=warnings,
        )
        if is_partial:
            # Partial records are sidecar-only: nothing the server has been shown accepts
            # one, and ``is_partial`` on the sidecar tells it apart from an upload=false skip.
            self._log.info(
                f"TCKDB partial {_escape_percent(log_name)} sidecar written; live upload skipped: %s (key=%s)",
                written.payload_path,
                key,
            )
            return self._finalize_skipped(written)
        self._log.info(
            f"TCKDB {_escape_percent(log_name) + ' ' if log_name else ''}payload written: %s (key=%s)",
            written.payload_path,
            key,
        )
        if not self._config.upload:
            return self._finalize_skipped(written)
        outcome = self._upload(written, payload, endpoint=endpoint)
        if artifacts and outcome.status == "uploaded":
            outcome = self._post_planned_artifacts(written, outcome, artifacts, output_doc)
        return outcome

    def _post_planned_artifacts(
        self,
        written: WrittenPayload,
        outcome: UploadOutcome,
        plan: Sequence[ArtifactPlanItem],
        output_doc: Mapping[str, Any] | None,
    ) -> UploadOutcome:
        """Post a bundle's logs to its calculations, by the ``calc_`` refs the bundle response returned.

        One request per calculation (cut into several when its files total more than the client's inline
        budget), each through :meth:`_submit_artifact_batch`, so a refusal of one calculation's files
        does not stop the others. A file that is not attached (the post failed or was refused, or the
        response named no ref for its calculation) is a sidecar finding on the bundle
        (``artifact_not_attached``) naming the calculation and the kind, and a warning log line; the
        bundle itself stays ``uploaded``. Returns ``outcome`` with ``artifact_outcomes`` set.
        """
        sc = written.sidecar
        by_key: dict[str, list[ArtifactPlanItem]] = {}
        for item in plan:
            by_key.setdefault(item.calculation_key, []).append(item)
        results: list[ArtifactUploadOutcome] = []
        first_error: BaseException | None = None
        for key, items in by_key.items():
            ref = outcome.calculation_key_refs.get(key)
            if not ref:
                reason = (
                    f"the upload response named no calc_ ref for calculation {key!r}, so its "
                    f"{', '.join(i.kind for i in items)} could not be posted")
                for item in items:
                    results.append(ArtifactUploadOutcome(
                        status="skipped", sidecar_path=None, idempotency_key=None, calculation_id=None,
                        kind=item.kind, calculation_ref=None,
                        skip_reason=f"{_W_CALCULATION_REF_NOT_RETURNED}: {reason}"))
                    self._report_artifact_not_attached(
                        written, key, None, item, status="skipped",
                        reason=f"{_W_CALCULATION_REF_NOT_RETURNED}: {reason}", server_error_code=None)
                if self._config.strict:
                    first_error = first_error or ValueError(reason)
                continue
            try:
                batch = self._submit_artifact_batch(
                    species_label=items[0].label,
                    calculation_ref=ref,
                    artifacts=[(item.kind, item.path) for item in items],
                    output_doc=output_doc,
                    in_input_order=True,
                ) or []
            except Exception as exc:
                # The bundle is deposited whatever happens here: an error of this calculation's request
                # (strict mode raising on a failed post, or a local one such as an unreadable log or a
                # sidecar that cannot be written) is recorded as its files not attached and the other
                # calculations are still posted. Only strict mode raises, and only after every finding
                # is in the bundle's sidecar.
                if self._config.strict:
                    first_error = first_error or exc
                batch = [
                    ArtifactUploadOutcome(
                        status="failed", sidecar_path=None, idempotency_key=None, calculation_id=None,
                        kind=item.kind, calculation_ref=ref, error=str(exc) or type(exc).__name__,
                        server_error_code=getattr(exc, "code", None))
                    for item in items
                ]
            for item, result in _pair_artifact_results(items, batch, ref):
                results.append(result)
                if result.status == "uploaded" or (
                        result.status == "skipped" and not (result.skip_reason or "").startswith(_FILE_SKIP)):
                    # Uploaded, or skipped for the configuration's own reason (``artifacts.upload`` or
                    # ``config.upload`` false) or because a pre-0.10 run stored it: nothing failed.
                    continue
                # Failed, or skipped at post time (a file that vanished or grew past the cap since it was
                # planned; the plan holds only files that passed both checks), or given no result at all.
                self._report_artifact_not_attached(
                    written, key, ref, item, status=result.status,
                    reason=result.error or result.skip_reason or "no reason recorded",
                    server_error_code=result.server_error_code)
        try:
            self._writer.update_sidecar(written.sidecar_path, sc)
        except Exception as exc:
            self._log.error("TCKDB could not write the artifact findings to %s: %s", written.sidecar_path, exc)
            if self._config.strict:
                first_error = first_error or exc
        if first_error is not None:
            raise first_error
        return dataclasses.replace(outcome, artifact_outcomes=results)

    def _report_artifact_not_attached(
        self,
        written: WrittenPayload,
        calculation_key: str,
        calculation_ref: str | None,
        item: ArtifactPlanItem,
        *,
        status: str,
        reason: str,
        server_error_code: str | None,
    ) -> None:
        """Add the ``artifact_not_attached`` finding to the bundle's sidecar and log it.

        A 409 ``idempotency_conflict`` is not that: TCKDB holds an earlier request under the key, so the
        finding is ``upload_idempotency_conflict`` (naming the same calculation and file).
        """
        conflict = _idempotency_conflict_finding(server_error_code, {
            "calculation_key": calculation_key, "calculation_ref": calculation_ref, "kind": item.kind,
            "filename": item.path.name, "label": item.label, "status": status}, scope=_SCOPE_POSTED_FILES)
        if conflict is not None:
            self._log.warning("TCKDB %s: %s", _W_UPLOAD_IDEMPOTENCY_CONFLICT, conflict["message"])
            written.sidecar.warnings.append(conflict)
            return
        message = (
            f"The {item.kind} {item.path.name} of calculation {calculation_key} ({item.label}) was not attached "
            f"({status}): {reason}. The calculation is deposited without it, so a record that cites it for an "
            f"energy or frequency role stays reference tier (left out of default reads, not approvable) until "
            f"the log is attached. {RERUN_NOTE} The log can be attached by its calculation ref"
            f"{' ' + calculation_ref if calculation_ref else ''}.")
        self._log.warning("TCKDB %s: %s", _W_ARTIFACT_NOT_ATTACHED, message)
        context: dict[str, Any] = {
            "action": "artifact_not_attached", "calculation_key": calculation_key,
            "calculation_ref": calculation_ref, "kind": item.kind, "filename": item.path.name,
            "label": item.label, "status": status, "error": reason}
        if server_error_code:
            context["server_error_code"] = server_error_code
        written.sidecar.warnings.append(AdapterWarning(
            _W_ARTIFACT_NOT_ATTACHED, message, None, context).to_dict(CHECK_SOURCE))

    def _upload_artifact_batch(
        self,
        *,
        prepared: list[PreparedArtifactUpload],
        idempotency_key_prefix: str,
    ) -> list[ArtifactUploadOutcome]:
        refused = self._refuse_invalid_artifact_batch(prepared)
        if refused is not None:
            return refused
        api_key = self._config.resolve_api_key()
        if not api_key:
            msg = (
                f"TCKDB API key not configured (tried: "
                f"{self._config.describe_api_key_sources()}); "
                "skipping artifact network call."
            )
            return self._record_artifact_batch_failure(prepared, msg, ValueError(msg))

        try:
            client = self._make_client(api_key)
        except Exception as exc:  # pragma: no cover - defensive
            return self._record_artifact_batch_failure(
                prepared, f"client init failed: {exc}", exc
            )

        try:
            self._ensure_ready(client, api_key=api_key)
            for item in prepared:
                _attach_preflight(item.written.sidecar, self._preflight_metadata)
            sent, failure = self._post_artifact_batches(
                client, prepared, idempotency_key_prefix=idempotency_key_prefix,
            )
        except Exception as exc:
            _close_quietly(client, "after artifact upload failure", self._log)
            return self._record_artifact_batch_failure(prepared, str(exc), exc)
        else:
            _close_quietly(
                client,
                "after artifact upload failure" if failure else "after artifact upload success",
                self._log,
            )

        position = {id(item): index for index, item in enumerate(prepared)}
        by_position: dict[int, ArtifactUploadOutcome] = {}
        for group, result in sent:
            # Each item takes the transport metadata and findings of the response to *its own*
            # request: the requests before a failure were stored by the server, one by one.
            request_summary = _summarize_artifact_batch_results([result])
            response = result.response
            response_data = getattr(response, "data", None)
            for item in group:
                sc = item.written.sidecar
                sc.status = "uploaded"
                sc.uploaded_at = utcnow_iso()
                sc.response_status_code = getattr(response, "status_code", None)
                sc.response_body = _summarize_response_body(request_summary)
                sc.public_refs = _extract_tckdb_public_refs(request_summary)
                server_warnings = _server_warnings(response_data)
                for warning in server_warnings:
                    self._log.warning("TCKDB artifact upload warning: %s", warning)
                sc.warnings = [*sc.warnings, *server_warnings]
                _append_request_id(sc, "artifact_upload", result)
                sc.idempotency_replayed = bool(getattr(response, "idempotency_replayed", False))
                sc.last_error = None
                sc.server_error_code = None
                self._writer.update_artifact_sidecar(item.written.sidecar_path, sc)
                self._log.info(
                    "TCKDB artifact batch upload succeeded: calc=%s kind=%s key=%s",
                    sc.calculation_ref or sc.calculation_id, sc.kind, sc.idempotency_key,
                )
                by_position[position[id(item)]] = ArtifactUploadOutcome(
                    status="uploaded",
                    sidecar_path=item.written.sidecar_path,
                    idempotency_key=sc.idempotency_key,
                    calculation_id=sc.calculation_id,
                    calculation_ref=sc.calculation_ref,
                    kind=sc.kind,
                    response=sc.response_body,
                    warnings=list(sc.warnings),
                )
        if failure is not None:
            message = str(failure.raised)
            failed_handle = failure.failed[0].handle if failure.failed else None
            for item in failure.failed:
                by_position[position[id(item)]] = self._record_artifact_failure(
                    item.written, message, failure.raised, raise_on_strict=False)
            for item in failure.not_sent:
                reason = (
                    "not sent: an earlier request for the same calculation failed: "
                    if item.handle == failed_handle else
                    f"not sent: an earlier artifact request, for calculation {failed_handle}, failed: "
                ) + message
                by_position[position[id(item)]] = self._record_artifact_failure(
                    item.written, reason, ValueError(reason), raise_on_strict=False)
            if self._config.strict:
                raise failure.raised
        return [by_position[index] for index in range(len(prepared))]

    @staticmethod
    def _post_artifact_batches(
        client: Any,
        prepared: list[PreparedArtifactUpload],
        *,
        idempotency_key_prefix: str,
    ) -> tuple[list[tuple[list[PreparedArtifactUpload], ArtifactBatchResult]], _ArtifactPostFailure | None]:
        """POST a plan's artifact requests through ``client.request_json``, stopping at the first failure.

        The requests, bodies and idempotency keys are those of
        ``TCKDBClient.upload_artifacts(batch_by_calculation=True)``: one request per calculation
        in first-seen order, cut into several when its files exceed the client's inline budget
        (see :func:`_artifact_batch_requests`). The first request of a calculation is keyed
        ``<prefix>:<first calculation key>:artifact-batch``, later ones ``...:artifact-batch-2``,
        ``-3``, and so on, each through ``validate_idempotency_key``. Sending through
        ``request_json`` instead of ``upload_artifacts`` returns the full ``TCKDBResponse``, headers
        included, where ``upload_artifacts`` returns the body with the status code, request id
        and replay flag but without the headers; it also keeps a ``calc_`` ref without an integer
        id, and lets the failure of one request be recorded against exactly the items it concerns.

        Returns ``(sent, failure)``: the items and result of every request the server answered,
        and ``None`` or, for the first request that raised, the error with its items and the
        items of the requests that were not sent after it. A file that cannot be sized or read
        fails its own request the same way. Each request is stored or refused whole by the
        server, so ``sent`` is stored whatever came after.
        """
        from tckdb_client.idempotency import validate_idempotency_key

        sent: list[tuple[list[PreparedArtifactUpload], ArtifactBatchResult]] = []
        covered: set[int] = set()
        made: dict[int | str, int] = {}
        bodies = _artifact_batch_bodies(prepared)
        while True:
            try:
                handle, group, body = next(bodies)
            except StopIteration:
                return sent, None
            except _ArtifactPlanError as plan_error:
                # A file that cannot be sized or read: its request fails, the ones after it are not sent.
                covered.update(id(item) for item in plan_error.items)
                rest = [item for item in prepared if id(item) not in covered]
                return sent, _ArtifactPostFailure(
                    plan_error.__cause__ or plan_error, failed=plan_error.items, not_sent=rest)
            except Exception as exc:  # the plan itself could not be made: nothing more is sent
                rest = [item for item in prepared if id(item) not in covered]
                return sent, _ArtifactPostFailure(exc, failed=rest, not_sent=[])
            covered.update(id(item) for item in group)
            first_key = group[0].calculation_key if group else str(handle)
            number = made.get(handle, 0) + 1
            suffix = "artifact-batch" if number == 1 else f"artifact-batch-{number}"
            try:
                response = client.request_json(
                    "POST",
                    ARTIFACTS_ENDPOINT_TEMPLATE.format(calculation_id=handle),
                    json=body,
                    idempotency_key=validate_idempotency_key(
                        f"{idempotency_key_prefix}:{first_key}:{suffix}"
                    ),
                )
            except Exception as exc:
                rest = [item for item in prepared if id(item) not in covered]
                return sent, _ArtifactPostFailure(exc, failed=list(group), not_sent=rest)
            made[handle] = number
            del body  # with the generator's own reference gone, the next request is built with this one freed
            sent.append((group, ArtifactBatchResult(
                handle=handle,
                calculation_keys=tuple(item.calculation_key for item in group),
                artifact_count=len(group),
                response=response,
            )))

    def _record_artifact_batch_failure(
        self,
        prepared: list[PreparedArtifactUpload],
        message: str,
        raised: BaseException,
    ) -> list[ArtifactUploadOutcome]:
        outcomes = [
            self._record_artifact_failure(item.written, message, raised, raise_on_strict=False)
            for item in prepared
        ]
        if self._config.strict:
            raise raised
        return outcomes

    def _record_artifact_failure(
        self,
        written: WrittenArtifact,
        message: str,
        raised: BaseException,
        *,
        raise_on_strict: bool = True,
    ) -> ArtifactUploadOutcome:
        sc = written.sidecar
        sc.status = "failed"
        sc.last_error = message
        sc.server_error_code = _server_error_code(raised)
        conflict = _idempotency_conflict_finding(
            sc.server_error_code, {"endpoint": sc.endpoint, "kind": sc.kind, "filename": sc.filename},
            scope=_SCOPE_POSTED_FILES)
        if conflict is not None:
            sc.warnings.append(conflict)
            self._log.warning("TCKDB %s: %s", _W_UPLOAD_IDEMPOTENCY_CONFLICT, conflict["message"])
        status_code = getattr(raised, "status_code", None)
        response_json = getattr(raised, "response_json", None)
        response_text = getattr(raised, "response_text", None)
        if status_code is not None:
            sc.response_status_code = status_code
        if response_json is not None:
            sc.response_body = _summarize_response_body(response_json)
        elif response_text:
            sc.response_body = _summarize_response_body(response_text)
        if isinstance(raised, TCKDBReadinessError):
            sc.preflight = {
                "ready": False,
                "status_code": getattr(raised, "status_code", None),
                "request_id": _request_id_from(raised),
            }
            _append_request_id(sc, "readyz", raised)
        else:
            _append_request_id(sc, "artifact_upload", raised)
        self._writer.update_artifact_sidecar(written.sidecar_path, sc)
        self._log.warning(
            "TCKDB artifact upload failed (strict=%s): calc=%s kind=%s err=%s",
            self._config.strict, sc.calculation_id, sc.kind, message,
        )
        if self._config.strict and raise_on_strict:
            raise raised
        return ArtifactUploadOutcome(
            status="failed",
            sidecar_path=written.sidecar_path,
            idempotency_key=sc.idempotency_key,
            calculation_id=sc.calculation_id,
            calculation_ref=sc.calculation_ref,
            kind=sc.kind,
            error=message,
            server_error_code=sc.server_error_code,
        )
