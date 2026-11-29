# Changelog: tckdb-chemkin

Releases are listed newest first. Releases up to 0.7.5 were made from the TCKDB repository, and
their entries are in [TCKDB's changelog](https://github.com/TCKDB/TCKDB/blob/main/CHANGELOG.md).

## 0.7.12

A reaction term that starts with a digit is read against the declared species. Before, the
leading digits of every term were taken as the stoichiometric coefficient, so the RMG species
`1-C11H23(151)` was read as one `-C11H23(151)` and reported as an unmapped species, and with
both `2C2H4(9)` and `C2H4(9)` declared, `2C2H4(9)` was silently read as two `C2H4(9)`.

- A term that is exactly a declared species name is that species with coefficient 1, even when
  a coefficient reading is also possible. Otherwise the shortest run of leading digits whose
  value is not 0 and whose remainder is a declared species is the coefficient (`21-C4H9` is
  2 x `1-C4H9`, `01A` is 1 x `A`, `121-C4H9` is one `21-C4H9` when both are declared, and `222`
  is 2 x `22` when `22` is declared). A prefix of value 0 is not taken when choosing the shortest
  prefix; when no other prefix leaves a declared name, the old split applies, so `0H2` is
  0 x `H2`. A term whose remainder is not declared is split as before (a term of only digits
  stays whole).
- Where a declared name decides the reading, it matches Cantera's `ck2yaml` and RMG-Py. The
  differences: a term whose remainder is not declared keeps its split-off leading number (both
  readers refuse an undeclared species); a non-integer coefficient is refused (Cantera reads
  it); whitespace inside a term is not removed (`2 H2 O` is not `2 H2O`); a term with a leading
  zero (`02H2`, `0H2`) is read by the rules above, where Cantera does not read it.
- Only ASCII digits are read as a coefficient: a term that starts with an Arabic-indic or
  fullwidth digit is an ordinary name with coefficient 1. It used to be split as a coefficient.
- SPECIES is read before REACTIONS, whatever the order of the blocks in the file.
- A term that starts with a decimal number (`0.5 O2`, `1.5H2`, `1.5`, `.5`, `1.`, `10.`) is
  refused with the line number and the term, unless the whole term is a declared name (a
  species `1.2-C4H6` is read as that species, and `21.2-C4H6` is 2 x `1.2-C4H6` because the
  remainder after the coefficient is declared). It used to be read as a species named `.5 O2`
  or `.5H2` (the digit before the point taken as the coefficient), `1.5` as 1 x `.5` and `10.`
  as 10 x `.`. The declared-remainder reading comes first, so a species literally named `.5H2`
  makes `1.5H2` 1 x `.5H2`.
- A declared species whose name is `M` preceded by digits (`2M`) is that species. It used to be
  read as 2 x `M` and marked a third body; it no longer does.
- A coefficient written with a space (`2 1-C4H9`) is refused when the joined text (`21-C4H9`) is
  also a declared species, because Cantera and RMG-Py remove the space and read the joined name.
- The DUPLICATE warnings write a coefficient with a space when the name starts with a digit
  (`2 1-C4H9`) or when the joined text is a declared species (`2 C2H4(9)` beside a declared
  `2C2H4(9)`), so the equation does not read as another species. Warnings for other names are
  unchanged.
- A number on a reaction line (a rate parameter, a number between slashes, a collider
  efficiency) must be a plain decimal number in ASCII: an optional sign, digits with an optional
  decimal point (`1`, `1.`, `.5`, `1.5`) and an optional exponent `E`, `e`, `D` or `d` with an
  optional sign and digits. Anything else is refused with the line number and the token, written
  in ASCII, where it used to raise Python's own `could not convert string to float` message. This
  refuses `inf`, `nan`, `Infinity`, numbers with underscores (`1_000`), non-ASCII digits and a
  value too large for a float, which Python's `float` read (a rate parameter of `nan` or `inf`
  would have been uploaded).
- A Fortran `D` exponent (`1.0D13`, `1.d0`) is read on the Arrhenius line and as a collider
  efficiency (`AR/1.0D0/`), as it already was in the slash lists of `LOW`, `TROE`, `SRI`,
  `REV`, `PLOG` and `CHEB`. Those inputs used to be refused, so a mechanism written with `D`
  exponents now parses.
