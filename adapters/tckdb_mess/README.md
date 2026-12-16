# tckdb-mess

Readers for [MESS](https://github.com/Auto-Mech/MESS) and
[VaReCoF](https://github.com/Auto-Mech/VaReCoF) files: the master-equation input and output, the
VaReCoF `tst.inp`, `divsur.inp`, `mc_flux.inp` and `structure.inp`, and the flux file a MESS `Core Rotd`
names; and the deposit map, with its checks against the Gaussian logs the map names. These are parts 1 and 2
of the MESS adapter. **There is no upload step yet:** nothing here builds a payload or contacts a server.
The payload builders (VRC-TST, phase space theory, variational TST) and the uploader follow.

Version 0.1.0 is unreleased.

```
pip install -e tckdb_core -e adapters/tckdb_mess      # from a checkout of tckdb-adapters
```

It depends on `tckdb-adapters-core` (the warning-code registry, the sidecar warning shape and the Gaussian log
reader), on `tckdb-client` and `tckdb-schemas`, and on PyYAML (the deposit map). It does not need RDKit.

## What it reads

Every reader is a pure function that returns frozen dataclasses. `read_*` takes a path and
`parse_*` takes the text.

| Function | File | Returns |
|---|---|---|
| `read_mess_input` | MESS input | `MessInput`: `TemperatureList` and `PressureList` with their units, `Well`, `Bimolecular` (its `Fragment` blocks and `GroundEnergy`) and `Barrier` blocks; each block's `Geometry`, `Frequencies`, `ZeroEnergy`, `SymmetryFactor` and `ElectronicLevels`; `Core RigidRotor`, `Core Rotd` (`File`, `Units`, `ZeroEnergy[kcal/mol]`) and `Core PhaseSpaceTheory` (`PotentialPrefactor[au]`, `PotentialPowerExponent`, `TSTLevel`); `Variational` barriers as ordered `RRHO` points. Keyword units are kept as written. The comment on the line that opens a block is kept (`Well W1   # C2H6` is often the only place a name appears). |
| `read_mess_output` | MESS `.out` | `MessOutput`: the `Wells`, `Bimolecular Products` and `Barriers` tables and the six kinds of rate table, with their labels and units. `***` is read as `None` (MESS has no value), `O-O` stays a row label. |
| `read_tst_input` | VaReCoF `tst.inp` | `TstInput`: the grids, `face`, `face_symm` and `facets_sampled` (from `tst.inp` alone), the sampling and file settings. |
| `read_mc_flux_input` | VaReCoF `mc_flux.inp` | `McFluxInput`: `MultiInputFile`, `OutputFile`, `Face`; `facets_covered(tst, mc_flux)` sums `face_symm` over the faces the flux file covers. |
| `read_divsur_input` | VaReCoF `divsur.inp` | `DivsurInput`: pivot points per fragment, distances, cycles and `facets_total` (the product of the two pivot-point counts). Lengths are bohr by the program's convention; the file never states a unit. |
| `read_structure_input` | VaReCoF `structure.inp` | `StructureInput`: the rigid fragments the sampler moves (`Nonlinear`, `Linear` or `Monoatomic`), each atom with its symbol, mass number and Angstrom coordinates. |
| `read_flux_file`, `read_flux_for_barrier` | the flux file | `FluxFile`: energies and numbers of states. The energy unit is the `Units` of the `Core Rotd` block, not the file's. |
| `symmetry_inputs` | the above | `SymmetryInputs`: fragment symmetry numbers, fragments that are identical by content, `facets_sampled` (from `tst.inp` and `mc_flux.inp`) and `facets_total`, the per-point factors of a `Variational` barrier. |

## The deposit map and its checks

A MESS input and output state a rate and the model behind it. They do not say what the species are, which ESS
calculations the model came from, how the rate was fitted or at what level a sampling ran. The depositor says so in
a YAML map, and `load_deposit(path)` reads it into frozen dataclasses (`Deposit`). Paths resolve against the map's
directory. The shape is strict: an unknown key, a missing required key, a species entry with neither
`smiles` and `log` nor `same_as`, or a method block that contradicts `method` is refused with a coded
`MessReadError`. SMILES stay strings; nothing parses them.

```yaml
mess_input: mess_rotd.inp          # required
mess_output: mess_rotd.out         # required: the rate
mess_log: mess_rotd.log            # optional: the MESS log (a PST run's TST level)
barrier: B1                        # needed when the input has several barriers
method: vrc_tst                    # optional; must match the barrier's core
mess_version: "2026.11.0"          # optional
species:                           # every MESS name on the barrier's two sides
  W1:  {smiles: "C",     log: ../g16_ch4/ch4_opt_freq.log}
  CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}
  H:   {smiles: "[H]",   log: ../g16_ch4/h_atom.log}
  # for CH3 + CH3:  CH3_2: {same_as: CH3_1}
vrc_tst: {tst_input: tst.inp, mc_flux_input: mc_flux.inp, dividing_surfaces: divsur.inp,
          structure_input: structure.inp, sampling_level: {method: casscf, basis: cc-pvdz}, correction_level: none}
# One method block only, the one `method` names (the loader refuses two). The others look like this:
#   phase_space_theory: {prefactor_source: estimated}
#   variational_tst_scan: {points: {1: ../g16_ch4/ch4_proj_R160.log},
#                          constrained_opt_logs: {1: ../g16_ch4/ch4_path_R160.log}, path_coordinate: [1, 5]}
rate: {fit: null}                  # a depositor's fit is kept as read
```

`check_deposit_files(deposit)` reads the MESS files, the VaReCoF files and the logs (with the core's Gaussian
reader, which asks for a normal termination of every job step) and compares them. `check_deposit` takes the parsed
files and reads nothing. The result is a `CheckReport` of refusals and findings; the codes are in the
[warning-code page](../../docs/contract/MESS_WARNING_CODES.md).

- **Refusals** (the deposit cannot go on): a species or path point not mapped; a log that is not usable
  (`ess_log_not_usable`, with the core reader's own code as `context.reader_code`); a geometry that differs from the
  log's (element sequence, or a pairwise distance beyond 1e-3 Angstrom); frequencies that differ (count, or
  values beyond 0.01 cm-1 that are not the log's times one common factor, which needs three or more values and a
  factor between 0.8 and 1.1 (so a fragment with one or two frequencies cannot be told from a scaled one, and a real scaling of
  it is refused as "differ"); a path point whose log prints 3N-6 values where MESS has 3N-7, or whose frequency step's route has no
  `Freq=Projected`, was not projected); an imaginary frequency on a well or fragment; a stoichiometry, method or
  PST exponent that is inconsistent; a path point of another composition than the well; a `path_coordinate` that
  contradicts the frozen bond of the constrained optimisation logs or names an atom beyond the adduct's; a
  constrained optimisation log with no frozen bond, or numbered like no point of the barrier; no usable rate; `capture` or `inverse_laplace_transform`; and a species whose
  log states no reusable electronic energy (a correlated or double-hybrid log).
- **Findings** (the deposit goes on): frequencies scaled from the log (with the factor); a zero energy that differs
  from the logs' E(SCF) + ZPE by more than 0.05 kcal/mol (MESS's bimolecular energy is its `GroundEnergy` plus the
  ground of each fragment, and the wells' and path points' `ZeroEnergy` is on that scale; a fragment's ground is its
  `ZeroEnergy` for an RRHO, or its lowest `ElectronicLevels` energy for an `Atom`), and a zero energy that could not be
  compared (including a fragment with an `ElectronicEnergy` and no `ZeroEnergy`, whose ground is not recomputed; an RRHO
  fragment with neither keyword is a model MESS refuses, and is refused here as `fragment_energy_not_stated`); a
  symmetry number that differs from the log's; an electronic degeneracy that is not the log's multiplicity (a spin-orbit split or orbitally
  degenerate ground state, such as O 3P or a 2Pi radical, can differ without a real mismatch; nothing is inferred from
  it); identical fragments the map and the input disagree on; a `structure.inp` geometry that differs from the fragment
  log; and `barrierless_field_not_stated` (`field`, `method`) for each field of the barrierless block that no
  file or map entry states.

The checks decide nothing that is TCKDB's: the symmetry-factor rule is not applied here (the builder wires TCKDB's own
function), a sampling level is not compared with `run.tml`, and a rate fit is not compared with the k-infinity
table.

