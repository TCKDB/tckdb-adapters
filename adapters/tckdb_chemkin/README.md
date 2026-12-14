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
never guesses a structure. A lumped or pseudo species, a name with no structure,
is declared by a species-map row with an empty SMILES cell and its charge and
multiplicity stated: `LUMP,,0,2`. Both values are required and the adapter never
fills either in: `LUMP,`, `LUMP,,0` and `LUMP,,,2` are errors. The charge must be a
whole number and the multiplicity a whole number of at least 1; no electron
count is checked, because there is no structure. `--allow-pseudo` is the gate: a
pseudo row without it is an error naming the flag, and with it a name that has no
row stays unmapped, like any other, and the report says that a pseudo species
needs a species-map row `name,,charge,multiplicity`. The pseudo species is sent
as `{"molecule_kind": "pseudo", "smiles": "<name>", "charge": <stated>,
"multiplicity": <stated>}` where the mechanism uses it (a kinetics participant, a
third-body collider, a transport record), and its idempotency keys carry the
stated values where it is a reaction participant, a third-body collider or the record's own species. A pseudo species has no composition, so a thermo card that
states one for it fails the formula cross-check, and the report says the species map declares it
pseudo. A pseudo row's values are sent as written and only checked to be whole
numbers (the multiplicity at least 1). A row with the SMILES left out and both values filled in
(`CH4,,0,1`) is a pseudo species by this rule, and with `--allow-pseudo` it is sent as pseudo `CH4`;
without the flag a row with no SMILES and a value missing keeps the message "needs at least
name,smiles".

At TCKDB (schemas 0.197), a pseudo species is stored as sent on every route that resolves a species; its
SMILES is a label that is never parsed. A label with whitespace, `~`, `*` or `[#0]` is refused
(`species_smiles_invalid`), and so is one equal to a stored molecule's SMILES at the same charge and multiplicity
(`species_kind_conflict`).

The adapter never derives a multiplicity from a SMILES, because one structure
can be a singlet or a triplet (`O=O`, `[C]=O`). A CSV row or a `SMILES=`
comment without a multiplicity stops the run before anything is uploaded when
the mechanism uses that species through the map or the comment; the error lists
every affected species with its CSV row or species name and says where to add
the value. Only a missing multiplicity on a row for a species the mechanism does
not use blocks nothing: every row of the map is checked, so an invalid row (a
SMILES RDKit cannot read, a charge that disagrees with the SMILES, a stated
multiplicity that does not fit) stops the run whether or not the mechanism uses
the species. A stated multiplicity must be a whole number of at
least 1 whose parity fits the electron count at the charge that is sent, and it
may not exceed the electron count + 1. An RMG
dictionary states the multiplicity by its `multiplicity N` line, which is used
and checked; the RMG rule applies to it: the line may not exceed the unpaired
electrons the atom lines state + 1. For a block with no line, the format's own
rule applies (unpaired electrons + 1). A CSV row without a multiplicity is refused even when
the dictionary or a comment also knows the name, because the source you chose
for that name does not state it.

A `MULT=<n>` in a species comment with no `SMILES=` beside it resolves nothing
by itself: a species no other source knows stays unmapped (with or without
`--allow-pseudo`), and the value is ignored in whatever form it is written there. When a source does
resolve the species (the species map, including a pseudo row, the dictionary or the
bath-gas table), the value must equal that source's multiplicity, and a different one is refused
(`AR ! MULT=3` against the singlet in the bath-gas table). The message names the
species, the comment and the source it contradicts, and does not say which is
right. An equal value is accepted silently. The same rule holds for the map and
the dictionary. A map row is itself a full statement: `AR,[Ar],0,3` is accepted
and does not contradict the bath-gas table. Beside a source that resolves the
species, a `MULT=` that is not a whole number of at least 1, or a second `MULT=`,
is refused too.

A charge in the CSV must agree with the SMILES. When the charge cell is filled
and differs from the formal charge of the row's SMILES, the row is refused,
because the two would describe different species, and the message does not say
which of the two is wrong. An empty cell takes the formal charge of the SMILES.
A SMILES may contain only SMILES characters: ASCII letters and digits
and `[ ] ( ) = # $ : / \ @ + - . % < >` (the last two only for a dative bond,
`->`). RDKit reads the start of a string and drops the rest, so `CC` followed by
stray characters would otherwise upload as ethane; a space and any other character are
refused, and so is an empty SMILES where one is read as a SMILES (a `SMILES=` in a comment with no
text after it states no structure, and a dictionary block holds an adjacency list). In a species-map row an
empty or blank SMILES cell is not read as a SMILES: it declares a pseudo species when the row states its
charge and multiplicity (above). A wildcard atom (`*`, `[*]`) is refused too: it
is not a species. An atom-map number (`[CH3:1]`) is accepted. A bracket atom's
isotope (1 to 65535) and charge (-128 to 127) must fit what RDKit stores; RDKit
would otherwise wrap `[70000C]` to a different isotope and `[C+300]` to a
different charge. An isotope written as zero (`[0C]`, `C[0H]`) is refused,
because RDKit reads it as no isotope and the atom would be sent unlabelled.

The SMILES that is sent must be the molecule the text states. RDKit's default
reading deletes some bracket hydrogens, and their charge, before it checks the
structure, so `C[H+]`, `C[H--]`, `C[#1--]`, `C[HH9]`, `C([#1H9])O` and `[H]=C`
would be sent as `C` or `CO`, and `[Na+].C[H--]` with the charge +1 where the
text states -1. Two charged hydrogens whose charges cancel (`C([H+2])[H-2]`)
would be sent as `C` too. The adapter reads the text with every hydrogen atom
kept as written and reads the SMILES it would send the way TCKDB does, adds
every hydrogen as an atom to both, and refuses the species when the
(element, formal charge, isotope) of their atoms are not the same multiset, or
when the text cannot be read with its hydrogens kept. The comparison is per
atom, so charges that cancel across two atoms are caught. The message names the
species and the row, comment or block, states the formula and charge of both
readings (and, when those agree, the atoms whose charge or isotope differs),
and ends "The species is not sent."; it does not say which value to write. The
check compares atoms, charges, isotopes and hydrogen counts, and the bonds that touch a hydrogen; the
other bond orders are not compared. RDKit writes a neutral, unlabelled hydrogen with one bond as a hydrogen
count, which stands for a single bond, so a text that states another bond to such a hydrogen, one that
RDKit does not itself turn into a single bond, is refused. `[H]->[Fe]` and `[Fe]<-[H]` would be sent as
`[FeH]`, `[H]->[Fe]<-[H]` as `[FeH2]` and `[H]->O` as `O`; the message names the
bond and says RDKit reads it as a single bond. `[H]:[Fe]` is refused too (on an RDKit that cannot read it
with its hydrogens kept, the refusal says so instead). An aromatic bond that RDKit's own sanitisation
already turns into a single bond (`c1ccccc1:[H]`) is not refused by this check; whether RDKit reads such a
text at all depends on its version. A hydrogen RDKit keeps as an
atom states its bond as written (`[2H]->[Fe]`, `C[H]->[Fe]`, `[H-]->[Fe+]`, `[H][H]->[Fe]`); the
dative bonds TCKDB refuses are the next paragraph's. Unpaired
electrons are not compared: the multiplicity is stated separately and checked
against the electron count. An RMG dictionary block is checked the same way
(the built molecule against the SMILES written for it), and an atom line with
`i0` is refused like `[0C]`. Text that states the atoms RDKit sends (`[H]O[H]`,
`[H][H]`, `[H+]`, `C[H-]`, `C[2H+]`, `[OH-]`) is accepted and sent as before.