- The payloads of a reaction with such a term change, so a re-upload of such a mechanism is
  recorded by TCKDB as a new deposit.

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
  `[ ] ( ) = # $ : / \ @ + - . % < >`. RDKit reads the start of a string and drops the rest, so
  `CC` followed by stray characters, a space or a tab used to upload as ethane. The check is by
  character only; RDKit still does the parsing. `<` and `>` are in the alphabet because RDKit
  writes and reads a dative bond (`->`, `<-`). `~` (a SMARTS any-bond RDKit also reads) is refused.
  A wildcard atom (`*`, `[*]`) is refused with the message that a wildcard atom is not a species;
  an atom-map number (`[CH3:1]`) is accepted. `--allow-pseudo` does not go through this check.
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
  the dictionary is ignored. In a whole-file parse without `names=`, a block that has a label and
  no atom line is refused too, so a title line or a stray `END` line in a species dictionary is
  refused by the library's whole-file parse; the command line skips it as an unused block. A
  label-only block beside a real block of the same label is refused as a repeated label.
- One run reports every problem in the structure inputs, not the first. `tckdb-chemkin-import`
  checks every row of the species map, the dictionary blocks the mechanism uses (see below) and the
  structure comments of the species the mechanism resolves through a comment. It prints one
  `IDENTITY ERROR:` report to stderr and exits with code 2 before any
  upload. The report gives the number of problems and groups them under headings (species map,
  dictionary, structure comments, multiplicity not stated, unmapped species, formula mismatches
  of the species that did resolve), in a fixed order, in ASCII, and suggests no multiplicity or
  charge. A row or block with a problem is not used and does not fall through to a
  lower-priority source, and its species is not also reported as unmapped. An unreadable value
  found while the mechanism is normalised (for example an unknown units token) still prints one
  `INPUT ERROR:` line; the CLI resolves structure identity first, so that line cannot hide the
  structure report. Both used to end in a traceback or stop at the first problem.
- Only the dictionary blocks the mechanism uses are checked, so a gas-phase mechanism can be given
  a dictionary that also holds surface species (element `X`). A block is used when its label is a
  species name of the mechanism (declared in SPECIES, or used in a reaction, an efficiency list or
  as a fall-off collider) and the species map
  has no row for that name; a map row, valid or not, wins its name, so the dictionary block under
  it is not used. A block that is not used is not read: it is never a problem and never a species.
  A label that names more than one block is refused when the mechanism uses it and skipped when it
  does not. A block with no label line cannot be tied to a name, so it is always a problem. When
  blocks were skipped, the command prints one line on stderr after any report, on a successful
  run and on a failed one: `Species dictionary: 3 blocks the mechanism does not use were not
  checked.` (`1 block ... was not checked.` for one). The line is not counted as a problem.
