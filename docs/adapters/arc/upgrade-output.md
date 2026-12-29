# Upgrading an ARC output.yml

`tckdb-arc-upgrade-output` upgrades the `output.yml` of a finished ARC run from `schema_version` `1.3` to `1.4`, and
completes a `1.4` `output.yml` that a writer before `ess_native_logs` and `conformer_ess_native_log` wrote. Output 1.4
states, among others, the program and the native log of a PySCF job and the rotor counts the `thermodynamic_target` is
decided from, so an upgraded document can deposit more than its original. A `1.0`, `1.1` or `1.2` document is refused:
re-run the project with a current ARC to get a `1.4` one. The upload itself reads every version from 1.0 to 1.4 and does
not need the upgrade.

```bash
PYTHONPATH=/path/to/ARC tckdb-arc-upgrade-output <project_directory> <output_path> [--overwrite]
```

The command ships with `tckdb-arc`. Upload its result with `tckdb-arc-upload <input.yml> --output-file <output_path>`.

## What it needs

The missing values are built by ARC's own restart loading and `output.yml` writer, so the command needs an importable ARC
that writes output schema 1.4, with its compiled extensions and in ARC's own environment. ARC is not on PyPI; put its
checkout on `PYTHONPATH`. Without such an ARC the command writes nothing and says which it is: no ARC, an ARC of another
output schema, or a 1.4 one that lacks a function the upgrader uses. Nothing else in `tckdb-arc` needs ARC for this.

It reads `<project_directory>/output/output.yml` and `<project_directory>/restart.yml`, and writes the result to
`<output_path>`, creating its missing directories, and never to the project's `output.yml` or `restart.yml`. An existing
file at `<output_path>` is replaced only with `--overwrite`; a directory there is refused. The written file gets the
permissions of any new file. When the document cannot be upgraded nothing is written, the reason is printed on stderr
after `Not upgraded:`, and the exit code is 1.

## Validation

The result is validated against the `output.yml` schema of the importable ARC, so that ARC must define every key the
document's writer emitted. A top-level key it does not define, such as `cost_metrics` for an ARC without it, is not
dropped: the document is refused.

ARC's schema describes what a run writes. An upgraded document states two things a run does not, and validation allows
exactly these, only in a document with `upgraded_from: "1.3"`:

- the header key `upgraded_from: "1.3"` itself, which the adapter reads to accept the `parser_evidence.json` of the 1.3
  run;
- `null` where neither file records the value: `statmech.optical_isomers_source` or `statmech.external_symmetry_source`
  beside a stated value, and a reaction's `ts_adapter_failures` and `identity_reaction`.

Everything else must satisfy ARC's schema as it is. Pre-release 1.4 schemas of ARC define `upgraded_from` themselves;
the command works with these too.

## Completing a 1.4 document

- Each species and TS record that lacks `ess_native_logs` gets it, and each record with conformers that lacks
  `conformer_ess_native_log` gets it, from the logs the record names (`opt_log`, `freq_log`, `sp_log`, `composite_log`,
  `neb_log`, `irc_logs`), taken against `<project_directory>`, and for each conformer from the optimization log
  `restart.yml` records (`conformer_logs`). An `ess_software`, `conformer_ess_software` or rotor scan `ess_software`
  entry of `yaml` is re-identified from its log as the program it names.
- `restart.yml` is optional. A log that is not on disk is not read: when the run's calculation files are not available,
  `ess_native_logs` is `null`, every `conformer_ess_native_log` entry is `null`, and a `yaml` entry stays `yaml`. Without
  `restart.yml`, every `conformer_ess_native_log` entry is `null`.
- `upgraded_from: null`, which pre-release 1.4 writers stated in every document, is dropped: current ARC does not write
  the key, and an absent key says the same. `upgraded_from: "1.3"` is kept.
- Every other key and every value the document holds is kept. Completing a completed document, or one the current writer
  wrote, writes the same document.
- The document is refused when its record lists cannot be read, a `restart.yml` the project holds cannot be read as a
  mapping, a record states `conformer_ess_software`, `conformer_ess_version` or `conformer_ess_native_log` as anything
  but a list as long as its `conformers`, or the completed document does not validate.

## Upgrading a 1.3 document

- Species records get `is_cyclic`, species and TS records `internal_rotors`, every rotor entry of their `statmech` lists
  `delocalised`, and the header `schema_version: "1.4"` and `upgraded_from: "1.3"`.
- `1.3` documents were written by five successive writers, recognised by the keys their records hold. Each is named by
  the key it added: `first`; `nmd_forced` (TS records; reactions also gained `reactant_species_labels`,
  `product_species_labels` and `ts_atom_map`); `composite_step_routes` (every species and TS record; TS records also
  gained `neb_succeeded`, and `rmg_database.matches_arc_rmg_db_path` and the `endpoint` of each
  `irc_participant_mapping` side were removed); `opt_blocks` (every species and TS record; TS records also gained
  `irc_log_blocks`); and `ess_input_options` (every species and TS record; TS records also gained
  `irc_log_input_options`, `statmech` gained `unresolved_torsions` and `rotor_scans_enabled`, and reactions gained
  `family_source` and `identity_reaction`). A document whose records point to different writers is refused.
