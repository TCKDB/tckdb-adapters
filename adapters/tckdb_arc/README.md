# tckdb-arc

[![tckdb-arc](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FTCKDB%2Ftckdb-adapters%2Fmain%2Fadapters%2Ftckdb_arc%2Fpyproject.toml&query=%24.project.version&label=tckdb-arc)](https://github.com/TCKDB/tckdb-adapters/blob/main/adapters/tckdb_arc/CHANGELOG.md)

The ARC adapter for TCKDB. It reads an ARC project's `output/output.yml`, with ARC's
parser evidence file when there is one, and builds TCKDB species, reaction and
transition-state uploads. Each payload is written to disk before any request is made, so
it can be inspected and replayed.

Requires Python 3.11+, `tckdb-client` 0.297.x and `tckdb-schemas` 0.231.x, and
`tckdb-adapters-core` from this repository. Install instructions are in the
[repository README](https://github.com/TCKDB/tckdb-adapters/blob/main/README.md).

`tckdb-schemas` is installed with its `chem` extra, which brings RDKit: the `thermodynamic_target` of a thermo
block is decided by TCKDB's own function, `tckdb_schemas.chemistry.thermo_target_from_structure`, from the
species' SMILES and the rotor counts ARC states.

## Use

ARC runs the adapter at the end of a run when the project's `input.yml` has an enabled
`tckdb` block. A block that uploads computed species:

```yaml
tckdb:
  enabled: true
  base_url: https://tckdb.example.org/api/v1
  upload_mode: computed_species   # or conformer, computed_reaction, computed_ts
  upload: true                    # false writes the payloads and sends nothing
```

Only `enabled` and `base_url` are required. `upload` defaults to `true` and `upload_mode`
to `conformer`. Calculation logs are uploaded too, with no `artifacts` block: a record whose
calculations carry no output log is reference tier at TCKDB (its default reads leave it out and it
cannot be approved). `artifacts: {upload: false}` sends none.

Put the API key in the `TCKDB_API_KEY` environment variable; the `api_key_*` keys in the
table below name other places to keep it. The same sweep can be run later on a finished
project. Build and inspect first with `--offline`, then upload by leaving it off:

```bash
tckdb-arc-upload /path/to/project/input.yml --offline
tckdb-arc-upload /path/to/project/input.yml
tckdb-arc-upload /path/to/project/input.yml --upload-mode computed_reaction
tckdb-arc-upload /path/to/project/input.yml --project-directory /elsewhere/project
tckdb-arc-upload /path/to/project/input.yml --output-file /path/to/project/output/output_completed.yml
```

`--offline` writes payloads and sidecars and makes no request. Payloads go under
`<project>/tckdb_payloads/` unless `payload_dir` says otherwise. `--upload-mode` overrides
the mode in the input file. The project directory is `--project-directory`, else
`project_directory` in the input file, else the directory that holds the input file. The document read is `<project>/output/output.yml`
(a project without one is skipped with a message, exit code 0), or the file named by
`--output-file`: an ARC output document of any schema version the adapter reads, such as the
`output_completed.yml` the upgrader (below) writes beside an original it never edits. A relative path is
resolved against the current working directory, not the project directory, and a file that does not
exist is an error (message on stderr, exit code 2), not a skip. The paths inside the document (the
`calcs/...` logs, `restart.yml`, the Arkane files, `parser_evidence.json`) are always resolved against
the project directory, never against the directory of the file given, so the same document uploads the
same payloads whatever it is called and wherever it is kept. A document the upgrader wrote (schema 1.4
with `upgraded_from: "1.3"`) still names the `parser_evidence.json` the 1.3 run wrote: the adapter reads
it from `<project>/output/` when its `output_schema_version` is the document's own or `upgraded_from`
(1.3) and its `document_id` is the one the document's descriptor names; any other version or id, and the
file of a different run, is refused and the Hessians and IRC results fall back to the logs. An upgraded
document is another document than the one it came from, so its payloads can differ from the original's.
A file that is not a supported ARC output document is an error (exit code 2). When the server is not
ready, the command the adapter logs to re-run the upload names `--output-file` with the absolute path.
No payload or sidecar records the name or path of the file read.

### Upgrading an older `output.yml`

`tckdb-arc-upgrade-output` upgrades the schema 1.3 `output.yml` of a finished run to 1.4, or adds to an earlier 1.4 one
the keys its writer did not emit, so that the upload can state what 1.4 states:

```bash
PYTHONPATH=/path/to/ARC tckdb-arc-upgrade-output /path/to/project /path/to/project/output/output_completed.yml
tckdb-arc-upload /path/to/project/input.yml --output-file /path/to/project/output/output_completed.yml
```

It never replaces the project's own `output.yml`. Unlike the upload it needs ARC importable, one that writes output schema
1.4, and it stops with a message when there is none. [Upgrading an ARC `output.yml`](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/adapters/arc/upgrade-output.md) says what it adds, what it
leaves `null` and what it refuses.

### Labelling the jobs of a finished run with their ARC commit

An `output.yml` without `job_arc_releases` does not state which ARC ran each job, so its calculations are sent without
one. `tckdb-arc-label-commits` works it out from ARC's logs and the time each job's submit script was written:

```bash
tckdb-arc-label-commits /path/to/project                  # prints a table, writes nothing
tckdb-arc-label-commits /path/to/project --write          # also writes output/output_arc_commits.yml
tckdb-arc-upload /path/to/project/input.yml --output-file /path/to/project/output/output_arc_commits.yml
```

[Labelling jobs with their ARC commit](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/adapters/arc/label-commits.md) says what it reads and what it leaves unknown.

### Correcting the input geometries of a finished run

ARC used to state the output of the coarse optimization as its input. `tckdb-arc-correct-output` takes the input geometry of
each optimization from the job's own input file, and labels the jobs with their ARC commits as well:

```bash
tckdb-arc-correct-output /path/to/project                 # prints what changes, writes nothing
tckdb-arc-correct-output /path/to/project --write         # also writes output/output_corrected.yml
tckdb-arc-upload /path/to/project/input.yml --output-file /path/to/project/output/output_corrected.yml
```

[Correcting the output of a finished run](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/adapters/arc/correct-output.md) says what it checks and what it leaves out.

### From Python

```python
from tckdb_arc import TCKDBAdapter, TCKDBConfig, run_upload_sweep

config = TCKDBConfig.from_dict(input_dict["tckdb"])        # None when the block is disabled
adapter = TCKDBAdapter(config, project_directory=project_directory)
run_upload_sweep(adapter=adapter, project_directory=project_directory, tckdb_config=config)
```

## The `tckdb` block

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Master switch. Nothing is built when it is off. |
| `base_url` | required | The TCKDB API root, for example `https://host/api/v1`. |
| `upload_mode` | `conformer` | One mode per run: `conformer`, `computed_species`, `computed_reaction` or `computed_ts`. |
| `upload` | `true` | `false` writes payloads and sidecars and sends nothing. |
| `payload_dir` | `tckdb_payloads` | Where payloads and sidecars go, relative to the project directory. |
| `api_key_env` | `TCKDB_API_KEY` | Name of the environment variable that holds the API key. |
| `api_key_file` | unset | A file that contains only the key. |
| `api_key_env_file` | unset | A dotenv-style file with a `<api_key_env>=` line (`TCKDB_API_KEY=` unless `api_key_env` is set). It is parsed, never executed. |
| `preflight` | `true` | Probe the server's `/readyz` before the first upload. |
| `validate_before_upload` | `true` | Check each request against the shipped tckdb-schemas contract (the published model for the conformer, computed-species, computed-reaction and transition-state routes, the JSON Schema for the rest) just before it is posted. A request that fails is not posted: the payload stays on disk, the sidecar is `failed` with `payload_failed_local_validation` and the findings, and `strict` raises. `false` posts whatever was built; use it when the installed tckdb-schemas is not the version the server runs. |
| `strict` | `false` | Raise on a failed upload. Otherwise the failure is logged and recorded in the sidecar, and the run continues. |
| `timeout_seconds` | `30` | Timeout of each phase of a request (connect, each read), not of the whole request. |
| `retry_max_attempts` | `3` | Attempts at one request, the first included, when it fails with a connection error, a timeout, or a 429, 502, 503 or 504. Each replay carries the same idempotency key, so TCKDB stores the upload once. A refusal is not replayed. `1` turns retrying off. An integer from 1 to 10. |
| `retry_backoff_seconds` | `1.0` | Each wait is jittered and capped at 30 s: the first is between 0.5 and 1 times this, and the un-jittered wait doubles each time (each wait is jittered separately). A `Retry-After` from the server is honoured, up to 120 s per wait. A number of at least 0. |
| `project_label` | the project name in `output.yml` | Part of every idempotency key. |
| `artifacts` | `{upload: true, kinds: [output_log], max_size_mb: 50, content_encoding: zstd}` | Sends each calculation's output log. Every file travels as one zstd frame with the raw file's `sha256` and `bytes` (`content_encoding: identity` sends it as it is); `max_size_mb` is the size of the raw file, so a file over it is skipped whatever it compresses to; a bundle's written payload holds the frames that were posted, and the batches posted after a bundle are built and compressed again on every run (the frame is the client's, so the same file gives the same bytes for a given client and zstd build). Keys are over the raw files, not the encoding: changing `content_encoding` and rerunning is a replay on TCKDB from df7b28e4, which hashes each file as its raw content. A server that hashes the body as sent (an older one) answers 409 instead, the sidecar finding `upload_idempotency_conflict` (it states no single cause: an earlier run in another encoding, a client timeout that raced the request's own replay, or a key stored before df7b28e4) and TCKDB keeps the earlier upload; run the upload again (with the earlier `content_encoding` if you changed it). A current server has no fallback for a key an older one stored: any keyed request that carries a file (a computed bundle with an inline log as much as a post to a calculation's artifacts) stored before df7b28e4 answers 409 to every retry under that key, even a byte-identical one, until the key expires after 30 days, so a rerun does not replay it; only a new key (TCKDB records a new deposit) avoids the wait. A block that omits `upload` sends them too; `upload: false` sends none, and add `input` to `kinds` for input decks. In `computed_species` and `computed_reaction` mode they are posted to each calculation after the bundle is accepted (the bundle carries the output log of each `freq` calculation, which TCKDB checks against the recorded Hessian method at deposit, and no other; an `input` deck stays inline too); in `conformer` mode they are posted after each upload; `computed_ts` mode sends none and says so (`ts_artifacts_not_uploaded`: the TS calculations are deposited without logs and cannot be given any). A file over `max_size_mb` or missing from disk is skipped and reported (a log line and a sidecar warning: `artifact_over_size_cap`, `artifact_file_missing`); a log whose post fails or is refused is the sidecar finding `artifact_not_attached` and a line of the sweep summary; a calculation that thermo, statmech or kinetics cite for an energy or frequency role and ARC records no log for is `required_role_log_not_recorded`. A calculation whose log is ARC's hand-over `output.yml` (PySCF, ASE, TorchANI) is sent that file as an `ancillary` artifact (asked for by `output_log` or `input` in `kinds`; `kinds: [ancillary]` alone sends nothing; a `.yml` input deck is sent the same way, as `ancillary`, since the `input` kind takes `.gjf` and `.in` only), never as the `output_log`, which is the native log ARC records beside it (output 1.4: PySCF's `pyscf.log`, sent like any other program's log: a freq calculation's inline, the others posted after the bundle; TCKDB recognises PySCF's banner from 0.216); one with no native log, the coarse stage of an optimization included, is sent no `output_log` and reported as `native_program_log_not_recorded`. Every `output_log` is first checked with TCKDB's own banner function (`tckdb_schemas.output_log_signature.output_log_program`, the first 4096 bytes of the file; imported, never copied), whatever the program: a file TCKDB would refuse (a log cut before its banner, a traceback written before PySCF printed one, a text file named `.log`) is sent as an `ancillary` artifact under its name with `.txt` appended (`pyscf.log.txt`, content unchanged, posted after the bundle, never inline), the calculation gets no `output_log` from it, and the sidecar finding is `output_log_signature_unrecognized` (the program the calculation is sent as, the file, the action). TCKDB 0.218 recognises TeraChem (`TeraChem v`), so a TeraChem log is an `output_log` like any other program's (nothing reads it there: the server stores it with `output_log_not_fully_read`); a freq calculation with an unrecognised log is no longer inline in the bundle (it changes the bundle payload and key; TCKDB used to refuse such a bundle whole, now it deposits). A record with no output log on a calculation it cites for such a role is reference tier at TCKDB: its default reads leave it out and it cannot be approved. Top-level `upload: false` still sends nothing. |
| `allow_partial_uploads` | `true` | Write a `.partial` sidecar for a reaction whose transition state did not converge. A partial sidecar is never posted. |
| `rights` | unset | The upload's `rights` fragment (licence, the depositor's attestation, optional source terms), validated against `tckdb_schemas.rights.DepositRights`. Without it no rights are sent. |

