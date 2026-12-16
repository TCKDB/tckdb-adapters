# Changelog

## 0.1.0

First, unreleased version: readers for MESS and VaReCoF files, the deposit map and its checks. There is no upload
step yet. Pinned to TCKDB 3f726b7 (tckdb-schemas 0.221.0, tckdb-client 0.285.0; bounds
`tckdb-client>=0.285,<0.286`, `tckdb-schemas>=0.221,<0.222`, `tckdb-adapters-core>=0.5.24,<0.6`). The 0.216 and 0.218 contracts
(the program banner an `output_log` must carry; PySCF, then TeraChem recognised) and the 0.217 one (stored selection orderings)
change nothing here: the package reads files and uploads nothing, so it attaches no output log. Nor does the 0.219
contract (the `barrierless` block, `RateTreatment`, `tckdb_schemas.barrierless_symmetry`): `symmetry_inputs` still waits for
the upload step, and its TODO to feed the symmetry check is not a one-line import, so it is left as it is. Nor do the 0.220 contract
(the optional calculation field `output_log_absence`) and the 0.221 one (`tckdb_schemas.method_keys`, the rule for when two method
names are one method): the readers state no output-log absence and compare no method names.

- `read_mess_input`: a MESS input into frozen dataclasses (global `TemperatureList` and `PressureList`; `Well`,
  `Bimolecular` with its `Fragment` blocks and `GroundEnergy`; `Barrier` with `RRHO`, `Core RigidRotor`,
  `Core Rotd` and `Core PhaseSpaceTheory`, or a `Variational` path of ordered `RRHO` points), keyword units as
  written, the comment that carries a chemistry name kept. An unread keyword is kept raw and reported as
  `mess_keyword_not_read`; a construct this reader does not read (`Rotor`, `Tunneling`, `Union`, a `Core`
  other than `RigidRotor`, `Rotd` and `PhaseSpaceTheory` such as `MultiRotor`, or a misspelled `Core` kind)
  refuses the file, as does any text after the `End` that closes `Model` other than a bare `End`. A barrier
  keeps its two partners in the order written, each a well or a bimolecular product (`Barrier B P1 W1`, and
  well to well, are read as MESS reads them). A `Core Rotd` `Units` outside MESS's own unit list is refused.
  A geometry atom line may be `symbol x y z`, `symbol isotope x y z` (the mass number is kept on
  `Atom.isotope`) or the Gaussian `index Z type x y z` (read as the element of Z), the three forms MESS reads.
- `read_mess_output`: the `.out` tables (wells, bimolecular products, barriers, and the six rate-table kinds),
  `***` read as no value, the high-pressure row `O-O` kept as a label. MESS prints 3 significant digits, so
  298.15 K prints as 298 and 1000 K and 1004 K both as 1e+03: give `mess_input=` and the printed conditions are
  mapped to the input's `TemperatureList` and `PressureList` by order, as MESS runs them (it keeps each in a
  set: ascending, duplicates removed; `MessInput.temperatures_as_run` and `pressures_as_run`). Without it the
  printed numbers are kept and two tables with the same printed condition are refused.
- `read_tst_input`, `read_mc_flux_input` and `read_divsur_input`: VaReCoF `tst.inp` (`face`, `face_symm`), the
  `mc_flux.inp` whose `Face` keyword selects the faces a flux file sums (`facets_covered`), and
  `divsur.inp` (pivot points, distances, cycles, `facets_total`; bohr by the program's convention). Keywords
  `multi` skips silently are reported as `varecof_keyword_not_read_by_multi`.
- `read_flux_file` and `read_flux_for_barrier`: the two-column file a `Core Rotd` names.
- `symmetry_inputs`: the inputs of TCKDB's symmetry check (fragment symmetry numbers, identical `Fragment`
  blocks, facets sampled and total, the per-point `SymmetryFactor` of a `Variational` barrier). `facets_sampled`
  is the sum of `face_symm` over the faces `tst.inp` sampled that `mc_flux.inp` selects; with no `mc_flux.inp`
  it is from `tst.inp` alone and `varecof_facets_sampled_from_tst_only` says so. It checks nothing: the rule is
  TCKDB's.
- A malformed file raises `MessReadError` with a code from `MessReadErrorCode`, the file and the line.
- Warning-code registry and `docs/contract/MESS_WARNING_CODES.md`.
- `read_structure_input`: the VaReCoF `structure.inp` (`Nonlinear`, `Linear` and `Monoatomic` blocks) into frozen
  dataclasses; a malformed file is `varecof_structure_input_malformed`.
- `load_deposit`: the deposit map, a YAML file in which the depositor states what a MESS run is (SMILES and Gaussian
  log of every species on the barrier, `same_as` for identical fragments, the method and its block, the path-point
  logs of a variational run, a rate fit). Frozen dataclasses; paths resolve against the map's directory; the shape is
  strict (an unknown key, a missing required key, a species with neither `smiles` and `log` nor `same_as`, and a
  method block that contradicts `method` are each a coded `MessReadError`, `mess_deposit_*`). `rate.fit` is read
  and kept. A `dynamical_correction_factor` is in (0, 1], as the contract has it. No RDKit: SMILES stay strings. Adds
  the PyYAML dependency.
- `check_deposit_files` and `check_deposit`: the map against the MESS input and output, the VaReCoF files and the
  Gaussian logs (read with the core's reader). Refusals: species or path point not mapped, log not usable
  (`ess_log_not_usable`, the core reader's code in `context.reader_code`), geometry or frequencies differing from the
  log's (1e-3 Angstrom; 0.01 cm-1 or one common scale factor, which needs three or more values and a factor of 0.8 to
  1.1, else `scale_factor_implausible`; a non-projected path-point log, by its value count or its route), an imaginary
  frequency on a well or fragment, an inconsistent stoichiometry, method or PST exponent, a path point of another
  composition than the well, a `path_coordinate` that contradicts the constrained optimisation logs' frozen bond or
  lies beyond the adduct, a constrained log with no frozen bond or numbered like no point, no usable rate,
  `capture` and `inverse_laplace_transform` (`barrierless_method_not_supported`), and a species with no usable
  reused electronic energy. Findings: scaled frequencies, zero energy beyond 0.05 kcal/mol (or not comparable; MESS's bimolecular energy is
  `GroundEnergy` plus the ground of each fragment, an RRHO's `ZeroEnergy` or an `Atom`'s lowest `ElectronicLevels` energy,
  and the check follows it; a fragment with an `ElectronicEnergy` and no `ZeroEnergy` is skipped, one with neither
  keyword is refused as `fragment_energy_not_stated`), symmetry
  number (wells and fragments only: a path point's log is a nosymm C1 job), electronic degeneracy, identical fragments, `structure.inp` geometry, and `barrierless_field_not_stated`.
  The checks apply no TCKDB rule (the symmetry-factor check is the builder's).
- `docs/contract/MESS_WARNING_CODES.md` now also lists the core's `EssLogReadCode`, after the core's own section.
- Fixtures: a `deposit.yml` per run, the Gaussian 16 logs they name (sanitised: install and scratch paths, process
  ids, the archive host and user), the `structure.inp` of the two VRC-TST runs and the MESS log of the two PST runs.

No payload change: the package does not upload yet.
