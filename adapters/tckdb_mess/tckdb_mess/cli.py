"""``tckdb-mess-upload``: build and upload the barrierless rate of one MESS deposit map.

Usage::

    tckdb-mess-upload deposit.yml --config tckdb.yml
    tckdb-mess-upload deposit.yml --offline
    tckdb-mess-upload deposit.yml --config tckdb.yml --strict
    tckdb-mess-upload deposit.yml --base-url http://localhost:8000/api/v1 --api-key-file ~/.tckdb/key

The command reads the deposit map and every file it names, runs the checks, builds the computed-reaction request and
uploads it (the logs that do not travel in the bundle are posted to their calculations after it). ``--offline`` writes
the payload, the sidecar and the artifact plan and contacts nothing.

Payloads land in ``<payload_dir>/computed_reaction/`` (``tckdb_payloads`` under the deposit map's directory unless the
configuration or ``--payload-dir`` says otherwise).

Exit codes: 0 when the request was uploaded or, offline, written; 1 when the deposit was refused (the refusal
sidecar is written, nothing is posted), the upload failed, or strict mode raised; 2 for a command-line or input
error (a file that does not exist, an invalid configuration, an API key that cannot be read).

A calculation log that could not be attached after the bundle was uploaded does not change the exit code in a lax run
(0, as the ARC command does: the bundle is deposited and the sidecar records each file not attached); each one is
named on stderr with the sidecar's path. With ``--strict`` the upload step raises after the bundle, and the command
exits 1 with a message that says the bundle was uploaded.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tckdb_core.config import TCKDBConfig
from tckdb_core.outcomes import UploadOutcome

from .config import load_tckdb_block, parse_tckdb_config
from .errors import MessReadError
from .uploader import TCKDBMessUploader

__all__ = ["main", "parse_args"]

_PROG = "tckdb-mess-upload"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the command line. ``argv=None`` reads ``sys.argv``."""
    parser = argparse.ArgumentParser(
        prog=_PROG,
        description=("Build the barrierless rate of one MESS deposit map as a TCKDB computed-reaction request and "
                     "upload it (reads the files the map names; nothing is re-run)."))
    parser.add_argument("deposit", metavar="deposit.yml", help="Path to the deposit map.")
    parser.add_argument("--config", default=None, metavar="PATH",
                        help="A YAML file with a tckdb: block (base_url, api key settings, payload_dir, artifacts, "
                             "rights, strict, ...). The options below override it.")
    parser.add_argument("--offline", action="store_true",
                        help="Force upload=false: write the payload, the sidecar and the artifact plan to disk and "
                             "make no network call. Useful for previewing what would be uploaded.")
    parser.add_argument("--strict", action="store_true",
                        help="Raise (exit 1) where the core's strict mode does: a request TCKDB refuses, a payload "
                             "that fails the shipped contract before the POST, a file that could not be attached.")
    parser.add_argument("--base-url", default=None, help="The TCKDB API base URL (overrides tckdb.base_url).")
    parser.add_argument("--api-key-env", default=None, metavar="NAME",
                        help="Name of the environment variable that holds the API key (default TCKDB_API_KEY).")
    parser.add_argument("--api-key-file", default=None, metavar="PATH",
                        help="A file that holds only the API key (used when the variable is unset).")
    parser.add_argument("--api-key-env-file", default=None, metavar="PATH",
                        help="A dotenv-style file with a TCKDB_API_KEY assignment (parsed, never executed).")
    parser.add_argument("--payload-dir", default=None, metavar="DIR",
                        help="Where payloads and sidecars are written (relative to the deposit map's directory).")
    parser.add_argument("--project-label", default=None, help="A label baked into the idempotency key.")
    return parser.parse_args(argv)


def _build_config(args: argparse.Namespace) -> TCKDBConfig:
    """The configuration of the command: the ``--config`` block, then the options. Raises ``ValueError`` (or ``OSError``)."""
    block: dict[str, Any] = {}
    if args.config is not None:
        loaded = load_tckdb_block(args.config)
        if loaded is None:
            raise ValueError(f"{args.config} has no tckdb block.")
        block = dict(loaded)
        if not block.get("enabled", True):
            raise ValueError(f"tckdb.enabled is false in {args.config}.")
    block["enabled"] = True
    for key, value in (("base_url", args.base_url), ("api_key_env", args.api_key_env),
                       ("api_key_file", args.api_key_file), ("api_key_env_file", args.api_key_env_file),
                       ("payload_dir", args.payload_dir), ("project_label", args.project_label)):
        if value is not None:
            block[key] = value
    if args.offline:
        block["upload"] = False
    if args.strict:
        block["strict"] = True
    config = parse_tckdb_config(block, require_base_url=block.get("upload", True) is not False)
    assert config is not None  # enabled is set above
    if config.upload:  # an unreadable key file is an input error, found before anything is written
        config.resolve_api_key()
    return config


