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
  the SPECIES entry, and says where to add the value; it names no value. A map row without a
  multiplicity that the mechanism does not use does not block the run. A row without a
  multiplicity is refused even when the RMG dictionary, a comment or the bath-gas table also
  knows the name.
- The multiplicity in a map row is validated like `MULT=`: a whole number of at least 1 whose
  parity fits the electron count at the charge that is sent.
- A charge in a map row must equal the formal charge of the row's SMILES. A filled charge cell
  that differs (`X,[CH3],1,1`) is refused, where it used to override the SMILES and describe a
  different species. The message does not say which of the two is wrong. A row with no
  multiplicity is checked too. An empty cell still takes the formal charge. `species_from_smiles` applies the same rule to
  its `charge` argument. The charge cell takes ASCII digits with an optional sign.
- A SMILES (a map row, a `SMILES=` comment, `species_from_smiles`) is refused when it is empty or
  contains a character outside the SMILES alphabet: ASCII letters and digits and
  `[ ] ( ) = # $ : / \ @ + - . % * < >`. RDKit reads the start of a string and drops the rest, so
  `CC` followed by stray characters, a space or a tab used to upload as ethane. The check is by
  character only; RDKit still does the parsing. `<` and `>` are in the alphabet because RDKit
  writes and reads a dative bond (`->`, `<-`). `~` (a SMARTS any-bond RDKit also reads) is refused.
  The isotope and charge a bracket atom states must fit what RDKit stores (isotope 0 to 65535,
  charge -128 to 127): RDKit wraps `[70000C]` to isotope 4464 and `[C+300]` to charge 44, so the
  text is checked, not the parsed value.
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
- One run reports every problem in the structure inputs, not the first. `tckdb-chemkin-import`
  checks every row of the species map and every block of the dictionary, whether or not the
  mechanism uses it, and the structure comments of the species the mechanism resolves through a
  comment. It prints one `IDENTITY ERROR:` report to stderr and exits with code 2 before any
  upload. The report gives the number of problems and groups them under headings (species map,
  dictionary, structure comments, multiplicity not stated, unmapped species, formula mismatches
  of the species that did resolve), in a fixed order, in ASCII, and suggests no multiplicity or
  charge. A row or block with a problem is not used and does not fall through to a
  lower-priority source, and its species is not also reported as unmapped. An unreadable value
  found while the mechanism is normalised (for example an unknown units token) still prints one
  `INPUT ERROR:` line; the CLI resolves structure identity first, so that line cannot hide the
  structure report. Both used to end in a traceback or stop at the first problem.
- An RMG dictionary block that RDKit cannot build is a reported problem for that block and not a
  traceback: an impossible valence, an element that is not in the periodic table (a surface site
  `X`, `R` or `L`), a bond to an atom that no line defines or to itself, an unpaired-electron or
  lone-pair count outside 0 to 8, a formal charge outside -128 to 127, an isotope outside 0 to
  65535 (RDKit raised `OverflowError` or wrapped the value for these), and any `OverflowError`,
  `RuntimeError`, `TypeError`, `ValueError` or Boost `ArgumentError` RDKit raises while the block
  is built. RDKit's own stderr output (parse errors, a C++ stack trace for an unknown element) is
  blocked while the adapter parses a structure and restored afterwards. A problem in a block
  names the line the block starts on.
- A label that names more than one dictionary block is refused, identical blocks included
  (the last block used to win silently). The one problem names the label and every block's
  starting line, and none of the blocks is used.
- Public API. `parse_species_map_csv(text, problems=None)` and
  `parse_species_dictionary(text, problems=None)` take an optional list. With none, a file with
  any invalid row or block raises one `IdentityResolutionError` (a `ValueError`, as before) that
  lists every one of them, instead of the first. With a list, each invalid row or block is
  appended to it as a `StructureProblem` and stored in the returned map under its species name
  (the map's value type widens to include `StructureProblem`), and nothing is raised.
  `IdentityResolver` has a `problems` field for that list and `resolve_mechanism` raises one
  `IdentityResolutionError` with everything; the resolver also raises for a used species whose
  entry is a `StructureProblem` when it was not given the list. The CSV map's values can also be
  `MissingMultiplicity` (a row with no multiplicity). `IdentityResolutionError` has
  `missing_multiplicity` and `problems` arguments and attributes beside `unmapped` and
  `mismatches`, and its message is the grouped report (it used to join the groups with ` | `).
  `StructureProblem` and `MissingMultiplicity` are importable from `tckdb_chemkin.identity`.
  `resolve_one` raises `IdentityResolutionError` for a CSV row or a comment with no
  multiplicity and for an invalid entry; a structure comment with an invalid value no longer
  raises a bare `ValueError` from it.
- `species_from_smiles` takes `multiplicity` as a required keyword argument and checks it. The
  bath-gas table states its multiplicities.
- `--allow-pseudo` help states that a pseudo species is sent with charge 0 and multiplicity 1 and
  that these are placeholders the adapter fills in, not properties of the lumped species. The
  behaviour is unchanged.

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
