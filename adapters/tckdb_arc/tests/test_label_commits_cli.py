"""``tckdb-arc-label-commits``: the ARC commit of each job of a finished run, from its logs and file times."""

import datetime
import os
import shutil
import time
from pathlib import Path

import pytest
import yaml

from tckdb_arc.label_commits_cli import _submission_time, main, read_session
from tckdb_arc.provenance import _arc_release_of_logs

A, B = "a" * 40, "b" * 40
DAY = datetime.datetime(2026, 12, 1, 8, 0, 0)


def _at(hours):
    return DAY + datetime.timedelta(hours=hours)


def _touch(path, hours, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    stamp = _at(hours).timestamp()
    os.utime(path, (stamp, stamp))


def _log(path, start, commit, *, ended=None, written=None):
    """An ARC log of a session started at ``start`` hours, ended with a footer or last written at ``written``."""
    lines = [f"ARC execution initiated on {_at(start).ctime()}", "", "#" * 63,
             "#   Version: 1.1.0                                            #", "#" * 63, ""]
    if commit is not None:
        lines += ["The current git HEAD for ARC is:", f"    {commit}", "    Tue Dec 1 06:35:54 2026 +0200"]
    lines += ["", "Starting project p"]
    if ended is not None:
        lines += ["Total execution time: 1", f"ARC execution terminated on {_at(ended).ctime()}"]
    _touch(path, written if written is not None else ended, "\n".join(lines) + "\n")


def _archived(run, hours, kind="arc", suffix="log"):
    return run / "log_and_restart_archive" / f"{kind}.old.{_at(hours).strftime('%H%M%S_%b%d_%Y')}.{suffix}"


def _append(log, line):
    """Add a line to an ARC log without changing its file time."""
    written = log.stat().st_mtime
    log.write_text(f"{log.read_text()}{line}\n")
    os.utime(log, (written, written))


def _list(arc_log, log):
    """Log in a session that it ran the job behind ``log``, as ARC does."""
    label, job_name = Path(log).parts[-3:-1]
    number = " (a9)" if "conf" in job_name else ""
    _append(arc_log, f"Running local queue job {job_name}{number} using gaussian for {label} (fine opt)")


def _job(run, log, hours, name="submit.sh", listed_in=()):
    """A job made at ``hours`` and logged in the session of ``_run`` that ran then, or in the logs given."""
    _touch((run / log).parent / name, hours)
    (run / log).write_text("log\n")
    for arc_log in listed_in or [_archived(run, 10) if hours < 10 else run / "arc.log"]:
        _list(arc_log, log)


def _run(tmp_path, name="run", **records):
    """A run folder whose first session (commit A, 0 h to 10 h) was killed and restarted under B (10 h to 20 h)."""
    run = tmp_path / name
    (run / "output").mkdir(parents=True)
    document = {"schema_version": "1.3", "arc_version": "1.1.0", "arc_git_commit": B,
                "species": [{"label": "CH4", **records}], "transition_states": []}
    (run / "output" / "output.yml").write_text(yaml.safe_dump(document, sort_keys=False))
    _log(_archived(run, 10), 0, A, written=10)
    _log(run / "arc.log", 10, B, ended=20)
    return run


def _labelled(run, *args):
    """Run the command with ``--write`` and return ``{log: commit or None}`` of the document it wrote."""
    main([str(run), *args, "--write"])
    document = yaml.safe_load((run / "output" / "output_arc_commits.yml").read_text())
    return {log: release and release["arc_git_commit"] for log, release in document["job_arc_releases"].items()}


OPT, FREQ, SP = (f"calcs/Species/CH4/{job}/output.out" for job in ("opt_a1", "freq_a2", "sp_a3"))


def test_jobs_of_two_sessions_get_their_own_commits(tmp_path, capsys):
    scan, irc = "calcs/Species/CH4/scan_a4/output.out", "calcs/TSs/TS0/irc_a5/output.out"
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ, rotor_scans=[{"source_log": scan}], irc_logs=[irc])
    _job(run, OPT, 1)
    _job(run, FREQ, 11)
    _job(run, scan, 9, name="input.in")
    _job(run, irc, 19)
    assert _labelled(run) == {OPT: A, FREQ: B, scan: A, irc: B}
    assert "4 of 4 jobs labelled, 0 unknown." in capsys.readouterr().out