A dative bond is refused when TCKDB's SMILES reading refuses it. Two rules, copied from TCKDB's backend (neither is in
`tckdb-schemas`; `tests/test_dative_acceptor.py` compares them with the backend's own functions):
a hydrogen atom with charge 0 or above cannot donate a dative bond, so `[2H]->[Fe]`, `C[H]->[Fe]` and
`[H][H]->[Fe]` are refused (`species_smiles_hydrogen_dative_donor`; a hydride, `[H-]->[Fe+]`, may donate; this one is
checked on the text sent); and an acceptor written without brackets whose hydrogen count RDKit changes by counting the
dative bond toward its valence is refused (`species_smiles_dative_acceptor_hydrogens`: `N->B` reads as H3N->BH2, not
as ammonia borane, and `C->O` is refused the same way). That second rule is for a depositor's text, so it is applied to
the text the source states. A bracketed acceptor passes it (`N->[BH2]`, `CN->[BH2]`, `N->[CH3]`, `[NH3]->[Cu]`), as do a
charge-separated spelling (`[NH3+][BH3-]`) and an N-oxide's oxygen (`CN->O`, stored by TCKDB as `[N+][O-]`).

TCKDB applies the same rule to the SMILES it receives, and RDKit writes `N->[BH2]` as `B<-N`, which would be refused. So
for a species whose canonical text would trip the rule, and for that species only, the adapter sends the same molecule in
RDKit's all-hydrogens-explicit spelling: `[BH2]<-[NH3]` for `N->[BH2]`, `[BH2]<-[NH2][CH3]` for `CN->[BH2]`,
`[CH3]<-[NH3]` for `N->[CH3]`. It sends that spelling only after it checks it: it reads back as the molecule the
source states and as the same canonical text, it passes TCKDB's text rules and both dative rules; if not, the species is
refused. Every other species is sent as RDKit writes it. The species identity key (the FixedH InChI of the skeleton) and
so the idempotency keys read the molecule, not the spelling, and are the same for the two. The message of a
refusal names the species, the source text, the atom and its two hydrogen counts (or the donor's charge), and the TCKDB
code, and ends "The species is not sent."

A species-map row has four cells. A non-empty cell after the fourth is refused,
and the message names the row and the cell position; trailing empty cells
(`O2,O=O,0,3,`) are accepted. A header row is recognised by its first two cells,
`name` and `smiles`, and skipped whatever follows them.

Conflicting or unreadable input is refused, not resolved by position or
skipped. A species named by two CSV rows, a label that names two dictionary
blocks (even identical ones), a comment with two `SMILES=` or two `MULT=`
tokens, and a multiplicity above the electron count + 1 are errors. A line in an
RMG dictionary block that is not an atom line, a `multiplicity N` line or a
`metal`/`facet` line (the keyword lines RMG's reader accepts; the adapter does
not use them) is an error, as is a block with no label line and a block with a label
and no atom line (the name does not fall through to a lower source). So is an atom line
whose element is not in the periodic table (`R` or `L`) or whose values do not
fit an atom: unpaired electrons and lone pairs from 0 to 8, a formal charge from
-128 to 127, an isotope from 0 to 65535. A number written with more than six
digits is refused, and a zero-padded one (`i0000002`) is reported for its digits
and not for a range. A surface site (RMG's element `X`) is refused with the
message "surface species are not supported", whatever its bond list looks like
(RMG writes orders such as `vdW` there) and wherever the line sits in the block
(RMG writes the adsorbate first and `X` last). A surface mechanism is refused as well: a `SITE`
or `BULK` section header (the keyword alone on a line, followed directly by `/name/`, or followed by
blanks and `SDEN` or a `/name/` group; outside any section also a line that starts with the keyword and
holds a slash group written like a number after a name (`BULK C(D)/3.52/`, `SITE PT(S) H(S) SDEN/2.7E-9/`),
ends in `END`, or is followed by an `END` line before any other section keyword, `SITE` or `BULK`; a
title line such as `Site mechanism for H2`, `Site mechanism for Pt/Rh/Al2O3` or `site measurements
1/2/2020` is not one, while a title that has one of those three shapes is, unless a `!` is written in
front of it), or a
`STICK`, `COV`, `MWON` or `MWOFF` line after a reaction, stops the read with a message that names
the line and says tckdb-chemkin reads gas-phase mechanisms only. A gas species named `SITE` or
`STICK` is still read. On any other atom a bond order that is
not `S`, `D`, `T`, `Q` or `B` is refused with a message that says the order is not
supported. The bond lists of a
block must agree, as RMG's own reader requires: a bond listed by one atom and not
by the other, a bond stated with two different orders (`{2,S}` on atom 1 and
`{1,D}` on atom 2), an atom index used by two atom lines and the same partner
listed twice on one atom are errors; the message names the species, the line the
block starts on and the atoms. A problem in a dictionary block names the line the
block starts on. A byte-order mark at the top of the CSV or the dictionary is
ignored.

A dictionary may hold species the mechanism never uses (a gas-phase mechanism
given a dictionary that also has surface species). Only the blocks the mechanism
uses are checked: a block whose label is a species name the mechanism declares in
SPECIES (a reaction, an efficiency list and a fall-off collider may name only declared
species, so every name they use is declared) that the species map has no row for. A block the mechanism does not use is not
read, so it can never be a problem and never be used; a block under a name the map
maps is one of them, because the map row wins that name. A label that names more
than one block is refused when the mechanism uses it and skipped when it does
not. A block with no label line cannot be tied to a name and is always a problem.
When blocks were skipped, the run prints one line on stderr, after any report and
whether the run succeeds or fails, for example `Species dictionary: 3 blocks the
mechanism does not use were not checked.`; it is not counted as a problem.

One run reports every problem in the structure inputs, not the first. It checks
every row of the species map, the dictionary blocks described above and the
structure comments of the species the mechanism resolves through a comment (and a
lone `MULT=` beside a species that a source resolves). It prints one `IDENTITY ERROR:` report on stderr,
exits with code 2 and uploads nothing. The report states the number of problems
and groups them under headings: the species map, the dictionary, the structure
comments, the species with no stated multiplicity, the unmapped species, the
formula mismatches against the thermo composition and the charge mismatches. The order is fixed (the
species map and dictionary by position, the rest by species name), and the text
is ASCII. It names the place of each problem and suggests no multiplicity and no
charge. A row or block with a problem is not used and is not replaced by a
lower-priority source, so its species is not also reported as unmapped.

A thermo card of an ion states its charge by the electron `E` in its composition: `E  -1` for a cation
(`H   3O   1E  -1`), `E   1` for an anion. The electron is no atom, so it is left out when the formula of
the structure is compared with the card, and a card that writes a non-zero `E` states the charge minus
that count. It is compared with the charge of the resolved structure, and a difference is a charge
mismatch (`H3O+: charge 1 from the structure vs -1 from the thermo card (E 1)`). A charged species whose
card writes no `E`, an `E` of 0 and a pseudo species are not compared. A species named `E` is not
mapped from its card: it needs a structure from a source like any other species.

An input file that cannot be used prints one `INPUT ERROR:` line on stderr and
exits with code 2, with no traceback and nothing uploaded: a file that is missing
or unreadable, a file that is not valid UTF-8, and a mechanism, thermo or
transport file that does not parse. The line names the file (its path as Python
writes it, with any non-ASCII character escaped) and the reason, and is ASCII.
Every file is read before any is parsed, so an unreadable file stops the run at
once. An unreadable value found while the mechanism is normalised (for example a
fall-off reaction with no `LOW` line) prints the same kind of line; the structure report comes
first, so such a problem cannot hide it. An unknown word on the `REACTIONS` line is refused when the
file is parsed, before the structure inputs are read.

Reaction terms are read against the names in the SPECIES section, which is read before REACTIONS. A
term that is exactly a declared name is that species, so `1-C11H23(151)` is one species and not a
coefficient 1 and `-C11H23(151)`. Otherwise leading digits are the stoichiometric coefficient,
taking the fewest digits whose value is not 0 and that leave a declared name (`21-C4H9` is 2 x
`1-C4H9`, `01A` is 1 x `A`, and `21.2-C4H6` is 2 x `1.2-C4H6` when that is declared). Only ASCII
digits are coefficients: a term that starts with another digit is an ordinary name. A prefix of
value 0 is not taken when choosing the shortest prefix; when no other prefix leaves a declared name,
the leading zeros are split off as a coefficient of 0, which is refused (see below). When no
remainder is a declared name, the leading digits are still split off as the coefficient and the rest
is read as a species name, which the reaction then refuses as undeclared (see below; Cantera and
RMG-Py refuse an undeclared species too), and a term of only digits stays whole. A term that starts with a decimal number
(`1.5`, `.5`, `10.`, `0.5 O2`, `1.5H2`, `2.5 1.2-C4H6`) is refused, unless the whole term is a
declared name (`1.2-C4H6`) or the rule above reads it (a species literally named `.5H2` makes
`1.5H2` 1 x `.5H2`). A spaced coefficient whose joined text is also a declared name (`2 1-C4H9`
beside a declared `21-C4H9`) is refused, and `2 1.2-C4H6` is 2 x `1.2-C4H6`. Where a declared name
decides the reading it matches Cantera's `ck2yaml` and RMG-Py, with these differences: a term whose
remainder is not declared is read with its split-off leading number and then refused as an undeclared
name (both readers refuse an undeclared species); a non-integer coefficient, which Cantera reads, is refused; whitespace inside a term is
not removed (`2 H2 O` is not `2 H2O`); and where a zero-valued prefix and a longer prefix both
leave a declared name, the zero-valued prefix is skipped here (`01A` is 1 x `A` when `A` and `1A`
are both declared, `02H2` is 2 x `H2` when `H2` and `2H2` are) and taken by Cantera 3.2, which
reads 0 x `1A` and 0 x `2H2` (RMG-Py was not run for this case). Where only one reading leaves a
declared name, Cantera 3.2 agrees (`02H2` is 2 x `H2`). A coefficient of 0 (`0H2`) is refused here,
where Cantera 3.2 reads it as 0 x `H2`.

A species name may contain `+` (an ion: `CH+`, `HCO+`, `H3O+`, `AR+`), so a `+` separates two terms
only where the declared names say so. A side is cut at `+` characters only, a term must read as a
declared name (with or without a coefficient) or `M`, and a term may span at most as many `+` as the
most plus-rich declared name has. With `CH` and `CH+` declared, `CH+ + O` and `CH++O` are `CH+` and
`O`. A side that can be read in more than one way as declared species (`A++B` with `A`, `A+`, `B`
and `+B` declared, or `A+B` with `A`, `B` and `A+B` declared) is refused, naming two readings, because
the file does not say which is meant, and so is a side when a full reading of it uses a term that is
itself ambiguous (`2 C++B` with `C`, `C+`, `2C+`, `+B` and `B` declared); an ambiguous candidate that
no full reading uses is ignored (`2 C+ + B` with `C`, `C+`, `2C` and `B` declared is 2 x `C+` + `B`).
A side with no reading as declared species is read at every `+`. If it has a `+` with no name
beside it (`CH+ + O` with `CH+` undeclared, a `+` at the start or the end of a side, two in a row) it
is refused, naming the undeclared names it finds (`UNDECL + A+` and `A++X` with `A+` declared are
refused this way); otherwise the names it holds go on to the check below. This assumes an undeclared
name contains no `+`: a name that ends in `+` must be declared in SPECIES to be read as one name. A fall-off collider may end in `+`
(`(+H3O+)`). The arrow is found first, so `A+=B`, `A+<=>B` and `A+=>B` all have `A+` on the left.
The arrows are `=`, `<=>` and `=>`; a reaction whose arrow is `<=` is refused, naming the line, and nothing is sent.

A reaction may name only species the SPECIES section declares: a reactant, a product, a named fall-off
collider (`(+N2)`; `(+M)` and a plain `+M` need no declaration) and a collider on an efficiency line.
A name that is not declared refuses the file, naming the line and up to five of the names, so a typo in
a reaction is never resolved as a species of its own. A file whose SPECIES section declares no species,
or that has none, refuses every reaction, and the message says which. Names are matched exactly,
including their case (`ar/0.7/` does not name a declared `AR`); only `M` and `m` are the same third body.

A reaction has one fall-off collider. A side that states more than one group (`(+N2)(+XX)`) is refused,
and so is a reaction whose two sides state different colliders (`H+O2(+N2)<=>HO2(+AR)`; `(+M)` and `(+m)`
are the same); the message names the line and the colliders. A group on one side only
(`H+O2(+M)<=>HO2`) is read as a fall-off with that collider, as it always was.

On an efficiency line, a last token with no efficiency after it (`H2/2.0/ XX`, `H2/2.0/ XX/`, or a list
split as `H2/2.0/ H2O/` and `6.0/`) is refused, naming the line, and so is a collider given twice for
one reaction, on one line or two, whether the values differ or not.

A coefficient above 1 is sent as repeated participants, because a TCKDB participant has no
coefficient field and states a species that takes part n times by listing it n times. Each side of
a reaction lists one participant per occurrence, in the order written: `2H2 + O2` is sent as
`H2 + H2 + O2`, and `H + O2 + H` is sent as `H + O2 + H`, never sorted or regrouped. The third body
(`M`, `(+M)`, a `(+X)` collider) is never a participant. A coefficient of 0, or above 32767 (the
largest count TCKDB stores for one participant), is refused with the line number.

A DUPLICATE group is the DUPLICATE-marked reactions that are the same reaction as written, whatever their rate forms:
the same species the same number of times on each side, whatever the order of the terms (`2OH <=> H2O2` and
`OH + OH <=> H2O2`, `A + B <=> C` and `B + A <=> C`), with the sides swapped where one of the two is reversible. Members
that also share their written direction (the same sides and the same reversibility) can be one record. `A <=> B` with
`B <=> A`, or `A + B <=> C` with `A + B => C`, are one group, but TCKDB files them as different reactions. A
stoichiometric multiple is another reaction: `2A => 2B` and `A => B` are not a group, because TCKDB files them as two
reactions and each record is the full mass-action rate of its own (they have different A-units), so neither is part of
the other's sum. A group is sent as one record or not at all, because TCKDB never sums separate kinetics records (several
records on one reaction are alternative determinations, and one of them is picked, so a member sent alone would read as
the whole rate). A group whose members are plain or modified Arrhenius rates, with or without a simple `+M` third body, is
sent as one multi-Arrhenius reaction when they agree on the third body (the same collider efficiencies) and none carries an
auxiliary line the record cannot hold (`REV/`, `FORD/`, `RORD/` and the other auxiliary lines the adapter does not read;
the merge would not be exact). A group whose members are all PLOG is sent as one `multi_plog` record (TCKDB 0.212) under the
same conditions: `plog_terms` holds one term per member line, in file order, and each term is that member's whole PLOG table
in the shape of `plog_entries` (its own pressure grid; several entries at one pressure inside a member stay together in its
term; entries are never merged across terms, because the rate is the sum of the terms' PLOG values). The record has no
`plog_entries`, no scalar `a`, no `is_third_body` and no `t0_k`, and the members' main-line Arrhenius expressions (the
reference expression a single PLOG sends) are not sent, because TCKDB refuses a scalar `a` on the kind and the terms hold
the rate; the record's `note` says so ("The members' reaction-line Arrhenius expressions are not sent, because multi_plog
has no field for them."). Several PLOG lines at one pressure inside one reaction are already one record and are sent
as written. Every other group is skipped whole, with none of its members sent: fall-off and Chebyshev duplicates, a
group of mixed rate forms (an Arrhenius member beside a PLOG one, which waits for a TCKDB record form that holds both),
members that disagree on the third body or
carry such an auxiliary line, and members that write the reaction differently (a different reversibility or swapped
sides). A line of the same reaction that carries no DUPLICATE marker is left out with a skipped group, because sent alone
it would read as the whole rate. Each skipped group is one `duplicate_group_not_sent` warning that names the equation, the
line of every member and of every unmarked repeat left out, and the reason, and the run report counts them (the CLI lists
them under "Kinetics DUPLICATE groups not sent", the JSON summary under `duplicate_groups_skipped`). Such groups stay
skipped until TCKDB has a record form that sums them. `_GROUP_MERGERS` in `tckdb_chemkin/normalizer.py` is the one table of
the group kinds that become one record. The rest of the mechanism is sent.
A DUPLICATE group that has an unmarked repeat (the same reaction written again without DUPLICATE) is not sent as one
record either: one record beside a separate record of the same reaction would be a partial rate, so the group is skipped
with its unmarked repeats (found repeatedly, so a repeat of a repeat is included). A DUPLICATE line with no partner in its
own group is a whole rate and is sent, and it carries exactly one of two warnings. It gets `undeclared_repeat` when an
unmarked line repeats it (the same rate form, and the same reaction up to a stoichiometric multiple, the check Cantera
makes), with the line named in that message; otherwise it gets `duplicate_marker_without_partner` (this includes a marker
beside a line with the same species but another direction, and two markers that are multiples of each other). A reaction
repeated without DUPLICATE is sent line by line as written, with `undeclared_repeat`, except the lines left out with a
skipped group; the message says which lines are sent.

Before a kinetics record is sent, the adapter asks TCKDB's own rules about it (`tckdb_chemkin/sum_check.py`, which holds
no rule of its own: it calls `tckdb_schemas.fragments.kinetics_plog.kinetics_sum_refusal` for the refusal and
`tckdb_schemas.fragments.kinetics_arrhenius.kinetics_sum_groups` for the sums whose warnings TCKDB stores). The server
calls `kinetics_sum_groups`, `judge_arrhenius_sums` and `multi_plog_total_refusal` itself and inlines the rest of its
validator chain (`validate_arrhenius_a`, `validate_multi_plog_units`); `kinetics_sum_refusal` is tckdb-schemas' copy of that
chain, checked upstream against the server on a few cases, and `tests/test_sum_check_backend_parity.py` compares this
module's verdicts and stored warnings with the server's own validators over a generated set of payloads when
`TCKDB_BACKEND_PATH` names a backend that imports. TCKDB refuses a lone Arrhenius expression whose A is not a finite number
above zero (a plain, third-body or modified rate, a fall-off limit, a PLOG pressure with one entry: 422
`kinetics_arrhenius_a_not_positive`), and it judges each sum (a multi-Arrhenius set, the entries of one PLOG pressure, and
for a `multi_plog` record those of one pressure of one term) as a
sum: the terms are in one unit (`kinetics_arrhenius_sum_units_differ`), and the sum is finite and above zero over the
record's stated temperature range (`kinetics_arrhenius_sum_not_positive`). A CHEMKIN rate states no range, so none is sent
and none is invented: the sum is judged on 300 to 3000 K, refused when it is not above zero anywhere in that window, and
stored with a warning when it fails only part of it or nearly cancels. A term of a sum may have either sign, so a DUPLICATE
group sent as one multi-Arrhenius record, or several PLOG lines at one pressure, in which one term is negative is sent
as written when the sum is above zero (`tests/test_negative_a_terms.py`). In a `multi_plog` record the lone-entry rule and
the sums are per term: a negative entry is a term of a sum only when another entry of its own table is at its pressure (entries
of two terms at one pressure are two tables, not one sum), a refused entry is named `plog_terms[t][i].a` (0-based), and all
entries of all terms are in one unit of A (`kinetics_arrhenius_sum_units_differ`, field `plog_terms`;
`tests/test_multi_plog.py`). TCKDB also refuses a `multi_plog` record whose total is not finite at a fitted pressure
(422 `kinetics_arrhenius_sum_not_positive`, reason `not_finite`, field `plog_terms`); that is judged here too, with the other
rules, so such a record is withheld before the request. A record TCKDB would refuse is not sent: one
coded warning (`kinetics_not_sent_a_not_positive`, `kinetics_not_sent_sum_not_positive` or
`kinetics_not_sent_sum_units_differ`) carries the server's code and context, the rest of the mechanism is sent, and the CLI
lists the record under "Kinetics records not sent" (the JSON summary under `kinetics_withheld`). A record TCKDB would store
with a warning is sent, and `kinetics_sum_not_positive_in_window` or `kinetics_sum_near_cancellation` reports the warning
before the upload (`tests/test_sum_check.py`). A code of TCKDB's rules that this adapter has no code of its own for is
reported under `kinetics_not_sent_server_rule` (a refusal) or `kinetics_server_warning` (a stored warning), with the
server's code and context in the message.

Every kinetics record states `direction: forward`: a CHEMKIN line gives the rate of the reaction as
written, left to right. It also states the kinetics-level `reversible`: `true` for `<=>` and `=`, `false`
for `=>`, whatever the form of the rate (plain, third body, fall-off, PLOG, Chebyshev, DUPLICATE group).
The reaction block carries no `reversible`: TCKDB refuses it there, because a reaction is one reaction
whichever way it is written. A reaction written as a direct line and as a `(+M)`
line is two records, each with its own line's values. A line with a `REV/` reverse rate sends no
kinetics-level `reversible` (whatever the `REV/` values, `REV / 0 0 0 /` included), because its reverse rate is stated and does not follow from equilibrium (TCKDB's
CHEMKIN export then writes `<=>` and lists a `kinetics_reversible` gap for it);
the `REV/` rate itself is not sent, and the import reports it as a warning
(`Explicit REV/ reverse-rate on reaction (line N) dropped`).

A number on a reaction line (a rate parameter, a value between slashes, a collider efficiency) is
a plain decimal number in ASCII: an optional sign, digits with an optional decimal point, and an
optional exponent introduced by `E`, `e`, `D` or `d` (`1.0E+13`, `1.E13`, `1.0D13`). `inf`, `nan`,
`1_000`, non-ASCII digits and a value too large for a float are refused with the line number and
the token.

A Chebyshev rate is a `TCHEB`, a `PCHEB` and a `CHEB` group, each line written `KW/ values /` with
nothing else on the line (`CHEB/2 2 1 2 3 4/`, header and coefficients together, is fine; two groups
on one line are not). `TCHEB` and `PCHEB` hold exactly two values with 0 < min < max, and a reaction
states each once. The first `CHEB` line holds N and M, whole numbers of at least 1 (`2.` and `2.0`
count), and the coefficients, over all the `CHEB` lines, number N x M exactly. All three keywords are
required: the 300-2500 K and 0.001-100 atm range that used to be filled in when the file stated none
is gone. A line at fault is named by its own line; a block that does not add up is named by the line of
its reaction and the line of its `CHEB` header.

A reaction states one form of its rate. It is refused, naming its line and the lines of the keywords,
when it states two of `PLOG`, a Chebyshev group (named by its first `TCHEB`, `PCHEB` or `CHEB`) and
`LOW`; `HIGH` (a chemically activated rate, which would have been read as a fall-off with the wrong
`k0`); `LOW`, `TROE` or `SRI` more than once; `TROE` with `SRI`, or either without `LOW`; `LOW`, `TROE`
or `SRI` on a reaction with no `(+M)` or `(+species)`; `PLOG` or a Chebyshev group on a reaction with a
plain third body `+M`; or `PLOG` with `(+M)`. A `(+M)` reaction with a Chebyshev group (RMG's form) and a
`(+M)` reaction with `LOW` and `TROE` or `SRI` are read as before.

The unit words are read from the `REACTIONS` line itself and from nowhere else. A word is `MOL`,
`MOLE` or `MOLES` (concentrations in moles), `MOLEC`, `MOLECULE` or `MOLECULES` (in molecules), or an
energy word: one of the units the adapter converts (`CAL/MOLE`, `CAL/MOL`, `KCAL/MOLE`, `KCAL/MOL`,
`JOULES/MOLE`, `JOULES/MOL`, `JOUL/MOLE`, `KJOULES/MOLE`, `KJOULES/MOL`, `KJOU/MOLE`, `KELVIN`,
`KELVINS`, `EVOLT`, `EVOLTS`, in either case) or one of the four-character forms CHEMKIN reads, exactly
`CAL/`, `KCAL`, `JOUL`, `KJOU`, `KELV` or `EVOL` (stored as `CAL/MOLE`, `KCAL/MOLE`, `JOULES/MOLE`,
`KJOULES/MOLE`, `KELVINS` or `EVOLTS`). A word that only starts like one of them (`CAL/MOLECULE`,
`KJOULES/KMOL`, `KCALORIES`) is refused. The line may hold one word of each kind, in either order; a
kind it does not state keeps its default (`CAL/MOLE`, `MOLES`). A second word of a kind or a word that
is none of these is refused with the line. A reaction equation on the `REACTIONS` line (`REACTIONS
H+O2=OH+O 1e13 0 0`, or after unit words) is refused, naming the line: that line carries unit words
only. A line after a bare `REACTIONS` is not read as units: it is an auxiliary line before any reaction.

Every record states the units of its rates, from the `REACTIONS` line (or its defaults, `MOLES`): a plain, third-body
or fall-off high-pressure A in `a_units`, each term of a DUPLICATE group in `arrhenius_entries[].a_units`, each
PLOG entry in `plog_entries[].a_units` (in `plog_terms[][].a_units` for a PLOG DUPLICATE group), a fall-off low-pressure A in `falloff.low_a_units`, and a Chebyshev
fit in `a_units`. The fit has no unit field of its own: its coefficients are log10 of the rate in the units of
the reaction's order (the third body of `(+M)` adds no order), so `a_units` is where TCKDB reads them, and its
export lists a `kinetics_units_assumed` gap for a Chebyshev record without one. The Chebyshev placeholder
main line is still not sent as a rate. A rate whose order is 0 or above 3 is refused by the adapter, because TCKDB has no unit for it.

A second `ELEMENTS`, `SPECIES` or `REACTIONS` section is refused, naming its line and the first one's
(CHEMKIN concatenates them, and only the last was kept); several `THERMO` sections are merged. In a
`SPECIES` or `ELEMENTS` section a whole-word `END` anywhere on a line closes the section (`SPECIES H2 O2
END`, `ELEMENTS H O END`), the names are read from what follows the keyword and a text after `END` on
the line is refused. After such an `END` (one that shares its line with other words) only blank lines
and comments may stand before the next section keyword; any other line, an `END` line included, is
refused. An `END` alone on its line closes the section as before.

A NASA-7 thermo card is four lines, read field by field. Its name is the first token of columns 1 to
24. RMG's and Arkane's writer moves the other fields of the first line to the right when the name is
longer than 16 characters; such a line is read as shifted when it is exactly as long as that shift
implies (80 columns plus the name length minus 16, ending in the index `1`, with exactly 8 blanks
after the name), and is also read in the standard columns; if only one of the two readings is a
first line, that one is taken, and if both are and they differ, the line is refused as ambiguous.

A first line must hold a composition, a phase column that is blank (empty or only whitespace, a tab included) or holds an ASCII letter (`G`,
`L` and `S`, in either case, are read as gas, liquid and solid; a blank is read as gas, reported once per
import; any other letter is read as no phase), and a low and a high temperature in their own fields. The
composition is four fields of five columns (columns 25-44), and a fifth in columns 74-78 when a
letter starts there. A field is blank, or an element symbol of one or two letters in its first two
columns and a whole-number count in its last three, in any position there (`3`, `3.`, `3.0`); a field
whose count is 0 is an absent element when its symbol columns are blank, hold only `0` characters (a
padding of `0   0`) or hold a letter (`O   0`), and a zero count beside any other symbol is refused. The
electron `E` alone may have a negative whole count (`E  -1`, a cation) and is kept as written. A symbol with no count, a count with no
symbol, a count that is not a whole number or is negative (except that of `E`), a symbol that is not letters (a count too
wide for its columns runs into the next field) and any other character are refused with the line
and the field number. The common temperature is in columns 66-73 (66-75 when no element symbol
follows), or the default temperatures supply it, and a card with neither is refused. Columns 76-79
of a first line must be blank (one digit after a blank is accepted and not read), so a common
temperature that runs past column 75 is refused and not cut; with a fifth element, column 79 must
be blank (no digit is excepted: it may be the end of the count). The default
temperatures (low, common, high) are exactly three numbers, either after `THERMO` or `THERMO ALL`
on the header line itself or alone on the first line after the header; a line of only numbers or
numeric-looking tokens that is not three numbers (`300 1000`, `nan nan nan`, `300,1000,5000`) is
refused, any other line is read as a card line, and nothing is looked for after the first card.

A coefficient line is fixed-width or free-format, decided once from the line, and the two are never
mixed. It is fixed-width when its numbers sit in the five 15-column fields of columns 1-75 (a
negative number may fill its field and touch the next one): then every field must hold exactly one
number, a blank field is refused and not closed up, whatever else the line holds, and columns 76-79
must be blank, so a card index written against the last number is refused (on line 4, columns 61-75
may hold a fifth number, which is ignored). Only columns 1-75 decide whether a line is fixed-width.
Any other line is free-format: whitespace-separated numbers, exactly five (four on line 4), where a
last token that is the single digit equal to the line's own number (2, 3 or 4) is the card index,
wherever it sits, and is never a number; a number that ends in columns 76-80 is refused, as is one
whose exponent of more than two digits ends in the line's own index and one that ends in column 80
with the line's own index as its last character, wherever it starts (it may be a number or a number
with the index glued on). The index in column 80 of lines 2 to 4, where a line has one, must be the number
of the line, so a card with a line missing is refused at the line found in its place. A line that
is not part of a card is refused at its own line, naming the card it interrupts, when it stands where a
first line belongs, when it stands where a coefficient line belongs and holds text that is not
numbers, or when a later line of the card carries the index of the position it holds; a line that
carries index 2, 3 or 4 where a card starts is refused as a sign of an extra line in the card before
it. A stray line that
looks like a coefficient line, in a card whose lines carry no indices, is read as the coefficient
line it stands in for. Two cards for one species must agree (phase columns as the payload maps them: without regard to case, and a blank is gas, so a `G` card and a blank-phase card agree),
and the message names the first value that differs and the line of each card, the first card's line
for the first. Every number is read by the same number grammar as the
reaction lines. A card cut short, a first line that ends in `&` (extended composition) and a number
that is not one are refused with the line, the species and the token. An input line or field echoed
in a thermo error is cut at 80 characters.

Every thermo block states `thermodynamic_target: {"kind": "equilibrium_ensemble", "declared_by":
"chemkin_format"}`, whether the card is in the mechanism file or in a separate `--thermo` file. TCKDB accepts
`declared_by: chemkin_format` only for a gas-phase NASA-7 record, which the format defines as the standard
ideal-gas ensemble. A card whose phase column is `G` (either case) or blank (empty or only whitespace) is read as gas phase and sent
with `phase: gas`; the blank-phase cards of an import are reported in one warning,
`thermo_blank_phase_read_as_gas`, which says how many there were. A card whose phase is `L`, `S` or any other
letter is not sent: the file states no target for it. Each is a `thermo_not_sent_not_gas_phase` warning
(`Thermo of species 'X' not sent: ...`), and the run report lists them (`Thermo cards not sent`, and
`thermo_withheld` with `--json`). The species keeps its kinetics and its transport record.

## Warning codes

Every warning of an import is the text `[<code>] <message>` (a `WARN:` line on the command line, an entry of
`warnings` with `--json`, `BuiltPayloads.warnings` and the upload report). The codes are registered in
`tckdb_chemkin.warning_codes.ChemkinWarning` and listed, with their meaning, in
[`docs/contract/CHEMKIN_WARNING_CODES.md`](https://github.com/TCKDB/tckdb-adapters/blob/main/docs/contract/CHEMKIN_WARNING_CODES.md). The package keeps its own registry because it does
not depend on `tckdb-adapters-core`.

A `!` comment that was wrapped by hand onto a line with no `!` of its own is skipped, in one place
only: where a card's first line is expected (before a card, between two cards, or before the default
temperatures). The line is skipped when the physical line above it holds a `!` or was itself
skipped (and is not the `THERMO` header), it holds no `!` of its own, and it has no shape a card line
has: no card index (a last token that is a lone 1-4, a digit 1-4 in column 80, or a line over 80
columns ending in `1`), fewer than half of its tokens numeric, no two numbers in columns 46-55 and 56-65,
no element in the composition columns, no `&` and not `ALL`. One note per THERMO section lists the
skipped lines (at most ten numbers); it is in `Mechanism.parse_warnings`, printed as a `WARN:` line
and in `warnings` with `--json`, for the `--thermo` file as well. A line after a blank line, after a
card line with no comment, or inside a card is refused as before, and so is a sentence that happens to
have a card's shape (ending in ` 1`, holding `&`, or digits and letters in columns 25-29 that read as
an element).

