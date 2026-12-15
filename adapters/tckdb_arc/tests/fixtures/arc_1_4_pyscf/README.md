Hand-composed output.yml 1.4 document of two PySCF species (H2O, a closed-shell singlet, and OH, a doublet), for
`tests/test_pyscf_provenance.py`. It is not writer output: the species records are the key set of a real ARC species
record (taken from `arc_1_3_levels`) with the values of water and hydroxyl, and the PySCF provenance keys output 1.4
adds (`ess_software`, `ess_versions`, `ess_native_logs`, `conformer_ess_software`, `conformer_ess_version`,
`conformer_ess_native_log`) written as ARC's `arc/output.py` writes them for PySCF jobs.

* `H2O`: opt, freq and sp ran in PySCF (`pyscf`, banner `PySCF 2.13.1`), each with its `pyscf.log` named in
  `ess_native_logs`; three screened conformers, the first with a native log, the second a PySCF conformer whose
  `conformer_ess_native_log` entry is `null`, the third with no program (`null` in all three lists, so it is not filed).
* `OH`: the same jobs with `ess_native_logs: null` (no job names a native log) and `ess_versions` of PySCF.

`calcs/Species/<label>/<job>/output.yml` and `pyscf.log` are files of ARC's PySCF writer
(`arc/job/adapters/scripts/pyscf_script.py`, ARC 60d5df5b7), copied byte for byte from the example jobs that ARC
commit's author kept, except that the `OH` job files have `pyscf_version` and `log_file` removed (the files of an `OH`
job name no native log, as the document says). The `opt` job of `H2O` is the closed-shell water optimization with its
27 KB `pyscf.log`; every other job (including the conformer's) is the open-shell OH frequency job, standing in for a job
the examples do not cover: the adapter reads the path of these files and not their content, so their geometry, level
and energies do not match the record that names them.

Sanitisation: the example files were sanitised when they were written (`<host>` for the node name, `<kernel>` and
`<kernel build>` for the kernel strings, `<pyscf_env>` for the Python environment path); no user name, host name, e-mail
address, cluster name, job id or home or cluster path remains in them or in `output.yml` (`test_pyscf_provenance.py`
greps both fixtures for them). The date and the Python and library versions in the log banners are those of the example
run.
