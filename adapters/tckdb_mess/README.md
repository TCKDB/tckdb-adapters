# tckdb-mess

Readers for [MESS](https://github.com/Auto-Mech/MESS) and
[VaReCoF](https://github.com/Auto-Mech/VaReCoF) files: the master-equation input and output, the
VaReCoF `tst.inp` and `divsur.inp`, and the flux file a MESS `Core Rotd` names. This is part 1 of
the MESS adapter. **There is no upload step yet.** It comes when TCKDB's barrierless contract
(VRC-TST, phase space theory and variational TST along a path) merges, because that contract decides
what an upload carries. Nothing here builds a payload or contacts a server.

Version 0.1.0 is unreleased.

```
pip install -e tckdb_core -e adapters/tckdb_mess      # from a checkout of tckdb-adapters
```

It depends on `tckdb-adapters-core` (the warning-code registry and the sidecar warning shape) and on
`tckdb-client` and `tckdb-schemas`. It does not need RDKit.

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
| `read_flux_file`, `read_flux_for_barrier` | the flux file | `FluxFile`: energies and numbers of states. The energy unit is the `Units` of the `Core Rotd` block, not the file's. |
| `symmetry_inputs` | the above | `SymmetryInputs`: fragment symmetry numbers, fragments that are identical by content, `facets_sampled` (from `tst.inp` and `mc_flux.inp`) and `facets_total`, the per-point factors of a `Variational` barrier. |

## What it does not do

- It does not check a barrier's `SymmetryFactor`. The rule is TCKDB's; `symmetry_inputs` exposes
  the numbers it needs and `tckdb_mess/symmetry.py` carries a TODO for the import from
  `tckdb_schemas` once TCKDB ships it. Two `Fragment` blocks of equal content are reported as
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
`rerun_sigma/` inputs beside the original inputs whose symmetry numbers were wrong, and the upstream MESS
example. The upstream example (`tests/fixtures/mess_examples/`) is copied unmodified from the MESS repository
under the Apache License 2.0; its `README.md` names the commit and paths and its `LICENSE` is the licence text. A test greps every fixture for path-like, host-like and person-like strings.
