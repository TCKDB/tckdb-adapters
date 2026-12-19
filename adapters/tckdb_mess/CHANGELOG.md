# Changelog

## 0.1.1

Tracks TCKDB 7982325 (tckdb-schemas 0.231.0, tckdb-client 0.299.0). Requires
`tckdb-client>=0.299,<0.300` and `tckdb-adapters-core>=0.5.25,<0.6` (were `>=0.297,<0.298` and
`>=0.5.24,<0.6`). Package code is unchanged.

## 0.1.0

First, unreleased version: readers for MESS and VaReCoF files, the deposit map and its checks, the bundle builder for
barrierless rates (`vrc_tst`, `phase_space_theory`, `variational_tst_scan`), and the uploader and `tckdb-mess-upload`
command that post it. Pinned to TCKDB 243a713 (tckdb-schemas 0.231.0, tckdb-client 0.297.0; bounds
`tckdb-client>=0.297,<0.298`, `tckdb-schemas>=0.231,<0.232`, `tckdb-adapters-core>=0.5.24,<0.6`). The 0.216 and 0.218 contracts
(the program banner an `output_log` must carry; PySCF, then TeraChem recognised) and the 0.217 one (stored selection orderings)
change nothing here: the readers attach no output log (the bundle builder below does). The 0.219 contract (the `barrierless` block,
`RateTreatment`, `tckdb_schemas.barrierless_symmetry`) is used by the bundle builder through the core's wrappers. The 0.220 contract
(the optional calculation field `output_log_absence`) changes nothing here: the package states no output-log absence. The 0.221 one
(`tckdb_schemas.method_keys`, the rule for when two method names are one method) reaches the package through the core's Gaussian log
reader (`species.py` names the level with `level_of_theory`; `checks.py` reads each log with `read_gaussian_log`, which refuses steps at
different levels): the reader now names a `ROCBS-QB3` route `rocbs-qb3` (it was `cbs-qb3`) and does not take `ROCBS-QB3` and `CBS-QB3`
steps for one level; every other level it reads is named as before, and the six barrierless bundles of the fixtures are byte-identical. The 0.223 contract adds `pyscf` to `tckdb_schemas.ess_software_detection.SoftwareName` and to the deposit-warning software vocabularies; the package uses neither, and the six bundles are byte-identical on 0.221 and on 0.223. The 0.226, 0.229 and 0.230 contracts change nothing here (contract text; chemistry helpers the package does not import; the advisory `statmech_external_symmetry_disagrees_with_output_log`, for a statmech the package does not send). The 0.231 contract changes what TCKDB does with a variational deposit (`MESS_MAPPING.md`, "The path points") and nothing the package sends: the seven fixture runs (bundle, sidecar, artifact plan and idempotency key) are byte-identical on 0.223 and on 0.231.

- `read_mess_input`: a MESS input into frozen dataclasses (global `TemperatureList` and `PressureList`; `Well`,
  `Bimolecular` with its `Fragment` blocks and `GroundEnergy`; `Barrier` with `RRHO`, `Core RigidRotor`,
  `Core Rotd` and `Core PhaseSpaceTheory`, or a `Variational` path of ordered `RRHO` points), keyword units as
  written, the comment that carries a chemistry name kept. An unread keyword is kept raw and reported as
  `mess_keyword_not_read`; a construct this reader does not read (`Rotor`, `Tunneling`, `Union`, a `Core`
  other than `RigidRotor`, `Rotd` and `PhaseSpaceTheory` such as `MultiRotor`, or a misspelled `Core` kind)
  refuses the file, as does any text after the `End` that closes `Model` other than a bare `End`. A barrier
  keeps its two partners in the order written, each a well or a bimolecular product (`Barrier B P1 W1`, and
  well to well, are read as MESS reads them). A `Core Rotd` `Units` outside MESS's own unit list is refused.
  A geometry atom line may be `symbol x y z`, `symbol isotope x y z` (the mass number is kept on
  `Atom.isotope`) or the Gaussian `index Z type x y z` (read as the element of Z), the three forms MESS reads.
- `read_mess_output`: the `.out` tables (wells, bimolecular products, barriers, and the six rate-table kinds),
  `***` read as no value, the high-pressure row `O-O` kept as a label. MESS prints 3 significant digits, so
  298.15 K prints as 298 and 1000 K and 1004 K both as 1e+03: give `mess_input=` and the printed conditions are
  mapped to the input's `TemperatureList` and `PressureList` by order, as MESS runs them (it keeps each in a
  set: ascending, duplicates removed; `MessInput.temperatures_as_run` and `pressures_as_run`). Without it the
  printed numbers are kept and two tables with the same printed condition are refused.
