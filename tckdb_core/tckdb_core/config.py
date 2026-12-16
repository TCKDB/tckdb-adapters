"""Configuration shared by every producer adapter: fields, defaults, API-key resolution.

The adapter is opt-in. A producer parses its own input into a
:class:`TCKDBConfig` (the ARC adapter reads the ``tckdb`` block of its
input file); this module holds only what is the same for every producer, the
fields and defaults and the API-key resolution, and no parser.

API keys themselves are never stored in YAML. The config carries only:

- ``api_key_env`` — the *name* of an env var holding the key
  (default: ``TCKDB_API_KEY``).
- ``api_key_file`` — optional path to a plain text file containing only
  the raw key.
- ``api_key_env_file`` — optional path to a shell/dotenv-style file
  containing a ``TCKDB_API_KEY`` assignment (parsed, never executed).

At upload time, :func:`resolve_tckdb_api_key` resolves the key in that
order; an env var always wins so a temporary override on the command
line still works regardless of the producer's input file.
"""

import math
import os
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tckdb_client.builders import artifact as client_artifact
from tckdb_schemas.enums import ArtifactKind


class InputError(ValueError):
    """Raised when parsing adapter input/config fails.

    Used for api-key file / config errors; a standalone class so the package
    carries no producer dependency.
    """


DEFAULT_PAYLOAD_DIR = "tckdb_payloads"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_RETRY_MAX_ATTEMPTS = 3
#: The most attempts ``retry_max_attempts`` may ask for; a larger number is rejected.
MAX_RETRY_ATTEMPTS = 10
DEFAULT_RETRY_BACKOFF_SECONDS = 1.0
DEFAULT_API_KEY_ENV = "TCKDB_API_KEY"

# Upload-mode switch. ``conformer`` (default) keeps the existing
# /uploads/conformers + per-artifact path. ``computed_species`` builds
# one self-contained bundle and posts it to /uploads/computed-species.
# ``computed_reaction`` builds a reaction bundle (reactants, products,
# inline TS, kinetics) and posts it to /uploads/computed-reaction.
# A run picks one mode; mixing per-species is intentionally not
# supported — combining species + reaction uploads in one run is a
# follow-up that needs a wider config change.
UPLOAD_MODE_CONFORMER = "conformer"
UPLOAD_MODE_COMPUTED_SPECIES = "computed_species"
UPLOAD_MODE_COMPUTED_REACTION = "computed_reaction"
# ``computed_ts`` uploads each converged transition state on its own to
# ``/uploads/transition-states`` (the standalone TS endpoint), with the
# reaction (reactants/products, family, reversibility) embedded from the
# TS's reaction record. Distinct from ``computed_reaction``, which carries
# the TS inline in a full reaction bundle alongside species + kinetics.
UPLOAD_MODE_COMPUTED_TS = "computed_ts"
VALID_UPLOAD_MODES = frozenset({
    UPLOAD_MODE_CONFORMER,
    UPLOAD_MODE_COMPUTED_SPECIES,
    UPLOAD_MODE_COMPUTED_REACTION,
    UPLOAD_MODE_COMPUTED_TS,
})

# The artifact kinds TCKDB accepts: the members of tckdb-schemas' ``ArtifactKind``
# enum (not a copy of it), so an unknown kind fails when the config is parsed
# rather than as an HTTP 422.
VALID_ARTIFACT_KINDS = frozenset(kind.value for kind in ArtifactKind)

# Subset of VALID_ARTIFACT_KINDS the shared upload path can produce.
# Listing a valid-but-not-implemented kind in a producer's config is
# permitted (so users can opt into future kinds early) but warned at
# parse time so the silent-zero-uploads outcome is visible.
#
# As new upload paths land, add their kinds here. Today:
#   - output_log: the calculation's log file
#   - input:      the calculation's input deck
#   - ancillary:  a file a producer records beside a calculation that is not the program's own log (for
#                 the ARC adapter, the file an in-core job such as PySCF hands its results over in)
IMPLEMENTED_ARTIFACT_KINDS = frozenset({"output_log", "input", "ancillary"})

DEFAULT_ARTIFACT_KINDS: tuple[str, ...] = ("output_log",)
DEFAULT_ARTIFACT_MAX_SIZE_MB = 50
#: How a file travels: ``zstd`` is one zstd frame of it (TCKDB 0.208 on); ``identity`` is the file as it is.
DEFAULT_ARTIFACT_CONTENT_ENCODING = "zstd"


