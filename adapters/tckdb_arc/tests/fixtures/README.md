`arc_output_yml_schema_ebc88ec8.json` is ARC's `arc/schemas/output_yml_schema.json` at commit ebc88ec8 (PR #1059 head), vendored verbatim; refresh with `git -C <ARC checkout> show <commit>:arc/schemas/output_yml_schema.json > arc_output_yml_schema_<commit>.json` and update `ARC_SCHEMA` in `test_arc_1_3_ts_atom_map.py`.

The thermo-carrying species of `arc_1_2`, `arc_1_3_levels`, `arc_1_3_thermo`, `arc_1_3_samples/species_thermo.output.yml`,
`benzene_b3lyp_def2tzvp` and `golden/phase3_output.yml` are real ARC writer output of their schema version with the two
output 1.4 species keys `is_cyclic` and `internal_rotors` added by hand (the thermodynamic target is decided from them).
Their values are literal in each file: no ring and no rotor, except where the file's own `statmech` lists rotors, in which
case `internal_rotors.identified` is the number listed. The 1.4 keys are not in ARC's 1.3 schema, so
`arc_1_3_samples_ebc88ec8` (validated against it) carries none.

