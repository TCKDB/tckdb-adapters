# Changelog: tckdb-chemkin

Releases are listed newest first. Releases up to 0.7.5 were made from the TCKDB repository, and
their entries are in [TCKDB's changelog](https://github.com/TCKDB/TCKDB/blob/main/CHANGELOG.md).

## 0.7.11

The adapter no longer derives a multiplicity from a SMILES. Earlier releases sent radical count +
1 when a species-map row or a `SMILES=` comment stated none, which made `O=O` a singlet and
`[C]=O` a triplet. This release refuses those inputs instead, because the same structure can be
either spin state.

- A species-map row with no fourth column, or a `SMILES=` comment with no `MULT=`, stops the run
  before any upload. The error lists every affected species in one message, names the CSV row or
  the SPECIES entry, and says where to add the value; it names no value. A map row the mechanism
  does not use does not block the run. A row without a multiplicity is refused even when the RMG
  dictionary, a comment or the bath-gas table also knows the name.
- The multiplicity in a map row is validated like `MULT=`: a whole number of at least 1 whose
  parity fits the electron count at the charge that is sent (a charge in the row overrides the
  SMILES formal charge).
- An RMG dictionary's `multiplicity N` line is now used. It was ignored. It must be one whole
  number, fit the electron count and not exceed the unpaired electrons + 1. A block with no
  line still takes unpaired electrons + 1, the rule the RMG format defines. A species whose line
  differs from unpaired electrons + 1 now builds a different payload and so a different
  idempotency key.
- A stated multiplicity above the electron count + 1 is refused. Multiplicity tokens accept ASCII
  digits only.
- Input that states two things is refused instead of resolved by position: a second species-map
  row for a name (the last row used to win) and a comment with more than one `MULT=` or `SMILES=`
  token (the first used to win).
- A line in an RMG dictionary block that is not an atom line, a `multiplicity N` line or a
  `metal`/`facet` line is refused (it was ignored, so a mistyped `mult 1` fell back to unpaired
  electrons + 1), and so is a block with no label line. A leading byte-order mark in the CSV or
  the dictionary is ignored.
- `tckdb-chemkin-import` prints one `INPUT ERROR:` line to stderr and exits with code 2 for an
  invalid value in the species map, the species dictionary or a structure comment, or an unreadable
  value found while the mechanism is normalised (for example an unknown units token). It used to end
  in a traceback.
- `species_from_smiles` takes `multiplicity` as a required keyword argument and checks it. The
  bath-gas table states its multiplicities.

## 0.7.10

Tracks TCKDB 67a812c (tckdb-schemas 0.177.3, tckdb-client 0.211.0). Requires
`tckdb-client>=0.211,<0.212` (was `>=0.210,<0.211`). Package code is unchanged.

## 0.7.9

The package moved from `tckdb_chemkin/` to `adapters/tckdb_chemkin/` in the repository. The project
URLs and the README's source and changelog links name the new path, and the checkout install is
`pip install -e adapters/tckdb_chemkin`. Parsing, identity resolution, payloads, dependencies,
idempotency keys and the `tckdb-chemkin-import` command are unchanged.

## 0.7.8

Tracks TCKDB 292e647 (tckdb-schemas 0.177.1, tckdb-client 0.210.1). Requires
`tckdb-client>=0.210,<0.211` (was `>=0.209,<0.210`). Package code is unchanged.

## 0.7.7

Requires `tckdb-client>=0.209,<0.210` (was `>=0.208,<0.209`). Parsing, identity resolution,
payloads and idempotency keys are unchanged.

## 0.7.6

The package lives in this repository, at `tckdb_chemkin/`, with its history. Parsing, identity
resolution, payloads, dependencies and the `tckdb-chemkin-import` command are unchanged, so a
mechanism builds the same payloads and idempotency keys as under 0.7.5.

- The project URLs and the README's links name the tckdb-adapters repository, and the changelog
  is this file. From a checkout, the install is `pip install -e tckdb_chemkin`.
- `tests/test_package_version.py` reads the package's own `pyproject.toml`: its name is
  `tckdb-chemkin` and it lists `tckdb-client` as a dependency. It used to read the TCKDB client's
  `pyproject.toml` two directories up.
