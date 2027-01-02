"""Command line that works out which ARC commit ran each job of a finished ARC run.

Usage::

    tckdb-arc-label-commits /path/to/run [--source /path/to/earlier/run ...] [--document PATH] [--write]

For an ``output.yml`` whose writer did not state ``job_arc_releases``. Each ARC session logs when it started, the
commit it ran and every job it ran (``arc.log``, and ``log_and_restart_archive/arc.old.*.log`` of the sessions before
a restart), and ARC writes a job's ``submit.sh`` or input file when it makes the job. A job gets the release of the
session whose log lists it, when that is one release, the time of the job lies in that session, and no session of
another release covers that time. Everything else stays unknown, with the reason printed. Nothing is labelled when the
file times and the times in the logs disagree, because the folder was copied without its times or ``TZ`` is wrong.

The table is printed and nothing is written, unless ``--write`` is given: then a copy of the document with the releases
found is written beside it, as ``<name>_arc_commits.yml``. No existing file is replaced.

Times in ARC's logs are local times of the machine ARC ran on, with no zone. On a machine in another zone, set ``TZ``.
"""

import argparse
import os
import re
import sys
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tckdb_arc._vendor import read_yaml_file

ARCHIVE = "log_and_restart_archive"
JOB_LOG_KEYS = ("opt_log", "coarse_opt_log", "freq_log", "sp_log", "composite_log", "neb_log", "gsm_log")
#: What ARC writes when it makes a job, the submit script first (``submit_filenames``, ``input_filenames`` of ARC's settings).
JOB_FILES = ("submit.sh", "submit.sl", "submit.sub", "input.gjf", "input.in", "input.yml", "input.sh", "ZMAT")
HEADER_LINES = 60
#: How much later than its last logged time ARC may have written a log (it reports the TCKDB upload after that line).
LOG_SLACK = 600
#: How much earlier than the logged run times say a later job may have been made.
RUN_TIME_SLACK = 60
TIME_FORMAT = "%a %b %d %H:%M:%S %Y"

_START = re.compile(r"^ARC execution initiated on (.+?)\s*$")
_END = re.compile(r"^ARC execution terminated on (.+?)\s*$")
_VERSION = re.compile(r"^#\s+Version:\s+(\S+)")
_HEAD = re.compile(r"^\s*([0-9a-f]{40})\s*$")
_RUNNING = re.compile(r"^Running (?:local )?(?:incore|queue) job (?:on \S+ )?(\S+) (?:.* )?using \S+ for (.+?)\s*$")
_ENDING = re.compile(r"^\s*Ending job (\S+) for (.+) \(run time: (?:(\d+) days?, )?(\d+):(\d\d):(\d\d)")
_STAMP = re.compile(r"\.old\.(\d{6}_[A-Za-z]{3}\d{2}_\d{4})\.")


class LabelError(Exception):
    """The run folder cannot be read, or the result cannot be written."""


@dataclass(frozen=True)
class Session:
    """One ARC execution: when it ran, which ARC it was, and the lines of its log.

    Times are ``(earliest, latest)`` epoch seconds: the two differ when the logged local time occurred twice, as the
    clock was set back. ``end`` is ``None`` for a killed session, whose log states none. ``limit`` is then the last
    moment it can have run: the start of the next session, or the time its log was last written.
    """

    start: tuple[float, float]
    end: tuple[float, float] | None
    limit: float
    version: str | None
    commit: str | None
    log: Path
    lines: tuple[str, ...]

    @property
    def release(self) -> tuple[str | None, str | None]:
        return self.version, self.commit

    def lists(self, label: str, job_name: str) -> bool:
        """Whether the log says that this session ran the job of the species."""
        return any(name == job_name and (rest == label or rest.startswith(f"{label} ")) for name, rest in (
            match.groups() for match in map(_RUNNING.match, self.lines) if match))

    def may_cover(self, when: float) -> bool:
        """Whether the session can have been running at the time."""
        return self.start[0] <= when <= (self.end[1] + 1 if self.end else self.limit + 1)

    def covers(self, when: float) -> bool:
        """Whether the session was running at the time, or, for a killed one, whether it can have been."""
        return self.start[1] <= when <= (self.end[0] + 1 if self.end else self.limit + 1)


