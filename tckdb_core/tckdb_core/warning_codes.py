"""The table of warning codes the shared code emits, and the registry type producers use.

Every self-check finding an adapter writes to a sidecar carries a stable ``code``. Codes are
registered, not scattered: a producer defines its own codes as a :class:`CodedEnum` (each
member is the code string plus a one-line description) and emits them through
:class:`~tckdb_core.adapter_warnings.WarningSink` / :class:`~tckdb_core.adapter_warnings.AdapterWarning`,
so the dict shape is the one the sidecar has always held. Codes emitted by this package's own
code live here (:class:`CoreWarning`); codes that depend on how a producer states its results
stay with the producer.

A member is a ``str``, so ``code == "calculation_ref_not_returned"`` holds and the member
serialises as that string; use ``.value`` where a plain ``str`` is wanted.
"""

from __future__ import annotations

import enum
from collections.abc import Iterator


class CodedEnum(str, enum.Enum):
    """An enum whose members are warning-code strings with a one-line ``description``."""

    description: str

    def __new__(cls, code: str, description: str):
        member = str.__new__(cls, code)
        member._value_ = code
        member.description = description
        return member

    # ``str`` formatting, not ``Enum``'s: ``f"{member}"`` and ``str(member)`` are the code.
    __str__ = str.__str__
    __format__ = str.__format__


class CoreWarning(CodedEnum):
    """Codes emitted by ``tckdb_core`` itself (every producer inherits them)."""

    CALCULATION_REF_NOT_RETURNED = (
        "calculation_ref_not_returned",
        "The upload response carried no `calculation_ref`, so a calculation's artifacts were not "
        "uploaded: TCKDB (0.116) addresses a calculation by its `calc_` ref only and refuses an integer id.",
    )
    ARTIFACT_FILE_MISSING = (
        "artifact_file_missing",
        "A calculation's log (or input deck) is named by the producer's output, but the file is not on disk, so "
        "it is not attached to the calculation. TCKDB files a record as reference tier (left out of default "
        "reads, not approvable) when a calculation it cites for an energy or frequency role has no output log; "
        "the finding does not say that this calculation is cited so.",
    )
    ARTIFACT_OVER_SIZE_CAP = (
        "artifact_over_size_cap",
        "A calculation's log (or input deck) is larger than `artifacts.max_size_mb`, so it is not attached to "
        "the calculation. TCKDB files a record as reference tier (left out of default reads, not approvable) "
        "when a calculation it cites for an energy or frequency role has no output log; the finding does not "
        "say that this calculation is cited so.",
    )
    ARTIFACT_NOT_ATTACHED = (
        "artifact_not_attached",
        "A log (or input deck) was not attached to its calculation after the bundle was deposited: the post to "
        "`/calculations/{calculation_ref}/artifacts` failed or was refused (for example 409 on a calculation "
        "that was approved, 403 on one the caller may not change), a local error stopped it (an unreadable file, a "
        "sidecar that could not be written), or the response named no `calc_` ref for the calculation. The calculation exists without the file. A record that cites it for an energy or "
        "frequency role stays reference tier until the log is attached. A re-run retries it only within TCKDB's "
        "30-day idempotency window and only when the failure was not a refusal (a 409 on an approved calculation "
        "and a 403 are permanent); the finding carries the `calculation_ref`, so the log can be attached by it.",
    )
    OUTPUT_LOG_SIGNATURE_UNRECOGNIZED = (
        "output_log_signature_unrecognized",
        "A file that would be sent as a calculation's `output_log` does not open with a program banner TCKDB "
        "recognises (`tckdb_schemas.output_log_signature.output_log_program` finds none in the first 4096 bytes), "
        "so TCKDB would refuse it as an `output_log` (422 `output_log_signature_unrecognized`; inside a bundle that "
        "refuses the whole deposit). It is sent as an `ancillary` artifact instead, its content unchanged, under its "
        "name with `.txt` appended (the `ancillary` kind does not take `.log`), posted after the bundle and never "
        "inline, so the calculation gets no `output_log` from it. TCKDB reads nothing from an ancillary "
        "file. A record that cites the calculation for an energy or frequency role has no output log for it and is "
        "reference tier (left out of default reads, not approvable). Typical causes: a log cut before the banner, a "
        "Python traceback written before PySCF printed its banner, a PySCF log that opens with a dumped input script "
        "longer than the 4096-byte window, or a program TCKDB has no signature for. The context names the "
        "`program` the calculation is sent as, the `filename` and the name it is `sent_as`.",
    )
    UPLOAD_IDEMPOTENCY_CONFLICT = (
        "upload_idempotency_conflict",
        "TCKDB answered 409 `idempotency_conflict`: it already holds a request under this key that does not match this one, "
        "kept that one and stored nothing from this request. For a request that carries a file the key covers the "
        "files' raw `sha256` and size, not how they travelled, so either an earlier run sent the same files in "
        "another `artifacts.content_encoding` or as another zstd frame (TCKDB from df7b28e4 replays such a resend; "
        "an older server hashes the body as sent), or "
        "a client timeout let this request race its own replay and the other attempt was stored, or the key was "
        "stored by a TCKDB older than df7b28e4: any request that carries a file (a bundle with an inline log or a "
        "post to a calculation's artifacts) stored before that deploy answers 409 to every retry under its key, even "
        "a byte-identical one, until the key expires after 30 days; only a new key (TCKDB records a new deposit) "
        "avoids that sooner. For a request "
        "with no file the key covers the whole body, so it is the second cause. Run the upload again (with the earlier "
        "`artifacts.content_encoding` if you changed it): it replays the stored response, except for a key of the "
        "third kind, which keeps answering 409, and for a bundle it "
        "then posts the logs this run did not. A bundle that was refused with this code did not post its logs "
        "in this run, so the record it stored stays reference tier until the rerun posts them.",
    )
    PAYLOAD_FAILED_LOCAL_VALIDATION = (
        "payload_failed_local_validation",
        "A request did not match the tckdb-schemas contract for its route, so it was not posted: the payload "
        "file stays on disk and the sidecar is `failed`. This is the adapter's own check, not a server refusal; "
        "`validate_before_upload = false` turns it off.",
    )
    PAYLOAD_LOCAL_VALIDATION_UNAVAILABLE = (
        "payload_local_validation_unavailable",
        "The adapter's own pre-POST contract check raised an error of its own, so the request was posted "
        "unchecked: an internal checker failure is not a verdict on the request.",
    )


def registry(*enums: type[CodedEnum]) -> Iterator[tuple[str, str, str]]:
    """``(code, description, member name)`` for every member of ``enums``, in definition order."""
    for enum_cls in enums:
        for member in enum_cls:
            yield member.value, member.description, member.name