- A surface site (RMG's element `X`) in a block the mechanism uses is refused with the message
  "surface species are not supported", naming the species and the line the block starts on. Other
  symbols that are not elements (`R`, `L`) keep the "not in the periodic table" message. An atom
  line whose element is `X` gets this message whatever its bond list looks like, including bond
  orders RMG writes on a surface site that the adapter does not read (`vdW`, `H`, numbers), and
  wherever the line sits in the block: RMG writes the adsorbate first and `X` last, and a
  malformed line before it does not hide the message. An atom label written `*` with no digits is
  accepted on that line. On any other atom a bond order outside `S`, `D`, `T`, `Q`, `B` is still
  refused, and the message now says the order is not supported (or that it is empty, for `{2,}`).
- A block the mechanism uses that has a label and no atom line (`AR` and a `multiplicity 3` line,
  or a label alone) is a problem naming the species and the line the block starts on. It used to
  be dropped, so the name fell through to a lower source: `AR` went to the bath-gas table as a
  singlet and an unknown name to a pseudo species under `--allow-pseudo`. A block of that shape the
  mechanism does not use is still skipped and counted.
- Messages the mechanism parser raises that quote the input (a reaction or auxiliary line, an
  equation, a species name on a thermo card) are ASCII: a non-ASCII character is written as an
  escape.
- A number with more than six digits in an RMG atom line or a bracket atom is refused, as before. A
  zero-padded one (`i0000002`, `[0000013C]`) is now reported as having too many digits and not as
  outside a range it is inside.
- A `MULT=<n>` in a species comment with no `SMILES=` beside it was ignored. It still resolves
  nothing by itself (an otherwise unmapped species stays unmapped, or is sent as a pseudo species
  with `--allow-pseudo`, and the value is ignored in any form there), but when a source resolves the
  species (the species map, the dictionary or the bath-gas table) the value must equal that
  source's multiplicity: `AR ! MULT=3` is refused where it used to be sent as a singlet. The message
  names the species, the comment and the source it contradicts and does not say which is right. An
  equal value is accepted silently. A map row is a full statement and wins by priority:
  `AR,[Ar],0,3` is accepted and does not contradict the bath-gas table. A `MULT=` that is not a
  whole number of at least 1, or a second `MULT=`, is a problem here too, beside such a source
  only. A species with no
  multiplicity in the map, or whose entry is already a problem, is reported for that and its lone
  `MULT=` is not compared.
- The bond lists of an RMG block must agree, as RMG's own reader requires. Refused, with the
  species, the line the block starts on and the atoms: a bond listed by one atom and not by the
  other, a bond stated with two orders (`{2,S}` on atom 1, `{1,D}` on atom 2; the first used to
  win), an atom index used by two atom lines and the same partner listed twice on one atom (RMG's
  reader does not check the last two, but its writer never produces them).
- A species-map row with a non-empty cell after the fourth (`O2,O=O,0,3,extra`) is refused, naming
  the row and the cell position. Trailing empty cells (`O2,O=O,0,3,,`) are accepted. A header row
  is recognised by its first two cells, `name` and `smiles`, and skipped whatever follows.
- An input file that cannot be used prints one `INPUT ERROR:` line on stderr and exits with code 2,
  with no traceback and nothing uploaded. It covers the mechanism, `--thermo`, `--transport`,
  `--species-map` and `--species-dict`: a file that is missing or unreadable (`OSError`), a file
  that is not valid UTF-8 (`UnicodeDecodeError`; the files are now read as UTF-8 and not in the
  locale's encoding) and a file that does not parse (`ChemkinParseError` and the `ValueError` and
  `IndexError` the parsers raise). A reaction-section keyword line with too few values (`LOW / 1 2 /`)
  is a `ChemkinParseError` that names the line number and the line. The `INPUT ERROR` line names
  the file, as Python writes its path, and the reason, in ASCII. All files are read before
  any is parsed, so an unreadable file stops the run at once. These used to end in a traceback with
  exit code 1.
- An RMG dictionary block that RDKit cannot build is a reported problem for that block and not a
  traceback: an impossible valence, an element that is not in the periodic table (`R` or `L`), a
  bond to an atom that no line defines or to itself, an unpaired-electron or
  lone-pair count outside 0 to 8, a formal charge outside -128 to 127, an isotope outside 0 to
  65535 (RDKit raised `OverflowError` or wrapped the value for these), and any `OverflowError`,
  `RuntimeError`, `TypeError`, `ValueError` or Boost `ArgumentError` RDKit raises while the block
  is built. RDKit's own stderr output (parse errors, a C++ stack trace for an unknown element) is
  blocked while the adapter parses a structure and restored afterwards. A problem in a block
  names the line the block starts on.
- A label that names more than one dictionary block is refused when the mechanism uses it,
  identical blocks included (the last block used to win silently). The one problem names the label
  and every block's starting line, and none of the blocks is used.
- Public API. `parse_species_map_csv(text, problems=None)` and
  `parse_species_dictionary(text, problems=None, *, names=None)` take an optional list. With none,
  a file with any invalid row or block raises one `IdentityResolutionError` (a `ValueError`, as
  before) that lists every one of them, instead of the first. With a list, each invalid row or block is
  appended to it as a `StructureProblem` and stored in the returned map under its species name
  (the map's value type widens to include `StructureProblem`), and nothing is raised.
  `IdentityResolver` has a `problems` field for that list and `resolve_mechanism` raises one
  `IdentityResolutionError` with everything; the resolver also raises for a used species whose
  entry is a `StructureProblem` when it was not given the list. The CSV map's values can also be
  `MissingMultiplicity` (a row with no multiplicity). `IdentityResolutionError` has
  `missing_multiplicity` and `problems` arguments and attributes beside `unmapped` and
  `mismatches`, and its message is the grouped report (it used to join the groups with ` | `).
  `StructureProblem` and `MissingMultiplicity` are importable from `tckdb_chemkin.identity`.
- Public API for the dictionary scope. `parse_species_dictionary` without `names` checks every
  block, as before. With `names`, a collection of labels, it checks only those blocks and skips
  the rest unread. It returns a `SpeciesDictionary` (a `dict` subclass, importable from
  `tckdb_chemkin.identity`) whose `unchecked_blocks` is the number of skipped blocks, counted once
  per block, 0 without `names`. `dictionary_labels_in_use(mech, csv_map=None)` gives the labels a
  mechanism can use, which is what the command passes as `names`.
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
