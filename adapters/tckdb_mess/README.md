# tckdb-mess

Readers for [MESS](https://github.com/Auto-Mech/MESS) and
[VaReCoF](https://github.com/Auto-Mech/VaReCoF) files: the master-equation input and output, the
VaReCoF `tst.inp`, `divsur.inp`, `mc_flux.inp` and `structure.inp`, and the flux file a MESS `Core Rotd`
names; the deposit map, with its checks against the Gaussian logs the map names; the bundle builder that turns
a `vrc_tst`, `phase_space_theory` or `variational_tst_scan` barrierless rate into a TCKDB computed-reaction payload; and
the uploader and the `tckdb-mess-upload` command that write and post it. **A `variational_tst_scan` deposit needs a TCKDB server at 0.231.0 or
later and waits for the depositor's own judgement** (see "Variational deposits" below).

Version 0.1.0 is unreleased.

```
pip install -e tckdb_core -e adapters/tckdb_mess      # from a checkout of tckdb-adapters
```

It depends on `tckdb-adapters-core` (the upload pipeline and sidecars, the warning-code registry and the Gaussian log
reader), on `tckdb-client` and `tckdb-schemas`, and on PyYAML (the deposit map). It does not need RDKit.

## What it reads

Every reader is a pure function that returns frozen dataclasses. `read_*` takes a path and
`parse_*` takes the text.

| Function | File | Returns |
|---|---|---|
| `read_mess_input` | MESS input | `MessInput`: `TemperatureList` and `PressureList` with their units, `Well`, `Bimolecular` (its `Fragment` blocks and `GroundEnergy`) and `Barrier` blocks; each block's `Geometry`, `Frequencies`, `ZeroEnergy`, `SymmetryFactor` and `ElectronicLevels`; `Core RigidRotor`, `Core Rotd` (`File`, `Units`, `ZeroEnergy[kcal/mol]`) and `Core PhaseSpaceTheory` (`PotentialPrefactor[au]`, `PotentialPowerExponent`, `TSTLevel`); `Variational` barriers as ordered `RRHO` points. Keyword units are kept as written. The comment on the line that opens a block is kept (`Well W1   # C2H6` is often the only place a name appears). |
| `read_mess_output` | MESS `.out` | `MessOutput`: the `Wells`, `Bimolecular Products` and `Barriers` tables and the six kinds of rate table, with their labels and units. `***` is read as `None` (MESS has no value), `O-O` stays a row label. |
| `read_tst_input` | VaReCoF `tst.inp` | `TstInput`: the grids, `face`, `face_symm` and `facets_sampled` (from `tst.inp` alone), the sampling and file settings. |
| `read_mc_flux_input` | VaReCoF `mc_flux.inp` | `McFluxInput`: `MultiInputFile`, `OutputFile`, `Face`; `facets_covered(tst, mc_flux)` sums `face_symm` over the faces the flux file covers. |
| `read_divsur_input` | VaReCoF `divsur.inp` | `DivsurInput`: pivot points per fragment, distances, cycles and `facets_total` (the product of the two pivot-point counts). Lengths are bohr by the program's convention; the file never states a unit. |
| `read_structure_input` | VaReCoF `structure.inp` | `StructureInput`: the rigid fragments the sampler moves (`Nonlinear`, `Linear` or `Monoatomic`), each atom with its symbol, mass number and Angstrom coordinates. |
| `read_flux_file`, `read_flux_for_barrier` | the flux file | `FluxFile`: energies and numbers of states. The energy unit is the `Units` of the `Core Rotd` block, not the file's. |
| `symmetry_inputs` | the above | `SymmetryInputs`: fragment symmetry numbers, fragments that are identical by content, `facets_sampled` (from `tst.inp` and `mc_flux.inp`) and `facets_total`, the per-point factors of a `Variational` barrier. |

## The deposit map and its checks

A MESS input and output state a rate and the model behind it. They do not say what the species are, which ESS
calculations the model came from, how the rate was fitted or at what level a sampling ran. The depositor says so in
a YAML map, and `load_deposit(path)` reads it into frozen dataclasses (`Deposit`). Paths resolve against the map's
directory. The shape is strict: an unknown key, a missing required key, a species entry with neither
`smiles` and `log` nor `same_as`, or a method block that contradicts `method` is refused with a coded
`MessReadError`. SMILES stay strings; nothing parses them.

```yaml
mess_input: mess_rotd.inp          # required
mess_output: mess_rotd.out         # required: the rate
mess_log: mess_rotd.log            # optional: the MESS log (a PST run's TST level)
barrier: B1                        # needed when the input has several barriers
method: vrc_tst                    # optional; must match the barrier's core
mess_version: "2026.11.0"          # optional
species:                           # every MESS name on the barrier's two sides
  W1:  {smiles: "C",     log: ../g16_ch4/ch4_opt_freq.log}
  CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}
  H:   {smiles: "[H]",   log: ../g16_ch4/h_atom.log}
  # for CH3 + CH3:  CH3_2: {same_as: CH3_1}
vrc_tst: {tst_input: tst.inp, mc_flux_input: mc_flux.inp, dividing_surfaces: divsur.inp,
          structure_input: structure.inp, sampling_level: {method: casscf, basis: cc-pvdz}, correction_level: none}
# One method block only, the one `method` names (the loader refuses two). The others look like this:
#   phase_space_theory: {prefactor_source: estimated}
#   variational_tst_scan: {points: {1: ../g16_ch4/ch4_proj_R160.log},
#                          constrained_opt_logs: {1: ../g16_ch4/ch4_path_R160.log}, path_coordinate: [1, 5]}
rate: {fit: null}                  # a depositor's fit is kept as read
```

`check_deposit_files(deposit)` reads the MESS files, the VaReCoF files and the logs (with the core's Gaussian
reader, which asks for a normal termination of every job step) and compares them. `check_deposit` takes the parsed
files and reads nothing. The result is a `CheckReport` of refusals and findings; the codes are in the
[warning-code page](../../docs/contract/MESS_WARNING_CODES.md).

- **Refusals** (the deposit cannot go on): a species or path point not mapped; a log that is not usable
  (`ess_log_not_usable`, with the core reader's own code as `context.reader_code`); a geometry that differs from the
  log's (element sequence, or a pairwise distance beyond 1e-3 Angstrom); frequencies that differ (count, or
  values beyond 0.01 cm-1 that are not the log's times one common factor, which needs three or more values and a
  factor between 0.8 and 1.1 (so a fragment with one or two frequencies cannot be told from a scaled one, and a real scaling of
  it is refused as "differ"); a path point whose log prints 3N-6 values where MESS has 3N-7, or whose frequency step's route has no
  `Freq=Projected`, was not projected); an imaginary frequency on a well or fragment; a stoichiometry, method or
  PST exponent that is inconsistent; a path point of another composition than the well, or whose geometry is not its constrained optimisation's (an imaginary projected frequency of a path point is not refused: a path point is not a minimum, so it is sent as the log prints it, negative, with `freq_n_imag` the count the log states, and that needs a TCKDB server at 0.231.0 or later, which exempts a calculation of a constrained conformer from its minimum rule while an older one refuses it); a path point with no constrained optimisation log in the map (`constrained_opt_not_in_map`, naming the ordinal); a `path_coordinate` that
  contradicts the frozen bond of the constrained optimisation logs or names an atom beyond the adduct's; a
  constrained optimisation log with no frozen bond, or numbered like no point of the barrier; no usable rate; `capture` or `inverse_laplace_transform`; and a species whose
  log states no reusable electronic energy (a correlated or double-hybrid log).
- **Findings** (the deposit goes on): frequencies scaled from the log (with the factor); a zero energy that differs
  from the logs' E(SCF) + ZPE by more than 0.05 kcal/mol (MESS's bimolecular energy is its `GroundEnergy` plus the
  ground of each fragment, and the wells' and path points' `ZeroEnergy` is on that scale; a fragment's ground is its
  `ZeroEnergy` for an RRHO, or its lowest `ElectronicLevels` energy for an `Atom`), and a zero energy that could not be
  compared (including a fragment with an `ElectronicEnergy` and no `ZeroEnergy`, whose ground is not recomputed; an RRHO
  fragment with neither keyword is a model MESS refuses, and is refused here as `fragment_energy_not_stated`); a
  symmetry number that differs from the log's; an electronic degeneracy that is not the log's multiplicity (a spin-orbit split or orbitally
  degenerate ground state, such as O 3P or a 2Pi radical, can differ without a real mismatch; nothing is inferred from
  it); identical fragments the map and the input disagree on; a `structure.inp` geometry that differs from the fragment
  log; and `barrierless_field_not_stated` (`field`, `method`) for each field of the barrierless block that no
  file or map entry states.

The checks decide nothing that is TCKDB's: the symmetry-factor rule is not applied here (the bundle builder wires TCKDB's own
function), a sampling level is not compared with `run.tml`, and a rate fit is not compared with the k-infinity
table.