- Each record gets each key it lacks. These keys are deleted: `rmg_database.quantum_corrections_path`,
  `rmg_database.matches_arc_rmg_db_path`, and the `endpoint` of each `irc_participant_mapping` side.
- These values are replaced, because the document's writer stated them with another meaning or on weaker evidence than
  `1.4` states them; every other value the document holds is kept:

    | Writer before | Replaced values |
    |---|---|
    | `composite_step_routes` | `xyz_isotopes`, `opt_input_xyz_isotopes`, `coarse_opt_input_xyz_isotopes` and every entry of `conformers_isotopes` (read from ARC's geometries, not from the logs), `statmech.rigid_rotor_kind` (from moments of inertia, not from `point_group`), `atom_map` with `atom_map_reactant_labels`, `atom_map_product_labels`, `atom_map_source` and `atom_map_method` (exported without checking the atom order of the exported geometries), `reaction_coordinate_mode_index`, and `arc_aec_yml_sha256` (computed at export, not recorded by the run) are `null`; `ts_atom_map` is `null` with the reason `no_atom_map`; `irc_participant_mapping.atom_order_matches_ts` is `null` where it was `true`; an empty `reactant_species_labels` or `product_species_labels` is `null` |
    | `opt_blocks` | `freq_hessian_method` is `null` (its rules changed between writers of the same keys) |
    | `ess_input_options` | the ORCA levels are respelled as the `1.4` writer spells them, and `conformer_energy_level` is `null` when `restart.yml` does not give the same level; the `ts_atom_map_unavailable_reason` `irc_fallback_path` becomes `not_recorded` |

- The added values are built from `restart.yml` by the ARC writer's own functions. `optical_isomers_source` and
  `external_symmetry_source` are `null`, and `ts_adapter_failures` is `null` unless the restart dictionary of the
  reaction's TS records them. A reaction that holds a rate gets the `ts_validation_caution` the current writer states for
  its TS, from the TS's `ts_checks`, `irc_label`, the `irc` job type and the `output` dictionary of `restart.yml`. A
  value only an ESS log or the Arkane output holds is `null`: `opt_blocks`, `freq_blocks`, `sp_blocks`,
  `composite_blocks`, `composite_step_routes`, `sp_energy_method_taken`, `neb_succeeded`, a rate's
  `reverse_rate_computed`, and every entry of `conformer_ess_software`, `conformer_ess_version` and `irc_log_blocks`.
- An `ess_software`, `conformer_ess_software` or rotor scan `ess_software` entry of `yaml`, ARC's parser name for an
  in-core job's `output.yml`, is re-identified from that log as the program it names (`pyscf`). `ess_native_logs` and
  `conformer_ess_native_log` are read from the logs `restart.yml` records, and are `null` wherever `ess_software` or the
  matching `conformer_ess_software` entry is.
- A reaction's `family_source`, `family_candidates`, `n_family_candidates` and `family_tie` are the ones `restart.yml`
  holds, and `null` when it holds no family.
- `is_cyclic` and `identity_reaction` are judged only on the graphs `restart.yml` holds, each species' `mol` entry or
  adjacency list: `is_cyclic` is `null` for a species with neither, and `identity_reaction` is `null` unless every
  participant has one. `internal_rotors` and the `delocalised` marks are built, as a run builds them, on the graph of the
  species `restart.yml` restores; a TS record states no search.
- A `source_log` of an added `unresolved_torsions` entry is relative to the `<project_directory>` given, and is omitted
  when the scan log is not under it.
- The `parser_evidence` descriptor is kept as it is, and names the sidecar written with the `1.3` document.

The document is refused when:

- either file does not hold the records an upgrade reads, or ARC cannot restore a species or reaction of `restart.yml`;
- it holds a top-level key the schema of the importable ARC does not define;
- its records point to different writers;
- a species, TS or reaction of it is not in `restart.yml`, or `restart.yml` states another reaction family;
- a record's multiplicity, charge or `statmech.e0_kj_mol` is not the one `restart.yml` holds (E0 within 1e-6 kJ/mol);
- a record's `statmech.torsions`, `rejected_torsions` or `unresolved_torsions` lists another number of rotors than
  `restart.yml` holds with `success` `true`, `false` and `null`, or a record without `statmech` has rotors in
  `restart.yml`;
- a record states `conformer_ess_software`, `conformer_ess_version` or `conformer_ess_native_log` as anything but a list
  as long as its `conformers`;
- the upgraded document does not validate.