A line made only of the characters `#`, `-`, `=`, `*`, `~` and `_` (and blanks or tabs), such as a
row of `#` drawn between cards, is skipped in the same places. One that directly follows a `!` comment or
a line skipped as its continuation is part of that chain and is counted in the note about wrapped
comments, as it always was. Any other (after a card, after a blank line, before the first card) is
skipped by this rule, starts no chain, so the line after it is read as before, and inside a card it is
refused as any other line. A line with any other character (`#### 1`, `+++`, `#a`) is refused as
before. A second note, appended after the one about wrapped comments and in the same places, lists the
lines skipped by this rule (at most ten numbers).

## Species TCKDB stores as one

TCKDB does not keep a species under the drawing it receives. It keys a species on the FixedH InChI
of a bond-free skeleton of the drawing (every bond single, the charge of every atom that can take
part in resonance dropped, radicals filling the valence that is left), plus the charge and the
multiplicity. Two drawings of one delocalised molecule are therefore one species: `C=C(C)[O]` and
`[CH2]C(C)=O` (acetonyl), `[CH2]C=C=C` and `C=C[C]=C` (i-C4H5), `C[C+](C)O` and `CC(C)=[OH+]`. A
singlet and a triplet, or two charges, stay apart, and so do tautomers (`CC=O` and `C=CO`). Isotopes
and stereo are not part of the key.

