"""The native log of a job ARC handed over in an ``output.yml``, and the file kinds of its artifacts.

ARC runs some programs (PySCF, ASE, TorchANI) in its own process and writes an ``output.yml`` for each job; for PySCF it
sits beside PySCF's own ``pyscf.log``. The ``<job>_log`` fields of the project ``output.yml`` point at that per-job
``output.yml``, never at the ``pyscf.log``. Output 1.4 (ARC PR #1059) states the native log
(``arc/output.py`` ``_get_ess_native_logs``, ``_get_conformer_ess``; ``arc/parser/adapters/yaml.py`` ``parse_native_log``):

* ``ess_software.<job>`` is the program the per-job file names (``pyscf``; a file that names none, ASE's and
  TorchANI's, stays ``yaml``). Before 1.4 it was ``yaml`` for all of them; the 1.3 to 1.4 upgrader (``output_upgrade``)
  rewrites it from the per-job files, so the adapter does not infer a program from a level;
* ``ess_native_logs.<job>`` is the run-relative path of that job's ``pyscf.log``, and only of a log that is a
  hand-over file naming a native log beside it (ARC's ``parse_native_log`` accepts nothing else). A Gaussian, ORCA,
  Q-Chem or Molpro job, whose log is the program's own, has no entry; the whole mapping is null when no job has one;
* ``conformer_ess_native_log`` is the same, one entry per conformer, with ``null`` where there is none.

What is sent: a ``<job>_log`` that is a hand-over ``output.yml`` (``.yml`` or ``.yaml``), whatever the program, goes
up as an ``ancillary`` artifact and never as the ``output_log`` (TCKDB's ``output_log`` kind takes ``.log``, ``.out``
and ``.orca`` names only, parses nothing ancillary, and the energies in that file are kJ/mol). The native log, where
ARC records one beside that file, is the calculation's ``output_log``. A calculation with a hand-over file and no
native log gets no ``output_log``; the finding ``native_program_log_not_recorded`` says so, and nothing in the payload
does. The input deck ARC records for such a job is a ``.yml`` file too (``input.yml``), which TCKDB's ``input`` kind
(``.gjf``, ``.in``) does not take: it is sent as ``ancillary`` as well.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any

PYSCF = "pyscf"

#: The file kinds ARC's hand-over file can have; any other file a job's log field names is the program's own log.
_HANDOVER_SUFFIXES = frozenset({".yml", ".yaml"})


def is_pyscf(program: Any) -> bool:
    """Whether a program name, as sent, is PySCF."""
    return "".join(ch for ch in str(program or "").lower() if ch not in "-_ ") == PYSCF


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
    """The ``(kind, path)`` files of a calculation after hand-over files are sorted out.

    ``handover`` is whether a recorded log was a hand-over ``output.yml`` (there is something to say about the native
    log only then); ``native_log`` is whether the native log is among ``sources`` as the ``output_log``; ``elsewhere``
    is the native log ARC names for the job when it was not used because it is not beside the hand-over file (it
    belongs to another stage of the job, such as the fine optimization after a coarse one).
    """

    sources: list[tuple[str, str]] = field(default_factory=list)
    handover: bool = False
    native_log: bool = False
    elsewhere: str | None = None

    @property
    def native_log_missing(self) -> bool:
        return self.handover and not self.native_log


def beside(native_log: str, handover_file: str) -> bool:
    """Whether a native log sits in the folder of the hand-over file it belongs to (ARC accepts no other)."""
    return PurePath(native_log).parent == PurePath(handover_file).parent


def route_files(sources: Sequence[tuple[str, str]], native_log: str | None) -> RoutedFiles:
    """Sort a calculation's recorded files: a hand-over file is ``ancillary``, the native log beside it the ``output_log``.

    ``sources`` are the ``(kind, recorded path)`` pairs the record names for the calculation. A file that is not a
    hand-over file keeps its kind. The native log goes where the first hand-over file it sits beside was, once; ARC
    records one native log per job type, so a stage of the job that ran in another folder (a coarse optimization)
    does not take the fine stage's.
    """
    routed: list[tuple[str, str]] = []
    handover = False
    native_placed = False
    elsewhere = None
    for kind, path in sources:
        if kind == "output_log" and is_handover_file(path):
            handover = True
            if native_log and not native_placed:
                if beside(native_log, path):
                    routed.append(("output_log", native_log))
                    native_placed = True
                else:
                    elsewhere = native_log
            routed.append(("ancillary", path))
        elif kind == "input" and is_handover_file(path):
            # ARC records a PySCF or ASE job's input.yml as its input deck; TCKDB's ``input`` kind takes .gjf and
            # .in names only, so the file goes up as ancillary, posted after the bundle like the hand-over log.
            routed.append(("ancillary", path))
        else:
            routed.append((kind, path))
    return RoutedFiles(routed, handover, native_placed, None if native_placed else elsewhere)


__all__ = [
    "PYSCF", "RoutedFiles", "beside", "is_handover_file", "is_pyscf", "native_log_of_conformer", "native_log_of_job",
    "route_files",
]
