# Changelog: tckdb-qcschema

Releases are listed newest first. Releases up to 0.9.7 were made from the TCKDB repository, and
their entries are in [TCKDB's changelog](https://github.com/TCKDB/TCKDB/blob/main/CHANGELOG.md).

## 0.9.13

Tracks TCKDB 6272b80 (tckdb-schemas 0.233.1, tckdb-client 0.306.0). Requires
`tckdb-client>=0.306,<0.307` and `tckdb-schemas>=0.233,<0.234` (were `>=0.211,<0.212` and
`>=0.177,<0.178`). The 0.220 contract adds the optional calculation field `output_log_absence`, which this adapter does not state
(its raw-document artifact is `ancillary`, never an `output_log`, so nothing it sends can raise `calculation_output_log_contradiction`),
and the 0.221 contract ships `tckdb_schemas.method_keys`, the rule for when two method names are one method, which this adapter does not use (it
compares no method names). The 0.216 and 0.218 contracts (the program banner an `output_log` must carry; PySCF, then TeraChem recognised) and the 0.217 one (stored selection orderings) change nothing
here (nor does the 0.219 one, an additive `barrierless` block on a computed-reaction kinetics fit: this adapter sends no kinetics): the adapter attaches no `output_log` (its raw-document artifact is `ancillary`, named `<stem>.qcschema.json`). The 0.214.1 contract (a Molpro `spin_treatment` check) and the 0.215 contract (the species identity key,
the SMILES reading and the isotope helpers in `tckdb_schemas.chemistry`, which needs RDKit) change nothing this adapter
sends: it reads no deck for a spin and computes no species identity, and it keeps its two-entry `D`/`T` table
(`exporter._HYDROGEN_ISOTOPE_SYMBOLS`) rather than depend on RDKit for it; `tests/test_hydrogen_isotope_symbols_parity.py`
compares it with TCKDB's `HYDROGEN_ISOTOPE_SYMBOLS` wherever RDKit is installed. It sends no thermo record, so the optional
`thermodynamic_target` and `enthalpy_reference_kind` of TCKDB 0.202 change nothing here, and neither does anything the 0.209,
0.210, 0.211 and 0.212 contracts add (the Arrhenius A rule and sum checks, `EnergyTransferIn` fields, the `multi_plog` model kind and `kinetics_additive_component_needs_group`): it sends no kinetics or transport record. The 0.213 and 0.214 contracts add the sum checks and sum warnings of a kinetics record for producers, which this
adapter does not send, and the 0.212.1 contract stores a program under its one canonical spelling (`Q-Chem` for `qchem`, `QChem` or
`q-chem`); none of these three contracts changes a payload built here. TCKDB 0.211 stores a Hessian whose frame is a rigid rotation of its geometry's, rotated into that frame, with the warning `hessian_frame_aligned_to_input_geometry` (a Hessian it used to leave unstored with `hessian_not_stored_geometry_mismatch`): a server-side outcome that changes no request this adapter builds. The species-record source-geometry rubric (TCKDB #1145) judges records this adapter does not send.

The raw document travels as a zstd frame. TCKDB 0.208 reads an artifact with `content_encoding: "zstd"` as one complete
zstd frame of the file in `content_base64`, with the raw file's `sha256` and `bytes` beside it, and stores and serves the
raw file. Both places the adapter attaches the raw QCSchema document send it so (`mapping.raw_document_artifact`, the
client's `zstd_wire_fields` at `DEFAULT_ZSTD_LEVEL`): the `ancillary` artifact posted to
`/calculations/{ref}/artifacts` after a conformer upload, and the drive's and its parent optimization's artifacts inline
in a scan bundle (`/uploads/computed-species`). There is no switch; the conformer request itself carries no artifact. The
duplicate pre-check searches by the raw file's digest, which is what TCKDB still stores, so it is unchanged, and the
`--allow-duplicate` keys are unchanged. A scan bundle is validated by the published model, which decodes a frame, and is
then dumped with the model's wire-form context so the request carries the frame, not the file. The idempotency keys derive from the
document's canonical digest and not from the body, so they do not depend on the encoding, and TCKDB from df7b28e4 hashes each
file as its raw content, so a resend that changes only the transport form replays the stored response of a key that TCKDB
stored (a key stored before that deploy keeps answering 409 to every retry until it expires after 30 days). `precheck_duplicate` searches
by the raw file's digest first and refuses a document TCKDB already holds (`already_imported`) before any request is
made; `--allow-duplicate` skips that refusal and mints fresh keys.

Reads. An export reads a calculation, its geometries, its Hessian and a same-level single point, none of which is a
product record, so TCKDB's reference-tier wall does not apply and no request carries `include_reference`
(`tests/test_read_walk.py` runs the real client over a mock transport and checks every request). The `export` command's
client carries the client's `RetryPolicy`: every request of an export is a GET (the search for a same-level single
point asks with `method_http="GET"`; the client's default POST is never replayed), so one that meets 503 (a statement
timeout is 503 `query_timeout`) is asked for again with the same parameters, and a scan's walk over its points
continues from that page instead of starting over. A single-point search that still fails after the replays leaves
`properties.return_energy` out and logs a warning; only a `TCKDBError` is treated so, any other exception is raised. The walk pages by `offset`, not by cursor, so `invalid_cursor` cannot
arise; it is not replayed. A timeout that outlasts the three attempts ends the export with one error line.
`--smiles` is passed to TCKDB verbatim, with no RDKit reading of its own, so a SMILES TCKDB refuses (an unbracketed
dative acceptor such as `N->B`: `species_smiles_dative_acceptor_hydrogens`) reaches the user as TCKDB's 422. The payload records
the adapter version, so its request body differs from 0.9.12's; the idempotency keys do not.

The 0.223 contract adds `pyscf` to `tckdb_schemas.ess_software_detection.SoftwareName` (the program detector now returns it for a log whose own line is `PySCF version X.Y.Z`) and to the `software` and `observed_software` values of the deposit warnings; no schema, refusal code or warning code changed, and 0.222 was never released. This adapter uses neither (its raw-document artifact is `ancillary`), so no payload changes. The 0.226 contract changes the contract text only (repeated table text is printed once; nothing it lists is dropped). The 0.229 contract exports from `tckdb_schemas.chemistry` the rotor-bond and delocalised-scan helpers (`structural_rotor_bonds`, `resonance_multiple_bonds`, `geometry_atom_map`, `delocalised_pivots`), the 0.230 one adds `tckdb_schemas.symmetry_number` (the advisory warning `statmech_external_symmetry_disagrees_with_output_log`, never a refusal; `OUTPUT_LOG_NOT_READ` gains `point_group`), and the 0.231 one isolates a conformer whose primary `opt` states `constraints` in a conformer group of its own and skips the species-minimum imaginary-mode rule for a `freq` on it (new in `tckdb_schemas.bundle_source_rules`: `is_constrained_primary`, `anchored_calculations_by_conformer_key`, `minimum_rule_exempt_conformer_keys`, `minimum_rule_exempt_calculation_keys`); no schema shape, refusal code or warning code changed in any of them. This adapter builds no statmech and no conformer group, and its raw-document artifact is never an `output_log`, so the 0.230 check has no log to read; the `import --dry-run` and `report` output of every fixture document is byte-identical on 0.223 and on 0.231. The 0.232 and 0.233 contracts (three reaction families TCKDB defines; `tckdb_schemas.output_log_ending` and two advisory output-log warnings; the refusal `current_password_incorrect`) change nothing here: its raw-document artifact is `ancillary`, and it sends no `reaction_family`. No payload changes.
An export's API-version field, which falls back to the `tckdb-client` package version when the server states none, reads
0.306.0.

## 0.9.12

Tracks TCKDB 67a812c (tckdb-schemas 0.177.3, tckdb-client 0.211.0). Requires
`tckdb-client>=0.211,<0.212` (was `>=0.210,<0.211`). Package code is unchanged. The payload records
the adapter version, so its request body differs from 0.9.11's; the idempotency keys do not.

## 0.9.11

The package moved from `tckdb_qcschema/` to `adapters/tckdb_qcschema/` in the repository. The
`Source` and `Changelog` project URLs and the README's source and changelog links name the new
path, and the checkout install is `pip install -e adapters/tckdb_qcschema`; those metadata edits
are the reason for the release. Reading, mapping, export logic, dependencies and the
`tckdb-qcschema` command are unchanged. The adapter version is recorded in what the package
produces, so the output differs from 0.9.10's only where it records that version: an imported
document's request body (the result origin's `producer`, the parser stamp and `adapter_version`
in `calculation.parameters_json`) and an exported document's `provenance.routine` and
`export_adapter_version`. The idempotency keys do not change.