When two CHEMKIN names of one mechanism are one species by that rule, the run says so, once for each
group, in the warnings (a `WARN:` line on the command line, an entry of `warnings` with `--json`),
whether or not anything is uploaded:

```
TCKDB stores these CHEMKIN species as one species (charge 0, multiplicity 2, identity key InChI=1/C3H5O/c1-3(2)4/h1H2,2H3): 'A' drawn as C=C(C)[O], 'B' drawn as [CH2]C(C)=O. Each record is sent with its own drawing; TCKDB files the thermo and transport records of these names on that species and reads a reaction that names any of them as a reaction of it.
```

Nothing is merged. Each name is sent with the structure its source gave, both names' thermo and
transport records are sent (TCKDB keeps them as two records of one species), and the reactions are
not regrouped: CHEMKIN declares them as different reactions, and summing their rates would be an
interpretation. Names with an identical SMILES are reported too. A species TCKDB exports prints the
drawing it stored, which is the display form of the first deposit, so an exported mechanism may name
a species with a different SMILES than the one deposited; compare species by identity, not by text.

TCKDB keeps stereoisomers and isotopologues of one species as separate entries of it, told apart by a
stereo descriptor and an isotope key, so the records of those names are not filed together. When the
names of a group differ in stereo or isotopes (`C/C=C/C` and `C/C=C\C`, or `C` and `[2H]C`), the
warning says TCKDB keeps them as separate entries of that one species and lists the names by entry.
When the drawings do not show whether two names are one entry (one states stereo and the other does
not), it says they are one species and that TCKDB may keep them as separate entries. Only when the
names are the same drawing, or state no stereo and no isotopes, does it say the records are filed on
that species together.