- `read_tst_input`, `read_mc_flux_input` and `read_divsur_input`: VaReCoF `tst.inp` (`face`, `face_symm`), the
  `mc_flux.inp` whose `Face` keyword selects the faces a flux file sums (`facets_covered`), and
  `divsur.inp` (pivot points, distances, cycles, `facets_total`; bohr by the program's convention). Keywords
  `multi` skips silently are reported as `varecof_keyword_not_read_by_multi`.
- `read_flux_file` and `read_flux_for_barrier`: the two-column file a `Core Rotd` names.
- `symmetry_inputs`: the inputs of TCKDB's symmetry check (fragment symmetry numbers, identical `Fragment`
  blocks, facets sampled and total, the per-point `SymmetryFactor` of a `Variational` barrier). `facets_sampled`
  is the sum of `face_symm` over the faces `tst.inp` sampled that `mc_flux.inp` selects; with no `mc_flux.inp`
  it is from `tst.inp` alone and `varecof_facets_sampled_from_tst_only` says so. It checks nothing: the rule is
  TCKDB's.
- A malformed file raises `MessReadError` with a code from `MessReadErrorCode`, the file and the line.
- Warning-code registry and `docs/contract/MESS_WARNING_CODES.md`.
- `read_structure_input`: the VaReCoF `structure.inp` (`Nonlinear`, `Linear` and `Monoatomic` blocks) into frozen
  dataclasses; a malformed file is `varecof_structure_input_malformed`.
- `load_deposit`: the deposit map, a YAML file in which the depositor states what a MESS run is (SMILES and Gaussian
  log of every species on the barrier, `same_as` for identical fragments, the method and its block, the path-point
  logs of a variational run, a rate fit). Frozen dataclasses; paths resolve against the map's directory; the shape is
  strict (an unknown key, a missing required key, a species with neither `smiles` and `log` nor `same_as`, and a
  method block that contradicts `method` are each a coded `MessReadError`, `mess_deposit_*`). `rate.fit` is read
  and kept. A `dynamical_correction_factor` is in (0, 1], as the contract has it. No RDKit: SMILES stay strings. Adds
  the PyYAML dependency.
