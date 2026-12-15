# Changelog

## 0.1.0

First, unreleased version: readers for MESS and VaReCoF files. There is no upload step yet; it waits for
TCKDB's barrierless contract.

- `read_mess_input`: a MESS input into frozen dataclasses (global `TemperatureList` and `PressureList`; `Well`,
  `Bimolecular` with its `Fragment` blocks and `GroundEnergy`; `Barrier` with `RRHO`, `Core RigidRotor`,
  `Core Rotd` and `Core PhaseSpaceTheory`, or a `Variational` path of ordered `RRHO` points), keyword units as
  written, the comment that carries a chemistry name kept. An unread keyword is kept raw and reported as
  `mess_keyword_not_read`; a construct this reader does not read (`Rotor`, `Tunneling`, `Union`, ...) refuses
  the file.
- `read_mess_output`: the `.out` tables (wells, bimolecular products, barriers, and the six rate-table kinds),
  `***` read as no value, the high-pressure row `O-O` kept as a label.
- `read_tst_input` and `read_divsur_input`: VaReCoF `tst.inp` (`face`, `face_symm`, `facets_sampled`) and
  `divsur.inp` (pivot points, distances, cycles, `facets_total`; bohr by the program's convention). Keywords
  `multi` skips silently are reported as `varecof_keyword_not_read_by_multi`.
- `read_flux_file` and `read_flux_for_barrier`: the two-column file a `Core Rotd` names.
- `symmetry_inputs`: the inputs of TCKDB's symmetry check (fragment symmetry numbers, identical `Fragment`
  blocks, facets sampled and total). It checks nothing: the rule is TCKDB's.
- A malformed file raises `MessReadError` with a code from `MessReadErrorCode`, the file and the line.
- Warning-code registry and `docs/contract/MESS_WARNING_CODES.md`.
