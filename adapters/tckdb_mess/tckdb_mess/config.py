"""The ``tckdb`` block of a tckdb-mess configuration file, parsed into the core's :class:`~tckdb_core.config.TCKDBConfig`.

The core holds the fields, their defaults and the API-key resolution and no parser; each producer decides where the
settings live. A MESS deposit map states a run, not an upload (and its shape is closed: an unknown key is refused), so
the settings are a second YAML file, ``--config tckdb.yml`` of ``tckdb-mess-upload``::

    tckdb:
      base_url: http://localhost:8000/api/v1
      api_key_env: TCKDB_API_KEY          # the NAME of an environment variable; or:
      # api_key_file: ~/.tckdb/key         #   a file that holds only the key
      # api_key_env_file: ~/.tckdb/env     #   a dotenv-style file with a TCKDB_API_KEY line
      payload_dir: tckdb_payloads         # relative to the deposit map's directory
      upload: true                        # false writes the payload, sidecar and plan and contacts nothing
      strict: false
      artifacts: {upload: true, kinds: [output_log], max_size_mb: 50, content_encoding: zstd}
      rights: {...}                       # tckdb_schemas.rights.DepositRights

An API key is never read from the file itself, only from the environment or a key file the block names. A key the
block does not know is refused (a misspelt ``strcit: true`` must not run a lax upload). :func:`parse_tckdb_config`
returns ``None`` for a block that is absent or says ``enabled: false``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from tckdb_client.builders import artifact as client_artifact

from tckdb_core.config import (
    DEFAULT_API_KEY_ENV,
    DEFAULT_ARTIFACT_CONTENT_ENCODING,
    DEFAULT_ARTIFACT_KINDS,
    DEFAULT_ARTIFACT_MAX_SIZE_MB,
    DEFAULT_PAYLOAD_DIR,
    DEFAULT_RETRY_BACKOFF_SECONDS,
    DEFAULT_RETRY_MAX_ATTEMPTS,
    DEFAULT_TIMEOUT_SECONDS,
    IMPLEMENTED_ARTIFACT_KINDS,
    UPLOAD_MODE_COMPUTED_REACTION,
    VALID_ARTIFACT_KINDS,
    TCKDBArtifactConfig,
    TCKDBConfig,
)

__all__ = ["load_tckdb_block", "load_tckdb_config", "parse_tckdb_config"]

_LOG = logging.getLogger("tckdb_mess")

_KEYS = frozenset({
    "enabled", "base_url", "api_key_env", "api_key_file", "api_key_env_file", "payload_dir", "upload", "preflight",
    "strict", "validate_before_upload", "timeout_seconds", "retry_max_attempts", "retry_backoff_seconds",
    "project_label", "artifacts", "rights"})
_ARTIFACT_KEYS = frozenset({"upload", "kinds", "max_size_mb", "content_encoding"})


def _unknown(raw: Mapping[str, Any], known: frozenset[str], where: str) -> None:
    extra = sorted(str(key) for key in raw if key not in known)
    if extra:
        raise ValueError(f"{where} has unknown key(s) {extra}; the keys are {sorted(known)}.")


def _parse_rights(raw: Any) -> dict[str, Any] | None:
    """The ``rights`` block as the upload's ``rights`` fragment, validated against ``tckdb_schemas.rights``."""
    if raw is None:
        return None
    from tckdb_schemas.rights import DepositRights

    try:
        rights = DepositRights.model_validate(raw)
    except ValueError as exc:
        raise ValueError(f"tckdb.rights is not a valid rights fragment: {exc}") from exc
    return rights.model_dump(mode="json", exclude_none=True)


