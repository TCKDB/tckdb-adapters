# tckdb-chemkin

Reads a CHEMKIN mechanism (`chem.inp`, with optional `therm.dat` and
`tran.dat`) and turns it into TCKDB thermo, transport and kinetics uploads.

```
pip install tckdb-chemkin
```

It installs `tckdb-client` and RDKit with it. From a checkout of
[tckdb-adapters](https://github.com/TCKDB/tckdb-adapters), `pip install -e adapters/tckdb_chemkin`.

## Command

```
tckdb-chemkin-import chem.inp --thermo therm.dat --transport tran.dat \
    --species-dict species_dictionary.txt --species-map map.csv \
    --mechanism-name GRI-Mech --mechanism-version 3.0 \
    [--dry-run | --upload] [--base-url URL] [--json]
```

Parsing, unit handling and payload building run offline. Only `--upload`
contacts a server: it needs the API root in `--base-url` or
`$TCKDB_BASE_URL` and an API key in `$TCKDB_API_KEY`. `--dry-run` builds the
payloads and their idempotency keys without sending anything.

## Species identity

CHEMKIN names carry no structure, so every species must be mapped to a SMILES,
charge and multiplicity. The sources, in order:

1. a CSV map (`--species-map`, `name,smiles,charge,multiplicity`; the charge
   may be left empty, the multiplicity is required);
2. an RMG `species_dictionary.txt` (`--species-dict`), read through RDKit;
3. `! SMILES=... MULT=<n>` comments on the SPECIES declarations (`MULT=` is
   required beside `SMILES=`);
4. a built-in table for the bath gases AR, HE, NE and N2, all singlets.

A name no source resolves is an error, and nothing is uploaded. The adapter
never guesses a structure. `--allow-pseudo` maps such a name to a pseudo species
instead. A pseudo species is sent with charge 0 and multiplicity 1; these two
values are placeholders the adapter fills in, not properties of the lumped
species.

The adapter never derives a multiplicity from a SMILES, because one structure
can be a singlet or a triplet (`O=O`, `[C]=O`). A CSV row or a `SMILES=`
comment without a multiplicity stops the run before anything is uploaded when
the mechanism uses that species through the map or the comment (a row for a
species the mechanism does not use blocks nothing); the error lists every
affected species with its CSV row or species name and says where to add the
value. A stated multiplicity must be a whole number of at
least 1 whose parity fits the electron count at the charge that is sent. An RMG
dictionary states the multiplicity by its `multiplicity N` line, which is used
and checked; for a block with no line, the format's own rule applies
(unpaired electrons + 1). A CSV row without a multiplicity is refused even when
the dictionary or a comment also knows the name, because the source you chose
for that name does not state it.

A charge in the CSV must agree with the SMILES. When the charge cell is filled
and differs from the formal charge of the row's SMILES, the row is refused,
because the two would describe different species, and the message does not say
which of the two is wrong. An empty cell takes the formal charge of the SMILES.
A SMILES may contain only SMILES characters: ASCII letters and digits
and `[ ] ( ) = # $ : / \ @ + - . % * < >` (the last two only for a dative bond,
`->`). RDKit reads the start of a string and drops the rest, so `CC` followed by
stray characters would otherwise upload as ethane; an empty SMILES, a space and
any other character are refused. A bracket atom's isotope (0 to 65535) and charge
(-128 to 127) must fit what RDKit stores; RDKit would otherwise wrap `[70000C]`
to a different isotope and `[C+300]` to a different charge.

Conflicting or unreadable input is refused, not resolved by position or
skipped. A species named by two CSV rows, a label that names two dictionary
blocks (even identical ones), a comment with two `SMILES=` or two `MULT=`
tokens, and a multiplicity above the electron count + 1 are errors. A line in an
RMG dictionary block that is not an atom line, a `multiplicity N` line or a
`metal`/`facet` line (the keyword lines RMG's reader accepts; the adapter does
not use them) is an error, as is a block with no label line. So is an atom line
whose element is not in the periodic table (a surface site `X`, `R` or `L`) or
whose values do not fit an atom: unpaired electrons and lone pairs from 0 to 8,
a formal charge from -128 to 127, an isotope from 0 to 65535. A problem in a
dictionary block names the line the block starts on. A byte-order mark at the
top of the CSV or the dictionary is ignored.

One run reports every problem in the structure inputs, not the first. It checks
every row of the species map and every block of the dictionary (whether or not
the mechanism uses it) and the structure comments of the species the mechanism
resolves through a comment. It prints one `IDENTITY ERROR:` report on stderr,
exits with code 2 and uploads nothing. The report states the number of problems
and groups them under headings: the species map, the dictionary, the structure
comments, the species with no stated multiplicity, the unmapped species and the
formula mismatches against the thermo composition. The order is fixed (the
species map and dictionary by position, the rest by species name), and the text
is ASCII. It names the place of each problem and suggests no multiplicity and no
charge. A row or block with a problem is not used and is not replaced by a
lower-priority source, so its species is not also reported as unmapped. An
unreadable value found while the mechanism is normalised (for example an unknown
units token) prints one `INPUT ERROR:` line instead.

## Python API

The stages are importable on their own: `parse_mechanism`,
`parse_thermo_file`, `parse_transport_file`, `normalize_mechanism`,
`IdentityResolver` and `build_all_payloads` from `tckdb_chemkin`, and
`upload_payloads` from `tckdb_chemkin.uploader`.

`parse_species_map_csv(text)` and `parse_species_dictionary(text)` raise one
`IdentityResolutionError` (a `ValueError`) that lists every invalid row or block.
Pass `problems=[]` to collect them instead: each invalid row or block is appended
to the list as a `StructureProblem` (from `tckdb_chemkin.identity`) and stored in
the returned map under its species name, where it is never used as a species.
Give the same list to `IdentityResolver(problems=...)`, and `resolve_mechanism`
raises one `IdentityResolutionError` with everything (its `.problems`,
`.unmapped`, `.missing_multiplicity` and `.mismatches`).

## Links

- Documentation: https://tckdb.github.io/TCKDB/
- Source: https://github.com/TCKDB/tckdb-adapters/tree/main/adapters/tckdb_chemkin
- Changelog: https://github.com/TCKDB/tckdb-adapters/blob/main/adapters/tckdb_chemkin/CHANGELOG.md
- License: MIT