- `check_deposit_files` and `check_deposit`: the map against the MESS input and output, the VaReCoF files and the
  Gaussian logs (read with the core's reader). Refusals: species or path point not mapped, log not usable
  (`ess_log_not_usable`, the core reader's code in `context.reader_code`), geometry or frequencies differing from the
  log's (1e-3 Angstrom; 0.01 cm-1 or one common scale factor, which needs three or more values and a factor of 0.8 to
  1.1, else `scale_factor_implausible`; a non-projected path-point log, by its value count or its route), an imaginary
  frequency on a well or fragment, an inconsistent stoichiometry, method or PST exponent, a path point of another
  composition than the well, a `path_coordinate` that contradicts the constrained optimisation logs' frozen bond or
  lies beyond the adduct, a constrained log with no frozen bond or numbered like no point, no usable rate,
  `capture` and `inverse_laplace_transform` (`barrierless_method_not_supported`), and a species with no usable
  reused electronic energy. Findings: scaled frequencies, zero energy beyond 0.05 kcal/mol (or not comparable; MESS's bimolecular energy is
  `GroundEnergy` plus the ground of each fragment, an RRHO's `ZeroEnergy` or an `Atom`'s lowest `ElectronicLevels` energy,
  and the check follows it; a fragment with an `ElectronicEnergy` and no `ZeroEnergy` is skipped, one with neither
  keyword is refused as `fragment_energy_not_stated`), symmetry
  number (wells and fragments only: a path point's log is a nosymm C1 job), electronic degeneracy, identical fragments, `structure.inp` geometry, and `barrierless_field_not_stated`.
  The checks apply no TCKDB rule (the symmetry-factor check is the builder's).
- `docs/contract/MESS_WARNING_CODES.md` now also lists the core's `EssLogReadCode`, after the core's own section.
- Fixtures: a `deposit.yml` per run, the Gaussian 16 logs they name (sanitised: install and scratch paths, process
  ids, the archive host and user), the `structure.inp` of the two VRC-TST runs and the MESS log of the two PST runs.

- `build_barrierless_bundle(deposit) -> (payload, WarningSink)` and `build_barrierless_request(deposit)` (the same with
  the artifact plan, the check report and the method): one `ComputedReactionUploadRequest` for a `vrc_tst` or
  `phase_space_theory` barrier. The fragments are the reactants and the well is the product; species, conformers and
  `opt`/`freq`/`sp` calculations come from the Gaussian logs; one `modified_arrhenius` `high_p_limit` kinetics entry with
  the `barrierless` block (core `BarrierlessFacts`/`barrierless_block`), its energy links and `energy_level_of_theory`
  (core rule). Runs `check_deposit_files` and raises on a refusal; reads only the files the deposit names.
  `capture` and `inverse_laplace_transform` are refused with `barrierless_method_not_supported`.
- The `variational_tst_scan` bundle (`tckdb_mess/path_points.py`). Each point of the MESS `Variational` barrier is a conformer
  of the adduct (`<adduct>_point_<k>`) whose primary `opt` is built from the point's constrained optimisation log (its final
  geometry, the frozen bond as a `bond` constraint, the log posted after the bundle) and a `freq` calculation
  (`<adduct>_point_<k>_freq`) on that geometry with the projected frequencies as the log prints them and the log inline.
  The `freq_on` edge is sent only where the frequency log's `%oldchk` is the optimisation log's `%chk` (compared by
  basename, a missing `.chk` normalised; the geometry match is the evidence, the name only decides whether the edge is
  stated; `mess_path_point_freq_not_linked` otherwise, naming ASCII basenames only). Each point is linked as `reaction_path_point` with its ordinal (the
  order in the MESS block) and the distance of the `path_coordinate` atoms in its geometry; `path_coordinate` is the
  map's or the one bond every constrained log freezes, and when neither states it no point is sent
  (`barrierless_field_left_out`, `path_points_need_coordinate`) and nothing is inferred. The map must give a constrained
  optimisation log for every point (`constrained_opt_not_in_map` otherwise), and a point's frequency log must end at the
  geometry of its constrained optimisation. No symmetry group is read for this method (the contract takes none). The
  `variational_ch4` fixture gains the six other constrained optimisation logs (`g16_ch4/ch4_path_R200` to `R400`,
  sanitised like the first). TCKDB warns `freq_list_incomplete_for_geometry` on each point: expected (projected
  frequencies). From TCKDB 0.231.0 a conformer whose primary `opt` states `constraints` (each point's does) is isolated
  in a conformer group of its own, with no basin, no representative geometry and no `conformer_basin_wide`, and its `freq`
  skips the species-minimum imaginary-mode rule; a server below 0.231.0 chains the points to the CH4 minimum, makes a
  stretched point the adduct's representative geometry and emits `conformer_basin_wide` per member
  (`MESS_MAPPING.md`, "The path points"). The point groups still appear as extra conformers in the adduct's conformer list
  on 0.231.0 (a TCKDB follow-up). An imaginary projected frequency of a path point is not refused
  (a path point is not a minimum; the `path_point_imaginary_frequency` refusal is gone): it is sent as the log prints
  it, negative, with `freq_n_imag` the count the log states, and the frequency comparison with MESS stays a comparison of
  signed values. This needs a TCKDB server at 0.231.0 or later, which exempts a `freq` on a constrained conformer from
  the species-minimum rule; an older server refuses it (`n_imag_contradicts_minimum`). MESS's own `RRHO` reader accepts
  only positive values under `Frequencies[1/cm]`, so a positive MESS value is not taken as the magnitude of a negative
  log value (refused as `mess_frequencies_differ_from_log`). The imaginary-frequency refusal for the well and the
  fragments (`mess_imaginary_frequency`) is unchanged, and the seven fixture runs have no imaginary point, so their bundles,
  sidecars and keys are byte-identical.
- Two interpretations, both marked: the rate's Arrhenius fit made by the adapter when the map states none
  (`kinetics_fit_by_adapter`, a closing sentence in the kinetics `note`, refused above 10% deviation from the table), and
  the molecule `sp` calculation that reuses the opt+freq log's last SCF energy (`parameters_json.tckdb_origin`). A fit the
  map states is sent as stated and compared with the table (`mess_rate_fit_deviates` above 10%, never refused).
- The stated symmetry factor is checked by TCKDB's own rule (`barrierless_symmetry_factor_mismatch`; never a refusal, the
  factor is sent as stated). Only a file the package parses with a reader is attached to the barrierless block, verbatim;
  a raw flux file, a sampling template, `mc_flux.inp`, a MESS log and a Gaussian deck are named in
  `mess_file_not_attached`.
- New codes `kinetics_fit_by_adapter`, `mess_rate_fit_deviates`, `barrierless_symmetry_factor_mismatch`,
  `mess_file_not_attached`, `barrierless_field_left_out`, `kinetics_energy_level_not_declared`;
  `check_deposit_files` accepts files already read (`read_deposit_files`, `DepositFiles`).
- `docs/contract/MESS_MAPPING.md`: what goes where, and the two interpretations.
- Review fixes: `identical_fragments` is sent only when the map and the MESS input agree and the SMILES allow it, else it
  and the factor are left out (`mess_identical_fragments_undecided`); the `flux_file` of the map is compared with the file
  MESS reads by resolved path; a stated fit in a per-mole bimolecular unit is accepted (converted only for the
  comparison), only a molecularity mismatch refuses; a stated fit whose range holds no table temperature is sent with
  `mess_rate_fit_not_compared` instead of refused; `mess_analysis_release_not_stated` for a missing `mess_version`; any
  `SCRF` in a route refuses the log (the `SCRF=Check` of a generated step excepted); the fit note names the temperatures
  it left out; the deposit map reads `1e-10` and `9.69e3` as numbers; an attached file with an absolute-path-like line is
  named in `mess_file_contains_absolute_path` and sent unchanged.

- The upload step. `TCKDBMessUploader(TCKDBUploaderBase)` (`PRODUCER_TAG` `tckdb_mess`, `PRODUCER_NAME` `tckdb-mess`,
  `IDEMPOTENCY_NAMESPACE` `mess`, `LOGGER_NAME` `tckdb_mess`) has one submit method, `submit_barrierless(deposit)`, for the
  computed-reaction route. It builds with `build_barrierless_request` (the encoding of an inline file follows
  `artifacts.content_encoding`), runs the geometry-anchor, input-geometry and inline-output-log pre-checks on the
  finished payload and ends in the core's `_write_and_upload`: `config.rights` is attached, the key is built from the
  finished payload (`mess:[<project>:]<reactants>_to_<products>:<barrier>:computed_reaction:<hash>`, over the raw
  content of every attached file and its `mess_barrier_label`, so the transport does not change it), the payload and
  sidecar are written before any request (the sidecar carries the bundle's findings), and the `opt` and `sp` logs are
  posted to their calculations after the bundle through the core's artifact plan. Strict mode, the readiness probe, the
  retries and the local contract check are the core's, unchanged. Beside the payload it writes
  `<label>.artifact_plan.json` (the logs posted after the bundle, the barrier, the method and the finding codes); a
  refused deposit (a check, the builder or a pre-check) writes `<label>.refused.meta.json` instead (every refusal and
  finding, no payload), raises its first refusal as `MessReadError` and posts nothing. The file label is the map's
  name without its extension.
- `parse_tckdb_config`, `load_tckdb_block` and `load_tckdb_config`: the `tckdb:` block of a configuration file
  (`base_url`, the API-key sources, `payload_dir`, `upload`, `strict`, `preflight`, `validate_before_upload`, the timeout
  and retry fields, `project_label`, `artifacts`, `rights`) as the core's `TCKDBConfig`. An unknown key is refused.
- `tckdb-mess-upload deposit.yml [--config PATH] [--offline] [--strict] [--base-url URL]
  [--api-key-env NAME] [--api-key-file PATH] [--api-key-env-file PATH] [--payload-dir DIR] [--project-label LABEL]`.
  `--offline` writes the payload, the sidecar and the plan and contacts nothing. Exit 0 uploaded or written, 1 refused, failed or raised in strict mode, 2
  input or configuration error (a value of the wrong type, an unreadable API key file). A log not attached after the bundle
  is exit 0 when lax (as `tckdb-arc-upload`) and each one is named on stderr; strict says the bundle was uploaded.
- The `artifacts` settings apply to every Gaussian log of the request, inline or posted after it
  (`build_barrierless_request(..., artifact_gate=)`, which the uploader passes): `upload: false`, a `kinds` without
  `output_log`, a file not on disk or over `max_size_mb` (`artifact_file_missing`, `artifact_over_size_cap`, once per file)
  leave the log out of the bundle and the artifact plan. Without a gate every log is attached, as before.
- An idempotency key the core refuses (a long `--project-label`) is a refusal (`mess_deposit_value_invalid`) and writes no plan
  file; a payload written for a map removes that map's refusal file from an earlier run.
- A value of the wrong type in the `tckdb:` block (a quoted `"false"`, a `kinds` that is not a list of names) is an input
  error naming the key, and the shared `rights` and `artifacts` blocks are read by the core's `parse_rights` and
  `parse_artifacts_config`.
- A variational deposit needs a TCKDB server at 0.231.0 or later (its constrained-conformer fix, TCKDB #1194), and its
  upload waits for the depositor's own judgement on the extra path-point conformers TCKDB still lists on the adduct; no
  code gate stops one (`MESS_MAPPING.md`, "The path points").
- Docs: `docs/adapters/mess/` gains "The deposit map" and "Uploading a deposit".
- No core change.