@dataclass(frozen=True)
class Label:
    """What was found for one job log: its release, or ``None`` with the reason."""

    release: dict[str, str | None] | None
    job_time: float | None
    reason: str


def _epochs(text: str, fmt: str) -> tuple[float, float] | None:
    """The earliest and latest epoch seconds a local time can mean, or ``None`` when it does not have the format."""
    try:
        fields = time.strptime(text, fmt)
        found = [time.mktime((*fields[:8], dst)) for dst in (0, 1)]
    except (ValueError, OverflowError):
        return None
    found = [epoch for epoch in found if time.localtime(epoch)[:6] == fields[:6]]
    return (min(found), max(found)) if found else None


def read_session(log: Path) -> Session | None:
    """The session an ``arc.log`` (or an archived one) records, or ``None`` when its header is not ARC's.

    The end is the log's ``ARC execution terminated on`` line; a killed run has none.
    """
    lines = log.read_text(errors="replace").splitlines()
    started = _START.match(lines[0]) if lines else None
    start = _epochs(started.group(1), TIME_FORMAT) if started else None
    if start is None:
        return None
    header = lines[:HEADER_LINES]
    version = next((match.group(1) for match in map(_VERSION.match, header) if match), None)
    commit = None
    for i, line in enumerate(header[:-1]):
        if line.startswith("The current git HEAD for ARC is:"):
            head = _HEAD.match(header[i + 1])
            commit = head.group(1) if head else None
            break
    ended = next((match for match in map(_END.match, reversed(lines)) if match), None)
    end = _epochs(ended.group(1), TIME_FORMAT) if ended else None
    stamp = _archive_time(log)
    return Session(start=start, end=end, limit=stamp[1] if stamp else log.stat().st_mtime, version=version,
                   commit=commit, log=log, lines=tuple(lines))


def _archive_time(log: Path) -> tuple[float, float] | None:
    """When an archived log was copied, as its name states: the start of the next session."""
    stamp = _STAMP.search(log.name)
    return _epochs(stamp.group(1), "%H%M%S_%b%d_%Y") if stamp else None


def check_log_time(session: Session) -> None:
    """Raise ``LabelError`` when a log's file time disagrees with the last time the log or its name states.

    ARC wrote ``arc.log`` last at its termination line or shortly after, and copied an archived log at the time in
    its name.
    """
    stated = _archive_time(session.log) or session.end
    written = session.log.stat().st_mtime
    earliest = float("-inf") if _archive_time(session.log) else -2
    if stated is None or any(earliest <= written - when <= LOG_SLACK for when in stated):
        return
    raise LabelError(
        f"{session.log} was last written at {_local(written)} but states {_local(stated[1])}. Either the folder was "
        "copied without keeping its file times (copy it with cp -a or rsync -a), or ARC ran in another time zone (set TZ)")


def check_job_times(run: Path, sessions: list[Session]) -> None:
    """Raise ``LabelError`` when jobs were made before a job that the log says had ended first could have ended.

    That is so when a copy gave every file the time of the copy. Jobs that ran more than once are not compared.
    """
    listed = [match.groups() for session in sessions for match in map(_RUNNING.match, session.lines) if match]
    for session in sessions:
        made: dict[tuple[str, str], float] = {}
        ended, last = float("-inf"), ""
        for line in session.lines:
            if match := _RUNNING.match(line):
                name, rest = match.groups()
                label = rest.partition(" ")[0]
                found = [_file_time(run / "calcs" / kind / label / name) for kind in ("Species", "TSs", "TS_guesses")]
                times = [when for when, _ in filter(None, found)]
                if len(times) != 1 or sum(job == name and other.partition(" ")[0] == label for job, other in listed) > 1:
                    continue
                made[(name, label)] = times[0]
                if times[0] < ended - RUN_TIME_SLACK:
                    raise LabelError(
                        f"{session.log} says that {name} of {label} was made after {last} ended, but the files in the "
                        "job folders are closer in time than that job ran. The folder was copied without keeping its "
                        "file times (copy it with cp -a or rsync -a)")
            elif match := _ENDING.match(line):
                name, label, days, hours, minutes, seconds = match.groups()
                if (name, label) in made:
                    ran = ((int(days or 0) * 24 + int(hours)) * 60 + int(minutes)) * 60 + int(seconds)
                    if made[(name, label)] + ran > ended:
                        ended, last = made[(name, label)] + ran, f"{name} of {label}"


