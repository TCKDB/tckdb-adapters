"""How an attached file is written into a request: as it is, or as one zstd frame.

TCKDB reads an artifact with ``content_encoding: "zstd"`` as one complete zstd frame of the file in
``content_base64``, with the raw file's ``sha256`` and ``bytes`` beside it. The frame, its level and the
fields come from ``tckdb_client.builders.artifact`` (``zstd_wire_fields``, ``DEFAULT_ZSTD_LEVEL``); this module only reads
a planned file with them and counts a request the way ``TCKDBClient.upload_artifacts(batch_by_calculation=True)``
does: the wire budget in frame bytes, the API's caps in raw bytes.

The three places that build an artifact body (the uploader, the pre-POST check and the test kit's mirror)
share it, so they cannot disagree about a frame.
"""

import base64
import hashlib
from pathlib import Path
from typing import Any

from tckdb_client.builders import artifact as client_artifact

#: ``content_encoding`` values a config or a plan item may carry.
IDENTITY = "identity"
ZSTD = "zstd"


def frame_bytes(content_base64: str) -> int:
    """The bytes a base64 string decodes to: what the client counts a zstd file as on the wire."""
    return len(content_base64) // 4 * 3 - content_base64.count("=")


def zstd_fields(
    path: str | Path,
    *,
    level: int = client_artifact.DEFAULT_ZSTD_LEVEL,
    sha256: str | None = None,
    size: int | None = None,
) -> dict[str, Any]:
    """The ``ArtifactIn`` fields for the file at ``path`` sent as a zstd frame, read now.

    ``sha256`` and ``size`` are what was declared when the file was planned; a file that no longer
    matches them has changed since (the server would refuse the frame), so this raises ``ValueError``
    before anything is sent. The result is ``content_base64``, ``content_encoding``, ``sha256`` and
    ``bytes`` of the client's ``zstd_wire_fields``: the digest and size are the raw file's.
    """
    fields = client_artifact.zstd_wire_fields(Path(path).read_bytes(), level)
    if size is not None and size != fields["bytes"]:
        raise ValueError(
            f"artifact {Path(path).name}: declared bytes={size:,} but the file now holds {fields['bytes']:,}; "
            "it changed after it was planned.")
    if sha256 is not None and sha256 != fields["sha256"]:
        raise ValueError(
            f"artifact {Path(path).name}: declared sha256 does not match the file's content; "
            "it changed after it was planned.")
    return fields


def item_zstd_fields(item: Any) -> dict[str, Any]:
    """:func:`zstd_fields` for a prepared artifact upload (its path, level and declared digest and size)."""
    return zstd_fields(
        item.path, level=getattr(item, "zstd_level", client_artifact.DEFAULT_ZSTD_LEVEL),
        sha256=getattr(item, "sha256", None), size=getattr(item, "bytes", None))


def is_zstd(item: Any) -> bool:
    """Whether ``item`` is sent as a zstd frame (a plan item that names no encoding is sent as it is)."""
    return getattr(item, "content_encoding", IDENTITY) == ZSTD


def artifact_body(item: Any, fields: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``ArtifactIn`` dict for a prepared artifact upload (reads the file).

    A zstd item takes ``fields`` (from :func:`item_zstd_fields`, when the caller already has them) or
    makes them; an identity item is the file base64-encoded with the declared ``sha256`` and ``bytes``.
    """
    filename = getattr(item, "filename", None) or Path(item.path).name
    body: dict[str, Any] = {"kind": item.kind, "filename": filename}
    if is_zstd(item):
        body.update(fields if fields is not None else item_zstd_fields(item))
        return body
    body["content_base64"] = base64.b64encode(Path(item.path).read_bytes()).decode("ascii")
    if getattr(item, "sha256", None) is not None:
        body["sha256"] = item.sha256
    if getattr(item, "bytes", None) is not None:
        body["bytes"] = item.bytes
    return body


class ArtifactEncodingError(ValueError):
    """A content encoding that is neither ``zstd`` nor ``identity``. ``code`` is ``artifact_content_encoding_unknown``."""

    code = "artifact_content_encoding_unknown"

    def __init__(self, content_encoding: Any):
        self.content_encoding = content_encoding
        text = f"content_encoding {content_encoding!r} is neither {ZSTD} nor {IDENTITY}."
        super().__init__(f"[{self.code}] " + text.encode("ascii", "replace").decode("ascii"))


def file_entry(path: str | Path, kind: str, filename: str, *, content_encoding: str = ZSTD) -> dict[str, Any]:
    """The inline ``ArtifactIn`` dict for the file at ``path``, read now: ``kind``, ``filename`` and the content.

    With ``content_encoding`` ``zstd`` the content is one frame of the file at the client's default level and the
    fields are the client's ``zstd_wire_fields``; with ``identity`` it is the file base64-encoded as it is. The
    ``sha256`` and ``bytes`` are the raw file's either way. The uploader's inline artifacts and a producer's own
    attached files (a barrierless rate's) are encoded here, so they cannot disagree about a frame.

    :raises ArtifactEncodingError: ``content_encoding`` is neither ``zstd`` nor ``identity`` (nothing is read).
    """
    if content_encoding not in (ZSTD, IDENTITY):
        raise ArtifactEncodingError(content_encoding)
    content = Path(path).read_bytes()
    entry: dict[str, Any] = {"kind": kind, "filename": filename}
    if content_encoding == ZSTD:
        entry.update(client_artifact.zstd_wire_fields(content, client_artifact.DEFAULT_ZSTD_LEVEL))
        return entry
    entry.update({
        "content_base64": base64.b64encode(content).decode("ascii"),
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
    })
    return entry


__all__ = [
    "IDENTITY",
    "ZSTD",
    "ArtifactEncodingError",
    "artifact_body",
    "file_entry",
    "frame_bytes",
    "is_zstd",
    "item_zstd_fields",
    "zstd_fields",
]