def artifact_kind_enabled(kinds: Iterable[str], kind: str) -> bool:
    """Whether a producer's ``artifacts.kinds`` asks for ``kind``.

    A kind is asked for by name. An ``ancillary`` file is also asked for by ``output_log`` or ``input``: it is a
    log or an input deck a producer records in a form the kind it belongs to does not take (a job's hand-over
    file, a ``.yml`` deck), sent as ancillary wherever that log or deck is asked for, with no entry of its own.
    """
    kinds = tuple(kinds)
    return kind in kinds or (kind == "ancillary" and ("output_log" in kinds or "input" in kinds))


@dataclass(frozen=True)
class TCKDBArtifactConfig:
    """Per-artifact upload knobs.

    Artifact upload is on by default and only ``output_log`` is in scope. A
    record whose calculations carry no output log is reference tier at TCKDB
    (its default reads leave it out and it cannot be approved), so a run
    uploaded with the defaults sends its logs. ``upload=False`` in an
    ``artifacts:`` sub-block of the ``tckdb`` config turns it off. The
    top-level ``TCKDBConfig.upload`` (offline) is separate and still sends
    nothing.

    ``content_encoding`` is how a file travels: ``zstd`` (the default) sends one zstd frame of it
    with the raw file's ``sha256`` and ``bytes`` beside it; ``identity`` sends the file as it is.
    ``max_size_mb`` is always the size of the raw file, whatever the encoding.
    """

    upload: bool = True
    kinds: tuple[str, ...] = DEFAULT_ARTIFACT_KINDS
    max_size_mb: int = DEFAULT_ARTIFACT_MAX_SIZE_MB
    content_encoding: Literal["identity", "zstd"] = DEFAULT_ARTIFACT_CONTENT_ENCODING  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if not isinstance(self.content_encoding, str) or self.content_encoding not in client_artifact.CONTENT_ENCODINGS:
            raise ValueError(
                f"artifacts content_encoding must be one of {sorted(client_artifact.CONTENT_ENCODINGS)}; "
                f"got {self.content_encoding!r}.")


@dataclass(frozen=True)
class TCKDBConfig:
    """TCKDB adapter configuration (producer-agnostic fields).

    ``enabled`` is the master switch. ``upload`` controls whether the
    adapter contacts the network at all — when false, payloads are
    written to disk and the sidecar is marked ``skipped``.

    Strict mode raises on upload failure; the default is to log a
    warning, record the error in the sidecar, and let the producer's run continue.
    """

    enabled: bool = False
    base_url: str | None = None
    api_key_env: str = DEFAULT_API_KEY_ENV
    api_key_file: str | None = None
    api_key_env_file: str | None = None
    payload_dir: str = DEFAULT_PAYLOAD_DIR
    upload: bool = True
    preflight: bool = True
    strict: bool = False
    #: Check every request against the shipped tckdb-schemas contract before it is posted; a request
    #: that fails is not posted and its sidecar is ``failed`` (``payload_failed_local_validation``).
    #: ``False`` posts whatever was built and leaves the check to the server.
    validate_before_upload: bool = True
    #: Applies to each phase of a request (connect, each read), not to the whole request.
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    #: Total attempts (the first included) the client makes at one request that cannot create a
    #: second record when replayed: a ``GET``, or a ``POST`` that carries an ``Idempotency-Key``
    #: (every upload does). Only a connection failure, a timeout, or a 429/502/503/504 is
    #: replayed, never a refusal. ``1`` sends no retry policy to the client, so nothing is replayed.
    #: An integer from 1 to :data:`MAX_RETRY_ATTEMPTS`.
    retry_max_attempts: int = DEFAULT_RETRY_MAX_ATTEMPTS
    #: The client's ``RetryPolicy.backoff_base``. Each wait is jittered and capped at 30 s: the
    #: first is between 0.5 and 1 times this, and the un-jittered wait doubles each time (each wait is
    #: jittered separately). A
    #: ``Retry-After`` the server sends is honoured, up to 120 s per wait (above that, no replay).
    retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS
    project_label: str | None = field(
        default=None,
        metadata={"help": "Optional project/run label baked into idempotency keys."},
    )
    upload_mode: str = UPLOAD_MODE_CONFORMER
    artifacts: TCKDBArtifactConfig = field(default_factory=TCKDBArtifactConfig)
    # Phase-1 partial-sidecar support. When true (default), the sweep
    # writes a partial computed-reaction sidecar for any reaction whose
    # TS is missing or non-converged: ``ts_label`` and ``kinetics`` are
    # stripped, the bundle is marked ``is_partial=true``, and the file
    # name gains a ``.partial`` infix. Partial sidecars are deliberately
    # *not* live-POSTed in phase-1 regardless of ``upload`` — they only
    # land on disk. Set to false to suppress partial sidecars entirely
    # (the sweep will then skip reactions with a non-converged TS and
    # log the reason). There is no separate ``live_upload_partial``
    # knob yet; add one only when the TCKDB server has confirmed it
    # accepts ``transition_state=null`` payloads.
    allow_partial_uploads: bool = True
    #: The upload's ``rights`` fragment (license, the depositor's attestation, optional source terms), sent with
    #: every upload this configuration makes. ``None`` sends none.
    rights: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        attempts = self.retry_max_attempts
        if (
            not isinstance(attempts, int)
            or isinstance(attempts, bool)
            or not 1 <= attempts <= MAX_RETRY_ATTEMPTS
        ):
            raise ValueError(
                f"tckdb.retry_max_attempts must be an integer from 1 to {MAX_RETRY_ATTEMPTS}; "
                f"got {attempts!r}."
            )
        backoff = self.retry_backoff_seconds
        if (
            not isinstance(backoff, (int, float))
            or isinstance(backoff, bool)
            or not math.isfinite(backoff)
            or backoff < 0
        ):
            raise ValueError(
                f"tckdb.retry_backoff_seconds must be a finite number >= 0; got {backoff!r}."
            )

    def resolve_api_key(self) -> str | None:
        """Resolve the API key from env or configured local files.

        Delegates to :func:`resolve_tckdb_api_key`. The value is never
        logged. Raises :class:`InputError` if a configured file is
        missing, empty, or doesn't define the key — misconfigured
        producer input should fail loud instead of silently producing
        zero uploads.
        """
        return resolve_tckdb_api_key(
            api_key_env=self.api_key_env,
            api_key_file=self.api_key_file,
            api_key_env_file=self.api_key_env_file,
        )

    def describe_api_key_sources(self) -> str:
        """Human-readable list of resolution sources, for log messages.

        Includes file paths only when configured, so the dominant
        "env-var-only" case stays terse.
        """
        sources = [f"env var '{self.api_key_env}'"]
        if self.api_key_file:
            sources.append(f"api_key_file={self.api_key_file}")
        if self.api_key_env_file:
            sources.append(f"api_key_env_file={self.api_key_env_file}")
        return ", ".join(sources)


