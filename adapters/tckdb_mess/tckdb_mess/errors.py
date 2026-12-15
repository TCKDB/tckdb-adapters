"""The one exception the readers raise."""

from __future__ import annotations

from .warning_codes import MessReadErrorCode


class MessReadError(ValueError):
    """A file is malformed, or cannot be read.

    ``code`` is a :class:`~tckdb_mess.warning_codes.MessReadErrorCode`, ``path`` the file as it was
    named to the reader (``<string>`` for text), ``line`` the 1-based line or ``None`` when the
    fault is the whole file. The text is ``[code] path:line: detail``.
    """

    def __init__(self, code: MessReadErrorCode, detail: str, *, path: str, line: int | None = None):
        self.code = code
        self.detail = detail
        self.path = path
        self.line = line
        where = path if line is None else f"{path}:{line}"
        super().__init__(f"[{code}] {where}: {detail}")