def test_nothing_is_written_without_write_and_an_existing_file_is_kept(tmp_path, capsys):
    run = _run(tmp_path, opt_log=OPT)
    _job(run, OPT, 1)
    original = (run / "output" / "output.yml").read_bytes()
    main([str(run)])
    out = capsys.readouterr().out
    assert OPT in out and A[:12] in out and "Nothing written" in out
    assert [path.name for path in (run / "output").iterdir()] == ["output.yml"]
    target = run / "output" / "output_arc_commits.yml"
    target.write_text("mine")
    with pytest.raises(SystemExit, match="exists and is not replaced"):
        main([str(run), "--write"])
    assert target.read_text() == "mine"
    assert (run / "output" / "output.yml").read_bytes() == original


def test_the_written_copy_differs_only_by_the_releases_and_is_read_by_the_adapter(tmp_path):
    run = _run(tmp_path, opt_log=OPT, sp_log=None, formula="NO", energy=-40.123456789012345)
    _job(run, OPT, 1)
    main([str(run), "--write"])
    original = yaml.safe_load((run / "output" / "output.yml").read_text())
    written = yaml.safe_load((run / "output" / "output_arc_commits.yml").read_text())
    releases = written.pop("job_arc_releases")
    assert written == original
    assert releases == {OPT: {"arc_version": "1.1.0", "arc_git_commit": A}}
    assert _arc_release_of_logs({"job_arc_releases": releases}, [OPT]) == {
        "name": "ARC", "version": "1.1.0", "git_commit": A}


def test_jobs_older_than_every_log_of_a_copied_run_need_the_source_run(tmp_path):
    source = tmp_path / "earlier"
    _log(source / "arc.log", -10, "c" * 40, ended=-5)
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ)
    _job(run, OPT, -7, listed_in=[source / "arc.log"])
    _job(run, FREQ, -3, listed_in=[source / "arc.log"])
    assert _labelled(run) == {OPT: None, FREQ: None}
    (run / "output" / "output_arc_commits.yml").unlink()
    # The second job's time is after the end of the session that lists it.
    assert _labelled(run, "--source", str(source)) == {OPT: "c" * 40, FREQ: None}


def test_overlapping_sessions_are_ambiguous_only_when_their_commits_differ(tmp_path, capsys):
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ)
    _job(run, OPT, 5)
    _job(run, FREQ, 15)
    other = tmp_path / "other"
    _log(other / "arc.log", 4, B, ended=16)
    assert _labelled(run, "--source", str(other)) == {OPT: None, FREQ: B}
    assert "sessions of different ARC releases cover this time" in capsys.readouterr().out


def _restart_file(run, hours, job_name, label="CH4", **job):
    _touch(_archived(run, hours, "restart", "yml"), hours, yaml.safe_dump(
        {"running_jobs": {label: [{"job_name": job_name, **job}]}}))


def test_a_job_running_at_the_restart_is_dated_by_its_submission_not_its_rewritten_files(tmp_path):
    run = _run(tmp_path, opt_log=OPT)
    _job(run, OPT, 10.01, listed_in=[_archived(run, 10)])
    _restart_file(run, 10, "opt_a1", job_id=7, job_status=["running", {}], initial_time=f"{_at(8)}.123456")
    assert _labelled(run) == {OPT: A}


def test_a_restored_job_with_no_recorded_submission_time_stays_unknown(tmp_path):
    run = _run(tmp_path, opt_log=OPT)
    _job(run, OPT, 10.01, listed_in=[_archived(run, 10)])
    _restart_file(run, 10, "opt_a1", job_id=7, job_status=["running", {}])
    assert _labelled(run) == {OPT: None}


def test_a_job_never_submitted_before_the_restart_belongs_to_the_restarted_arc(tmp_path):
    run = _run(tmp_path, opt_log=OPT)
    _job(run, OPT, 10.01)
    _restart_file(run, 10, "opt_a1", job_id=None, job_status=["initializing", {}], initial_time=str(_at(8)))
    assert _labelled(run) == {OPT: B}


