"""PySCF provenance: the program a job is sent as, its own log, and the file ARC hands its results over in.

ARC runs PySCF in its own process and writes an ``output.yml`` for each job, beside the ``pyscf.log`` PySCF wrote.
The ``<job>_log`` fields of ``output.yml`` point at that per-job ``output.yml``, never at the ``pyscf.log``. Output
1.4 (ARC PR #1059) states what is needed to tell them apart (``arc/output.py`` ``_get_ess_native_logs``,
``_get_conformer_ess``; ``arc/parser/adapters/yaml.py`` ``parse_native_log``):

* ``ess_software.<job>`` is ``pyscf`` (before 1.4 it was ``yaml``, the parser of the hand-over file; a hand-over file
  that names no program, as the ASE and TorchANI ones do not, stays ``yaml``);
* ``ess_native_logs.<job>`` is the run-relative path of that job's ``pyscf.log``. ARC fills it only for a log that is
  a hand-over file naming a native log, so a Gaussian, ORCA, Q-Chem or Molpro job, whose log is the program's own,
  has no entry (the whole mapping is null when no job has one) and nothing here applies to it;
* ``conformer_ess_native_log`` is the same, one entry per conformer, with ``null`` where there is none.

What is sent for a PySCF calculation: the program ``pyscf`` (with the version ``ess_versions`` states), the native log
as its ``output_log`` and the hand-over ``output.yml`` as an ``ancillary`` artifact. The ``output.yml`` is never the
``output_log``: TCKDB parses nothing ancillary, and the energies in that file are kJ/mol. A PySCF calculation with no
native log (a null entry, or any document older than 1.4) gets no ``output_log``; the finding
``native_program_log_not_recorded`` says so, and nothing in the payload does.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any

from tckdb_arc.provenance import _is_output_schema_1_4_or_later
from tckdb_arc.spin_treatment import header_software, program_key

PYSCF = "pyscf"

#: The file kinds ARC's hand-over file can have; any other file a job's log field names is the program's own log.
_HANDOVER_SUFFIXES = frozenset({".yml", ".yaml"})


def sent_program(
    output_doc: Mapping[str, Any] | None, program: Any, level: Mapping[str, Any] | None, ess_job_key: str,
) -> Any:
    """The program name a calculation is sent with: ``program``, or ``pyscf`` for a PySCF job a pre-1.4 document calls ``yaml``.

    Before output 1.4, ARC recorded ``yaml`` as the program of a PySCF job. It is read as PySCF only where the
    level the job ran at names PySCF (the level's own ``software``, else the header level's: the rule the
    ``spin_treatment`` decision already uses). A 1.4 document states the program, so a ``yaml`` in it (ASE,
    TorchANI) stays ``yaml``.
    """
    if program_key(program) != "yaml" or _is_output_schema_1_4_or_later(output_doc or {}):
        return program
    named = (level.get("software") if isinstance(level, Mapping) else None, header_software(output_doc, ess_job_key))
    for name in named:
        if name and program_key(name) != "yaml":
            return PYSCF if program_key(name) == PYSCF else program
    return program


def is_pyscf(program: Any) -> bool:
    """Whether a program name, as sent, is PySCF."""
    return program_key(program) == PYSCF


def native_log_of_job(record: Mapping[str, Any], software_key: str) -> str | None:
    """The run-relative path of the native log ARC records for the job ``software_key`` (``opt``, ``freq``, ``sp``, ...), else ``None``."""
    logs = record.get("ess_native_logs")
    value = logs.get(software_key) if isinstance(logs, Mapping) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def native_log_of_conformer(record: Mapping[str, Any], index: int) -> str | None:
    """The native log of conformer ``index``'s optimization (``conformer_ess_native_log``), else ``None``.

    The list is read only when it is index-aligned with ``conformers``.
    """
    logs = record.get("conformer_ess_native_log")
    conformers = record.get("conformers")
    if (not isinstance(logs, list) or not isinstance(conformers, (list, tuple)) or len(logs) != len(conformers)
            or not 0 <= index < len(logs)):
        return None
    value = logs[index]
    return value.strip() if isinstance(value, str) and value.strip() else None


def is_handover_file(path: Any) -> bool:
    """Whether a log path names the ``output.yml`` ARC wrote to hand a job's results over in."""
    return isinstance(path, str) and PurePath(path).suffix.lower() in _HANDOVER_SUFFIXES


@dataclass(frozen=True)
class RoutedFiles:
    """The ``(kind, path)`` files of a PySCF calculation, and whether a native log was among them.

    ``handover`` is whether the job's recorded log was a hand-over ``output.yml`` (there is something to say
    about the native log only then); ``native_log`` is whether it is among ``sources`` as the ``output_log``.
    """

    sources: list[tuple[str, str]] = field(default_factory=list)
    handover: bool = False
    native_log: bool = False

    @property
    def native_log_missing(self) -> bool:
        return self.handover and not self.native_log


def route_files(sources: Sequence[tuple[str, str]], native_log: str | None) -> RoutedFiles:
    """Sort a PySCF calculation's recorded files: the native log is the ``output_log``, the hand-over file is ``ancillary``.

    ``sources`` are the ``(kind, recorded path)`` pairs the record names for the calculation, in which the
    ``output_log`` is ARC's hand-over ``output.yml``. A file that is not a hand-over file keeps its kind. The
    native log goes where the first hand-over file was, once.
    """
    routed: list[tuple[str, str]] = []
    handover = False
    native_placed = False
    for kind, path in sources:
        if kind == "output_log" and is_handover_file(path):
            handover = True
            if native_log and not native_placed:
                routed.append(("output_log", native_log))
                native_placed = True
            routed.append(("ancillary", path))
        else:
            routed.append((kind, path))
    return RoutedFiles(routed, handover, native_placed)


__all__ = [
    "PYSCF", "RoutedFiles", "is_handover_file", "is_pyscf", "native_log_of_conformer", "native_log_of_job",
    "route_files", "sent_program",
]