A pseudo species has no structure, so it is never compared. A drawing TCKDB refuses (whitespace, a wildcard
atom, a charge above 118 in magnitude) or the InChI library cannot
encode has no key here and is not compared either (TCKDB falls back to a display-form SMILES that this
adapter does not compute). The key is a replica of TCKDB's backend rule in
`tckdb_chemkin/identity_key.py`; it mirrors TCKDB commit `bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be`,
and it is used for this report and for the idempotency keys only, never to change a payload.

The tests compare the replica with a table of keys that the backend's own function produced at that
commit. To compare it with the function itself, point `TCKDB_BACKEND_PATH` at the `backend/` directory
of a TCKDB checkout of that commit (or a later one), from `adapters/tckdb_chemkin`:

```
PYTHONDONTWRITEBYTECODE=1 TCKDB_BACKEND_PATH=/path/to/TCKDB/backend TCKDB_REQUIRE_BACKEND=1 \
    PYTHONPATH=/path/to/TCKDB/schemas/python/tckdb-schemas python -m pytest tests/test_identity_key.py tests/test_dative_acceptor.py
```

The backend imports `tckdb_schemas.species_smiles`, so `tckdb-schemas` must be the checkout's own (or a
release that ships that module), as `PYTHONPATH` does above. `tools/fetch_tckdb_backend.sh` fetches the
`backend/` files the comparison imports, not `schemas/`: with a fetched backend, put the schemas source
(`schemas/python/tckdb-schemas` of the same TCKDB commit, a sparse-checkout addition or a full checkout) on
`PYTHONPATH`, or install `tckdb-schemas` from that commit.

