# Labelling jobs with their ARC commit

An ARC run that was restarted under newer code has jobs of several ARC commits. Current ARC states the ARC of each job in
`output.yml` (`job_arc_releases`); an older `output.yml` states only the commit that was checked out when the file was
written, and the adapter does not put that on the calculations. `tckdb-arc-label-commits` works out the commit of each job
of a finished run from what ARC left in the run folder.

```bash
tckdb-arc-label-commits <run_folder> [--source DIR ...] [--document PATH] [--write]
```

It prints one line per job log the document names: when the job was made, the ARC version and commit, and where the time
was read or why the commit is unknown. Nothing is written without `--write`. With it, a copy of the document that holds
the result is written beside it as `<name>_arc_commits.yml`; an existing file is never replaced, and no other file of the run is
touched. Upload the copy with `tckdb-arc-upload <input.yml> --output-file <that file>`.

- `--source DIR` names an earlier run folder this one was copied from. Its logs are used too, for jobs that are older than
  every log in the run folder. Repeat it for several.
- `--document PATH` labels another document of the run instead of `output/output.yml`. To also upgrade a document with
  `tckdb-arc-upgrade-output`, upgrade it first and label the result.

ARC's logs state local times without a zone. On a machine in another time zone than the one ARC ran on, set `TZ`
(`TZ=Asia/Jerusalem tckdb-arc-label-commits ...`). Copy a run folder with its file times (`cp -a`, `rsync -a`, `scp -p`).

## How a commit is found

- **Sessions.** `arc.log` and each `log_and_restart_archive/arc.old.*.log` state when that ARC started, its version, its
  git HEAD and every job it ran (`Running local queue job opt_a12 using orca for CH4`). A session ends at the log's
  `ARC execution terminated on` line. A killed run has none, and counts only for the jobs its log lists.
- **Jobs.** ARC writes a job's submit script when it makes the job, so the modification time of `submit.sh` (or the input
  file, for a job with no submit script) dates it.
- **Jobs running at a restart.** The restarted ARC rewrites their files. These jobs are found in
  `log_and_restart_archive/restart.old.*.yml`, by species and job name, and dated by the submission time recorded there.

A job gets a commit only when the log of a session lists it under its species, its time lies in that session, and no
other ARC release is possible. It stays unknown, `null` in the written copy, when:

- no log lists it, or its time is not within the session that lists it;
- sessions of different releases list it (a conformer job run again in the same folder), or a session of another release
  covers its time;
- it ran in a pipe, where a worker process wrote the input with the ARC it found when it started, which no log states;
- it was running at a restart and the restart file has no submission time for it;
- a time that decides falls in the hour that occurs twice when the clock is set back;
- its log is not under the run's `calcs/`, its folder has no submit script or input file, or the session's log names no
  commit.

Nothing is labelled, and the reason is printed, when the file times cannot be the original ones or `TZ` is wrong:

- `arc.log` was last written before its termination line, or more than 10 minutes after it;
- an archived log is more than 10 minutes younger than the time in its name;
- a job was made earlier than the logged run time of a job that had ended before it allows.

A killed run that was never restarted and made no job after another had ended has nothing to compare, so a wrong `TZ` is
not noticed there. Its jobs still get only the commit of a log that lists them.

A release the document already states is kept. Screened conformers are labelled through the `conformer_logs` of
`restart.yml`; the job behind a conformer's separate single-point energy is recorded nowhere, so
`conformer_energy_arc_releases` is all `null`.

The commit is the checkout's HEAD when the session started. Uncommitted changes, and a checkout that was updated while ARC
was running, are not visible in the logs.
