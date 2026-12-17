# Uploading a deposit

`tckdb-mess-upload` reads a [deposit map](deposit-map.md) and the files it names, runs the checks, builds one
computed-reaction request, writes it to disk and posts it to `/uploads/computed-reaction`. The calculation logs that do
not travel inside the request are posted to their calculations afterwards.

!!! warning "Variational deposits need TCKDB 0.231.0 or later"
    A `variational_tst_scan` deposit needs a TCKDB server at 0.231.0 or later. From that release a path point's
    constrained optimisation sits alone in a conformer group of its own, so the points no longer chain to the adduct's
    minimum, none becomes the adduct's representative geometry and no `conformer_basin_wide` is emitted; an earlier server
    does all three, as described under "The conformer groups" in
    [what goes where](../../contract/MESS_MAPPING.md#the-path-points). Every path point's group still appears as an extra
    conformer in the adduct's conformer list; TCKDB knows, and it is a TCKDB follow-up. Uploading such a deposit waits
    for the depositor's own judgement on that listing. No code stops an upload: use `--offline` to look at one. `vrc_tst`
    and `phase_space_theory` deposits are not affected.

## Command line

```text
tckdb-mess-upload deposit.yml [--config PATH] [--offline] [--strict]
                  [--base-url URL] [--api-key-env NAME] [--api-key-file PATH] [--api-key-env-file PATH]
                  [--payload-dir DIR] [--project-label LABEL]
```

| Option | Meaning |
|---|---|
| `deposit.yml` | The deposit map. |
| `--config PATH` | A YAML file with a `tckdb:` block (below). The options that follow override it. |
| `--offline` | Set `upload: false`. The command writes the payload, the sidecar and the artifact plan and contacts nothing: no key lookup, no readiness probe, no request. |
| `--strict` | Set `strict: true` (below). |
| `--base-url URL` | The TCKDB API base URL. It is required unless `--offline` is given. |
| `--api-key-env NAME`, `--api-key-file PATH`, `--api-key-env-file PATH` | Where the API key comes from. The environment variable wins (default `TCKDB_API_KEY`); then a file that holds only the key; then a dotenv-style file with a `TCKDB_API_KEY` line, which is parsed and never executed. A key is never read from the configuration file itself. |
| `--payload-dir DIR` | Where payloads are written. A relative path is resolved against the map's directory (default `tckdb_payloads`). |
| `--project-label LABEL` | A label that goes into the idempotency key. |

There is no option to name another MESS output: the map is the depositor's statement of which files to send, and
`mess_output` in it is the one read.

Exit codes: `0` when the request was uploaded or, offline, written. `1` when the deposit was refused (nothing was
posted), the request itself failed, or strict mode raised. `2` for an input or command-line error: a map that does not
exist, an invalid configuration (an unknown key, a value of the wrong type), an API key file that cannot be read, no
server address on a real upload; nothing is written for any of these. A calculation log that could not be attached after
the bundle was uploaded is not an exit code of its own in a lax run: see the next section.

## The configuration file

```yaml
tckdb:
  base_url: http://localhost:8000/api/v1
  api_key_env: TCKDB_API_KEY
  payload_dir: tckdb_payloads
  upload: true
  strict: false
  project_label: ch3-h-2026
  artifacts: {upload: true, kinds: [output_log], max_size_mb: 50, content_encoding: zstd}
  rights: {license: CC-BY-4.0, depositor_attests_right_to_license: true}
```

The fields and their defaults are the core's `TCKDBConfig`: `preflight`, `validate_before_upload`, `timeout_seconds`,
`retry_max_attempts` and `retry_backoff_seconds` are read too, with the meaning they have for every adapter (see
[the core](../../core/index.md)). An unknown key is refused, so a misspelt `strcit: true` does not run a lax upload.
`rights` is checked against TCKDB's `DepositRights` model and sent with the request. A value of the wrong type is an
input error that names the key (exit `2`): a quoted `strict: "false"` is a string, not false, and is refused instead of
being read as true.

## What is written

For a map named `deposit.yml`, under `<payload_dir>/computed_reaction/`:

| File | Holds |
|---|---|
| `deposit.payload.json` | The request, exactly as it is posted. It is written before any network call, so a crash leaves it on disk. |
| `deposit.meta.json` | The core's sidecar: the endpoint, the idempotency key, the status (`pending`, `skipped`, `uploaded` or `failed`), the server's response and request ids, and `warnings`: every finding the checks and the builder reported, then the server's own. |
| `deposit.artifact_plan.json` | The logs that are posted to the request's calculations after it is accepted (calculation key, owner, kind, file), and what the checks decided: the barrier, the method, the finding codes and the encoding. The payload does not depend on this list. |

A second run moves the earlier payload and sidecar into an `archive/` directory before it writes the new pair. The
plan is replaced. A deposit whose idempotency key cannot be built (for example a very long `--project-label`) is a refusal
and writes none of the three.

## The idempotency key

The key is `mess:[<project>:]<reactants>_to_<products>:<barrier>:computed_reaction:<hash>`, where the two sides are the
bundle's species keys (for CH3 + H to CH4: `CH3-H_to_W1`) and the hash is a digest of the finished payload with every
attached file reduced to its kind, name, SHA-256, size and, for a flux file, its `mess_barrier_label`. The same
deposit gives the same key on every run, whatever the transport (`zstd` or `identity`) of the files. A change to a
file, the map or the adapter's mapping gives a new key, and TCKDB then records the upload as a new deposit.

## After the bundle: the logs

Each calculation's `freq` log travels inside the request; the `opt` and `sp` logs are posted to
`/calculations/{calculation_ref}/artifacts`, by the `calc_` ref the response names for each calculation key, one request
per calculation. A log whose first bytes carry no program banner TCKDB recognises is sent as `ancillary` instead (the
file name gains `.txt`), because TCKDB would refuse it as an `output_log` and refuse the whole deposit with it.

The `artifacts` settings are applied to every Gaussian log, the ones inside the request as well as the ones posted after
it, before the request is built. With `artifacts.upload: false`, or `kinds` without `output_log`, no log is attached. A
log that is not on disk, or is larger than `artifacts.max_size_mb`, is attached nowhere and reported once in the sidecar
(`artifact_file_missing`, `artifact_over_size_cap`); the request is built without it and the artifact plan does not list
it. TCKDB's own cap of one artifact applies besides: the builder checks the MESS and VaReCoF files against it.

A log that the server refused or that could not be attached after the bundle was accepted is reported in the sidecar
as `artifact_not_attached`; the bundle itself stays `uploaded`. In a lax run the command still exits `0`, as
`tckdb-arc-upload` does, because the bundle is deposited, and it names each file on stderr and says where the sidecar is:

```text
warning: not attached: output_log ch4_opt_freq.log of calculation CH4_opt (failed): ...
warning: the bundle was uploaded; 3 calculation log(s) were not attached. The sidecar records each: .../deposit.meta.json
```

The calculation is then deposited without that log, and a record that cites it for an energy or frequency role stays
reference tier at TCKDB until it is attached by the calculation's ref.

## Strict mode

Strict mode is the core's. Without it, a failure is recorded in the sidecar, the outcome's status is `failed` and the
command exits `1`. With it, the same failures raise, after the sidecar is written:

- TCKDB refuses the request, or the server cannot be reached;
- the payload fails TCKDB's shipped contract before the request (`payload_failed_local_validation`; nothing is sent,
  not even a readiness probe);