Without `TCKDB_REQUIRE_BACKEND=1` the comparison is skipped when the path is not set. It is not in
the `ci.yml` chemkin job. The comparison imports the `identity_key` module of the pinned TCKDB revision
(`backend/app/chemistry/identity_key.py`). The drift workflow runs it.

## Idempotency keys

Every upload carries an idempotency key built from the mechanism id (`--mechanism-id`, else
`--mechanism-name`, else the file name), the record kind and digests (the first 32 hex characters of a
sha256) of what names the record. A thermo or transport key is
`<mechanism id>:<kind>:<digest of the identity key>:m<multiplicity>[:q<charge>]:<digest of the CHEMKIN label>`, so
it depends only on the mechanism id, the kind, the species' own identity and its own label: adding a
second drawing of a species to the mechanism does not change the key of the first, and two names for
one species have different keys. A reaction key is `<mechanism id>:kinetics:<digest>:<ordinal>`, where the
digest covers the identity key, charge and multiplicity of each participant in the order sent, the record's
own `reversible` (`true`, `false`, or null for a line with a `REV/` rate, which states none), the model kind and, for a reaction that sends third-body efficiencies, the identity key, charge and
multiplicity of each collider in the order sent (the efficiency values are not part of it, as the rates are
not). A named fall-off collider (`(+N2)`) is not part of it. A reaction without efficiencies has no collider
part. The ordinal counts the records with the same participants, `reversible`, model kind and colliders in
file order, so reordering such records changes their keys. A line with a `REV/` rate has no `reversible`, so it
is counted apart from the lines of the same participants that state one.