def main(argv: list[str] | None = None, *,
         uploader_factory: Callable[[TCKDBConfig, str], Any] | None = None) -> int:
    """CLI entry point; returns the exit code.

    ``uploader_factory(config, project_directory)`` is a test seam: it returns an object with
    ``submit_barrierless``. By default the command builds a :class:`~tckdb_mess.uploader.TCKDBMessUploader`.
    """
    args = parse_args(argv)
    deposit_path = os.path.abspath(args.deposit)
    if not os.path.isfile(deposit_path):
        print(f"error: deposit map not found: {args.deposit}", file=sys.stderr)
        return 2
    try:
        config = _build_config(args)
    except (ValueError, OSError) as exc:
        print(f"error: invalid tckdb config: {' '.join(str(exc).split())}", file=sys.stderr)
        return 2

    project_directory = os.path.dirname(deposit_path)
    print(f"TCKDB CLI: deposit={deposit_path}")
    print(f"TCKDB CLI: base_url={config.base_url}  upload={config.upload}  strict={config.strict}")

    deposit = Path(deposit_path)
    uploader = (uploader_factory(config, project_directory) if uploader_factory is not None
                else TCKDBMessUploader(config, project_directory=project_directory))
    try:
        outcome: UploadOutcome | None = uploader.submit_barrierless(deposit)
    except MessReadError as exc:
        print(f"error: deposit refused, nothing was posted: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # strict mode raises the core's error; an unreadable key file is a ValueError
        message = f"error: {type(exc).__name__}: {' '.join(str(exc).split())}"
        sidecar = _sidecar_document(getattr(uploader, "sidecar_path", None), deposit)
        if sidecar is not None and sidecar[1].get("status") == "uploaded":
            # Strict mode raises after the bundle is in TCKDB, once the logs were tried: say what stands.
            print(f"{message}\nerror: the bundle WAS uploaded (the sidecar's status is uploaded); the error came "
                  f"after it, from the files posted to its calculations. Sidecar: {sidecar[0]}", file=sys.stderr)
            _print_not_attached(sidecar)
        else:
            print(message, file=sys.stderr)
        return 1
    if outcome is None:  # the config is disabled; _build_config never returns one
        print("error: the tckdb configuration is disabled.", file=sys.stderr)
        return 2
    print(f"TCKDB CLI: status={outcome.status}  payload={outcome.payload_path}  sidecar={outcome.sidecar_path}")
    print(f"TCKDB CLI: idempotency_key={outcome.idempotency_key}  warnings={len(outcome.warnings)}")
    for item in outcome.artifact_outcomes:
        print(f"TCKDB CLI: artifact {item.kind}: {item.status}")
    if outcome.status == "failed":
        print(f"error: the upload failed: {outcome.error}", file=sys.stderr)
        return 1
    if outcome.sidecar_path is not None and any(item.status == "failed" for item in outcome.artifact_outcomes):
        count = _print_not_attached(_sidecar_document(lambda _d: outcome.sidecar_path, deposit))
        print(f"warning: the bundle was uploaded; {count or 'some'} calculation log(s) were not attached. The sidecar "
              f"records each: {outcome.sidecar_path}", file=sys.stderr)
    return 0


def _sidecar_document(locate: Any, deposit: Path) -> tuple[Path, dict[str, Any]] | None:
    """The sidecar's path and content, or ``None`` when it cannot be found or read."""
    if locate is None:
        return None
    try:
        path = Path(locate(deposit))
        return path, json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def _print_not_attached(sidecar: tuple[Path, dict[str, Any]] | None) -> int:
    """One stderr line for each file the sidecar records as not attached; returns how many."""
    if sidecar is None:
        return 0
    path, document = sidecar
    count = 0
    for finding in document.get("warnings") or []:
        context = finding.get("context") or {}
        if context.get("action") != "artifact_not_attached":
            continue
        count += 1
        print(f"warning: not attached: {context.get('kind')} {context.get('filename')} of calculation "
              f"{context.get('calculation_key')} ({context.get('status')}): {context.get('error')}", file=sys.stderr)
    return count


if __name__ == "__main__":
    sys.exit(main())
