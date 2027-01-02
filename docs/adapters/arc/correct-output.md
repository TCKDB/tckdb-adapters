# Correcting the output of a finished run

`coarse_opt_input_xyz` of an `output.yml` is the geometry the coarse optimization started from. ARC used to write the
geometry it *ended* at there, so the adapter sent a wrong input geometry for that calculation. The results are not affected.
`tckdb-arc-correct-output` corrects a finished run from the input files in its folder. It also finds the ARC commit of each
job, as [`tckdb-arc-label-commits`](label-commits.md) does, so that one new document holds both corrections. It does not
need ARC.

```bash
tckdb-arc-correct-output <run_folder> [--source DIR ...] [--document PATH] [--write]
```

It prints the table of ARC commits, and then one line per input geometry: what is done with it, how far the atom that moves
most is from where the document had it (after the best rotation and translation), and where the geometry was read or why it
is left out. Nothing is written without `--write`. With it, a corrected copy is written beside the document as
`<name>_corrected.yml`; an existing file is never replaced. Upload the copy with
`tckdb-arc-upload <input.yml> --output-file <that file>`.

- `--source DIR` names an earlier run folder this one was copied from, for the ARC commits.
- `--document PATH` corrects another document of the run, for example `output/output_arc_commits.yml`. The commits it states
  are kept. When the commits cannot be worked out, a document that states some is still corrected, and any other is not.

## Which geometry is stated

| Field | Read from the input file in the folder of |
|---|---|
| `coarse_opt_input_xyz` | `coarse_opt_log` |
| `opt_input_xyz` | `opt_log`, or `composite_log` when there is no `opt_log` |

A log path that is absolute, or names the folder the run was copied from, is looked up from its `calcs` folder on inside
`<run_folder>`. No file outside the run's `calcs/` is read.

Input files of Gaussian, ORCA, Q-Chem, Molpro and TeraChem (its `coords.xyz`) are read, and the `input.yml` of ASE, PySCF,
TorchANI, Open Babel and Mockter jobs.

A geometry is **left out**, which sets the field to `null`, when:

- there is no input file, more than one, or one that holds several jobs or may state its geometry in Bohr;
- the program is CFOUR (a Z-matrix), xTB or Psi4, or the geometry is not a plain list of atoms;
- its elements are not those of the record, in the same order;
- an atom is more than 0.001 A from the first geometry the job's log prints, after the best rotation and translation. This
  is checked for Gaussian, ORCA and Q-Chem logs. Without a log the geometry is accepted and the line says so.

It is never replaced by the geometry of another job. The adapter sends an optimization whose input geometry is `null` without
`input_geometries`.
