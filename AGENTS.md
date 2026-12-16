# tckdb-adapters

Producer adapters that turn a tool's output into TCKDB upload payloads. `tckdb_core/`
(`tckdb-adapters-core`) is the shared, producer-agnostic core, at the repository root. Every
adapter is a package under `adapters/`. `adapters/tckdb_arc/` is the ARC adapter.
`adapters/tckdb_chemkin/` (`tckdb-chemkin`) and `adapters/tckdb_qcschema/` (`tckdb-qcschema`) are
file-format adapters for CHEMKIN mechanisms and MolSSI QCSchema documents; they import
`tckdb-client` and `tckdb-schemas` directly and do not use the core. `adapters/tckdb_mess/`
(`tckdb-mess`) reads MESS and VaReCoF files (readers, the deposit map and its log checks), builds the barrierless
bundle and uploads it (`TCKDBMessUploader`, the `tckdb-mess-upload` command; variational deposits need TCKDB 0.231.0 or later and wait
for the depositor's own judgement on the extra path-point conformers TCKDB lists). It subclasses the core's uploader and uses its warning registry and sidecar
shape. A new producer adapter is a
sibling package `adapters/tckdb_<producer>/`. (`adapters/` is the directory of adapter source
packages; `docs/adapters/` is the documentation site's section about them and holds no code.)

TCKDB decides the contract. The adapter conforms.

## Pointers

- Building a new adapter, or adding a route to the core: read `docs/writing_an_adapter.md`
  first. It has the scaffold, the submit sequence and the table of routes the core covers.
- Changing what the ARC adapter sends: read `docs/contract/ARC_MAPPING.md`, then update it
  in the same change.
- Moving the TCKDB pin, or reviewing a `chore/tckdb-drift-*` pull request: read
  `docs/tckdb_pin.md`.
- Running the live gate: read `docs/contract/INTEGRATION_GATE.md`.
- Releasing a package to PyPI, or changing `.github/workflows/publish-python.yml` or
  `tools/python_release.py`: read `docs/publishing.md`.
- Adding a documentation page: add it to `nav` in `mkdocs.yml`. `mkdocs build --strict` is
  the check; it must pass with no warnings. The site is built from `docs/`, `mkdocs.yml`,
  the READMEs, the changelogs and `CONTRIBUTING.md`. Install `requirements-docs.txt` in a
  separate virtualenv, never in the one the test suite uses.

## Read the producer contract before changing a mapping

Before changing any mapping from a producer's output to a TCKDB payload, read the contract
from the installed tckdb-schemas:

```bash
python -m tckdb_schemas.contract --print
python -m tckdb_schemas.contract --since <the tckdb-schemas version this adapter last targeted>
```

The second command shows what moved. The contract is generated from TCKDB's own routes,
models and refusal-code catalogue. It is the authority on what TCKDB accepts; memory and
ARC or RMG conventions are not.

## Send only what the source states

- When the source does not state a convention the contract requires (for example
  `enthalpy_reference_kind` or `reference_pressure_bar`), refuse to build that block or
  omit the field, and report a registered warning code. Add no new default.
- An interpretation may be sent only when it is visibly marked as one in the payload and
  in the sidecar. The pattern is `_kinetics_declarations` in
  `adapters/tckdb_arc/tckdb_arc/kinetics.py`: `claim_origin: depositor_interpretation`, a closing
  sentence in the kinetics `note`, and the `kinetics_declarations_interpreted` warning.
  Sending a new interpretation is the repository owner's decision. Ask before adding one.
- The ARC adapter has five documented exceptions to the two rules above: `formation_298k`
  for pre-1.2 output under the heuristic checks, the opt level on an IRC calculation
  (`irc_level_assumed_opt_level`), the `thermodynamic_target` where ARC states no rotor counts that decide it
  (TCKDB's own function decides from the SMILES; `thermo_target_declared` records its `source`) or only a
  pre-1.3 torsion `treatment` label, read as Arkane's use when a freq Hessian was found (marked in the sidecar's
  `rotor_facts_note` and in the thermo `note`), and the method of a Molpro single point in a document with no
  `sp_energy_method_taken` key (schema below 1.4): the adapter names it from its knowledge of ARC's parser
  (`ccsd(t)-f12b`, right only for the ARC writers from before ARC PR #1181) or from the recorded single-point energy and
  the attached log (`mrci+q`, in a 1.4 or later document too where nothing is stated for the energy) and reports it as `molpro_method_declared_as_taken`; an `mrci` the log cannot confirm
  keeps the recorded method with `molpro_method_not_confirmed`. A method `output.yml` does state is declared as stated
  and is not an exception (reason `stated_by_output_yml`); a stated value that does not fit the recorded method, or
  is unknown, is not sent and is reported as `molpro_method_not_confirmed`, as is a `ccsd(t)-f12` single point in a 1.4 or
  later document with nothing stated for its energy (no F12b is inferred).
  The fifth exception is the `spin_treatment` of a calculation whose deck and `scf_reference` state none, for a species or
  transition state of multiplicity above 1: `unrestricted`, ARC's own rule, applied only to the programs whose ARC writer
  composes an open-shell job unrestricted (`is_species_restricted` through `is_restricted` in the Gaussian, Q-Chem, ORCA
  including its NEB writer and TeraChem writers, and UKS in PySCF), and only at a level that has an SCF reference (a
  force-field, composite or semi-empirical level, or one of unknown method type, gets none). CFOUR, Molpro and any other
  or unknown program get no rule: a Molpro job is decided by its deck alone (`scf_reference` is not read for it), and
  where nothing is stated that is reported as `spin_treatment_not_stated`. The rule is reported as
  `spin_treatment_from_arc_rule` (`adapters/tckdb_arc/tckdb_arc/spin_treatment.py`). A singlet with no statement states
  none, and `restricted` is never sent for an open shell. A reference a job's own deck states (read by
  `tckdb_core/deck_spin.py`) or `scf_reference` states is stated, not an exception.
  `docs/contract/ARC_MAPPING.md`, "Exceptions to rules 1
  and 3", lists them. Keep the list complete when one is added or removed.
- **tckdb-mess interpretations.** `adapters/tckdb_mess` sends exactly two interpretations, both approved by the
  repository owner and both marked in the payload and the sidecar (`docs/contract/MESS_MAPPING.md`, "The two
  interpretations"). (1) The rate's `a`, `n` and `reported_ea` when the depositor's map states no fit: the adapter's
  modified Arrhenius fit of the MESS high-pressure-limit table (`tckdb_core.kinetics_block.fit_modified_arrhenius`, t0 1 K,
  refused above 10% deviation), marked with `mark_interpretation`: a closing sentence in the kinetics `note` and the
  `kinetics_fit_by_adapter` warning. A fit the map states is sent as stated and only compared with the table
  (`mess_rate_fit_deviates`). (2) The `sp` calculation of a molecule, which reuses the last SCF energy of its opt+freq
  log and is marked with `parameters_json.tckdb_origin` (`reused_result_origin`). Every other field comes from a file or
  the map, or is left out with `barrierless_field_not_stated`. Only a file the package parses with a reader is attached to
  the barrierless block. A third interpretation is the repository owner's decision; ask before adding one.
- A minimum with an imaginary frequency stays refused. TCKDB's soft-mode tolerance is not
  copied into an adapter.

## Dependency direction

`tckdb_<producer>` imports `tckdb_core`; `tckdb_core` imports `tckdb-client` and
`tckdb-schemas`. Core source names no producer: no `arc` or `tckdb_arc` import, and no
`output.yml`, `parser_evidence`, `restart.yml` or `arc.` string, comments included (write
"the ARC adapter"). `tckdb_core/tests/test_core_is_producer_agnostic.py` is the guard; a
second producer adds its own names to it.

Code that reads a producer's keys lives in the producer package and passes plain values to
the core.

## Reuse the core

A producer package uses these as they are, and extends the core with a parameter when one
almost fits:

| Need | Core module |
|---|---|
| Upload, readiness probe, sidecars, strict mode, artifact batches | `uploader.TCKDBUploaderBase` (subclass it; set `PRODUCER_TAG`, `PRODUCER_NAME`, `IDEMPOTENCY_NAMESPACE`, `LOGGER_NAME`) |
| Posting a finished thermo, kinetics, statmech, transport, reaction or network request | `TCKDBUploaderBase.submit_standalone` (`standalone`); validates against the shipped schema, builds nothing |
| Payload and sidecar files | `payload_writer.PayloadWriter` (`self._writer`) |
| Artifacts on the wire (zstd frame or as is), cutting a plan into requests | `artifact_wire`, `uploader._artifact_batch_bodies`; the frame is the client's `zstd_wire_fields` at `DEFAULT_ZSTD_LEVEL`, never a producer's own |
| Whether TCKDB takes a file as an `output_log` (its banner check), before it is planned or inlined | `artifact_signature`; `TCKDBUploaderBase._screen_output_log` reports a refused file and the producer sends it as `ancillary` (`coerce_artifact_filename` adds `.txt`); the table is TCKDB's `tckdb_schemas.output_log_signature`, never a copy |
| Idempotency keys | `idempotency` (pass the producer's namespace) |
| Checking a request against the shipped contract before the POST; the endpoint-to-schema table | `validation` (`ROUTE_SCHEMAS`; `TCKDBUploaderBase._upload` runs it; `config.validate_before_upload`) |
| Config fields, API-key resolution | `config` |
| Endpoints, payload kinds | `constants` |
| Warnings | `adapter_warnings.WarningSink`, `warning_codes.CodedEnum` |
| Level-of-theory identity; typed level qualifiers from a deck | `level_rules`, `method_families`, `deck_qualifiers` |
| Numerics and units | `thermo_numerics`, `rmg_units`, `composition`, `xyz`, `isotopes`, `reaction_flatten` |
| TCKDB rule pre-checks | `rules`, `ts_evidence`, `ts_evidence_rules`, `route_level` |
| Reaction-family fields; the `thermodynamic_target` block | `reaction_family`, `thermo_target` |
| Rate fields of a kinetics block, its `source_calculations`, the interpretation mark, a modified-Arrhenius fit of a rate table | `kinetics_block` |
| The `barrierless` block of a rate with no saddle point, its attached files, TCKDB's symmetry-factor judgement | `barrierless` |
| Values read from a Gaussian log (geometry, SCF energy, frequencies, ZPE, symmetry number, route, level) | `ess_logs.read_gaussian_log`, `ess_logs.level_of_theory` |
| Tests | `tckdb_core.testing`: `contract`, `contract_hook`, `contract_pin`, `stubs`, `backend_import`, `live` |

Submit sequence for every route: build the payload with a `WarningSink`, run the
pre-checks, then `self._write_and_upload(...)`. It attaches `config.rights` when set, builds
the idempotency key from the finished payload, writes with `self._writer.write(...)`, and
finishes with `_finalize_skipped` or `_upload`. The write always precedes the request.

Import a rule, enum or model from `tckdb_schemas` whenever it ships one. A replica in this
repository is allowed only for a rule that exists solely in TCKDB's backend, and it carries
a parity test (`tckdb_core.testing.backend_import`). Build thermo blocks in the adapter;
`tckdb_client.builders` fills a default `enthalpy_reference_kind`.

## Scaffolding `adapters/tckdb_<producer>/`

1. Create the directory `adapters/tckdb_<producer>/` with `pyproject.toml` (depends on
   `tckdb-adapters-core`; bounds `tckdb-schemas` and `tckdb-client` to the core's minor lines;
   its pytest `pythonpath` is `[".", "../../tckdb_core"]`, as in `adapters/tckdb_arc/pyproject.toml`),
   `README.md`, `CHANGELOG.md`, the package `tckdb_<producer>/` and `tests/`.
2. Add the package to `pythonpath` and `testpaths` under `[tool.pytest.ini_options]` in the
   root `pyproject.toml` (that is what makes a root `pytest` run find it), to
   `.github/workflows/ci.yml`, and add one row to the `PACKAGES` table of `tools/tckdb_drift.py`
   (what `--bump` moves; the `Package` class documents the fields, and the publish script, the
   drift workflow and the drift tests are all built from the table). Add it to the install lines
   in "Running tests" below and in `CONTRIBUTING.md`.
3. Add it to the documentation site: stub pages under `docs/adapters/<tool>/`, `mkdocs.yml`,
   `docs/adapters/index.md`, `.github/workflows/docs.yml` and the root `README.md`. The steps
   are in section 7 of `docs/writing_an_adapter.md`.
4. Write the `TCKDBUploaderBase` subclass, one submit method per route, and the builders.
5. Register warning codes and wire the tests below.

Done when the package's suite passes, every item in the checklist at the end of
`docs/writing_an_adapter.md` holds, and the full suite passes once.

## Runtime strings are ASCII

A string a package raises, logs, appends to `warnings` or passes as `message=` stays ASCII: it
can reach a sidecar, a log or a TCKDB column. Write `--`, `...` and `->`. `python
tools/check_runtime_ascii.py` checks the four packages and `--audit` fails on a source file
that is neither scanned nor declared in its `UNSCANNED_BY_DESIGN`; CI runs both. A new package
goes into its `DEFAULT_TARGETS`.

## Warning codes

Every code is a member of the package's `CodedEnum` registry (`adapters/tckdb_arc/tckdb_arc/warning_codes.py`
is `ArcWarning`; `tckdb_core/tckdb_core/warning_codes.py` is `CoreWarning`) and is emitted through the registry member.
After adding or changing a code, run `python tools/gen_warning_codes.py` and commit the
generated pages with it (a change to a core code regenerates every adapter's page).
`adapters/tckdb_arc/tests/test_warning_registry.py` fails on a stale page, an unregistered code or a
registered code nothing emits. The MESS adapter's equivalent is `adapters/tckdb_mess/tests/test_mess_warning_registry.py`
(`docs/contract/MESS_WARNING_CODES.md`, listing its read errors and findings and then the core's).

Each adapter has its own registry, its own page and its own registry test. `tckdb-chemkin` does not use
the core, so its registry (`adapters/tckdb_chemkin/tckdb_chemkin/warning_codes.py`, `ChemkinWarning`, with its own
copy of the `CodedEnum` base and `coded()`, which writes `[<code>] <message>`) lists no core codes on its page,
`docs/contract/CHEMKIN_WARNING_CODES.md`. A chemkin warning is emitted through `coded(ChemkinWarning.X, ...)`. ARC's page is
`docs/contract/WARNING_CODES.md`, a name that READMEs and tests already use; a new adapter's
is `docs/contract/<TOOL>_WARNING_CODES.md`. Its package defines `DOC_RELATIVE_PATH` and a
`render_markdown()` that returns the page's text, and `tools/gen_warning_codes.py` gets
`(warning_codes.DOC_RELATIVE_PATH, warning_codes.render_markdown)` added to `DOCUMENTS`. The
tool imports every adapter it lists, so each must be installed to run it. A page lists the
adapter's codes and then the core's, because every adapter's uploads run the shared upload
code, so the core's codes (source `tckdb_core_self_check`) appear in its sidecars and logs
too. `docs/writing_an_adapter.md`, section 5, has the full steps.

## Contract tests and the pin

Validate every payload the adapter builds against the shipped JSON Schema for its route,
e.g.
`jsonschema.Draft202012Validator(tckdb_schemas.contract.json_schema("ThermoUploadRequest")).validate(payload)`,
and pin the tckdb-schemas version the tests ran against.

- The kit is `tckdb_core.testing.contract` and `.contract_hook`. The pin,
  `TARGET_SCHEMAS_LINE`, is one line in `tckdb_core/tckdb_core/testing/contract.py`.
- ARC wiring: `adapters/tckdb_arc/tests/_contract.py`, `adapters/tckdb_arc/tests/conftest.py` and
  `adapters/tckdb_arc/tests/test_contract_pin.py` (twin: `tckdb_core/tests/test_core_contract_pin.py`).
  A new package needs its own `conftest.py` hook registration and `test_contract_pin.py`,
  built from `tckdb_core.testing.contract_pin`.
- The conftest hook checks the four whole-request builders (conformer, computed-species,
  computed-reaction, transition-state) and the artifact request bodies with the route's
  published pydantic model and the shipped JSON Schema. Use `contract_validate` where a
  test checks a payload or fragment itself.
- The hook does not run the route handlers' rules (e.g. `thermo_energy_level_*`,
  `calculation_geometry_composition_mismatch`) or check headers, and JSON Schema `format`
  keywords are not enforced. Only the live gate reaches those.

A scheduled workflow proposes pin bumps as a pull request or issue. The contract-reading
rule applies to that pull request: a green suite shows only that today's payloads still
validate. Move `TARGET_SCHEMAS_LINE`, the `pyproject.toml` bounds of every package and `tckdb-pin.toml`
together with `python tools/tckdb_drift.py --bump`, never by hand in one place.

## Live integration gate

`adapters/tckdb_arc/tests/integration` uploads to a TCKDB backend and reads the rows back. It is
skipped unless `TCKDB_INTEGRATION_URL` is set. The target must be loopback, on a port other
than 8010, with an artifact bucket named `tckdb-integ*`; the fixture in
`tckdb_core.testing.live` fails the run otherwise. Keep those guards intact in any new
gate. Tests, tools and agents in this repository contact only such an isolated local
backend, and an agent starts one only when the user asks.

## Running tests

- Run serially: `python -m pytest -p no:xdist -p no:cacheprovider <paths>`.
- While working, run only the test files your change touches. Run the full suite once at
  the end, from the repository root.
- In a git worktree whose editable installs point at another checkout, prefix
  `PYTHONPATH=$PWD/tckdb_core:$PWD/adapters/tckdb_arc`.
- Install order from a checkout: `pip install -e tckdb_core -e adapters/tckdb_arc -e adapters/tckdb_mess`
  (then each further adapter).
- `adapters/tckdb_chemkin` and `adapters/tckdb_qcschema` run from their own directories
  (`cd adapters/tckdb_chemkin && python -m pytest`). They are not in the root run: their
  `tests/conftest.py` and `test_uploader.py` share module names with the core's and the ARC
  adapter's, and collection fails. `adapters/tckdb_mess` is in the root run (its test modules have names of
  their own: keep it so) and also runs from its own directory.
- A new package with its own `pyproject.toml` also goes into `PACKAGES` in
  `tools/python_release.py` and the publish workflow's choices; `tools/tests` fails until it is.

## Versions and changelogs

A change to package code bumps that package's patch version and adds an entry to its
`CHANGELOG.md`. When `tckdb_arc` needs the new core, raise its `tckdb-adapters-core`
bound. Say in the entry when a release changes a payload: the payload hash is part of the
idempotency key, so TCKDB records a re-upload as a new deposit.
`tckdb_core/tckdb_core/__init__.py`, `adapters/tckdb_chemkin/tckdb_chemkin/__init__.py`,
`adapters/tckdb_mess/tckdb_mess/__init__.py` and
`adapters/tckdb_qcschema/tckdb_qcschema/__init__.py` hold `__version__`; keep each equal
to its `pyproject.toml` version. A `tckdb-qcschema` payload records the adapter version, so any
version bump changes its request body (not its idempotency keys).

## ARC-specific decisions

- **Pre-1.2 enthalpies (a maintainer-approved interpretation).** Without output.yml 1.2's
  `atom_corrections_applied` flags, the adapter still declares
  `enthalpy_reference_kind: formation_298k` when the non-finite, magnitude, header-level,
  dispersion/solvation and light-species checks pass. This is a deliberate interpretation,
  not a default: Arkane's corrected H298 is a formation enthalpy by construction. The
  magnitude, light-species, header-level and dispersion/solvation checks are heuristics
  that make an uncorrected enthalpy very unlikely to pass; they are not proof that the
  corrections ran at the right level. The 1.2 flags supersede them when present.
- **`reference_pressure_bar` is omitted, never defaulted,** when ARC does not record
  `thermo.standard_state_pressure_pa` (or records an unusable value). The adapter reports
  `thermo_reference_pressure_not_stated` instead of filling 1.01325 bar.
- **Typed level-of-theory qualifiers come from a job's deck, never from ARC's `args`.** A
  calculation's level states `pno_truncation`, `ri_approximation`, `relativistic_hamiltonian` or
  `core_treatment` only when the input-deck text ARC recorded for that calculation's job
  (`ess_input_options`, `irc_log_input_options`, `conformer_input_options`,
  `conformer_energy_input_options`, output.yml 1.3) carries the token, read by
  `tckdb_core/tckdb_core/deck_qualifiers.py`. A calculation ARC records no deck for (rotor scans, path
  searches, the coarse opt, a placeholder opt) and a level that is no job's (scale-factor and
  correction-scheme levels, header levels) state none, and no job's qualifiers are copied onto
  them. Explicit negations (`NoRI`, `NoDKH`) are not sent, and the
  comparison of a calculation's level with a requested level treats a qualifier stated on one side
  only as agreeing (`level_rules.levels_agree`). A level at a Hartree-Fock or density-functional
  method states no `pno_truncation` (ORCA ignores `TightPNO` there; the rule is
  `deck_qualifiers.stateable_qualifiers`, reported as `level_qualifiers_not_applicable`). The token table is in
  `docs/contract/ARC_MAPPING.md`, "Levels of theory"; it must not state more than TCKDB's own
  parsers read.
- **The `thermodynamic_target` is TCKDB's own function, not a rule of this repository.**
  `adapters/tckdb_arc/tckdb_arc/thermo_target.py` calls `tckdb_schemas.chemistry.thermo_target_from_structure`
  with the species' SMILES as `output.yml` records it and, where the document states them, `RotorFacts`: the rotors
  used are the largest of the `statmech.torsions[].treatment` entries in `ROTOR_TREATMENTS`, `arkane_rotors_applied`
  and 1 for an `rrho_1d`, `rrho_nd` or `rrho_1d_nd` `arkane_treatment` (output 1.3 on; before 1.3 only the torsion treatment label, read as use when a freq Hessian was found, marked
  in the sidecar and in the thermo `note`); the scans are
  `internal_rotors.succeeded` (TCKDB counts only succeeded scans; a failed scan is not one); the delocalised scans
  are the per-entry `delocalised` marks of the succeeded scans, `statmech.torsions` (output 1.4; `rejected_torsions`
  is not read). When rotors were scanned and nothing states whether
  Arkane used them, no rotor use is passed (0 would be a fact the source does not state). Do not add a branch of
  the adapter's own: a change to the rule belongs in TCKDB. When the `source` is `structure` the thermo `note`
  says so. `thermo_target_not_decidable` has two causes and the adapter treats them differently. A SMILES that is
  missing or unreadable gives a thermo block sent without `thermodynamic_target` (TCKDB records
  `thermo_target_not_stated` and holds the record back from approval; the warning says the target is left out;
  no default, no note). Counts or use statements that contradict each other (a rotor treatment beside
  `arkane_rotors_applied` 0 or `rrho`, partly null scan counts) are refused and the species is not uploaded;
  that check comes first, so a contradiction refuses whatever the SMILES. `tckdb-arc` depends on `tckdb-schemas[chem]` (RDKit); the core does not, and
  importing the ARC package loads no RDKit (the function is imported when a species is decided).
- **`reaction_family_not_listed` is set only for a name that is absent from the list `tckdb-schemas`
  ships and near no listed name**, with a source note saying where the name came from. It is never set
  unconditionally, because it skips TCKDB's near-match check. A name TCKDB reads as listed (any spelling or
  alias it maps) is sent as the listed name. A near match (not listed, and `suggest_reaction_families`
  returns names) is omitted with the `reaction_family_near_match_omitted` warning: no `reaction_family`, no
  note, no flag (`tckdb_core.reaction_family.classify_reaction_family`).
- **No reaction-level `reversible`.** TCKDB refuses it on a reaction. A kinetics record states its
  own, from Arkane's `output.py` (`tckdb_arc.arkane_kinetics`).
- **A Molpro single point is declared at the method ARC took its energy for**
  (`tckdb_arc/molpro_method.py`). Where `output.yml` states it (`sp_energy_method_taken`: `ccsd(t)-f12a`,
  `ccsd(t)-f12b`, `mrci+q`, `mrci`; read for the record's own sp calculation only, from schema 1.4 on) it is declared
  as stated, if it fits the recorded method (a contradicting or unknown value, or a stated value for a method the
  adapter declares no refinement of, keeps the recorded method with `molpro_method_not_confirmed`); the log is not
  consulted. In a 1.4 or later document, nothing stated for the energy (a null key, no key in the record, a screened
  conformer's single point, a monoatomic's energy taken from `opt_final_energy_hartree`) states no method: a
  `ccsd(t)-f12` single point keeps its recorded method with `molpro_method_not_confirmed` (TCKDB takes the F12
  convention from the basis) and an `mrci` or `mrci-f12` one is read against the log as below. Only in a document of
  schema below 1.4 does the adapter infer `ccsd(t)-f12b` for every `ccsd(t)-f12` (the ARC parser that wrote such output
  ended on the F12b energy whatever the basis; ARC PR #1181 makes it take F12a for a vdz or vtz basis, so the
  inference is right only for writers from before it, and a 1.4 writer may include it). For
  `mrci` or `mrci-f12` it infers `mrci+q` or `mrci-f12+q` where the energy `output.yml` records equals the
  Davidson line of the log ARC exports for the single point and not its plain MRCI line (the deck does not decide it; with no
  log or no match the recorded method is kept and `molpro_method_not_confirmed` is reported). The inference is the
  fourth documented exception above; the stated method is not one.
