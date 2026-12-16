# Uploading a deposit

`tckdb-mess-upload` reads a [deposit map](deposit-map.md) and the files it names, runs the checks, builds one
computed-reaction request, writes it to disk and posts it to `/uploads/computed-reaction`. The calculation logs that do
not travel inside the request are posted to their calculations afterwards.

!!! warning "Variational deposits are on hold"
    Do not upload a `variational_tst_scan` deposit until the TCKDB release that carries its constrained-conformer fix
    ships (the version is to be stated here when it does). Until then TCKDB counts every path point's constrained
    optimisation as a defining calculation of the adduct's conformer group, so the points chain to the minimum and a
    stretched point can become the adduct's representative geometry. The effect is described under "Side effect on the
    conformer basin" in [what goes where](../../contract/MESS_MAPPING.md#the-path-points). No code stops such an upload:
    use `--offline` to look at one. `vrc_tst` and `phase_space_theory` deposits are not affected.

## Command line

```text
tckdb-mess-upload deposit.yml [--config PATH] [--offline] [--strict] [--output-file PATH]
                  [--base-url URL] [--api-key-env NAME] [--api-key-file PATH] [--api-key-env-file PATH]
                  [--payload-dir DIR] [--project-label LABEL]
```

| Option | Meaning |
|---|---|
| `deposit.yml` | The deposit map. |
| `--config PATH` | A YAML file with a `tckdb:` block (below). The options that follow override it. |
| `--offline` | Set `upload: false`. The command writes the payload, the sidecar and the artifact plan and contacts nothing: no key lookup, no readiness probe, no request. |
| `--strict` | Set `strict: true` (below). |
| `--output-file PATH` | Read this MESS output file in place of the `mess_output` the map names. A relative path is resolved against the current directory, and a file that does not exist is an error. The map's other files still resolve against the map. |
| `--base-url URL` | The TCKDB API base URL. It is required unless `--offline` is given. |
| `--api-key-env NAME`, `--api-key-file PATH`, `--api-key-env-file PATH` | Where the API key comes from. The environment variable wins (default `TCKDB_API_KEY`); then a file that holds only the key; then a dotenv-style file with a `TCKDB_API_KEY` line, which is parsed and never executed. A key is never read from the configuration file itself. |
| `--payload-dir DIR` | Where payloads are written. A relative path is resolved against the map's directory (default `tckdb_payloads`). |
| `--project-label LABEL` | A label that goes into the idempotency key. |

Exit codes: `0` when the request was uploaded or, offline, written. `1` when the deposit was refused (nothing was
posted), the upload failed, or strict mode raised. `2` for an input or command-line error: a map or output file that does
not exist, an invalid configuration, no server address on a real upload.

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
`rights` is checked against TCKDB's `DepositRights` model and sent with the request.

## What is written

For a map named `deposit.yml`, under `<payload_dir>/computed_reaction/`:

| File | Holds |
|---|---|
| `deposit.payload.json` | The request, exactly as it is posted. It is written before any network call, so a crash leaves it on disk. |
| `deposit.meta.json` | The core's sidecar: the endpoint, the idempotency key, the status (`pending`, `skipped`, `uploaded` or `failed`), the server's response and request ids, and `warnings`: every finding the checks and the builder reported, then the server's own. |
| `deposit.artifact_plan.json` | The logs that are posted to the request's calculations after it is accepted (calculation key, owner, kind, file), and what the checks decided: the barrier, the method, the finding codes and the encoding. The payload does not depend on this list. |

A second run moves the earlier payload and sidecar into an `archive/` directory before it writes the new pair. The
plan is replaced.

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
file name gains `.txt`), because TCKDB would refuse it as an `output_log` and refuse the whole deposit with it. A log that
could not be attached is reported in the sidecar as `artifact_not_attached`; the bundle itself stays `uploaded`.
`artifacts.max_size_mb` and `artifacts.upload` apply to the logs posted after the bundle. A file inside the request (a
`freq` log, the MESS and VaReCoF files) is limited by TCKDB's own cap of one artifact, which the builder checks.

## Strict mode

Strict mode is the core's. Without it, a failure is recorded in the sidecar, the outcome's status is `failed` and the
command exits `1`. With it, the same failures raise, after the sidecar is written:

- TCKDB refuses the request, or the server cannot be reached;
- the payload fails TCKDB's shipped contract before the request (`payload_failed_local_validation`; nothing is sent,
  not even a readiness probe);
- a log could not be attached to its calculation.

Strict mode does not make the adapter's own findings into refusals. A deposit the checks accept is built with its
findings as warnings, in strict mode or not.

## A refused deposit

A deposit is refused when a check refuses it (for example a species the map does not map, or a frequency list that
differs from the log's) or the builder cannot state a field from what the files say. Nothing is posted and no payload is
written. The command writes `deposit.refused.meta.json` beside where the payload would be, with `status: refused`, the
error that was raised, every refusal the checks found (code, message, where, context), the checks' findings, and the
barrier and method when they could be decided, and exits `1`. An earlier payload of the same map is left alone.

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