def test_a_piped_job_a_foreign_log_and_a_job_without_files_stay_unknown(tmp_path, capsys):
    piped = "calcs/batches/pipe_species_sp_batch_0/tasks/CH4_sp/attempts/0/calcs/Species/CH4/sp_a3/output.out"
    run = _run(tmp_path, opt_log="/elsewhere/opt.out", freq_log=FREQ, sp_log=piped)
    _job(run, piped, 5)
    assert _labelled(run) == {"/elsewhere/opt.out": None, FREQ: None, piped: None}
    out = capsys.readouterr().out
    for reason in ("not in the run's calcs folder", "no submit script or input file", "a pipe worker wrote the input"):
        assert reason in out


def test_a_session_that_logged_no_commit_gives_none(tmp_path):
    run = _run(tmp_path, opt_log=OPT)
    _log(_archived(run, 10), 0, None, written=10)
    _job(run, OPT, 1)
    assert _labelled(run) == {OPT: None}


def test_a_release_the_document_states_is_kept(tmp_path):
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ)
    path = run / "output" / "output.yml"
    document = yaml.safe_load(path.read_text())
    stated = {"arc_version": "1.0.0", "arc_git_commit": "d" * 40}
    path.write_text(yaml.safe_dump({**document, "job_arc_releases": {OPT: stated, FREQ: None}}))
    _job(run, OPT, 1)
    _job(run, FREQ, 1)
    assert _labelled(run) == {OPT: "d" * 40, FREQ: A}


def test_conformers_are_labelled_from_the_logs_of_restart_yml(tmp_path):
    conformer = "calcs/Species/CH4/conf_opt_a9/output.out"
    run = _run(tmp_path, opt_log=OPT, conformers=["C 0 0 0", "C 0 0 1"])
    _job(run, OPT, 1)
    _job(run, conformer, 11)
    (run / "restart.yml").write_text(yaml.safe_dump(
        {"species": [{"label": "CH4", "conformer_logs": [None, f"/moved/since/{conformer}"]}]}))
    main([str(run), "--write"])
    [record] = yaml.safe_load((run / "output" / "output_arc_commits.yml").read_text())["species"]
    assert record["conformer_arc_releases"] == [None, {"arc_version": "1.1.0", "arc_git_commit": B}]
    assert record["conformer_energy_arc_releases"] == [None, None]


def test_the_end_of_a_session(tmp_path):
    """The footer's time. A killed session has none: it can have run until the next one, or its log's last write."""
    _log(tmp_path / "arc.log", 0, A, ended=3, written=9)
    assert read_session(tmp_path / "arc.log").end == (_at(3).timestamp(),) * 2
    _log(tmp_path / "arc.log", 0, A, written=9)
    session = read_session(tmp_path / "arc.log")
    assert (session.end, session.limit) == (None, _at(9).timestamp())
    archived = _archived(tmp_path, 5)
    _log(archived, 0, A, written=9)
    session = read_session(archived)
    assert (session.end, session.limit) == (None, _at(5).timestamp())
    _touch(tmp_path / "arc.log", 1, "not an ARC log\n")
    assert read_session(tmp_path / "arc.log") is None


@pytest.mark.parametrize("line,label,job_name", [
    ("Running local queue job opt_a1 using orca for CH4", "CH4", "opt_a1"),
    ("Running queue job on server1 opt_a1 using orca for CH4 (fine opt)", "CH4", "opt_a1"),
    ("Running local queue job conf_opt_0 (a5107) using orca for P1", "P1", "conf_opt_0"),
    ("Running local queue job scan_a2 for pivots [[1, 2], [3, 4]] using orca for TS0 (constraints: B [1, 2] 2.29)",
     "TS0", "scan_a2"),
    ("Running incore job tsg1 (a5189) using kinbot for TS0", "TS0", "tsg1"),
])
def test_a_session_lists_the_jobs_it_logged(tmp_path, line, label, job_name):
    _log(tmp_path / "arc.log", 0, A, ended=3)
    _append(tmp_path / "arc.log", line)
    session = read_session(tmp_path / "arc.log")
    assert session.lists(label, job_name)
    assert not session.lists(label[:-1], job_name)
    assert not session.lists(label, job_name[:-1])


