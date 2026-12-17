"""The upload step of a barrierless MESS rate: :class:`TCKDBMessUploader`.

One deposit map is one barrier is one ``ComputedReactionUploadRequest``. :meth:`TCKDBMessUploader.submit_barrierless`
follows the submit sequence every route of the core follows: it loads the map, builds the request with
:func:`tckdb_mess.bundle.build_barrierless_request` (which runs the deposit checks and refuses on a failed one), runs the
pre-checks on the finished payload, and hands it to ``_write_and_upload``. That attaches ``config.rights``, builds the
idempotency key from the finished payload in the ``mess`` namespace, writes the payload and its sidecar (the sidecar
carries the bundle's findings, in the sidecar warning shape), and then skips (``config.upload`` false) or posts. The
calculation logs that do not travel inside the bundle are posted to their calculations afterwards by the core's
artifact plan machinery.

Three files are written beside each other under ``<payload_dir>/computed_reaction/``, named after the deposit map
(``deposit.yml`` gives ``deposit``)::

    deposit.payload.json          the request, as it is posted
    deposit.meta.json             the core's sidecar: status, response, the bundle's warnings
    deposit.artifact_plan.json    the logs posted after the bundle, and what the checks decided (barrier, method, codes)

The ``artifacts`` settings apply to every Gaussian log, inline or planned: the builder is given a gate that applies
``artifacts.upload``, ``kinds`` and the core's disk and ``max_size_mb`` checks (``_artifact_gate``).

A deposit that is refused (by the checks, by the builder, by a pre-check or because the idempotency key cannot be built)
writes ``deposit.refused.meta.json`` instead of a payload and a plan; it carries every refusal and every finding the checks reported, and the first refusal is raised as a
:class:`~tckdb_mess.errors.MessReadError`. Nothing is posted for it. A payload written later for the map removes the
refusal file.

Strict mode is the core's (:class:`~tckdb_core.config.TCKDBConfig` ``strict``): a request TCKDB refuses, a payload that
fails the shipped contract before the POST, or a file that could not be attached raises; otherwise the failure is
recorded in the sidecar and the outcome's status is ``failed``. The adapter's own findings never become refusals in
strict mode: a deposit the checks accept is built with them as warnings.

A ``variational_tst_scan`` deposit needs a TCKDB server at 0.231.0 or later, and its upload waits for the depositor's
own judgement on the extra path-point conformers TCKDB lists (see the README); no code gate stops it.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tckdb_core.config import TCKDBConfig, artifact_kind_enabled
from tckdb_core.constants import COMPUTED_REACTION_ENDPOINT, COMPUTED_REACTION_KIND
from tckdb_core.artifact_signature import inline_output_log_findings
from tckdb_core.outcomes import UploadOutcome
from tckdb_core.payload_writer import PayloadWriter, WrittenPayload, utcnow_iso
from tckdb_core.rules import geometry_anchor_refusals, undeclarable_input_geometries
from tckdb_core.uploader import TCKDBUploaderBase

from . import bundle as _bundle
from .checks import CheckReport, check_deposit_files
from .deposit import Deposit, load_deposit
from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E

__all__ = ["PLAN_SUFFIX", "REFUSED_SUFFIX", "TCKDBMessUploader", "deposit_label"]

#: The suffix of the file that records the artifact plan, in place of the payload's ``.payload.json``.
PLAN_SUFFIX = ".artifact_plan.json"
#: The suffix of the file a refused deposit writes, in place of the payload's and the sidecar's.
REFUSED_SUFFIX = ".refused.meta.json"

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def deposit_label(source: str | Path) -> str:
    """The file label of a deposit's payload, sidecar and plan: the map's file name without its extension, reduced to
    ``[A-Za-z0-9._-]`` (the form the core's writer gives a label, so the three files and the label agree)."""
    return (_SAFE.sub("-", Path(source).stem).strip("-.") or "unlabeled")[:120]


class _MessPayloadWriter(PayloadWriter):
    """The core's writer, which also removes the refusal sidecar of the same map once a payload is written for it: a
    refusal that was true of an earlier run must not sit beside the payload of a later one."""

    def write(self, **kwargs: Any) -> WrittenPayload:
        written = super().write(**kwargs)
        stem = written.payload_path.name.removesuffix(self.PAYLOAD_SUFFIX)
        written.payload_path.with_name(f"{stem}{REFUSED_SUFFIX}").unlink(missing_ok=True)
        return written


class TCKDBMessUploader(TCKDBUploaderBase):
    """Posts the barrierless rate of one deposit map to ``/uploads/computed-reaction``.

    ``config`` is a :class:`~tckdb_core.config.TCKDBConfig` (``tckdb_mess.config.parse_tckdb_config`` reads one from a
    YAML block); ``project_directory`` is what a relative ``payload_dir`` is resolved against (the CLI passes the
    deposit map's directory). Tests pass ``client_factory`` (``tckdb_core.testing.stubs``) so nothing touches a network.
    """

    PRODUCER_TAG = "tckdb_mess"
    PRODUCER_NAME = "tckdb-mess"
    IDEMPOTENCY_NAMESPACE = "mess"
    LOGGER_NAME = "tckdb_mess"

    def __init__(self, config: TCKDBConfig, *, project_directory: str | Path | None = None, client_factory=None):
        super().__init__(config, project_directory=project_directory, client_factory=client_factory)
        self._writer = _MessPayloadWriter(self._writer.root)

    def sidecar_path(self, deposit: Deposit | str | Path) -> Path:
        """Where the sidecar of a deposit map is written (it exists once the payload is written)."""
        source = deposit.source if isinstance(deposit, Deposit) else deposit
        return (self._writer.root / PayloadWriter.COMPUTED_REACTION_SUBDIR
                / f"{deposit_label(source)}{PayloadWriter.SIDECAR_SUFFIX}")

    def _artifact_gate(self):
        """The builder's rule for attaching a log: ``artifacts.upload`` is on, ``artifacts.kinds`` asks for the kind, and
        the core finds the file on disk and under ``artifacts.max_size_mb`` (it reports ``artifact_file_missing`` and
        ``artifact_over_size_cap`` into the bundle's findings, once per file). A log that fails is attached nowhere,
        inline or after the bundle."""
        settings = self._config.artifacts
        decided: dict[tuple[Path, str], bool] = {}

        def gate(path: Path, *, kind: str, calc_role: str, label: str, warnings: list[dict[str, Any]]) -> bool:
            if not settings.upload or not artifact_kind_enabled(settings.kinds, kind):
                return False
            if (path, kind) not in decided:
                decided[(path, kind)] = self._resolve_artifact_file(
                    path, calc_role=calc_role, kind=kind, label=label, warnings=warnings) is not None
            return decided[(path, kind)]

        return gate

    def submit_barrierless(self, deposit: Deposit | str | Path) -> UploadOutcome | None:
        """Build, write and (when ``config.upload``) post the computed-reaction bundle of one deposit.

        ``deposit`` is a map path or a loaded :class:`~tckdb_mess.deposit.Deposit`. Returns ``None`` when the config is
        disabled. A deposit that is refused writes the refusal sidecar and raises its first refusal as
        :class:`~tckdb_mess.errors.MessReadError`, in strict mode or not. Otherwise the outcome is the core's:
        ``skipped`` (offline), ``uploaded`` or ``failed``; strict mode raises where the core does.
        """
        if not self._config.enabled:
            return None
        source = deposit.source if isinstance(deposit, Deposit) else Path(deposit)
        label = deposit_label(source)
        try:
            loaded = deposit if isinstance(deposit, Deposit) else load_deposit(source)
            built = _bundle.build_barrierless_request(
                loaded, content_encoding=self._config.artifacts.content_encoding, artifact_gate=self._artifact_gate())
            self._precheck(built.payload, source)
            payload = built.payload
            reactants, products = payload["reactant_keys"], payload["product_keys"]
            # The key's labels are the MESS names of the two sides and the barrier, so two barriers of one project
            # never share one; the payload hash at its end tells two builds of one barrier apart. It is built before
            # anything is written: a key the core refuses (too long) is a refusal, and leaves no plan file behind.
            self._attach_rights(payload)
            species_label = f"{'-'.join(reactants)}_to_{'-'.join(products)}"
            try:
                self._idempotency_key(
                    payload, kind=COMPUTED_REACTION_KIND, project_label=self._config.project_label,
                    species_label=species_label, conformer_label=str(built.report.barrier or "no-barrier"))
            except ValueError as exc:
                raise MessReadError(E.DEPOSIT_VALUE_INVALID, f"the idempotency key cannot be built: {exc}",
                                    path=str(source)) from exc
        except MessReadError as exc:
            self._write_refusal(label, source, exc, deposit if isinstance(deposit, Deposit) else None)
            raise
        self._write_plan(label, loaded, built)
        return self._write_and_upload(
            payload=payload,
            kind=COMPUTED_REACTION_KIND,
            endpoint=COMPUTED_REACTION_ENDPOINT,
            label=label,
            project_label=self._config.project_label,
            species_label=species_label,
            conformer_label=str(built.report.barrier or "no-barrier"),
            log_name="computed-reaction",
            subdir=PayloadWriter.COMPUTED_REACTION_SUBDIR,
            warnings=built.warnings,
            attach_rights=False,
            artifacts=built.artifact_plan,
            output_doc=None,
        )

    # ------------------------------------------------------------------ pre-checks

    @staticmethod
    def _precheck(payload: Mapping[str, Any], source: str | Path) -> None:
        """TCKDB's rules the shipped schema does not check, run on the finished payload (the builder ran them on its
        way; a payload that fails one here was changed after, and TCKDB would refuse it)."""
        problems = [f"{code}: {detail}" for code, detail in geometry_anchor_refusals(payload, "computed_reaction")]
        problems += [f"calculation_input_geometry_mismatch: {field}"
                     for _calc, field in undeclarable_input_geometries(payload, "computed_reaction")]
        problems += inline_output_log_findings(payload)
        if problems:
            raise MessReadError(E.MODEL_INCONSISTENT, "the payload would be refused by TCKDB: " + "; ".join(problems),
                                path=str(source))

    # ------------------------------------------------------------------ files beside the payload

    def _bucket(self) -> Path:
        directory = self._writer.root / PayloadWriter.COMPUTED_REACTION_SUBDIR
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        """Write ``data`` as JSON through a temporary file, so a crash never leaves half a file."""
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, sort_keys=True, default=str)
                stream.write("\n")
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _write_plan(self, label: str, deposit: Deposit, built: _bundle.BarrierlessBundle) -> Path:
        """Record the artifact plan: the logs that are posted to the bundle's calculations once it is accepted (the
        payload does not depend on them), and what the checks decided. Written before the payload, so it exists
        whatever happens to the upload; offline it is the whole account of what an upload would post after the bundle.
        """
        items = [
            {"calculation_key": item.calculation_key, "label": item.label, "kind": item.kind, "path": str(item.path),
             "filename": item.path.name}
            for item in built.artifact_plan]
        document = {
            "deposit": str(deposit.source), "barrier": built.report.barrier, "method": built.method,
            "finding_codes": list(built.report.finding_codes), "warning_codes": [w["code"] for w in built.warnings],
            "content_encoding": self._config.artifacts.content_encoding,
            "artifacts_upload": self._config.artifacts.upload, "artifact_kinds": list(self._config.artifacts.kinds),
            "artifacts": items}
        path = self._bucket() / f"{label}{PLAN_SUFFIX}"
        self._write_json(path, document)
        return path

    def _write_refusal(self, label: str, source: str | Path, error: MessReadError, deposit: Deposit | None) -> Path:
        """Record a refused deposit: the refusal that was raised, every refusal and finding of the checks (best effort:
        a file the readers cannot read leaves only the error), and no payload."""
        report: CheckReport | None = None
        try:
            loaded = deposit if deposit is not None else load_deposit(source)
            report = check_deposit_files(loaded)
        except MessReadError:
            report = None
        document: dict[str, Any] = {
            "status": "refused", "payload_kind": COMPUTED_REACTION_KIND, "endpoint": COMPUTED_REACTION_ENDPOINT,
            "deposit": str(source), "created_at": utcnow_iso(), "error_code": str(error.code),
            "error": str(error),
            "refusals": [{"code": str(r.code), "message": r.message, "where": r.field, "context": dict(r.context)}
                         for r in (report.refusals if report is not None else ())],
            "warnings": [dict(w) for w in self._finding_dicts(report)]}
        if report is not None:
            document.update(barrier=report.barrier, method=report.method)
        path = self._bucket() / f"{label}{REFUSED_SUFFIX}"
        self._write_json(path, document)
        self._log.error("TCKDB deposit refused, nothing posted: %s (written to %s)", error, path)
        return path

    def _finding_dicts(self, report: CheckReport | None) -> Sequence[Mapping[str, Any]]:
        if report is None:
            return ()
        return [finding.to_dict(self.PRODUCER_TAG) for finding in report.findings]
