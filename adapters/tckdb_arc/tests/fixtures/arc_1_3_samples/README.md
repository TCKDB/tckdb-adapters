Three output.yml schema 1.3 documents written by ARC's real `write_output_yml`
(ARC PR #1059, head `bc731fb4`) and validated against its JSON schema, by a
small sample script. Read the structure, not the numbers: thermo, kinetics, correction totals,
switches and point groups are placeholders; every level is uhf/3-21g except the
stand-in Arkane level (bmk/cbsb7). The IRC logs and IRC endpoint geometries of
`reaction_kinetics` are borrowed or constructed, not a computed IRC.

**Hand-edited after ARC wrote it.** The checked-in `output.yml` is no longer the writer's own output: the two
output 1.4 species keys `is_cyclic` and `internal_rotors` were added by hand to `species_thermo.output.yml` only (`reaction_kinetics` and `legacy_restart` are untouched 1.3 documents), and `schema_version` (and the
evidence sidecar's `output_schema_version`) was relabelled `1.4` for them. It is not a 1.3 document and it is not
validated against ARC's 1.3 JSON schema as it stands; regenerating it from ARC would drop the edits. See `../README.md`.


* `species_thermo.output.yml`: iC3H7, nC3H7 (conformers with force-field energies),
  CH3NH2 (coupled-cluster sp level).
* `reaction_kinetics.output.yml`: nC3H7 <=> iC3H7 through TS0, with IRC logs and
  IRC endpoint species.
* `legacy_restart.output.yml`: objects rebuilt from a restart that predates every
  1.3 attribute (`levels` all null, empty IRC lists).

No sample carries a `parser_evidence.json`; the adapter must (and does) build from
them without the sidecar. No calculation logs are shipped: the paths inside are
run-relative and the tests that read the documents do not upload artifacts.

The thermo, correction and kinetics tests use the same files for structure and plumbing
checks, and numeric invariants only on synthetic records.