def test_a_killed_session_is_not_stretched_over_a_job_it_does_not_list(tmp_path, capsys):
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ)
    _log(run / "arc.log", 10, B, written=20)
    _job(run, OPT, 15, listed_in=[_archived(run, 10)])
    _touch((run / FREQ).parent / "submit.sh", 15)
    assert _labelled(run) == {OPT: None, FREQ: None}
    out = capsys.readouterr().out
    assert "the job's time is not within the session that lists it" in out
    assert "no session's log lists this job" in out


def _refusal(run, *args):
    """The message of a run that is refused, after checking that nothing was written."""
    with pytest.raises(SystemExit) as refused:
        main([str(run), *args, "--write"])
    assert [path.name for path in (run / "output").iterdir()] == ["output.yml"]
    return str(refused.value)


@pytest.mark.parametrize("killed", [False, True])
def test_a_copy_without_its_file_times_is_refused(tmp_path, killed):
    """Whether the last session was killed or not: the archived log is not as old as its name says."""
    run = _run(tmp_path, opt_log=OPT)
    if killed:
        _log(run / "arc.log", 10, B, written=20)
    _job(run, OPT, 1)
    copy = tmp_path / "copy"
    shutil.copytree(run, copy, copy_function=shutil.copyfile)
    message = _refusal(copy)
    assert "without keeping its file times" in message and "set TZ" in message


def test_a_copied_killed_run_is_refused_when_its_job_times_collapsed(tmp_path):
    """No logged time is left to compare: a job made after another had run for an hour cannot be as old as that one."""
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ)
    _archived(run, 10).unlink()
    _log(run / "arc.log", 10, B, written=20)
    _job(run, OPT, 11)
    _append(run / "arc.log", "  Ending job opt_a1 for CH4 (run time: 1:00:00)")
    _job(run, FREQ, 12.1)
    assert _labelled(run) == {OPT: B, FREQ: B}
    (run / "output" / "output_arc_commits.yml").unlink()
    for path in (run / OPT, run / FREQ):
        os.utime(path.parent / "submit.sh", (_at(20).timestamp(),) * 2)
    assert "freq_a2 of CH4 was made after opt_a1 of CH4 ended" in _refusal(run)


def _zone(monkeypatch, request, name):
    monkeypatch.setenv("TZ", name)
    time.tzset()
    request.addfinalizer(lambda: (monkeypatch.undo(), time.tzset()))


def test_a_wrong_time_zone_is_refused(tmp_path, monkeypatch, request):
    _zone(monkeypatch, request, "Asia/Jerusalem")
    run = _run(tmp_path, opt_log=OPT)
    _archived(run, 10).unlink()
    _job(run, OPT, 11)
    for name in ("UTC", "Asia/Tokyo"):
        monkeypatch.setenv("TZ", name)
        time.tzset()
        assert "another time zone (set TZ)" in _refusal(run)
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    time.tzset()
    assert _labelled(run) == {OPT: B}


@pytest.mark.parametrize("started,ended,written,labels", [
    ("Sun Oct 25 01:30:00 2026", "Sun Oct 25 08:00:00 2026", 7.5, [None, None, B]),
    ("Sat Oct 24 08:00:00 2026", "Sun Oct 25 01:30:00 2026", 1, [B, None, None]),
])
def test_a_job_near_a_logged_time_that_occurred_twice_stays_unknown(
    tmp_path, monkeypatch, request, started, ended, written, labels,
):
    """Jerusalem set its clocks back from 02:00 to 01:00 on 2026-10-25, so 01:30 was at 22:30 and at 23:30 UTC."""
    _zone(monkeypatch, request, "Asia/Jerusalem")
    first = datetime.datetime(2026, 10, 24, 22, 30, tzinfo=datetime.UTC).timestamp()
    run = _run(tmp_path, opt_log=OPT, freq_log=FREQ, sp_log=SP)
    _archived(run, 10).unlink()
    log = run / "arc.log"
    _log(log, 0, B, ended=0)
    start, footer = (f"{text} on {_at(0).ctime()}" for text in ("initiated", "terminated"))
    log.write_text(log.read_text().replace(start, f"initiated on {started}").replace(footer, f"terminated on {ended}"))
    os.utime(log, (first + written * 3600,) * 2)
    for job, hours in ((OPT, -1), (FREQ, 0.5), (SP, 1.5)):
        _job(run, job, 11)
        os.utime((run / job).parent / "submit.sh", (first + hours * 3600,) * 2)
    assert list(_labelled(run).values()) == labels