The key is never stored in YAML. The environment variable wins over either file.

Retry notes. `timeout_seconds` applies to each phase of a request (connect, each read), not to the
whole request. A request that makes no progress is given up after `timeout_seconds`, so with the
defaults one upload can then take about three such timeouts plus the waits; a slow but progressing
large upload can run longer on each attempt. Each wait is jittered separately and capped at 30 s:
the first is between 0.5 and 1 times `retry_backoff_seconds`, and the un-jittered wait doubles each
time. When the server sends `Retry-After` the client waits at least that long, up to 120 s per wait,
and does not replay at all above 120 s. The readiness probe runs once per uploader, so a server that
degrades mid-run costs this on every remaining upload. TCKDB does not lock an idempotency key while
a request is in progress. After a client-side timeout both the original request and the replay can
run, and whichever commits second is refused with `409 idempotency_conflict` and rolled back, so no
duplicate record is created. Either the original or the replay can be the one refused, so the
sidecar can be `failed` with `server_error_code: idempotency_conflict` although the data was stored.
Running the upload again later returns the stored response when the server stored a receipt for the
write; a response that carries `Idempotency-Receipt: failed` means it did not, and a later run
executes the write again.

Boolean keys (`enabled`, `upload`, `preflight`, `strict`, `validate_before_upload`, `allow_partial_uploads`) are read with Python's `bool()`: write YAML `true` or `false` (unquoted). A quoted `"false"` or `"no"` is a non-empty string and counts as true.