def _parse_artifacts(raw: Any) -> TCKDBArtifactConfig:
    if raw is None:
        return TCKDBArtifactConfig()
    if not isinstance(raw, Mapping):
        raise ValueError("tckdb.artifacts must be a mapping.")
    _unknown(raw, _ARTIFACT_KEYS, "tckdb.artifacts")
    kinds_raw = raw.get("kinds", DEFAULT_ARTIFACT_KINDS)
    kinds = (kinds_raw,) if isinstance(kinds_raw, str) else tuple(str(kind) for kind in kinds_raw)
    unknown = [kind for kind in kinds if kind not in VALID_ARTIFACT_KINDS]
    if unknown:
        raise ValueError(f"tckdb.artifacts.kinds contains unknown kind(s): {unknown}. Valid kinds: "
                         f"{sorted(VALID_ARTIFACT_KINDS)}.")
    not_implemented = [kind for kind in kinds if kind not in IMPLEMENTED_ARTIFACT_KINDS]
    if not_implemented:
        _LOG.warning("tckdb.artifacts.kinds includes kind(s) the TCKDB server accepts but this adapter does not "
                     "post: %s (implemented: %s); nothing is sent for them.", not_implemented,
                     sorted(IMPLEMENTED_ARTIFACT_KINDS))
    max_size_mb = raw.get("max_size_mb", DEFAULT_ARTIFACT_MAX_SIZE_MB)
    if isinstance(max_size_mb, bool) or not isinstance(max_size_mb, int) or max_size_mb <= 0:
        raise ValueError(f"tckdb.artifacts.max_size_mb must be an integer > 0; got {max_size_mb!r}.")
    encoding = raw.get("content_encoding", DEFAULT_ARTIFACT_CONTENT_ENCODING)
    if encoding not in client_artifact.CONTENT_ENCODINGS:
        raise ValueError(f"tckdb.artifacts.content_encoding must be one of {sorted(client_artifact.CONTENT_ENCODINGS)}; "
                         f"got {encoding!r}.")
    return TCKDBArtifactConfig(upload=bool(raw.get("upload", True)), kinds=kinds, max_size_mb=max_size_mb,
                               content_encoding=encoding)


def _text_or_none(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"tckdb.{key} must be a string or unset.")
    return value or None


def parse_tckdb_config(raw: Mapping[str, Any] | None, *, require_base_url: bool = True) -> TCKDBConfig | None:
    """Build the config of a ``tckdb`` block, or ``None`` when it is absent, empty or ``enabled: false``.

    ``require_base_url`` is ``False`` for an offline run, which contacts nothing: the server's address is then optional.

    :raises ValueError: an unknown key, a wrong type, a missing ``base_url`` (when required), an unknown artifact kind,
        or a ``rights`` fragment that is not valid.
    """
    if not raw:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("the tckdb block must be a mapping.")
    _unknown(raw, _KEYS, "tckdb")
    if not raw.get("enabled", True):
        return None
    base_url = raw.get("base_url")
    if base_url is not None and (not isinstance(base_url, str) or not base_url):
        raise ValueError("tckdb.base_url must be a non-empty string.")
    if base_url is None and require_base_url:
        raise ValueError("tckdb.base_url is required (an offline run, --offline, needs none).")
    return TCKDBConfig(
        enabled=True,
        base_url=base_url,
        api_key_env=str(raw.get("api_key_env", DEFAULT_API_KEY_ENV)),
        api_key_file=_text_or_none(raw, "api_key_file"),
        api_key_env_file=_text_or_none(raw, "api_key_env_file"),
        payload_dir=str(raw.get("payload_dir", DEFAULT_PAYLOAD_DIR)),
        upload=bool(raw.get("upload", True)),
        preflight=bool(raw.get("preflight", True)),
        strict=bool(raw.get("strict", False)),
        validate_before_upload=bool(raw.get("validate_before_upload", True)),
        timeout_seconds=float(raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
        # As written: the core's validation rejects a non-integer, a value below 1 or above the maximum.
        retry_max_attempts=raw.get("retry_max_attempts", DEFAULT_RETRY_MAX_ATTEMPTS),
        retry_backoff_seconds=raw.get("retry_backoff_seconds", DEFAULT_RETRY_BACKOFF_SECONDS),
        project_label=_text_or_none(raw, "project_label"),
        upload_mode=UPLOAD_MODE_COMPUTED_REACTION,
        artifacts=_parse_artifacts(raw.get("artifacts")),
        rights=_parse_rights(raw.get("rights")),
    )


def load_tckdb_block(path: str | Path) -> Mapping[str, Any] | None:
    """Read a configuration file (a YAML mapping whose only key is ``tckdb``) and return its block, or ``None`` when
    the file is empty or has no block.

    :raises ValueError: the file is not YAML, is not a mapping, or has a key other than ``tckdb``.
    :raises OSError: the file cannot be read.
    """
    try:
        document = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path} is not valid YAML: {' '.join(str(exc).split())}") from exc
    if document is None:
        return None
    if not isinstance(document, Mapping):
        raise ValueError(f"{path} did not parse as a mapping.")
    _unknown(document, frozenset({"tckdb"}), str(path))
    block = document.get("tckdb")
    if block is not None and not isinstance(block, Mapping):
        raise ValueError(f"the tckdb block of {path} must be a mapping.")
    return block


def load_tckdb_config(path: str | Path, *, require_base_url: bool = True) -> TCKDBConfig | None:
    """:func:`load_tckdb_block` and :func:`parse_tckdb_config` in one step."""
    return parse_tckdb_config(load_tckdb_block(path), require_base_url=require_base_url)