def parse_flag(raw: Mapping[str, Any], key: str, default: bool, *, where: str = "tckdb") -> bool:
    """The boolean ``raw[key]`` (``default`` when the key is absent), which must be a real boolean.

    A quoted ``"false"`` is a non-empty string and ``bool("false")`` is true, so reading it with ``bool()`` turns an
    ``enabled`` or ``strict`` the file says is off into one that is on. Anything that is not ``true`` or ``false`` (a
    string, a number, an empty value) raises :class:`InputError` naming ``<where>.<key>``.
    """
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise InputError(f"{where}.{key} must be true or false; got {value!r}.")
    return value


def parse_rights(raw: Any) -> dict[str, Any] | None:
    """A producer's ``rights`` block as the upload's ``rights`` fragment, validated against ``tckdb_schemas.rights``.

    ``None`` is no rights. A block that is not a valid fragment raises :class:`InputError`.
    """
    if raw is None:
        return None
    from tckdb_schemas.rights import DepositRights

    try:
        rights = DepositRights.model_validate(raw)
    except ValueError as exc:
        raise InputError(f"tckdb.rights is not a valid rights fragment: {exc}") from exc
    return rights.model_dump(mode="json", exclude_none=True)


def parse_artifacts_config(raw: Mapping[str, Any] | None) -> TCKDBArtifactConfig:
    """The ``artifacts:`` sub-block of a producer's ``tckdb`` block as a :class:`TCKDBArtifactConfig`.

    ``None`` or an empty block is the defaults. A value of the wrong type (a quoted ``"false"`` for ``upload``, a
    non-integer ``max_size_mb``, a ``kinds`` that is not a name or a list of names), an unknown kind, a size of zero
    or less and an unknown ``content_encoding`` each raise :class:`InputError` naming the key. The producer reports the kinds
    it does not post (:data:`IMPLEMENTED_ARTIFACT_KINDS`); this function does not log.
    """
    if not raw:
        return TCKDBArtifactConfig()
    if not isinstance(raw, Mapping):
        raise InputError("tckdb.artifacts must be a mapping.")
    upload = parse_flag(raw, "upload", True, where="tckdb.artifacts")
    kinds_raw = raw.get("kinds", DEFAULT_ARTIFACT_KINDS)
    if isinstance(kinds_raw, str):
        kinds_raw = (kinds_raw,)
    if not isinstance(kinds_raw, (list, tuple)) or not all(isinstance(kind, str) for kind in kinds_raw):
        raise InputError(f"tckdb.artifacts.kinds must be a kind name or a list of kind names; got {kinds_raw!r}.")
    kinds = tuple(kinds_raw)
    unknown = [kind for kind in kinds if kind not in VALID_ARTIFACT_KINDS]
    if unknown:
        raise InputError(
            f"tckdb.artifacts.kinds contains unknown kind(s): {unknown}. Valid kinds: {sorted(VALID_ARTIFACT_KINDS)}.")
    size = raw.get("max_size_mb", DEFAULT_ARTIFACT_MAX_SIZE_MB)
    if isinstance(size, float) and size.is_integer():
        size = int(size)
    elif isinstance(size, str) and size.strip().isdigit():
        size = int(size)
    if isinstance(size, bool) or not isinstance(size, int):
        raise InputError(f"tckdb.artifacts.max_size_mb must be an integer; got {raw.get('max_size_mb')!r}.")
    if size <= 0:
        raise InputError(f"tckdb.artifacts.max_size_mb must be > 0; got {size}.")
    encoding = raw.get("content_encoding", DEFAULT_ARTIFACT_CONTENT_ENCODING)
    if not isinstance(encoding, str) or encoding not in client_artifact.CONTENT_ENCODINGS:
        raise InputError(
            f"tckdb.artifacts.content_encoding must be one of {sorted(client_artifact.CONTENT_ENCODINGS)}; "
            f"got {encoding!r}.")
    return TCKDBArtifactConfig(upload=upload, kinds=kinds, max_size_mb=size, content_encoding=encoding)  # type: ignore[arg-type]