Redrawing a species under the same label keeps its key while its body changes, which TCKDB answers as a
conflict, not as a new deposit.

Every key is computed before the first request. If two records would share a key, or a key is longer
than the client's 200-character limit (a mechanism id of about 120 characters can do that), the run
stops with one `INPUT ERROR:` line that names the records (a reaction by its source line and equation)
and nothing is sent, in a dry run too; the warnings are printed first. The keys do not
depend on Python's hash seed.

## What TCKDB makes of an imported mechanism

A mechanism import has no calculations behind it: a record has no optimisation, frequency or energy
calculation and no output file, only the numbers the file states. TCKDB files such a record as
reference tier (a product record whose stored evidence basis is not calculations with output files). It is
stored and readable, and it can never be approved (an approval request answers 409
`reference_record_not_approvable`). The adapter itself reads nothing from TCKDB; this is what a reader of
the import meets.

The reference-tier wall keeps such a record out of every default read and out of every export:

- A list, search, count or selection of thermo, transport, kinetics or statmech records does not
  include it. The answer says how many it left out (`reference_tier.not_shown` in the `request` echo, or
  `reference_tier` on a legacy list). `include_reference=True` lists the records apart, never among the
  ordinary ones, under a name that depends on the route: `reference_records` on a scientific list or search,
  `reference_items` on a legacy list (`/thermo`, `/kinetics`), `reference_entries` on a species or reaction list.
  On a select or export-selected route it changes nothing, because a selection never considers a
  reference-tier record.
