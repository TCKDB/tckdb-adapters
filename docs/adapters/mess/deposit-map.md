# The deposit map

A MESS input and output state a rate and the model behind it. They do not say what the species are, which Gaussian
calculations the model came from, how the rate was fitted or at what level a VRC-TST sampling ran. The depositor
states those in a YAML file, the deposit map, and `tckdb-mess-upload` takes that file as its one argument.

The map is a statement, not a guess. The adapter takes a SMILES, a log or a sampling level from the map only; it never
derives one from a geometry or from a comment in a MESS file. A field that neither a file nor the map states is left out
of the request and reported, and nothing is filled with a default.

## One map, one barrier

One map describes one barrier of the MESS input, and a barrier is one TCKDB record: one rate, one channel. The
barrier's two fragments are the reactants and its well is the product, so the map describes the recombination. A MESS
input with several barriers needs one map per barrier, each naming its barrier with `barrier:`.

## Shape

Every path is relative to the map's own directory unless it is absolute. The shape is closed: an unknown key, a missing
required key, a species entry that gives neither `smiles` with `log` nor `same_as`, and a method block that
contradicts `method` are each refused with a coded error before anything is read.

```yaml
mess_input: mess_rotd.inp          # required
mess_output: mess_rotd.out         # required: the rate
mess_log: mess_rotd.log            # optional: the MESS log (a phase-space-theory run's TST level)
barrier: B1                        # needed when the input has several barriers
method: vrc_tst                    # optional; must match the barrier's core
mess_version: "2026.11.0"          # optional: the analysis software release
species:                           # every MESS name on the barrier's two sides
  W1:  {smiles: "C",     log: ../g16_ch4/ch4_opt_freq.log}
  CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}
  H:   {smiles: "[H]",   log: ../g16_ch4/h_atom.log}
  # for CH3 + CH3:  CH3_2: {same_as: CH3_1}
inputs:                            # optional: a species' Gaussian input deck (named, not attached)
  CH3: ../g16_ch4/ch3_opt_freq.gjf
vrc_tst:
  flux_file: ch3_h_rotd.flux
  tst_input: tst.inp
  mc_flux_input: mc_flux.inp
  dividing_surfaces: divsur.inp
  structure_input: structure.inp
  sampling_template: sampling.template   # optional: named, not attached
  raw_flux: [flux_raw_1.out]             # optional, a list: named, not attached
  sampling_level: {method: casscf, basis: cc-pvdz}
  correction_level: none
rate: {fit: null}                  # or {fit: {a: ..., a_units: ..., n: ..., ea: ..., ea_units: ..., t0_k: ..., tmin_k: ..., tmax_k: ...}}
```

`inputs`, `vrc_tst.sampling_template` and `vrc_tst.raw_flux` are named in the request's findings
(`mess_file_not_attached`) and not attached: TCKDB has a kind for a sampling template and a raw flux file, but this
package has no reader for either, and it attaches only a file it parses. A Gaussian input deck is the same.

Only one method block is allowed, the one the barrier's core names. A `phase_space_theory` map has
`phase_space_theory: {prefactor_source: estimated}`, and a `variational_tst_scan` map gives the projected-frequency log
and the constrained-optimisation log of each path point:

```yaml
variational_tst_scan:
  points:               {1: ../g16_ch4/ch4_proj_R160.log, 7: ../g16_ch4/ch4_proj_R400.log}
  constrained_opt_logs: {1: ../g16_ch4/ch4_path_R160.log, 7: ../g16_ch4/ch4_path_R400.log}
  path_coordinate: [1, 5]           # only when the constrained optimisation logs state no frozen bond
```

The map is the depositor's statement of which files to attach, so a path may leave the map's directory (a run layout
often shares `g16_*` logs beside the run directories). Every file the map names is read by this package's own reader
before it is attached, and only such a file is sent. See [what goes where](../../contract/MESS_MAPPING.md) for the files
that are named and not sent.

## What the checks do with it

Before a request is built, the checks read the MESS files, the VaReCoF files and every Gaussian log, and compare them
with the map. A **refusal** stops the deposit: nothing is posted, and `tckdb-mess-upload` writes the
[refusal sidecar](upload.md#a-refused-deposit). A **finding** goes into the request's sidecar as a warning and the
deposit goes on.

Refused:

- a species or path point the map does not map, and a MESS name on the barrier that the map lacks;
- a Gaussian log that is unusable (unreadable, not Gaussian, or a job step without a normal termination), or that states
  no electronic energy the adapter can reuse as a single point (a correlated or double-hybrid job);
- a MESS geometry that differs from the log's final geometry (the element sequence, or a pairwise distance beyond
  1e-3 Angstrom);
- frequencies that differ from the log's by more than 0.01 cm-1 and are not the log's times one common factor, and an
  imaginary frequency on a well or fragment;
- a stoichiometry, method or phase-space-theory exponent that is inconsistent;
- a path point that is not a projected frequency job, has no constrained optimisation log in the map, or whose
  geometry is not its constrained optimisation's (an imaginary projected frequency is not refused: it is sent as the log
  prints it, which needs a TCKDB server at 0.231.0 or later, see [uploading](upload.md));
- a MESS output with no usable rate, and the unsupported methods `capture` and `inverse_laplace_transform`.

Found (reported, not refused): scaled frequencies (with the factor), a zero energy that differs from the logs'
`E(SCF) + ZPE` by more than 0.05 kcal/mol, a symmetry number or electronic degeneracy that differs from the log's,
identical fragments the map and the MESS input disagree on, a `structure.inp` geometry that differs from the fragment
log, and each field of the barrierless block that no file or map entry states.

The codes are in the [warning-code page](../../contract/MESS_WARNING_CODES.md).

## What the map may leave out

| Key | If it is absent |
|---|---|
| `rate.fit` | The adapter fits a modified Arrhenius expression to the MESS high-pressure-limit table, and says so in the request and the warnings (`kinetics_fit_by_adapter`); it refuses when the fit deviates from a tabulated rate by more than 10%. A fit the map states is sent as stated and compared with the table. |
| `vrc_tst.sampling_level`, `correction_level`, `dynamical_correction_factor` | Left out and reported (`barrierless_field_not_stated`). Nothing is read from `run.tml`, and `none` is never assumed for the correction level. |
| `phase_space_theory.prefactor_source` | Left out and reported. The `10.0` in a MESS input is a placeholder. |
| `mess_version` | `analysis_software_release` is left out and reported (`mess_analysis_release_not_stated`). MESS writes its version nowhere. |
| `mc_flux_input` | `facets_sampled` is left out, and the master-equation symmetry factor with it. |