def read_sessions(folders: list[Path]) -> list[Session]:
    """The sessions logged in the run folders, in order. Of a log that is in several copies of a run, the longest counts.

    Raises ``LabelError`` for a folder whose logs do not have their original file times.
    """
    found: dict[tuple, Session] = {}
    for folder in folders:
        for log in [folder / "arc.log", *sorted((folder / ARCHIVE).glob("arc.old.*.log"))]:
            session = read_session(log) if log.is_file() else None
            if session is None:
                continue
            check_log_time(session)
            key = (session.start, *session.release)
            if key not in found or len(session.lines) > len(found[key].lines):
                found[key] = session
    return sorted(found.values(), key=lambda session: session.start)


def read_restored_jobs(run: Path) -> dict[str, list[tuple[str, float | None]]]:
    """``{job name: [(species label, submission time), ...]}`` of the jobs that were running at a restart.

    A restart rewrites the submit script and the input of every job it finds running, so the files of these
    jobs carry the time of the restart. Their submission time is the ``initial_time`` the restart file
    recorded (``None`` when it did not). A job that had not been submitted yet is left out: the restarted
    ARC wrote and submitted it.
    """
    restored: dict[str, list[tuple[str, float | None]]] = {}
    for path in sorted((run / ARCHIVE).glob("restart.old.*.yml")):
        content = read_yaml_file(str(path))
        running = content.get("running_jobs") if isinstance(content, Mapping) else None
        for label, jobs in (running.items() if isinstance(running, Mapping) else ()):
            for job in jobs if isinstance(jobs, list) else ():
                if not isinstance(job, Mapping) or not job.get("job_name"):
                    continue
                status = job.get("job_status")
                if job.get("job_id") is None and isinstance(status, list) and status[:1] == ["initializing"]:
                    continue
                restored.setdefault(str(job["job_name"]), []).append(
                    (str(label), _submission_time(job.get("initial_time"))))
    return restored


def _submission_time(value: Any) -> float | None:
    """A recorded submission time as epoch seconds, ``None`` when unreadable or when the local time occurred twice."""
    found = _epochs(str(value).partition(".")[0], "%Y-%m-%d %H:%M:%S")
    return found[0] if found and found[0] == found[1] else None


def _file_time(folder: Path) -> tuple[float, str] | None:
    """When ARC wrote the submit script or input file in a job folder, and the name of that file."""
    for name in JOB_FILES:
        if (folder / name).is_file():
            return (folder / name).stat().st_mtime, name
    return None


def job_time(run: Path, log: str, restored: Mapping[str, list[tuple[str, float | None]]]) -> tuple[float | None, str]:
    """When ARC made the job behind a log named in the document, and where that was read, or why it is unknown."""
    path = Path(os.path.normpath(log))
    if path.is_absolute() or path.parts[:1] != ("calcs",):
        return None, "the log is not in the run's calcs folder"
    if "tasks" in path.parts and any(part.startswith("pipe_") for part in path.parts):
        return None, "a pipe worker wrote the input, with the ARC of its own start"
    folder = run / path.parent
    listed = [when for label, when in restored.get(folder.name, []) if label == folder.parent.name]
    if listed:
        if None in listed:
            return None, "a restart rewrote the job's files and recorded no definite submission time"
        return min(when for when in listed if when is not None), "restart.old (running at a restart)"
    return _file_time(folder) or (None, "no submit script or input file in the job folder")


