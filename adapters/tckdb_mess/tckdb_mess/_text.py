"""Text helpers shared by the readers: reading a file, splitting a comment, reading a number."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from tckdb_core.adapter_warnings import AdapterWarning

from .errors import MessReadError
from .warning_codes import MessReadErrorCode, MessWarning

#: MESS's comment symbols (src/libmess/io.cc L28, ``_comment_symbol = "#!"``): a token that starts
#: with one of them begins a comment that runs to the end of the line (``IO::skip_comment``, L127-141).
COMMENT_SYMBOLS = "#!"

_TOKEN = re.compile(r"\S+")


def read_text(path: str | Path) -> tuple[str, str]:
    """``(text, name)`` of a UTF-8 text file; ``name`` is the path as given."""
    name = str(path)
    try:
        return Path(path).read_text(encoding="utf-8"), name
    except (OSError, UnicodeDecodeError) as exc:
        raise MessReadError(
            MessReadErrorCode.FILE_UNREADABLE, f"cannot read the file ({type(exc).__name__})", path=name
        ) from exc


def split_comment(line: str, symbols: str = COMMENT_SYMBOLS) -> tuple[str, str | None]:
    """``(code, comment)``: the text before the first token that starts with a comment symbol, and the
    text after that symbol (``None`` when the line has no comment)."""
    for match in _TOKEN.finditer(line):
        if match.group()[0] in symbols:
            return line[: match.start()], line[match.start() + 1:].strip()
    return line, None


def to_float(token: str, *, path: str, line: int, what: str, code: MessReadErrorCode) -> float:
    """A finite number as written; anything else raises ``code``."""
    try:
        if "_" in token:
            raise ValueError(token)
        value = float(token)
    except ValueError:
        raise MessReadError(code, f"{what}: {token!r} is not a number", path=path, line=line) from None
    if not math.isfinite(value):
        raise MessReadError(code, f"{what}: {token!r} is not finite", path=path, line=line)
    return value


def to_int(token: str, *, path: str, line: int, what: str, code: MessReadErrorCode) -> int:
    """An integer as written; anything else raises ``code``."""
    try:
        if "_" in token:
            raise ValueError(token)
        return int(token)
    except ValueError:
        raise MessReadError(code, f"{what}: {token!r} is not an integer", path=path, line=line) from None


def looks_numeric(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def warn(sink: list[AdapterWarning], code: MessWarning, message: str, field: str | None = None, **context: Any) -> None:
    """Append a finding in the sidecar shape."""
    sink.append(AdapterWarning(code=str(code), message=message, field=field, context=dict(context)))