The upload modes map to TCKDB routes:

| Mode | Route | One request per |
|---|---|---|
| `conformer` | `POST /uploads/conformers` | converged species |
| `computed_species` | `POST /uploads/computed-species` | converged species, with its thermo, statmech and corrections |
| `computed_reaction` | `POST /uploads/computed-reaction` | reaction, with its species, transition state and kinetics |
| `computed_ts` | `POST /uploads/transition-states` | converged transition state |

## What is written

For each upload the adapter writes `<label>.payload.json` (the exact request body) and
`<label>.meta.json` (the sidecar) in a subdirectory of `payload_dir` named after the upload
kind. A later run that builds a different payload for the same label moves the earlier pair
into `archive/` first. The sidecar starts as
`pending` and ends as `uploaded`, `skipped` or `failed`. It holds the endpoint, the
idempotency key, the response, the server's warnings and the adapter's own.

An idempotency key is `arc:<project>:<species>:<conformer>:<kind>:<payload hash>`. The
same ARC output gives the same key, and TCKDB answers a repeated key by replaying the first
response. A release of this adapter that changes a payload changes its hash, and TCKDB
then records a re-upload as a new deposit. The [changelog](https://github.com/TCKDB/tckdb-adapters/blob/main/adapters/tckdb_arc/CHANGELOG.md) marks those
releases.

The adapter's warnings each carry a stable code, and
[`docs/contract/WARNING_CODES.md`](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/contract/WARNING_CODES.md) lists them all.

## Evidence files and the optional ARC import

Hessians, IRC trajectories and GSM paths come from ARC's `parser_evidence.json`, which
ARC writes beside `output.yml`. The older `tckdb_evidence.json` is still read. With either
file the adapter needs neither ARC nor the calculation logs.

Without an evidence file, those three kinds of data can be parsed again from the logs
through `arc.parser`, which needs ARC importable. ARC is not installable with pip, so the
`[arc]` extra is an empty marker and declares nothing. When ARC is absent the three
sub-payloads are left out and the rest of the upload is unchanged.

## What is sent

[`docs/contract/ARC_MAPPING.md`](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/contract/ARC_MAPPING.md) is the reference: which
ARC fields become which TCKDB fields, the checks an enthalpy must pass before it is
declared a formation enthalpy, and what the adapter leaves out because ARC does not state
it. Two rules cover most of it:

- A value ARC does not state is omitted and reported with a warning code.
- When the adapter sends its own reading of ARC's documented behaviour, the payload and
  the sidecar both say that it is an interpretation.

Five documented exceptions exist: the formation-enthalpy declaration for output before
1.2, the opt level on an IRC calculation whose level is not stated, the `thermodynamic_target`
of a thermo block where ARC states no rotor counts that decide it (TCKDB's own function decides it
from the SMILES), and the method of a
Molpro single point in a document of schema below 1.4 (no `sp_energy_method_taken` key), which the adapter names
from its knowledge of ARC's parser (`ccsd(t)-f12b`) or from the recorded single-point energy and the attached log
(`mrci+q`) and reports as `molpro_method_declared_as_taken`; an `mrci` the log cannot confirm keeps the recorded method
with `molpro_method_not_confirmed`. A method `output.yml` states is declared as stated (`ccsd(t)-f12a`,
`ccsd(t)-f12b`, `mrci+q`, `mrci`) and is not an exception; a `ccsd(t)-f12` single point in a 1.4 or later document with nothing stated for its energy keeps the
recorded method with `molpro_method_not_confirmed`. The fifth is the `spin_treatment` of a calculation of a species
or transition state above multiplicity 1 whose deck and `scf_reference` state none: `unrestricted`, ARC's own rule,
reported as `spin_treatment_from_arc_rule`, for Gaussian, Q-Chem, ORCA, TeraChem and PySCF only (not CFOUR, Molpro or
any other program). The mapping page lists
them under "Exceptions to rules 1 and 3".

## Module layout

The adapter's code is in `tckdb_arc/`. `adapter.py` holds the `TCKDBAdapter` class, the tables only
the class reads, and the re-exports. The rest is in sibling modules, each importing only the ones
listed before it, and `tckdb_arc.adapter` still exports every name that moved.

- `self_check.py` renders the sidecar warning dict of one of the adapter's own findings.
- `geometry.py` normalises xyz text, checks isotope lists and builds the geometry block.
- `levels.py` resolves the level a calculation ran at, compares levels, and reads ARC's adaptive and restart markers.
- `calculations.py` holds the calculation keys, the small result-payload builders and the readers of a calculation's route, reuse and final settings.
- `path_search.py` resolves the log field of a transition-state guess, reads xTB and GSM node outputs, and holds the IRC level, direction and zero-energy reference.
- `thermo.py` holds the checks that decide whether an enthalpy is a formation enthalpy, the applied-energy-correction helpers and the composite-energy checks.
- `provenance.py` reads the output-schema version, indexes species and transition states, and reads software releases and data revisions.
- `statmech.py` classifies rotor and mode treatments and lists the calculations a statmech block cites.
- `kinetics.py` holds the kinetics determination key, the stated interpretation of an Arkane-stamped fit, tunneling labels and electron counts.
- `reactions.py` holds reaction participant slots, the transition-state atom-map slots and the transition-state SMILES handle.
- `core_aliases.py` binds the core's unit maps, reaction-flattening tables and rule helpers under the adapter's names, and wraps the unit, NASA and thermo-point builders so they log through the package logger.
- `level_payloads.py` turns ARC's level into a TCKDB level reference and builds the energy-level declaration and the levels a conformer states.
- `calculation_payloads.py` builds the frequency, single-point and monatomic result payloads, serialises constraints, and anchors Hessian and point geometries.
- `thermo_payloads.py` builds the applied energy corrections and the thermo block, and withholds energies a G4 loader shifted.
- `statmech_payloads.py` builds the statmech block, its torsions and rejected torsions, the frequency scale factor reference and the scan entries.
- `kinetics_payloads.py` builds the kinetics block and declares the level of its source energies.
- `path_payloads.py` builds the IRC and path-search result payloads.
- `ts_evidence_payloads.py` builds the IRC, energy-ordering and imaginary-mode evidence of a transition state.
- `reaction_payloads.py` builds the stated participants of a reaction and its atom map, and the reaction family fields (a listed family as its listed name alone, a near match omitted with `reaction_family_near_match_omitted`, any other unlisted name with `reaction_family_not_listed`).
- `arkane_kinetics.py` reads the reverse rate Arkane reports for a reaction in the project's kinetics `output.py` (it decides a kinetics block's `reversible`).
- `thermo_target.py` decides a thermo block's `thermodynamic_target` by calling TCKDB's `thermo_target_from_structure` with the species' SMILES and the rotor facts output.yml states (the rotors Arkane used from output 1.3, the succeeded scans and their delocalised marks from 1.4), sends the thermo block without a target when the SMILES is missing or unreadable (`thermo_target_not_decidable` says so), or refuses the species when its facts contradict each other; a target decided by the structure is marked in the thermo `note`.
- `molpro_method.py` names the method a Molpro single point's energy was taken at: the one `output.yml` states (`sp_energy_method_taken`), else `ccsd(t)-f12b`, or `mrci+q` where the recorded energy equals the attached log's Davidson line.
- `finding_warnings.py` holds the `_warn_*` functions that log a finding and return its sidecar warning.