## What it does not do

- It does not check a barrier's `SymmetryFactor`. The rule is TCKDB's; `symmetry_inputs` exposes
  the numbers it needs and `tckdb_mess/symmetry.py` carries a TODO for the builder to feed TCKDB's own check
  (`tckdb_schemas.barrierless_symmetry`) through the core's wrapper. Two `Fragment` blocks of equal content are reported as
  identical; MESS has no keyword that says so, and the reader does not decide it.
- It does not guess. A keyword the reader does not interpret is kept raw in `extra_keywords` and
  reported as `mess_keyword_not_read`. A `tst.inp` keyword that `multi` skips silently (it reads
  only the keys in its table, so `pot_file`, `is_smp_out`, `ds_out_file` and `flux_out_mode` do
  nothing there) is reported as `varecof_keyword_not_read_by_multi`. A construct that changes the
  model and that the reader does not read (`Rotor`, `HinderedRotorBundle`, `Tunneling`, `Union`, `Read`,
  `MonteCarlo`, `Escape`, ...) refuses the file instead of reading it in part.
- It is strict. A malformed file raises `MessReadError`, whose message is
  `[<code>] <file>:<line>: <detail>` and whose `code` is a `MessReadErrorCode`. There is no partial read.

## Where the rules come from

The grammar is MESS's own: the readers follow `src/libmess` and `src/mess_driver.cc` of Auto-Mech/MESS
at tag v2026.11.0 (commit `006157e`) and VaReCoF at commit `1a70564`, and each docstring cites the file
and line a unit or a meaning comes from. The warning codes are in
[`docs/contract/MESS_WARNING_CODES.md`](../../docs/contract/MESS_WARNING_CODES.md).

## Tests

```
pip install -e "adapters/tckdb_mess[test]"
(cd adapters/tckdb_mess && python -m pytest -p no:xdist -p no:cacheprovider)
```

The fixtures under `tests/fixtures/` are MESS and VaReCoF files from small runs (CH3 + H by VRC-TST,
by phase space theory and by variational TST, and CH3 + CH3 by VRC-TST), with the corrected
`rerun_sigma/` inputs beside the original inputs whose symmetry numbers were wrong, a `deposit.yml` per run, the
sanitised Gaussian 16 logs they name (`g16_ch4/`, `g16_c2h6/`), and the upstream MESS example. The upstream example (`tests/fixtures/mess_examples/`) is copied unmodified from the MESS repository
under the Apache License 2.0; its `README.md` names the commit and paths and its `LICENSE` is the licence text. A test greps every fixture for path-like, host-like and person-like strings.
