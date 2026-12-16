# tckdb-adapters-core

[![tckdb-adapters-core](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FTCKDB%2Ftckdb-adapters%2Fmain%2Ftckdb_core%2Fpyproject.toml&query=%24.project.version&label=tckdb-adapters-core)](https://github.com/TCKDB/tckdb-adapters/blob/main/tckdb_core/CHANGELOG.md)

The part of a TCKDB upload adapter that does not depend on which tool produced the data. A
producer adapter (`tckdb_arc` today) reads its tool's output and builds TCKDB payloads.
This package takes over once a payload exists, and it also holds the helpers that every
producer would otherwise write the same way.

To write an adapter on top of it, read
[`docs/writing_an_adapter.md`](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/writing_an_adapter.md).

## What belongs here

Anything that would be reused **verbatim** by another producer targeting the same
TCKDB contract, and **nothing that reads a producer's output format**.

| Module | What it holds |
|--------|---------------|
| `payload_writer` | Writes the payload JSON once and the sidecar eagerly, in one subdirectory per payload kind; sidecar and replay types. |
| `uploader` | `TCKDBUploaderBase`: readiness probe with backoff, the client's retry policy, POST, sidecar bookkeeping (status, response, server warnings, request ids, the server's error code on a failure), strict mode, artifact batches. |
| `standalone` | `submit_standalone` (a method of `TCKDBUploaderBase`) and `STANDALONE_ROUTES`: posts a finished thermo, kinetics, statmech, transport, reaction, network or pressure-dependent network request. It validates the request against the route's shipped JSON Schema (shape only), attaches `config.rights`, writes the payload and sidecar, and uploads with the same readiness, idempotency and strict-mode behaviour as the other routes. It builds none of these requests. |
| `validation` | `ROUTE_SCHEMAS` (the one endpoint-to-contract table, read by `standalone` and the test kit), the cached validators, `request_findings` (the published pydantic model where there is one, as the server runs it; the JSON Schema for the standalone routes) and `PayloadContractError`. `TCKDBUploaderBase` runs it before every POST, artifact batches included; a request that fails is not posted and its sidecar is `failed` with `payload_failed_local_validation`. `config.validate_before_upload = False` turns it off. |
| `outcomes` | `UploadOutcome`, `ArtifactUploadOutcome`, `TCKDBReadinessError`. |
| `constants` | Route endpoints and payload kinds (the four built routes, artifacts and the seven standalone record routes), the readiness retry policy, and the `origin_kind` values and log-file extensions read from tckdb-schemas. |
| `artifact_wire` | How an attached file is written into a request, as it is or as one zstd frame (`content_encoding`): `artifact_body`, the zstd fields of a planned file (the client's `zstd_wire_fields`, checked against the digest and size declared when it was planned) and `frame_bytes`, the wire size the client counts a frame as. The uploader, the pre-POST check and the test kit share it. |
| `idempotency` | Idempotency-key composition. The key namespace is a required argument. |
| `config` | Config fields and defaults, API-key resolution (env, key file, dotenv file), the artifact kinds read from tckdb-schemas. No parser. |
| `level_rules` | Replica of TCKDB's level-of-theory identity (folded dispersion, hash), which tckdb-schemas does not ship. The method identity key is imported from `tckdb_schemas.method_names`. |
| `deck_qualifiers` | `qualifiers_from_deck(program, text)`: the typed level qualifiers (`pno_truncation`, `ri_approximation`, `relativistic_hamiltonian`, `core_treatment`) an ORCA or Gaussian input deck states, with conflict detection and a shape check; `agree_with_echo` lets a log echo veto a field. `level_rules.levels_agree` compares a level that carries qualifiers with one that states none. |
| `method_families` | `method_family` and `ONE_ELECTRON_EXEMPT_FAMILIES`, a thin surface over `tckdb_schemas.method_families`, and `level_method_name`, the spin prefix read off `tckdb_schemas.method_keys`. |
| `constraints` | Held-fixed coordinate constraints and their serializer. |
| `keys` | Bundle-local key helpers (`safe_key_part`, `local_key_for_actor`, `calc_prefix_for_actor`). |
| `adapter_warnings` | `AdapterWarning` and `WarningSink`: the sidecar's warning dict shape, with the producer tag as a parameter. |
| `warning_codes` | `CodedEnum` (a code string plus a one-line description), `CoreWarning` (the codes this package emits) and `registry()`. A producer defines its own codes the same way. |
| `thermo_numerics` | `build_nasa_block`, `build_thermo_points`, `nasa_h298_kj_mol`: NASA-7 and Cp/H/S/G point shaping from neutral mappings. |
| `reaction_family` | `classify_reaction_family(name)`: `ABSENT`, `LISTED` (with the listed spelling in `canonical`), `NEAR_MATCH` (not listed and TCKDB's `suggest_reaction_families` returns names) or `NOT_LISTED`. `reaction_family_fields(family, source_note)`: the `reaction_family`, `reaction_family_source_note` and `reaction_family_not_listed` fields of a reaction block. A listed name (any spelling or alias TCKDB maps) is sent as the listed name, a `NOT_LISTED` name with the flag and its note, and a near match with nothing: the caller classifies first and reports the omission. `is_listed_reaction_family`, `suggested_reaction_families`. |
| `thermo_target` | `thermodynamic_target(kind, ...)`: the block that says what a thermo record's values describe (TCKDB accepts a record without it and holds it back from approval; `equilibrium_ensemble`, or `single_conformer` naming `conformer_key` or `conformer_group_ref`), checked with TCKDB's own rule. Which kind a record states is the producer's decision. |
| `rmg_units` | RMG kinetics-unit strings to TCKDB's `ArrheniusAUnits` / `ActivationEnergyUnits` (`a_units_to_tckdb`, `ea_units_to_tckdb`). |
| `reaction_flatten` | `flatten_result_fields` / `flatten_all_reaction_calcs`: wrapped `opt_result`/`freq_result`/`sp_result` to the computed-reaction route's flat fields, with the completeness guard. |
| `composition` | Element symbols from an xyz string or a formula, a formula string, the single-atom test. |
| `xyz`, `physical_constants` | Element data, `xyz_from_data` / `check_xyz_dict` / `xyz_to_str`, and `E_h_kJmol` (ported from ARC; the one definition of the hartree-to-kJ/mol factor). |
| `isotopes` | The isotope rule for geometries (`species_geometry_isotope_mismatch`): substitutions, SMILES multisets, reconciliation error, the geometry block. |
| `route_level` | Route line vs level comparison (`route_method_basis`, `route_contradicts_level`). |
| `software_release` | `split_version_banner`: an ESS banner split into version, revision and build as TCKDB would. |
| `kinetics_block` | `arrhenius_fields(...)` (a rate's plain values and TCKDB unit enums to the Arrhenius fields, with structured findings for what it leaves out), `source_calculation_links(...)` (the kinetics `source_calculations`, with optional `reaction_path_point` links), `mark_interpretation(...)` (a producer's interpretation sentence on the block's `note` and in the sidecar), `calculation_multiplicities` and `reused_result_origin`, and `fit_modified_arrhenius(...)` (an unweighted least-squares modified-Arrhenius fit of a rate table; it marks nothing). |
| `barrierless` | `barrierless_block(BarrierlessFacts)` (the `barrierless` dict of a kinetics fit from plain values, leaving out what is not stated or what TCKDB would refuse, with returned findings), `kinetics_artifact(path, kind, ...)` (one attached file, extension checked against TCKDB's allowlist, never renamed), `symmetry_findings(block)` (TCKDB's symmetry-factor judgement of the block that is sent, as findings; never refuses). |
| `ess_logs` | `read_gaussian_log(path_or_text)`: a Gaussian 09/16 log as a frozen `GaussianLog` (banner, route, charge and multiplicity, final geometry, SCF energy, frequencies, ZPE, rotational symmetry number, point group, `<S**2>`, frozen bonds, every job step; `None` where the log is silent; a log whose steps run at different levels is refused) and `level_of_theory(log)`; errors are `EssLogReadError` with an `EssLogReadCode`. Reads no producer's files and emits no warnings. |
| `rules` | TCKDB rule pre-checks with the producer's facts as arguments: `energy_level_declaration` (`assert_role_consistency`), `kinetics_energy_level_assessment` (per-participant kinetics spin), `designate_reaction_coordinate_index` (the window rule), `designate_by_tau` (the tau rule), `describe_level`. |
| `ts_evidence` | Transition-state `validation_evidence` record shapes (`irc_record`, `energy_ordering_record`, `imaginary_mode_record`) and the numeric rule that a pass its own energies contradict is not sent. |
| `ts_evidence_rules` | `offline_evidence_errors`: an offline replica of the server's evidence rules, to run on any built request. |
| `testing` | The test kit (below). Needs `pytest`; never imported by the runtime package. |

## What does not belong here

- Reading a producer's files or keys. `tests/test_core_is_producer_agnostic.py` fails if a
  module under `tckdb_core` imports `arc` or `tckdb_arc`, or names `output.yml`,
  `parser_evidence`, `restart.yml` or `arc.`.
- Chemistry mappings that depend on how a producer states its results.
- Producer defaults. A producer sets `PRODUCER_TAG`, `PRODUCER_NAME` and
  `IDEMPOTENCY_NAMESPACE` on its `TCKDBUploaderBase` subclass. The core has no default for
  the tag or the namespace that would be right for anyone.
- Replicas of rules that `tckdb-schemas` ships. Import them. The replicas that remain
  (`level_rules`, parts of `rules`) cover rules that exist only in TCKDB's backend, and
  each has a parity test against it.

## Writing a producer

```python
from tckdb_core.adapter_warnings import WarningSink
from tckdb_core.constants import COMPUTED_SPECIES_ENDPOINT, COMPUTED_SPECIES_KIND
from tckdb_core.payload_writer import PayloadWriter
from tckdb_core.uploader import TCKDBUploaderBase
from tckdb_core.warning_codes import CodedEnum


class MyToolWarning(CodedEnum):
    REFERENCE_PRESSURE_NOT_STATED = (
        "thermo_reference_pressure_not_stated",
        "The source records no standard-state pressure, so reference_pressure_bar is omitted.",
    )


class MyToolAdapter(TCKDBUploaderBase):
    PRODUCER_TAG = "tckdb_mytool"       # your own warnings: source "tckdb_mytool_self_check"
    PRODUCER_NAME = "MyTool"
    IDEMPOTENCY_NAMESPACE = "mytool"    # keys: "mytool:<project>:..."
    LOGGER_NAME = "tckdb_mytool"

    def _build_species_payload(self, record, warnings):
        # The producer's own mapping. A real one builds the whole request and
        # reports each omission through a registered code. This request is a
        # placeholder: before the POST the core checks the finished request against
        # the contract (`validate_before_upload`), and a real one is a whole
        # ComputedSpeciesUploadRequest.
        warnings.add(
            MyToolWarning.REFERENCE_PRESSURE_NOT_STATED,
            f"{record.label} states no standard-state pressure",
            "thermo.reference_pressure_bar",
            action="reference_pressure_omitted",
        )
        return {"species_entry": {"smiles": record.smiles}}

    def submit_species(self, record):
        if not self._config.enabled:
            return None
        warnings = WarningSink(self.PRODUCER_TAG)
        payload = self._build_species_payload(record, warnings)
        return self._write_and_upload(
            payload=payload, kind=COMPUTED_SPECIES_KIND, endpoint=COMPUTED_SPECIES_ENDPOINT,
            label=record.label, project_label=self._config.project_label,
            species_label=record.label, conformer_label="bundle",
            subdir=PayloadWriter.COMPUTED_SPECIES_SUBDIR, warnings=warnings)
```

For a thermo, kinetics, statmech, transport, reaction or network request, skip all of that:
build the request yourself and call `self.submit_standalone("thermo", request, label=...)`. The
core adds what the sequence below does after the build, and refuses a request the shipped
JSON Schema rejects. It does not build these requests; that stays in your package.

The order is fixed: build the payload, write it with its sidecar, then upload.
`_write_and_upload` does the part after the build: it sets `config.rights` on the payload
(overwriting), builds the idempotency key from the finished payload, writes the payload and
its sidecar, and finishes as skipped or uploads. Run your pre-checks before calling it. The
base class owns everything after the write: the readiness probe with backoff, the POST, the
sidecar's status, response, warnings and request ids, strict mode, and artifact batches
(`_prepare_artifact_upload`, `_upload_artifact_batch`). A producer that uploads a calculation's
log or input file calls `submit_artifacts_for_calculation(species_label=..., calculation_ref=...,
file_path=...)`, or `submit_artifact_batch_for_calculation(...)` for several files, with the
`calc_` ref from the upload response; the base class builds the sidecars and keys and posts one
request per calculation, or several when the files total more than the client's 64 MiB inline
budget (the first request keeps the plain key, later ones end in `artifact-batch-2`, `-3`; each
request is stored or refused whole, and when one fails the sidecars of the earlier ones stay
`uploaded`). It reads the project label from the config, else from your
`_project_label_for(output_doc)`.

The client the base class builds carries a retry policy made from `config.retry_max_attempts`
(default 3, the first attempt included; `1` sends no policy) and `config.retry_backoff_seconds`
(default 1.0). `tckdb-client` decides what is replayed: a `GET`, or a `POST` that carries an
`Idempotency-Key`, after a connection failure, a timeout, or a 429, 502, 503 or 504. A
`client_factory` builds the whole client, so the core sets nothing on it. When an upload fails
with a server error `code`, the sidecar and the outcome record it as `server_error_code`.

Hooks to override when needed: `_log` (the logger the pipeline writes to),
`_sleep_between_probes`, `_sleep_between_retries` (the wait between the client's replays),
`_project_label_for(output_doc)` and `_log_readiness_recovery`.

### Logging

The logger belongs to the producer, so two producers can live in one process.
`TCKDBUploaderBase` logs through `self._log`, which is `logging.getLogger(cls.LOGGER_NAME)`
(`"tckdb_core"` by default). A producer sets `LOGGER_NAME`, or overrides the `_log`
property to return a logger object of its own. Free functions here that log
(`serialize_constraints`, `build_nasa_block`, `a_units_to_tckdb`, ...) take a keyword
`log=`; without one the record goes to the `tckdb_core` logger.

### Warning codes

Findings are emitted as `AdapterWarning(code, message, field, context)` or through
`WarningSink.add`, which renders the sidecar dict
`{code, message, field, context: {source: "<producer>_self_check", ...}}`. Codes are
members of a `CodedEnum` registry. The core's own are `CoreWarning`. A producer registers
its own enum and generates its code table from it; the ARC adapter's table is
`docs/contract/WARNING_CODES.md`.

## Test kit: `tckdb_core.testing`

Any adapter's tests can import it. It imports `pytest` at module level, so it needs the
`[test]` extra. `tckdb_core/__init__` does not import it, and the runtime package works
without `pytest`. (`jsonschema` is a runtime dependency since 0.5.11, for `standalone`.)

| Module | Use |
|--------|-----|
| `contract` | `contract_validate(model, payload)`, `assert_request_is_accepted`, `REQUEST_MODELS` (only the routes whose request model tckdb-schemas publishes), `ROUTE_SCHEMAS` (every route the core carries; the same table `tckdb_core.validation` checks requests with before the POST), and `TARGET_SCHEMAS_LINE`, the one tckdb-schemas line every suite pins. Validates with the published pydantic model when there is one, then the shipped JSON Schema. |
| `contract_hook` | `contract_checks_fixture(adapter_cls=..., payload_builders={"_build_x": "<schema name>", ...})`: the autouse fixture that checks every request the adapter builds. `register_markers(config)` registers `payload_refused_by_contract`. An adapter's `conftest.py` names its own builders. |
| `contract_pin` | The four assertions of a package's `test_contract_pin.py`: installed tckdb-schemas line, `pyproject.toml` bound, contract document stamp, a shipped schema for every route. |
| `stubs` | `StubClient`, `StubResponse`, `SequencedReadyzClient` and `upload_calls`: stand-ins for `TCKDBClient`, handed to an adapter through `client_factory`. |
| `backend_import` | `backend_modules()` / `backend_level_hash()` / `backend_deck_qualifier_parsers()`: import TCKDB's backend identity rules and its ORCA and Gaussian deck parsers from `TCKDB_BACKEND_PATH`. `TCKDB_REQUIRE_BACKEND=1` turns "unavailable" into a failure. |
| `live` | The opt-in live gate: loopback and isolated-backend guards, retrying reads, settled row counts, the commit probe, and `live_tckdb_fixture()` for an integration `conftest.py` to register. |

## Public API

The modules in the table at the top are public, except names with a leading underscore.
Underscore-prefixed names are internals shared by the packages in this repository and can
change in any release. Helpers that used to carry an underscore and are now public
(`keys.safe_key_part`, `isotopes.xyz_symbols`, `outcomes.PreparedArtifactUpload`,
`uploader.artifact_batch_digest` and the others listed under 0.5.8 in the changelog) keep
their old names as aliases.

Import from `tckdb_core`, never through a producer package. `tckdb_arc` forwards the
public names of its old modules with a `DeprecationWarning`.

## Tests

```bash
pip install -e ".[test]"
TCKDB_BACKEND_PATH=/path/to/TCKDB/backend TCKDB_REQUIRE_BACKEND=1 python -m pytest -q
```

Without `TCKDB_BACKEND_PATH` the backend comparison of `level_rules` and of `deck_qualifiers` (against
TCKDB's ORCA and Gaussian deck parsers) skips.

## Changes

See [CHANGELOG.md](https://github.com/TCKDB/tckdb-adapters/blob/main/tckdb_core/CHANGELOG.md).