## The bundle builder

```python
from tckdb_mess import load_deposit, build_barrierless_bundle

payload, warnings = build_barrierless_bundle(load_deposit("deposit.yml"))
```

`build_barrierless_bundle(deposit)` runs `check_deposit_files` (a refusal raises its `MessReadError`) and builds one
`ComputedReactionUploadRequest` body for the deposit's barrier, with a `WarningSink` of everything the adapter left
out, noticed or interpreted. `build_barrierless_request(deposit)` returns the same plus the artifact plan (the logs
that are posted to the calculations once the bundle is accepted), the check report and the method. It reads only the files
the deposit names. Fields, sources and what is left out are in
[`docs/contract/MESS_MAPPING.md`](../../docs/contract/MESS_MAPPING.md); in short:

- the fragments are the reactants and the well is the product; species, conformers and the `opt`, `freq` and `sp`
  calculations come from the Gaussian logs (a single atom has one `sp` calculation);
- one kinetics entry: `modified_arrhenius`, `high_p_limit`, `computed`, with the `barrierless` block of the method
  (`vrc_tst`, `phase_space_theory` or `variational_tst_scan`). Each point of a variational rate is a conformer of the
  adduct whose `opt` is the point's constrained optimisation log, with a `freq` calculation of the projected frequencies
  (its log inline) and a `reaction_path_point` link carrying the point's ordinal and the distance of the
  `path_coordinate` atoms in its geometry; every point needs both logs in the map, and a point whose frequency job does
  not state that it ran from the optimisation's checkpoint (compared by basename, a missing `.chk` normalised; the
  geometry match, 1e-3 Angstrom, is the evidence, the name only decides whether the edge is stated) gets no `freq_on`
  edge. TCKDB warns `freq_list_incomplete_for_geometry` on each point (8 projected frequencies against 3N-6): expected.
  From TCKDB 0.231.0 a conformer whose primary `opt` states `constraints` (the frozen bond, sent for every point)
  defines no basin and joins none: each point sits alone in a conformer group of its own, none becomes the adduct's
  representative geometry and no `conformer_basin_wide` is emitted, and the `freq` on it skips the species-minimum
  imaginary-mode rule. A server below 0.231.0 chains the 7 points of `variational_ch4` to the CH4 minimum as one group
  and makes a stretched point (`W1_point_3`) the representative. On 0.231.0 the point groups still appear as extra
  conformers in the adduct's conformer list (a TCKDB follow-up; the adapter cannot leave the point conformers out and
  does not send `opt_converged: false`, which the logs do not state);