- A read by ref of one answers 404 `record_is_reference_tier` (`TCKDBReferenceTierError` in the client)
  unless the request says `include_reference=True`. A scientific detail read then returns the record under
  `reference_record`; a legacy read by id (`/thermo/{id}`, `/kinetics/{id}`) returns the plain body with the
  response header `X-TCKDB-Record-Tier: reference`.
- A CHEMKIN or Cantera export leaves it out whatever `min_review_status` says, and counts it under
  `export_summary.reference_tier`. A mechanism that was only imported therefore has no species an export can
  write: the default export is refused with 422 `export_no_species_entry`, whose context gives
  `species_with_only_reference_thermo`, and lowering `min_review_status` (the floors run `approved`,
  `under_review`, `not_reviewed`, `deprecated`, `rejected`, and a new record starts as `not_reviewed`) does not
  change that.
- The one way to write an imported record back is to name it. Pass its refs in `thermo_refs`,
  `transport_refs` and `kinetics_refs`, send `include_reference=True`, and lower `min_review_status` to a floor
  its status meets (the floor still applies to it). Naming a reference-tier record without the switch is
  refused with 422 `export_ref_reference_tier`. The written file marks the record `tier=reference` and
  the manifest lists it under `reference_records`.

```python
client.export_chemkin(
    {"species_refs": species_refs},
    thermo_refs=thermo_refs,
    kinetics_refs=kinetics_refs,
    include_reference=True,
    min_review_status="not_reviewed",
)
```

The refs are those of the records a read with `include_reference=True` lists under `reference_records`.
Compare a round trip by identity, not by text (above): the file prints the drawing TCKDB stored.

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
`.unmapped`, `.missing_multiplicity` and `.mismatches`). The values of the map
`parse_species_map_csv` returns can be a `ResolvedSpecies`, a
`MissingMultiplicity` (a row with no multiplicity) or a `StructureProblem` (an
invalid row); the values of the dictionary map are a `ResolvedSpecies` or a
`StructureProblem`. A value that is not a species cannot be sent: the resolver
reports it. `IdentityResolver.resolve_one` raises `IdentityResolutionError` for
such a name. `species_from_smiles(name, smiles, charge=None, *, multiplicity)`
requires `multiplicity` as a keyword argument; the adapter derives none. The
multiplicity and the charge must be integers (not a `bool`, a float or a string),
and an invalid value raises `StructureValueError` (a `ValueError`, importable from
`tckdb_chemkin.identity`).

`parse_species_map_csv(text, problems=None, *, allow_pseudo=False)` takes a keyword-only
`allow_pseudo`, which the command sets from `--allow-pseudo`. With it, a row with no SMILES and a charge or
multiplicity missing gets the pseudo-species message ("a row with no SMILES is a pseudo species and must
state its charge and multiplicity"); without it, that row gets "needs at least name,smiles". A row that
states both values is parsed as a pseudo species either way, and `IdentityResolver(allow_pseudo=...)`
decides whether it is used.

Without `names`, `parse_species_dictionary` checks every block. Pass
`names=dictionary_labels_in_use(mech, csv_map)` (from `tckdb_chemkin.identity`;
`csv_map` is the result of `parse_species_map_csv`, and may be omitted) to check
only the blocks the mechanism uses, as the command does. The returned map is a
`dict` subclass, `SpeciesDictionary`, whose `unchecked_blocks` attribute is the
number of blocks that were skipped (once per block, 0 without `names`), and whose
`unchecked_labels` attribute is the set of their labels. A skipped label is not in
the map, and `IdentityResolver` reports such a name as a problem (unless the species
map has a row for it) instead of resolving it from a comment or the bath-gas table.

## Links

- Documentation: https://tckdb.github.io/TCKDB/
- Source: https://github.com/TCKDB/tckdb-adapters/tree/main/adapters/tckdb_chemkin
- Changelog: https://github.com/TCKDB/tckdb-adapters/blob/main/adapters/tckdb_chemkin/CHANGELOG.md
- License: MIT
