`arc_output_yml_schema_ebc88ec8.json` is ARC's `arc/schemas/output_yml_schema.json` at commit ebc88ec8 (PR #1059 head), vendored verbatim; refresh with `git -C <ARC checkout> show <commit>:arc/schemas/output_yml_schema.json > arc_output_yml_schema_<commit>.json` and update `ARC_SCHEMA` in `test_arc_1_3_ts_atom_map.py`.

Real ARC writer output of their schema version, unedited: `arc_1_2`, `benzene_b3lyp_def2tzvp` (output 1.2) and
`golden/phase3_output.yml` (output 1.1) carry no 1.4 key, because a 1.2 or 1.1 document states none. The tests that build
thermo from them decide a target from the structure alone (a 1.2 or 1.1 document states no rotor count).

Hand-edited, therefore not real writer output of the version they are labelled: `arc_1_3_levels`, `arc_1_3_thermo` and
`arc_1_3_samples/species_thermo.output.yml` are ARC 1.3 writer output with the output 1.4 species key `internal_rotors`
added by hand (and `is_cyclic`, which the adapter does not read; the thermodynamic target is decided from the
`internal_rotors` counts; the two butanols also get `unresolved_torsions` entries, below), and are labelled
`schema_version: '1.4'` (and their evidence sidecars `output_schema_version: '1.4'`) because of them. Each fixture's own
README says so. None of them states a `delocalised` mark on a torsion entry, which ARC's writer added later at 1.4, so the
delocalised scans cannot be counted and their thermo targets are decided with no rotor facts beyond a used rotor.

`arc_1_4_rotor_facts/species.yml` is the exception to the hand-edited fixtures: ten species records of real ARC output,
the `output.yml` ARC 713df2e72 (PR 1059) re-exported for ARC runs TCKDB recorded (each entry names its source file; one is
the run's own schema 1.0 `output.v1.0.yml`), trimmed to the keys the thermodynamic target reads (`label`, `smiles`,
`internal_rotors`, `statmech.arkane_rotors_applied`, `arkane_treatment`, `torsions[].treatment` and `delocalised`,
`rejected_torsions[].delocalised`; `is_cyclic` is kept as written and is not read). The trimming is by hand; the values
are unedited. `tests/test_thermo_target.py` builds the two species no recorded run has (a ring, an ion) in code.

The values are literal in each file and always satisfy `identified == succeeded + failed + not_run`, which is the
number of `statmech.torsions`, `rejected_torsions` and `unresolved_torsions` entries together. `arc_1_3_thermo`'s
sBuOH and nBuOH (and `arc_1_3_levels`'s sBuOH) are the two butanols, for which ARC's own rotor finder (`ARCSpecies.determine_rotors` at ARC main,
run on `CCC(C)O` and `CCCCO`) identifies 4 rotors each; the rotors the fixture does not treat or reject are listed
as `unresolved_torsions` (`not_run`), with ARC's atom indices for them. NH3 has none. The other hand-edited species are
rotor-free, or carry the rotors their own `statmech` lists.
The 1.4 keys are not in ARC's 1.3 schema, so `arc_1_3_samples_ebc88ec8` (validated against it) carries none and
stays a 1.3 document.

`arc_1_4_pyscf` and `arc_1_3_pyscf` are hand-composed documents of two PySCF species (a 1.4 one and the same species as a 1.3
document records them), for the PySCF provenance tests. Their job folders hold ARC's PySCF writer files (`output.yml`, `pyscf.log`),
already sanitised, some standing in for jobs the examples do not cover. Each fixture's own README says which.

`arc_1_4_pyscf_failed_exception/pyscf.log` is the `pyscf.log` of an ARC PySCF job that raised before PySCF printed its banner: a
Python traceback only (an unknown basis name), no `PySCF version` line. Sanitised like the rest (`<pyscf_env>` for the
environment path, `<arc>` for the ARC checkout). TCKDB refuses such a file as an `output_log` (`output_log_signature_unrecognized`),
so the adapter sends it as an `ancillary` artifact; `test_pyscf_provenance.py` puts it in place of a job's `pyscf.log`.

`terachem/output.out` is ARC's TeraChem frequency test log (`arc/testing/freq/formaldehyde_freq_terachem_output.out` at ARC revision 26f382e46, TeraChem
v1.9-2018.07-dev, formaldehyde B3LYP/6-31G*), kept for `tests/test_arc_output_log_signature.py` (the banner `TeraChem v` that TCKDB 0.218
recognises) and `tests/test_pyscf_provenance.py` (a TeraChem freq log goes inline as an `output_log`). Sanitised: every absolute
path (the `ldd` listing of the program's libraries, the license file) is `<path>`, the license host ids are `<id>`, the machine name
is `<host>`, the compiling user is `<user>` and the vendor's contact address is `<email>`. The line endings are normalised from CRLF to LF; the banner, the
numbers and the layout are otherwise the original's.

`arc_output_upgrade/` holds the documents `tests/test_output_upgrade.py` upgrades and completes, moved unedited from ARC's `arc/testing/output_yml/`
(ARC commit c55055144). The five `schema_1.3_*_restart_rate.yml` are what the five successive 1.3 writers wrote for ARC's test project
`arc/testing/restart/2_restart_rate`, each named after its writer; `schema_1.4_before_native_logs_ch3.yml` is a 1.4 document of a writer from before
`ess_native_logs`, and states `upgraded_from: null`.

`input_geometries/` holds excerpts of three of ARC's optimization logs (`arc/testing/opt/iC3H7.out`, `arc/testing/orca_example_opt.log` and
`arc/testing/N2H4_opt_QChem.out` at ARC revision a78a8d998), for `tests/test_correct_output_cli.py`: the program's banner, the echoed input where the log has
one, and the first two geometries the log prints. Scratch paths are left out and the program path is `<path>`; the numbers and the layout are the original's.
