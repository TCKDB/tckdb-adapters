"""Whether TCKDB will take a file as an ``output_log``, decided before it is sent.

TCKDB refuses an ``output_log`` whose first ``OUTPUT_LOG_SIGNATURE_WINDOW`` bytes carry no program banner it knows
(422 ``output_log_signature_unrecognized``; a refusal inside a bundle refuses the whole deposit). The table and the
rule are ``tckdb_schemas.output_log_signature``, imported here as they ship: nothing in this repository copies the
banners, so a program TCKDB learns to recognise is recognised here at the next pin.

A file that fails the check is not sent as an ``output_log``. It is sent as an ``ancillary`` artifact (TCKDB stores
it and reads nothing from it), under a name the ``ancillary`` kind takes (:func:`ancillary_filename`), never inline.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tckdb_schemas.fragments.artifact import decode_zstd_frame
from tckdb_schemas.output_log_signature import OUTPUT_LOG_SIGNATURE_WINDOW, output_log_program

__all__ = [
    "OUTPUT_LOG_SIGNATURE_WINDOW", "inline_output_log_findings", "output_log_program", "output_log_program_of_file",
]


def output_log_program_of_file(path: str | Path) -> str | None:
    """The program TCKDB reads ``path`` as, from the first window of the file, or ``None`` when it recognises none.

    ``None`` is also returned for a file that cannot be read: it cannot be sent as a log either.
    """
    try:
        with Path(path).open("rb") as handle:
            head = handle.read(OUTPUT_LOG_SIGNATURE_WINDOW)
    except OSError:
        return None
    return output_log_program(head)


def inline_output_log_findings(request: Any) -> list[str]:
    """Every inline ``output_log`` entry of a finished request that TCKDB would refuse, as ``"<path>: <message>"``.

    An entry is any mapping with ``kind: "output_log"`` and a ``content_base64`` (a bundle's or a standalone request's
    ``artifacts`` item). Its content is decoded (one zstd frame under ``content_encoding: "zstd"``) and run through
    :func:`output_log_program`; a file with no recognised banner is a finding naming the entry by its path in the
    request and its ``filename``, prefixed with the code ``output_log_signature_unrecognized``. An entry whose content
    cannot be decoded is not reported here (the contract check reports it).
    """
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, Mapping):
            if node.get("kind") == "output_log" and isinstance(node.get("content_base64"), str):
                head = _head_of(node)
                if head is not None and output_log_program(head) is None:
                    found.append(
                        f"{path or '<root>'}: output_log_signature_unrecognized: {node.get('filename')!r} does not "
                        f"open with a program banner TCKDB recognises in its first {OUTPUT_LOG_SIGNATURE_WINDOW} "
                        "bytes, so TCKDB refuses the whole request")
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else str(key))
        elif isinstance(node, (list, tuple)):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    walk(request, "")
    return found


def _head_of(entry: Mapping[str, Any]) -> bytes | None:
    """The raw bytes of an inline artifact entry (its first window is enough), or ``None`` when it cannot be decoded."""
    try:
        data = base64.b64decode(entry["content_base64"], validate=True)
        if entry.get("content_encoding") == "zstd":
            data = decode_zstd_frame(data, int(entry["bytes"]))
    except Exception:  # noqa: BLE001 - a malformed entry is the contract check's finding, not this one's
        return None
    return data[:OUTPUT_LOG_SIGNATURE_WINDOW]