The modules that were already separate:

- `adaptive.py` reads `restart.yml` and `input.yml` for the adaptive-level and IRC-level markers and the `compute_rates` flag `output.yml` lacks.
- `arc13.py` reads what `output.yml` schema 1.3 states about levels, programs, routes and isotopes.
- `evidence.py` reads ARC's parser evidence and the older TCKDB evidence sidecars.
- `orca_neb.py` reads the converged band of an ORCA NEB run from its log.
- `config.py` parses the `tckdb` block of `input.yml`.
- `sweep.py` and `cli.py` run the upload sweep over a project's `output.yml` (or the file `--output-file` names), from ARC and from the command line. `run_upload_sweep` takes an optional `output_path` for it.
- `output_upgrade.py` upgrades a 1.3 `output.yml` to 1.4 and completes an earlier 1.4 one; it is the one module that imports ARC when loaded, and only `_arc_optional.require_arc_output_upgrade` loads it.
- `output_upgrade_schema.py` validates its result against ARC's schema, with the allowance for an upgraded document.
- `upgrade_cli.py` is its command, `tckdb-arc-upgrade-output`.
- `label_commits_cli.py` is the command `tckdb-arc-label-commits`, which finds the ARC commit of each job of a finished run.
- `correct_output_cli.py` is the command `tckdb-arc-correct-output`, which also corrects the input geometries of the optimizations.
- `warning_codes.py` is the registry of the warning codes the adapter emits.
- `idempotency.py` binds the core's idempotency-key inputs to the `arc` namespace.
- `constraints.py`, `level_rules.py` and `payload_writer.py` are compatibility modules that forward their old public names to `tckdb_core`.
- `_compat.py` builds the deprecation forwarding those three modules use.
- `_logging.py` owns the package logger.
- `_vendor.py` holds `read_yaml_file`, ported from ARC, and re-exports the core's xyz helpers and constants.
- `_arc_optional.py` is the guarded, lazy import boundary for ARC: its ESS parsers, and what the `output.yml` upgrader uses.

The adapter module and the modules split out of it log through the one `tckdb_arc` logger object in
`_logging.py`; `adaptive.py` and `orca_neb.py` use their own child loggers (`tckdb_arc.adaptive`,
`tckdb_arc.orca_neb`). Tests that capture log records patch the methods of that logger
(`mock.patch.object(tckdb_arc._logging.logger, "warning")`); replacing the name `tckdb_arc.adapter.logger`
redirects only the `TCKDBAdapter` class and the upload pipeline it calls.
A test that patches another name on a module of the adapter patches it on the module whose code looks
it up; `tests/test_adapter_module_surface.py` lists those names and checks the list against the tests.

## Tests

```bash
pip install -e "../../tckdb_core[test]" -e ".[test]"
python -m pytest
```

Tests that import ARC skip when ARC is not on the path (`test_output_upgrade.py` also when that ARC writes another output
schema than 1.4). See the repository README for the
backend comparison tests and the live integration gate.

## Changes

See [CHANGELOG.md](https://github.com/TCKDB/tckdb-adapters/blob/main/adapters/tckdb_arc/CHANGELOG.md).
