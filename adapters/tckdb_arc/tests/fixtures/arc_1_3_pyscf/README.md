The same two species as `arc_1_4_pyscf`, written the way an output.yml before 1.4 states PySCF jobs, for
`tests/test_pyscf_provenance.py`: `schema_version: '1.3'`, `ess_software` `yaml` for every job (ARC's name for the
parser of the hand-over `output.yml`), no `ess_versions`, no `ess_native_logs` and no native-log list for the conformers
(`conformer_ess_software` is `yaml`), with the header levels naming `pyscf` as their `software` (the adapter infers no program from them: such a job is sent as `yaml`). Hand-composed like
`arc_1_4_pyscf` (see its README), and not validated against ARC's 1.3 schema.

`calcs/Species/<label>/<job>/output.yml` are the example job files of `arc_1_4_pyscf` with `pyscf_version` and
`log_file` removed (the form of a hand-over file written before ARC recorded either), and there is no `pyscf.log`:
nothing in the document names one. The same sanitisation applies.