def test_a_submission_time_that_occurred_twice_is_not_used(tmp_path, monkeypatch, request):
    _zone(monkeypatch, request, "Asia/Jerusalem")
    assert _submission_time("2026-10-25 01:30:00.123456") is None
    assert _submission_time("2026-10-25 02:30:00.123456") == datetime.datetime(
        2026, 10, 25, 0, 30, tzinfo=datetime.UTC).timestamp()


def test_a_restored_job_is_matched_by_species_as_well_as_by_name(tmp_path):
    """conf_opt_0 of CH4 was running at the restart; conf_opt_0 of C2H6 is a job of the restarted ARC."""
    ours, other = (f"calcs/Species/{label}/conf_opt_0/output.out" for label in ("CH4", "C2H6"))
    run = _run(tmp_path, opt_log=ours, freq_log=other)
    _job(run, ours, 10.01, listed_in=[_archived(run, 10)])
    _job(run, other, 12)
    _restart_file(run, 10, "conf_opt_0", job_id=7, job_status=["running", {}], initial_time=str(_at(8)))
    assert _labelled(run) == {ours: A, other: B}


def test_a_restored_job_that_was_run_again_in_its_folder_stays_unknown(tmp_path, capsys):
    """Its recorded submission time is that of the first of the two jobs."""
    log = "calcs/Species/CH4/conf_opt_0/output.out"
    run = _run(tmp_path, opt_log=log)
    _job(run, log, 14, listed_in=[_archived(run, 10), run / "arc.log"])
    _restart_file(run, 10, "conf_opt_0", job_id=7, job_status=["running", {}], initial_time=str(_at(8)))
    assert _labelled(run) == {log: None}
    assert "ran this job in the same folder" in capsys.readouterr().out


def test_a_piped_conformer_is_not_taken_for_the_queue_job_of_the_same_name(tmp_path):
    queued = "calcs/Species/CH4/conf_opt_0/output.out"
    piped = f"calcs/Species/CH4/pipe_conf_opt_1/tasks/t0/attempts/0/{queued}"
    run = _run(tmp_path, conformers=["C 0 0 0"])
    _job(run, queued, 1)
    _job(run, piped, 11)
    (run / "restart.yml").write_text(yaml.safe_dump(
        {"species": [{"label": "CH4", "conformer_logs": [f"/moved/since/{piped}"]}]}))
    main([str(run), "--write"])
    [record] = yaml.safe_load((run / "output" / "output_arc_commits.yml").read_text())["species"]
    assert record["conformer_arc_releases"] == [None]


@pytest.mark.parametrize("prefix", ["/home/other/calcs/earlier_run/", "../earlier_run/"])
def test_a_log_path_of_another_folder_is_found_in_the_run(tmp_path, prefix):
    log = "calcs/Species/CH4/opt_a1/output.out"
    run = _run(tmp_path, opt_log=f"{prefix}{log}")
    _job(run, log, 1)
    assert _labelled(run) == {f"{prefix}{log}": A}


def test_an_unusable_folder_or_document_is_an_error(tmp_path):
    for folder in (tmp_path / "missing", tmp_path):
        with pytest.raises(SystemExit, match="Not labelled"):
            main([str(folder)])
    run = _run(tmp_path)
    (run / "arc.log").unlink()
    for log in (run / "log_and_restart_archive").iterdir():
        log.unlink()
    with pytest.raises(SystemExit, match="no ARC log with a start time"):
        main([str(run)])
