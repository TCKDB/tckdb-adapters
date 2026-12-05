`arc_output_yml_schema_ebc88ec8.json` is ARC's `arc/schemas/output_yml_schema.json` at commit ebc88ec8 (PR #1059 head), vendored verbatim; refresh with `git -C <ARC checkout> show <commit>:arc/schemas/output_yml_schema.json > arc_output_yml_schema_<commit>.json` and update `ARC_SCHEMA` in `test_arc_1_3_ts_atom_map.py`.

Real ARC writer output of their schema version, unedited: `arc_1_2`, `benzene_b3lyp_def2tzvp` (output 1.2) and
`golden/phase3_output.yml` (output 1.1) carry no 1.4 key, because a 1.2 or 1.1 document states none. The tests that build
thermo from them stand a target in (`pre_1_4_thermo_target` in `tests/conftest.py`).

Hand-edited, therefore not real writer output of the version they are labelled: `arc_1_3_levels`, `arc_1_3_thermo` and
`arc_1_3_samples/species_thermo.output.yml` are ARC 1.3 writer output with the two output 1.4 species keys
`is_cyclic` and `internal_rotors` added by hand (the thermodynamic target is decided from them; the two butanols also
get `unresolved_torsions` entries, below), and are labelled `schema_version: '1.4'` (and their evidence sidecars
`output_schema_version: '1.4'`) because of them. Each fixture's own README says so. None of them states `internal_rotors.delocalised` (or a torsion's `delocalised`),
which ARC's writer added later at 1.4; they are read as a document without it, and
`tests/test_thermo_target_delocalised.py` builds its records in code with literal values.

The values are literal in each file and always satisfy `identified == succeeded + failed + not_run`, which is the
number of `statmech.torsions`, `rejected_torsions` and `unresolved_torsions` entries together. `arc_1_3_thermo`'s
sBuOH and nBuOH (and `arc_1_3_levels`'s sBuOH) are the two butanols, for which ARC's own rotor finder (`ARCSpecies.determine_rotors` at ARC main,
run on `CCC(C)O` and `CCCCO`) identifies 4 rotors each; the rotors the fixture does not treat or reject are listed
as `unresolved_torsions` (`not_run`), with ARC's atom indices for them. NH3 has none. The other hand-edited species are
rotor-free, or carry the rotors their own `statmech` lists.
The 1.4 keys are not in ARC's 1.3 schema, so `arc_1_3_samples_ebc88ec8` (validated against it) carries none and
stays a 1.3 document.