- a field that no file or map entry states is left out and reported (`barrierless_field_not_stated`); nothing is defaulted,
  and no `reversible`, `reaction_family` or tunneling field is sent;
- a symmetry part TCKDB would refuse is left out with the fewest others and reported (`barrierless_field_left_out`, its
  `fields` and `kept`): one facet count without the other drops that count and the factor; more facets sampled than exist
  drops both counts and the factor; identical fragments with unequal symmetry numbers drops the numbers,
  `identical_fragments` and the factor; a factor without a part it needs drops the factor. `identical_fragments` is stated
  only when the map and the MESS input agree (`mess_identical_fragments_undecided` otherwise: it and the factor are left
  out; nothing is refused);
- **two interpretations**, both marked in the payload and in the warnings: the rate's `a`, `n` and `reported_ea` when the
  map states no fit (the adapter's modified Arrhenius fit of the MESS k-infinity table, refused above 10% deviation,
  with a closing sentence in the kinetics `note` and `kinetics_fit_by_adapter`), and the molecule `sp` calculation that
  reuses the opt+freq log's last SCF energy (`parameters_json.tckdb_origin`). A fit the map states is sent as stated and
  compared with the table (`mess_rate_fit_deviates` above 10%);
- the stated symmetry factor goes through TCKDB's own check; a mismatch is a warning, never a refusal;
- **every attached file is sent verbatim.** Only a file the adapter parses with a reader is attached to the barrierless
  block (the MESS input and output, the flux file, `tst.inp`, `divsur.inp`, `structure.inp`); a raw flux file, a sampling
  template, `mc_flux.inp`, a MESS log and a Gaussian input deck are named with `mess_file_not_attached` and not sent.
  Each attached file is also scanned for text that looks like an absolute path; `mess_file_contains_absolute_path` names
  the file and its line numbers (not the text) so the depositor can check it before upload. The file is not altered.
