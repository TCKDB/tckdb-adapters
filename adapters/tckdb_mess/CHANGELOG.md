# Changelog

## 0.1.1

Tracks TCKDB c60a298 (tckdb-schemas 0.219.0, tckdb-client 0.283.0). Requires
`tckdb-client>=0.283,<0.284` and `tckdb-schemas>=0.219,<0.220` and
`tckdb-adapters-core>=0.5.25,<0.6` (were `>=0.282,<0.283` and `>=0.218,<0.219` and `>=0.5.24,<0.6`).
Package code is unchanged.

## 0.1.0

First, unreleased version: readers for MESS and VaReCoF files. There is no upload step yet; it waits for
TCKDB's barrierless contract. Pinned to TCKDB bcbea0c (tckdb-schemas 0.218.0, tckdb-client 0.282.0; bounds
`tckdb-client>=0.282,<0.283`, `tckdb-schemas>=0.218,<0.219`, `tckdb-adapters-core>=0.5.24,<0.6`). The 0.216 and 0.218 contracts
(the program banner an `output_log` must carry; PySCF, then TeraChem recognised) and the 0.217 one (stored selection orderings)
change nothing here: the package reads files and uploads nothing, so it attaches no output log.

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