The unshipped scripts follow the move: `scripts/emit_backend_corpus.py` records its source
fixtures as `tckdb-adapters:adapters/tckdb_qcschema/tests/fixtures/<case>`, and
`scripts/capture_read_fixtures.py` and `scripts/capture_scan_read_fixtures.py` write the captured
reads under `adapters/tckdb_qcschema/tests/fixtures/` of the checkout named by
`TCKDB_ADAPTERS_ROOT`.

## 0.9.10

Tracks TCKDB 292e647 (tckdb-schemas 0.177.1, tckdb-client 0.210.1). Requires
`tckdb-client>=0.210,<0.211` and `tckdb-schemas>=0.177,<0.178` (were `>=0.209,<0.210` and
`>=0.176,<0.177`). Package code is unchanged. The payload records the adapter version, so its
request body differs from 0.9.9's; the idempotency keys do not.

## 0.9.9

Requires `tckdb-client>=0.209,<0.210` and `tckdb-schemas>=0.176,<0.177` (were `>=0.208,<0.209`
and `>=0.175,<0.176`). Reading, mapping and export are unchanged. The payload records the adapter
version, so its request body differs from 0.9.8's; the idempotency keys do not.

## 0.9.8

The package lives in this repository, at `tckdb_qcschema/`, with its history. Reading, mapping,
export, dependencies and the `tckdb-qcschema` command are unchanged.