- a stated fit may use a per-mole or per-molecule bimolecular unit; it is sent as stated and converted only for the
  comparison with the table. A fit whose range holds no table temperature is sent and reported
  (`mess_rate_fit_not_compared`).

## Uploading

```
tckdb-mess-upload deposit.yml --config tckdb.yml          # build, write and post
tckdb-mess-upload deposit.yml --offline                   # write the payload, sidecar and plan; contact nothing
tckdb-mess-upload deposit.yml --config tckdb.yml --strict # raise where the core's strict mode does
```

The options are `--config PATH` (a YAML file with a `tckdb:` block), `--offline`, `--strict`, `--base-url`,
`--api-key-env`, `--api-key-file`,
`--api-key-env-file`, `--payload-dir` and `--project-label`. An API key is read only from the environment or a key
file the configuration names, never from the configuration's own text. Exit codes: 0 uploaded or (offline) written; 1
the deposit was refused, the upload failed, or strict mode raised; 2 an input or configuration error. The page
[Uploading a deposit](../../docs/adapters/mess/upload.md) has the configuration file, the files written, the
idempotency key and strict mode in full.

`TCKDBMessUploader` (a subclass of the core's `TCKDBUploaderBase`; `PRODUCER_TAG` `tckdb_mess`, `PRODUCER_NAME`
`tckdb-mess`, `IDEMPOTENCY_NAMESPACE` `mess`, `LOGGER_NAME` `tckdb_mess`) has one submit method:

```python
from tckdb_mess import TCKDBMessUploader, parse_tckdb_config

config = parse_tckdb_config({"base_url": "http://localhost:8000/api/v1"})
outcome = TCKDBMessUploader(config, project_directory=".").submit_barrierless("deposit.yml")
```