- a log could not be attached to its calculation.

The last case raises after the bundle is in TCKDB: the command exits `1` and its message says that the bundle WAS
uploaded (the sidecar's status is `uploaded`), names each log not attached and gives the sidecar's path, so the exit code
is not read as "nothing was deposited". Re-running the command replays the bundle by its idempotency key.

Strict mode does not make the adapter's own findings into refusals. A deposit the checks accept is built with its
findings as warnings, in strict mode or not.

## A refused deposit

A deposit is refused when a check refuses it (for example a species the map does not map, or a frequency list that
differs from the log's) or the builder cannot state a field from what the files say. Nothing is posted and no payload is
written. The command writes `deposit.refused.meta.json` beside where the payload would be, with `status: refused`, the
error that was raised, every refusal the checks found (code, message, where, context), the checks' findings, and the
barrier and method when they could be decided, and exits `1`. An earlier payload of the same map is left alone, and the refusal file is removed when a payload is later written for the map.

## An imaginary frequency at a path point

A path point is not a minimum, so an imaginary value among the projected frequencies of a `variational_tst_scan` point
is not refused. The point's `freq` carries the frequencies exactly as the log prints them, negative values included,
and `freq_n_imag` is the count the log states. This needs a TCKDB server at 0.231.0 or later: from that release a `freq`
on a constrained conformer is exempt from the species-minimum imaginary-mode rule and TCKDB stores the modes as
deposited, while an older server refuses it (`n_imag_contradicts_minimum`). An imaginary frequency on a well or a
fragment is still refused (`mess_imaginary_frequency`). The frequencies are still compared with the MESS input's as
signed values; MESS's own `RRHO` reader accepts only positive values, so a positive MESS value is not taken as the
magnitude of a negative one in the log.

## Python

```python
from tckdb_mess import TCKDBMessUploader, parse_tckdb_config

config = parse_tckdb_config({"base_url": "http://localhost:8000/api/v1", "upload": False})
outcome = TCKDBMessUploader(config, project_directory=".").submit_barrierless("deposit.yml")
outcome.status, outcome.payload_path, outcome.sidecar_path, outcome.idempotency_key
```

`submit_barrierless` takes a map path or a loaded `Deposit`, returns `None` when the config is disabled, and raises the
first refusal as `MessReadError`. Tests pass `client_factory=` (`tckdb_core.testing.stubs`) so nothing touches a
network.

## Related pages

- [What goes where](../../contract/MESS_MAPPING.md): every field of the request, what is left out and why, and the
  adapter's two interpretations.
- [Warning codes](../../contract/MESS_WARNING_CODES.md): the findings in the sidecar.