def label_log(
    run: Path, log: str, sessions: list[Session], restored: Mapping[str, list[tuple[str, float | None]]],
) -> Label:
    """The release of the one ARC that logged the job behind ``log`` and was running when the job was made."""
    log = _run_relative(log, run)
    when, origin = job_time(run, log, restored)
    if when is None:
        return Label(None, None, origin)
    folder = Path(os.path.normpath(log)).parent
    listing = [session for session in sessions if session.lists(folder.parent.name, folder.name)]
    if not listing:
        return Label(None, when, "no session's log lists this job")
    if len({session.release for session in listing}) > 1:
        return Label(None, when, "sessions of different ARC releases ran this job in the same folder")
    if not any(session.covers(when) for session in listing):
        return Label(None, when, "the job's time is not within the session that lists it")
    release = listing[0].release
    if any(session.release != release and session.end and session.may_cover(when) for session in sessions):
        return Label(None, when, "sessions of different ARC releases cover this time")
    version, commit = release
    if commit is None:
        return Label(None, when, "the session's log names no ARC commit")
    return Label({"arc_version": version, "arc_git_commit": commit}, when, origin)


def _records(document: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    for key in ("species", "transition_states"):
        yield from (record for record in document.get(key) or [] if isinstance(record, dict))


def document_logs(document: Mapping[str, Any]) -> list[str]:
    """The job logs the document's records name, each once: the keys ARC gives ``job_arc_releases``."""
    logs: list[Any] = []
    for record in _records(document):
        logs.extend(record.get(key) for key in JOB_LOG_KEYS)
        logs.extend(record.get("irc_logs") or [])
        logs.extend(scan.get("source_log") for scan in record.get("rotor_scans") or [] if isinstance(scan, Mapping))
    return list(dict.fromkeys(log for log in logs if isinstance(log, str) and log))


def conformer_logs(run: Path) -> dict[str, list[str | None]]:
    """``{species label: [run-relative log or None, ...]}`` of the conformer optimizations ``restart.yml`` records."""
    path = run / "restart.yml"
    content = read_yaml_file(str(path)) if path.is_file() else None
    out: dict[str, list[str | None]] = {}
    for species in (content.get("species") or [] if isinstance(content, Mapping) else []):
        logs = species.get("conformer_logs") if isinstance(species, Mapping) else None
        if isinstance(logs, list):
            out[str(species.get("label"))] = [
                _run_relative(log, run) if isinstance(log, str) and log else None for log in logs]
    return out


def _run_relative(log: str, run: Path) -> str:
    """A recorded log path from its run's ``calcs`` folder on, so that it holds after the run folder was moved.

    The first ``calcs`` with the job's folder in this run counts, or else the first: a piped job has another one inside
    its attempt folder, and the path to the run may have one.
    """
    parts = Path(os.path.normpath(log)).parts
    tails = [os.path.join(*parts[i:]) for i, part in enumerate(parts[:-1]) if part == "calcs"]
    return next((tail for tail in tails if (run / tail).parent.is_dir()), tails[0] if tails else log)


def label_document(document: dict[str, Any], run: Path, sources: list[Path]) -> dict[str, Label]:
    """Add the releases found to ``document`` and return what was found for each log.

    A release the document already states is kept. ``conformer_arc_releases`` is added to a record whose
    conformer logs ``restart.yml`` names, with ``conformer_energy_arc_releases`` all null: no file records
    which job a conformer's energy came from.
    """
    sessions = read_sessions([run, *sources])
    if not sessions:
        raise LabelError(f"no ARC log with a start time in {run} or the source folders")
    check_job_times(run, sessions)
    restored = read_restored_jobs(run)
    stated = document.get("job_arc_releases")
    stated = dict(stated) if isinstance(stated, Mapping) else {}
    labels: dict[str, Label] = {}

    def release_of(log: str) -> dict[str, str | None] | None:
        if log not in labels:
            labels[log] = (
                Label(stated[log], None, "stated by output.yml") if stated.get(log)
                else label_log(run, log, sessions, restored))
        return labels[log].release

    document["job_arc_releases"] = {**stated, **{log: release_of(log) for log in document_logs(document)}}
    recorded = conformer_logs(run)
    for record in _records(document):
        conformers, logs = record.get("conformers"), recorded.get(str(record.get("label")))
        if not isinstance(conformers, list) or not logs or "conformer_arc_releases" in record:
            continue
        logs = (logs + [None] * len(conformers))[:len(conformers)]
        record["conformer_arc_releases"] = [release_of(log) if log else None for log in logs]
        record["conformer_energy_arc_releases"] = [None] * len(conformers)
    return labels


class _Dumper(yaml.SafeDumper):
    """Writes every value in full, without YAML aliases for a release that several jobs share."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def write_document(document: dict[str, Any], path: Path) -> None:
    """Write the document to a new file; an existing one is never replaced."""
    text = yaml.dump(document, Dumper=_Dumper, sort_keys=False, allow_unicode=True)
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError as e:
        raise LabelError(f"{path} exists and is not replaced") from e


def read_document(run: Path, sources: list[Path], path: Path | None) -> tuple[Path, dict[str, Any]]:
    """The document of a run, ``output/output.yml`` unless ``path`` names another one, and where it is."""
    path = path or run / "output" / "output.yml"
    for folder in (run, *sources):
        if not folder.is_dir():
            raise LabelError(f"{folder} is not a folder")
    try:
        document = read_yaml_file(str(path))
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise LabelError(f"cannot read {path}: {e}") from e
    if not isinstance(document, dict):
        raise LabelError(f"{path} is not an ARC output document")
    return path, document


def _local(when: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when))


def _table(labels: Mapping[str, Label]) -> str:
    rows = [("log", "job made", "ARC", "commit", "read from / why unknown")]
    for log, label in labels.items():
        release = label.release or {}
        made = _local(label.job_time) if label.job_time is not None else "-"
        rows.append((log, made, release.get("arc_version") or "-",
                     (release.get("arc_git_commit") or "unknown")[:12], label.reason))
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    return "\n".join("  ".join([*(cell.ljust(width) for cell, width in zip(row, widths)), row[4]]) for row in rows)


def print_labels(labels: Mapping[str, Label]) -> None:
    """Print what was found for each job, and the counts."""
    print(_table(labels))
    known = sum(label.release is not None for label in labels.values())
    print(f"\n{known} of {len(labels)} jobs labelled, {len(labels) - known} unknown.")


def main(argv: list[str] | None = None) -> None:
    """Parse the command line, print the table and, with ``--write``, write the labelled copy."""
    parser = argparse.ArgumentParser(
        prog="tckdb-arc-label-commits",
        description="Work out which ARC commit ran each job of a finished ARC run, from the jobs ARC's logs "
                    "list and the time each job's submit script was written. Prints a table; --write also writes a labelled copy of the "
                    "output document. Set TZ when ARC ran in another time zone.")
    parser.add_argument("run_folder", type=Path, help="The run folder, holding output/output.yml, arc.log and calcs/.")
    parser.add_argument("--source", type=Path, action="append", default=[], metavar="DIR",
                        help="An earlier run folder this one was copied from, whose logs are used too (repeatable).")
    parser.add_argument("--document", type=Path, default=None, metavar="PATH",
                        help="The ARC output document to label instead of <run_folder>/output/output.yml.")
    parser.add_argument("--write", action="store_true",
                        help="Write <name>_arc_commits.yml beside the document. An existing file is not replaced.")
    args = parser.parse_args(argv)
    try:
        path, document = read_document(args.run_folder, args.source, args.document)
        print_labels(label_document(document, args.run_folder, args.source))
        if args.write:
            target = path.with_name(f"{path.stem}_arc_commits.yml")
            write_document(document, target)
            print(f"Wrote {target}")
        else:
            print("Nothing written (use --write).")
    except (LabelError, OSError, yaml.YAMLError) as e:
        sys.exit(f"Not labelled: {e}")


if __name__ == "__main__":
    main()