- The payload records the adapter version (the result origin's `producer`, the parser stamp, and
  `adapter_version` in `calculation.parameters_json`), so a document imported under 0.9.8 has a
  different request body than under 0.9.7. The idempotency keys come from the document, not the
  payload, and are unchanged.
- The project URLs and the README's links name the tckdb-adapters repository, and the changelog
  is this file. From a checkout, the install is `pip install -e tckdb_qcschema`.
- `tests/test_report_coverage.py` reads the Psi4 B3LYP/def2-TZVP water Hessian (families v1 and
  v2) from `tests/fixtures/interchange/`, byte-identical copies of the documents in TCKDB's
  `backend/tests/fixtures/qcschema/water_b3lyp_def2tzvp_psi4/`. It no longer reads TCKDB's backend
  corpus: its eight route documents are byte-identical to the adapter's own fixtures, which the test
  already covers.
- `tests/test_package_version.py` reads the package's own `pyproject.toml` instead of the TCKDB
  client's.
- `scripts/emit_backend_corpus.py` takes `--tckdb <TCKDB checkout>` for the corpus it writes, and
  records its source fixtures as `tckdb-adapters:tckdb_qcschema/tests/fixtures/<case>`.
  `scripts/capture_read_fixtures.py` and `scripts/capture_scan_read_fixtures.py`, which run from a
  TCKDB checkout, write the captured reads into the tckdb-adapters checkout named by
  `TCKDB_ADAPTERS_ROOT`.