It builds the request with `build_barrierless_request`, runs the geometry-anchor, input-geometry and inline-log
pre-checks on the finished payload, and ends in the core's `_write_and_upload`: `config.rights` is attached, the
idempotency key is built from the finished payload in the `mess` namespace (it hashes every attached file by its raw
content, so the `zstd` or `identity` transport does not change it, and the barrier's `mess_barrier_label` is part of the
file's identity), the payload and the sidecar (with the bundle's findings as warnings) are written before any request,
and the `opt` and `sp` logs are posted to their calculations after the bundle. Next to the payload it writes
`<label>.artifact_plan.json`, the logs that are posted after the bundle and what the checks decided. A refused deposit
posts nothing, writes `<label>.refused.meta.json` (every refusal and finding the checks reported) and raises the
first refusal as a `MessReadError`. The label is the map's file name without its extension.

**Variational deposits.** A `variational_tst_scan` deposit needs a TCKDB server at 0.231.0 or later: from that release
the constrained optimisation of every path point is isolated in a conformer group of its own (no basin, no
representative geometry, no `conformer_basin_wide`; see `docs/contract/MESS_MAPPING.md`, "The path points"). The point
groups still appear as extra conformers in the adduct's conformer list; TCKDB knows, and it is a TCKDB follow-up. Uploading
such a deposit waits for the depositor's own judgement on that listing. No code stops the upload; `--offline` shows what
would be sent. `vrc_tst` and `phase_space_theory` deposits are not affected.

There is no live integration gate for this package: its tests run against the core's client stubs and contact no server.

## What it does not do

- It does not post k(T,P): the upload carries the high-pressure-limit rate of the barrier only (one record per
  channel).

- The checks do not decide a barrier's `SymmetryFactor`. The rule is TCKDB's; `symmetry_inputs` exposes
  the numbers it needs and the bundle builder feeds TCKDB's own check (`tckdb_schemas.barrierless_symmetry`) through
  the core's wrapper. Two `Fragment` blocks of equal content are reported as
  identical; MESS has no keyword that says so, and the reader does not decide it.
- It does not guess. A keyword the reader does not interpret is kept raw in `extra_keywords` and
  reported as `mess_keyword_not_read`. A `tst.inp` keyword that `multi` skips silently (it reads
  only the keys in its table, so `pot_file`, `is_smp_out`, `ds_out_file` and `flux_out_mode` do
  nothing there) is reported as `varecof_keyword_not_read_by_multi`. A construct that changes the
  model and that the reader does not read (`Rotor`, `HinderedRotorBundle`, `Tunneling`, `Union`, `Read`,
  `MonteCarlo`, `Escape`, ...) refuses the file instead of reading it in part.
- It is strict. A malformed file raises `MessReadError`, whose message is
  `[<code>] <file>:<line>: <detail>` and whose `code` is a `MessReadErrorCode`. There is no partial read.

## Where the rules come from

The grammar is MESS's own: the readers follow `src/libmess` and `src/mess_driver.cc` of Auto-Mech/MESS
at tag v2026.11.0 (commit `006157e`) and VaReCoF at commit `1a70564`, and each docstring cites the file
and line a unit or a meaning comes from. The warning codes are in
[`docs/contract/MESS_WARNING_CODES.md`](../../docs/contract/MESS_WARNING_CODES.md).

## Tests

```
pip install -e "adapters/tckdb_mess[test]"
(cd adapters/tckdb_mess && python -m pytest -p no:xdist -p no:cacheprovider)
```

The fixtures under `tests/fixtures/` are MESS and VaReCoF files from small runs (CH3 + H by VRC-TST,
by phase space theory and by variational TST, and CH3 + CH3 by VRC-TST), with the corrected
`rerun_sigma/` inputs beside the original inputs whose symmetry numbers were wrong, a `deposit.yml` per run, the
sanitised Gaussian 16 logs they name (`g16_ch4/`, `g16_c2h6/`), and the upstream MESS example. The upstream example (`tests/fixtures/mess_examples/`) is copied unmodified from the MESS repository
under the Apache License 2.0; its `README.md` names the commit and paths and its `LICENSE` is the licence text. A test greps every fixture for path-like, host-like and person-like strings.