def resolve_tckdb_api_key(
    *,
    api_key_env: str = DEFAULT_API_KEY_ENV,
    api_key_file: str | None = None,
    api_key_env_file: str | None = None,
) -> str | None:
    """Resolve the TCKDB API key from env or configured local files.

    Resolution order:

    1. ``api_key_env`` from the current process environment.
    2. ``api_key_file`` — plain text file containing only the raw key.
    3. ``api_key_env_file`` — shell/dotenv-style file containing a
       ``<api_key_env>=...`` assignment. Parsed, never executed.

    Args:
        api_key_env: Name of the env var to consult (default
            ``TCKDB_API_KEY``). Also used as the variable name to look
            for inside ``api_key_env_file``.
        api_key_file: Optional path to a plain text file whose entire
            (whitespace-stripped) contents are the API key.
        api_key_env_file: Optional path to a small dotenv-style file.

    Returns:
        The resolved API key (whitespace-stripped), or ``None`` when no
        source is configured / set.

    Raises:
        InputError: A file path is configured but missing, unreadable,
            empty, or doesn't define the variable.
    """
    env_key = os.environ.get(api_key_env)
    if env_key:
        return env_key.strip()

    if api_key_file:
        path = Path(api_key_file).expanduser()
        if not path.is_file():
            raise InputError(f"tckdb.api_key_file does not exist: {path}")
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(
                f"tckdb.api_key_file is not readable ({path}): {exc}"
            ) from exc
        key = content.strip()
        if not key:
            raise InputError(f"tckdb.api_key_file is empty: {path}")
        return key

    if api_key_env_file:
        path = Path(api_key_env_file).expanduser()
        if not path.is_file():
            raise InputError(f"tckdb.api_key_env_file does not exist: {path}")
        try:
            key = _read_tckdb_api_key_from_env_file(path, api_key_env)
        except OSError as exc:
            raise InputError(
                f"tckdb.api_key_env_file is not readable ({path}): {exc}"
            ) from exc
        if not key:
            raise InputError(
                f"tckdb.api_key_env_file does not define {api_key_env}: {path}"
            )
        return key

    return None


def _read_tckdb_api_key_from_env_file(path: Path, var_name: str) -> str | None:
    """Read ``var_name`` from a small shell/dotenv-style env file.

    Recognized assignment shapes (per :func:`shlex.split` in POSIX mode):

    - ``KEY=abc``
    - ``KEY='abc'``
    - ``KEY="abc"``
    - ``export KEY=...``

    Blank lines and ``#``-prefixed comments are ignored. Other variables
    are skipped. The file is parsed as text — never executed — and POSIX
    ``shlex`` mode does not perform ``$VAR`` interpolation.

    Returns the first matching value found, or ``None`` if the variable
    is not assigned (or its value is empty / unparseable).
    """
    prefix = f"{var_name}="
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if not line.startswith(prefix):
            continue
        value = line[len(prefix):].strip()
        if not value:
            return None
        try:
            tokens = shlex.split(value, posix=True)
        except ValueError:
            return None
        if tokens:
            return tokens[0].strip()
    return None
