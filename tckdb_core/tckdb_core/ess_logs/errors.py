"""The one exception the ESS log readers raise, and its codes."""

from __future__ import annotations

from tckdb_core.warning_codes import CodedEnum


class EssLogReadCode(CodedEnum):
    """Why a reader refused a log. These are read errors, not warnings: a reader emits no warnings."""

    FILE_UNREADABLE = (
        "ess_log_file_unreadable",
        "The log cannot be read: the path does not exist or is not a file.",
    )
    NOT_A_GAUSSIAN_LOG = (
        "not_a_gaussian_log",
        "The text carries none of the banner lines a Gaussian log starts with (the 'Entering Gaussian System' "
        "line, the 'This is part of the Gaussian(R) NN program' line, or the 'Gaussian NN:' version line).",
    )
    NO_NORMAL_TERMINATION = (
        "no_normal_termination",
        "The caller asked for a log that ended normally and a job step of the log has no 'Normal termination of "
        "Gaussian' line (the run was cut off or failed).",
    )
    LOG_STEPS_AT_DIFFERENT_LEVELS = (
        "log_steps_at_different_levels",
        "The job steps of the log state different method/basis pairs in their routes (a composite method such as "
        "CBS-QB3, or a --Link1-- job that changes the level), so a value read from the log would not belong to one "
        "level. A step whose route states no method/basis is taken to run at the others' level.",
    )
    GEOMETRY_NOT_FOUND = (
        "geometry_not_found",
        "The caller asked for a geometry and the log holds no Standard orientation or Input orientation block.",
    )
    GEOMETRY_MALFORMED = (
        "geometry_malformed",
        "An orientation block the geometry would be read from is cut short, has a row that is not an atom line, or "
        "names an atomic number that is not an element.",
    )


class EssLogReadError(ValueError):
    """A log is not the program's, is cut short where the caller needs it whole, or cannot be read.

    ``code`` is an :class:`EssLogReadCode`, ``source`` the path the log was read from (``<string>`` for text),
    ``line`` the 1-based line or ``None`` when the fault is the whole log. The text is ``[code] source:line:
    detail``, ASCII only.
    """

    def __init__(self, code: EssLogReadCode, detail: str, *, source: str, line: int | None = None):
        self.code = code
        self.detail = detail
        self.source = source
        self.line = line
        where = source if line is None else f"{source}:{line}"
        super().__init__(f"[{code}] {where}: {detail}")
