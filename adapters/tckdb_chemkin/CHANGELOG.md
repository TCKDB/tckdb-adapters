# Changelog: tckdb-chemkin

Releases are listed newest first. Releases up to 0.7.5 were made from the TCKDB repository, and
their entries are in [TCKDB's changelog](https://github.com/TCKDB/TCKDB/blob/main/CHANGELOG.md).

## 0.7.23

Tracks TCKDB 6272b80 (tckdb-schemas 0.233.1, tckdb-client 0.306.0). Requires
`tckdb-client>=0.306,<0.307` (was `>=0.211,<0.212`) and `tckdb-schemas[chem]>=0.233,<0.234` (now a direct
dependency: the gas-phase rule for a CHEMKIN thermo target is TCKDB's `thermo_declaration_error`, and, from
0.215, the species identity key and the SMILES reading are TCKDB's `tckdb_schemas.chemistry`, which needs the `chem`
extra, that is RDKit; the package already depended on RDKit). The 0.216 and 0.218 contracts (the program banner an `output_log`
must carry; PySCF, then TeraChem recognised) and the 0.217 one (stored selection orderings) change nothing here: the adapter attaches no output log. The 0.220 contract (the optional calculation field `output_log_absence`, and its refusal beside an `output_log`) and the 0.221 one
(`tckdb_schemas.method_keys`, the rule for when two method names are one method) change nothing here: this adapter builds no calculation and
compares no method names. The 0.219 contract
(the optional `barrierless` block of a computed-reaction kinetics fit, the `reaction_path_point` and `reaction_path_scan`
kinetics source roles, the `RateTreatment` names on a network channel treatment) is additive and changes no payload of
this adapter: it sends no computed-reaction bundle, no kinetics source link and no network.
TCKDB 0.202 makes `thermodynamic_target` and `enthalpy_reference_kind` optional on a thermo record; this
adapter states both on every thermo block it sends, so no payload of it changes. The 0.208 contract (an artifact may
be sent as a zstd frame) changes nothing here: this adapter attaches no artifact. The 0.210 contract refuses a lone
Arrhenius expression whose A is not a finite number above zero (422 `kinetics_arrhenius_a_not_positive`: a plain,
third-body or modified rate, a fall-off limit, a PLOG pressure with one entry) and accepts either finite sign on a term of
a sum. The 0.211 contract judges each sum (a multi-Arrhenius set, the entries of one PLOG pressure) as a sum: the terms
are in one unit (422 `kinetics_arrhenius_sum_units_differ`) and the sum is finite and above zero at both ends of the
record's stated temperature range and at about 200 points between them (422 `kinetics_arrhenius_sum_not_positive`); with
no stated range, which is every CHEMKIN record, it is judged on 300 to 3000 K, refused when it is not above zero anywhere
in that window and stored with the warning `kinetics_arrhenius_sum_not_positive_in_window` when it fails only part of it,
and a sum that falls below a thousandth of its positive terms earns `kinetics_arrhenius_sum_near_cancellation`.
Pre-check. The adapter now asks tckdb-schemas' own rules about each kinetics payload it built: `kinetics_sum_refusal`
(`tckdb_schemas.fragments.kinetics_plog`) for the first refusal in the server's order and, when that finds none,
`kinetics_sum_warnings` (the same module, tckdb-schemas 0.214) for the warnings TCKDB stores, each a
`KineticsSumWarning(field, code, context)` in the server's order (`tckdb_chemkin/sum_check.py`; a term's own unit or the
record's, the energy in kJ/mol by `ea_to_kj_mol`, no range because the payload states none and none is invented). The module
holds no copy of a rule: tckdb-schemas ships the groups, the energy conversion, the refusal and the warnings. The server
stores its sum warnings from `kinetics_sum_warnings` and calls `kinetics_sum_groups`, `judge_arrhenius_sums` and
`multi_plog_total_refusal` from its own validators; it inlines the rest of its validator chain (`validate_arrhenius_a`,
`validate_multi_plog_units`), which `kinetics_sum_refusal` is tckdb-schemas' copy of, and TCKDB's own tests check both
functions against the server. The adapter keeps no copy of a server rule, so it has no backend parity test.
A record TCKDB would refuse is not sent: one coded warning
(`kinetics_not_sent_a_not_positive` for a lone expression, a fall-off limit or a PLOG pressure with one entry whose A is not
above zero; `kinetics_not_sent_sum_not_positive`; `kinetics_not_sent_sum_units_differ`) carries the server's code and
context, the rest of the mechanism is sent, and the CLI lists the record under "Kinetics records not sent", its JSON summary
under `kinetics_withheld`, and the upload report carries their number. A record TCKDB would store with a warning is sent, and
`kinetics_sum_not_positive_in_window` or `kinetics_sum_near_cancellation` reports the warning before the upload. A code of
TCKDB's rules that this adapter has no code of its own for (a later tckdb-schemas 0.211.x may add one) is reported under
`kinetics_not_sent_server_rule` (a refusal) or `kinetics_server_warning` (a stored warning), with the server's code and
context in the message. This changes
which payloads are sent: a record with an A not above zero, or a sum not above zero in the window, reaches TCKDB's 422 no
longer. A DUPLICATE group sent as one multi-Arrhenius record, several PLOG lines at one pressure, or a PLOG group sent as
one `multi_plog` record (below), with a negative term whose sum is above zero is sent as written and accepted. `tests/test_negative_a_terms.py` pins that against the published
rule and the shipped schema, `tests/test_sum_check.py` the pre-check and `tests/test_sum_check_generated_set.py` its verdicts on
the payloads the builder makes from a generated set of mechanisms.

DUPLICATE groups are sent as one record or not at all. TCKDB never sums separate kinetics records: several records on
one reaction are alternative determinations and one of them is picked, so a DUPLICATE group sent as separate records is
stored wrong (one member reads as the whole rate, even when every A is positive). A group that fits exactly into one
record is sent as before: (modified-)Arrhenius members that agree on the third body are one `multi_arrhenius` record, and
several PLOG lines at one pressure inside one reaction are already a sum in one record. Members that are all PLOG are one
`multi_plog` record (TCKDB 0.212): `plog_terms` has one term per member line, in file order, and each term is that member's
whole PLOG table in the shape of `plog_entries` (its own pressure grid, `entry_index` from 1 inside the term, several entries
at one pressure staying together in their term; entries are never merged across terms, because the server sums the terms'
PLOG values, not the entries). The record sends no `plog_entries`, no scalar `a` (TCKDB refuses it on the kind), no
`is_third_body` and no `t0_k`; the members' main-line Arrhenius expressions, which a single PLOG sends as its reference
expression, have no place in the record and are not sent, and the record's `note` says so in one sentence. Every other DUPLICATE group is
skipped whole, with no member sent, and reported once as `duplicate_group_not_sent` (naming the equation, the line of
each member and the reason): fall-off and Chebyshev duplicates, groups of mixed rate forms (an Arrhenius member
beside a PLOG one, which waits for a TCKDB record form that holds both), members that disagree on the third body, members
one of which carries an
auxiliary line the merged record cannot hold (`REV/`, `FORD/`, `RORD/` or another auxiliary line the adapter
drops: the merge would not be exact; the reason names the keyword and the line), and members that write the reaction
differently (reversibility or swapped sides). A line of the same reaction with no DUPLICATE marker is left out with a
skipped group (sent alone it would read as the whole rate) and is named in the same warning. A group is the
DUPLICATE-marked reactions that are the same reaction as written, whatever their rate forms (`duplicates.duplicate_groups`,
which both the import report and the normalizer use): a stoichiometric multiple (`2A => 2B` beside `A => B`) is another
reaction, as TCKDB files it, so it is not a group and each marker is sent as a whole rate with
`duplicate_marker_without_partner`. A group that has an unmarked repeat is skipped too (one record beside a separate
record of the same reaction is a partial rate), with its unmarked repeats, which are found repeatedly: a repeat of a
repeat is left out as well. A DUPLICATE marker with no partner in its group is a whole rate and is still sent, with
exactly one of two warnings: `undeclared_repeat` when an unmarked line repeats it (the same rate form and the same
reaction up to a stoichiometric multiple, the check Cantera makes; the message names the line), otherwise
`duplicate_marker_without_partner` (which includes a marker beside a line with the same species but a different
direction, `H+O2=>OH+O` and `OH+O=>H+O2`). The
`undeclared_repeat` message states which of its lines are sent: a line of a skipped group is not, and the message says
so. The run report counts the skipped groups: the CLI prints "Kinetics DUPLICATE groups not sent (N)" with each equation
and its lines, its JSON summary lists them under `duplicate_groups_skipped`, and the upload (and dry-run) report carries
their number. Equations in these messages are ASCII (a non-ASCII character of a species name is escaped).
`_GROUP_MERGERS` in `tckdb_chemkin/normalizer.py` names the group kinds that fit into one record (`arrhenius` and `plog`).
This changes which payloads are sent: a mechanism with a PLOG DUPLICATE group sends one `multi_plog` record where 0.7.22
sent one `plog` record per member line (each a lone member that TCKDB read as the whole rate), and a mechanism with another
skipped group uploads fewer kinetics records than before. The payload of a PLOG DUPLICATE group is new, so TCKDB records its
upload as a new deposit. A reaction repeated without DUPLICATE (an undeclared repeat; Cantera refuses such a model) is otherwise
unchanged: every line is sent as written, with `undeclared_repeat`. The body of no other reaction's payload changes. Idempotency keys:
the ordinal that ends a kinetics key counts the records sent with the same identity text, so when records with that text
are skipped (the members and unmarked repeats of a skipped group), a later record with that text can have another ordinal
and so another key; the keys of reactions that share no identity text with a skipped group do not change.

Pre-check of a `multi_plog` record (`tckdb_chemkin/sum_check.py`), as TCKDB 0.212 and 0.213 judge it
(`kinetics_sum_refusal` of tckdb-schemas 0.213, a copy of the validator chain the server inlines): an entry alone at its pressure in its term needs an A above zero
(`kinetics_arrhenius_a_not_positive`, field `plog_terms[t][i].a`, 0-based; entries of two terms at one pressure are not a
sum); the entries at one pressure of one term are a sum (`plog_terms[t]`), judged by `judge_arrhenius_sums` as for a `plog`
record; every entry of every term is in one unit of A (`kinetics_arrhenius_sum_units_differ`, field `plog_terms`); and the total
of the terms is finite at each fitted pressure over 300 to 3000 K (`kinetics_arrhenius_sum_not_positive`, reason
`not_finite`, field `plog_terms`, `multi_plog_total_refusal`). A
record TCKDB would refuse is withheld with the coded warning of the matching `kinetics_not_sent_*` code, and every member
line is reported as withheld; a refusal or a stored warning that points into one term (`plog_terms[t]...`) also names the
source line of that member, and a stored warning (`kinetics_sum_not_positive_in_window`, `kinetics_sum_near_cancellation`)
names its term (the server's own context names only the pressure). The total of the terms is pre-checked too: a record whose total is not finite is withheld before the request
with `kinetics_not_sent_sum_not_positive` (no member line is named: the total belongs to no one term) and is not an errored
upload. The sum groups, the lone-A rule, the unit rule, the activation-energy table and the stored warnings are tckdb-schemas'
(no copy here): the refusal is `kinetics_sum_refusal` and the warnings are `kinetics_sum_warnings` (tckdb-schemas 0.214),
called after the refusal check finds nothing, each a `KineticsSumWarning(field, code, context)` in the server's order,
which is how the term of a `multi_plog` record is named. This adapter keeps no copy of a server rule, so it has no
backend parity test; TCKDB's own tests check both functions against the server.
`tests/test_sum_check_generated_set.py` runs the payload builder over every activation-energy header and both bases, the
fixture mechanisms and the unit arrangements of PLOG entries, and checks that `judge_kinetics_payload` gives the shipped
functions' verdict, including `multi_plog` records with an overflowing total and records with several stored warnings;
`tests/test_sum_check.py` pins literal verdicts (codes, fields in order, context values), taken from a run against the
TCKDB 3ed6f82 backend. `tests/test_sum_check.py` checks that the
adapter's energy-token table agrees with `ea_to_kj_mol` for every token with a TCKDB unit of its own.
The 0.212 contract changes nothing else here; the 0.211.2 refusal `kinetics_additive_component_needs_group` concerns a
determination stated by `key` with `representation_role` `additive_component`, which this adapter never states. The 0.212.1 contract stores a program under its one canonical
spelling (`Q-Chem` for `qchem`), on the server's side of a request, and the 0.213 and 0.214 contracts change no schema: they ship
the rules the pre-check above calls.

Dative bonds. A species whose SMILES TCKDB's reading refuses is not sent, and the message names the species, the source
text and the TCKDB code (`tckdb_chemkin/smiles_reading.py`, copies of two rules that exist only in TCKDB's backend,
compared with it in `tests/test_dative_acceptor.py`, which `ci.yml`'s chemkin job now runs against the fetched backend).
An unbracketed acceptor whose hydrogen count RDKit changes by counting the dative bond toward its valence is refused
(`species_smiles_dative_acceptor_hydrogens`) on the text the source states: `N->B`, `C->O`. A bracketed acceptor
(`N->[BH2]`, `CN->[BH2]`, `N->[CH3]`) passes that rule, but RDKit writes it without brackets (`B<-N`), a text TCKDB
refuses; for such a species only, the adapter sends RDKit's all-hydrogens-explicit spelling of the same molecule
(`[BH2]<-[NH3]`), after checking that it reads back as the molecule stated and as the same canonical text and passes
TCKDB's text and dative rules (otherwise the species is refused). Every other species keeps RDKit's canonical text. The
species identity key and the idempotency keys are the same for both spellings. A hydrogen with charge 0 or above that
donates a dative bond is refused on the text sent (`species_smiles_hydrogen_dative_donor`): `[2H]->[Fe]`, `C[H]->[Fe]`,
`[H][H]->[Fe]`; a hydride (`[H-]->[Fe+]`) is sent.

Imported records are reference tier. TCKDB's reference-tier wall keeps a record with no calculation behind it out of
every default read, selection and export; the README's "What TCKDB makes of an imported mechanism" says what a reader
meets (404 `record_is_reference_tier` on a read by ref, `export_no_species_entry` with
`species_with_only_reference_thermo` from a default export) and shows the one export that writes such records back
(named refs, `include_reference=True`, a lowered `min_review_status`); `tests/test_readme_export_call.py` binds that call
to the pinned client and a test of the payloads checks that none names a calculation. The adapter reads nothing from TCKDB.

Payloads change, so a re-upload of a mechanism is a request with a new body. Kinetics payloads change in
every record; a thermo payload of a gas card does not.

- `reaction.reversible` is no longer sent. TCKDB refuses it in the reaction block of `/uploads/kinetics`
  (422, an unknown field): a reaction is one reaction whichever way it is written.
- Every kinetics record states `direction: "forward"` (a CHEMKIN line gives the rate of the reaction as
  written) and the kinetics-level `reversible`: `true` for `<=>` and `=`, `false` for `=>`, for every form of
  the rate (plain, third body, fall-off, PLOG, Chebyshev, DUPLICATE group). A direct line and a `(+M)` line
  of one reaction stay two records.
- A line with a `REV/` reverse rate sends `direction: "forward"` and no `reversible`, because its reverse
  rate is stated and does not follow from equilibrium. The `REV/` rate is still dropped, with the same
  warning. TCKDB's CHEMKIN export writes `<=>` for a record that states no `reversible` and lists a
  `kinetics_reversible` gap for it.
- A Chebyshev record states `a_units`, from the `REACTIONS` line (default `MOLES`): the fit has no unit
  field of its own, and TCKDB reads its coefficients in the record's `a_units`. Every other form already
  stated its units (`a_units`, `arrhenius_entries[].a_units`, `plog_entries[].a_units`,
  `falloff.low_a_units`). On the RMG formic acid model (3002 reactions, 2986 kinetics records) 1674 records,
  all Chebyshev, had no unit; none has one missing now. TCKDB's export listed one `kinetics_units_assumed`
  gap for each of those 1674.
- Every thermo block carries `thermodynamic_target`, which TCKDB accepts as `declared_by: chemkin_format` only
  for a gas-phase NASA-7 record (a record without a target is accepted with the warning
  `thermo_target_not_stated` and cannot be approved; this adapter never sends one). A card whose phase column is
  `G` (either case) or blank (empty or only whitespace, a tab included) is read as gas phase and sent with `"phase": "gas"` and
  `{"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}`, a card from a separate `--thermo`
  file included; 0.7.22 sent a blank-phase card with no phase and no target. The import reports the blank-phase
  cards in one warning per import, `thermo_blank_phase_read_as_gas`, which says how many cards were read as gas
  (not one warning per card). A card whose phase is `L`, `S` or any other letter is not sent: the file states
  no target for it. Each such card is a `thermo_not_sent_not_gas_phase` warning, and the run report lists them
  (a `Thermo cards not sent` block in the text summary, `thermo_withheld` in `--json`). The species keeps its
  kinetics and transport. `build_thermo_payload` raises `ValueError` for a card that is not gas phase.
- Two cards for one species must state the same thing, and the phase is compared as the payload maps it: a
  `G` card and an otherwise identical blank-phase card agree (both are gas); a `G` card and an `L` card are
  still refused.
- Warning codes. The warnings of an import are registered in `tckdb_chemkin.warning_codes.ChemkinWarning`, and
  each warning text starts with its code, `[<code>] <message>`: `thermo_not_sent_not_gas_phase`,
  `thermo_blank_phase_read_as_gas`, `thermo_comment_continuation_skipped`, `thermo_rule_lines_skipped`,
  `explicit_reverse_rate_dropped` (the `REV/` warning), `unsupported_aux_skipped`,
  `duplicate_group_not_sent`, `duplicate_marker_without_partner`, `undeclared_repeat`,
  `kinetics_not_sent_a_not_positive`, `kinetics_not_sent_sum_not_positive`, `kinetics_not_sent_sum_units_differ`,
  `kinetics_sum_not_positive_in_window`, `kinetics_sum_near_cancellation`, `kinetics_not_sent_server_rule`,
  `kinetics_server_warning` and `species_stored_as_one`. The message after the code is the text 0.7.22 printed, except for
  `thermo_not_sent_not_gas_phase`, `thermo_blank_phase_read_as_gas`, `duplicate_group_not_sent` and the seven `kinetics_*` codes, which are new in this release. A reader that matched a warning by its first words matches
  the code now. `docs/contract/CHEMKIN_WARNING_CODES.md` lists them and a
  test fails when it is stale. The registry is inside this package: it does not depend on
  `tckdb-adapters-core`.
- A reaction line whose arrow is `<=` is refused, naming the line. CHEMKIN's arrows are `=`, `<=>` and
  `=>`; 0.7.22 read `<=` as one-way with the left side as reactants.
- The README states what TCKDB does with an imported mechanism: it has no calculations, is reference tier
  and cannot be approved, and TCKDB's default (approved-only) CHEMKIN export of it answers 422
  `export_no_species_entry`, naming `min_review_status`, not an empty file.

Idempotency keys: a kinetics key is built from the participants, the record's own `reversible` (`true`,
`false`, or null when the line states none) and the model kind; 0.7.22 read the reaction's `reversible`,
which is no longer sent. A record without `REV/` has the key text 0.7.22 built, because the reaction's flag
equalled the arrow, and a thermo key does not change. A line with `REV/` has its own text (`reversible` null),
so the ordinal of a later record with the same participants and model kind no longer counts it: that record's
ordinal drops by one and its key is the key 0.7.22 gave the `REV/` record, while the `REV/` record has a new
key. For `H+O2<=>O+OH` with `REV/`, followed by `H+O2<=>O+OH` without it, 0.7.22 sent `K:0` and `K:1`; now the
`REV/` line has a new key and the plain line has `K:0`. Every other kinetics key is the 0.7.22 key, except that the ordinal of a record counts the records sent with the same identity text, so when members of a DUPLICATE group (or an unmarked repeat of one) with that text are skipped, the keys of the later records that share that identity text can change.

The ordinal also does not count a record that is withheld because TCKDB would refuse it (see the pre-check above), so a
withheld record shifts the keys of the later records with the same identity text, as a skipped one does. For
`2OH=>H2O2  -1.0E+12 0.0 0.0` on line 8 followed by `2OH=>H2O2  2.0E+12 0.0 0.0` on line 9, the plain line 9 has the
ordinal `:0` (the key a file holding only line 9 gives it), not `:1`. If the withheld line is later corrected, it takes
`:0` and line 9 moves to `:1`: a re-import after the correction deposits both lines under keys that differ from the
keys of the first import.

There is no compatibility shim for records deposited by 0.7.22: the adapter does not rebuild 0.7.22's key
for any record, so the keys above are the only ones it sends.

What an operator sees on a re-import. TCKDB at the revision this release tracks keeps a receipt for each successful write, under
(user, method, endpoint, key) with a hash of the body, for 30 days; the same key with another body is 409
`idempotency_conflict`. A kinetics body of 0.7.22 carries `reaction.reversible`, which a TCKDB at
tckdb-schemas 0.185 or later refuses (422), so that TCKDB holds no receipt for it and the re-import is accepted.
Where 0.7.22 deposited to an older TCKDB that was upgraded afterwards, its receipts remain for up to 30 days:
there the same key with the new body is 409, and a shifted key (above) can meet the receipt of a different
record. A new `--mechanism-id` makes every key new, so every record is a new deposit.

A thermo key does not change, but the body of a thermo record of a blank-phase card does: 0.7.22 sent it
with no phase and no target, now it states `phase: gas` and the equilibrium-ensemble target. A re-import of
such a card within TCKDB's receipt window therefore meets 409 `idempotency_conflict` for it where an
earlier TCKDB accepted the 0.7.22 body (one that did not yet require `thermodynamic_target`) and still holds
its receipt. Only a `G` card's thermo record is unchanged.

Code tidy-ups, no payload change. `tckdb_chemkin/species_smiles.py` no longer carries its own copy of TCKDB's SMILES
text check: it asks `tckdb_schemas.species_smiles` (default flags) and reports the refusal as the same
`SpeciesSmilesError(problem, position)` with the same message as before, so every refusal, message and payload is
unchanged. The module docstrings that said the pinned `tckdb-schemas` does not ship that module are corrected, as is the
`payloads.py` docstring on the NASA mapping (`a1..a7` carry the low range, `b1..b7` the high, as the code does).

The species identity key and the SMILES reading are TCKDB's, not copies. TCKDB 0.215 ships
`tckdb_schemas.chemistry.species_identity.identity_key_of_smiles` (the function the server calls) and
`tckdb_schemas.chemistry.smiles_reading` (`acceptor_hydrogen_loss`, `hydrogen_donor_charges`,
`refuse_dative_acceptor_hydrogen_change`, `mol_from_smiles`), so `tckdb_chemkin/smiles_reading.py` and the replica of
the key in `tckdb_chemkin/identity_key.py` (the skeleton InChI, the N-oxide rewrite, the isotope check, the onium
rule, the pinned commit `TCKDB_COMMIT`) are removed and `identity.py` imports TCKDB's functions. What stays in
`identity_key.py` is this adapter's own: `tckdb_identity` (the `(key, charge, multiplicity)` a species is filed under),
`key_basis` (what names a species in an idempotency key: the key, else `smiles:<the SMILES sent>`, `pseudo:<label>` for
a pseudo species), `one_species_warnings` and its helpers (which names land on one species, and where TCKDB files their
records, from the stereo and isotopes the drawings state; the isotope test is TCKDB's `normalize_isotope`). The key is
asked once for each SMILES (`functools.lru_cache`), as before.

A species is now refused where TCKDB refuses its SMILES, instead of being sent and met by a 422. The old replica read
the text with RDKit's plain parser, so it gave a key to text the server refuses; TCKDB's `identity_key_of_smiles`
returns `None` for it (and for a structure InChI cannot encode, which the server keys on a display form this adapter does
not compute). Every SMILES the adapter sends, whatever its source (a species map, a dictionary block or a structure
comment), now also passes `tckdb_schemas.chemistry.species_identity.identity_constitution` and
`refuse_dative_acceptor_hydrogen_change` as the last check, and a species they refuse is not sent, with TCKDB's code or
message in the refusal. Two kinds of species were sent before and are now refused: an isotope that does not exist
(`[5C]`, `[12H]CO`, `[999C]`: `is not a known isotope`) and a labelled hydrogen whose charge TCKDB drops when it
stores the species without its isotope label (`C[2H+]`, sent as `[2H+]C`, `[2H+]O`, `[3H+]C`:
`species_smiles_hydrogen_folded`). TCKDB refused both on upload. Every other species is sent as before.

What a species with no key does. A pseudo species and a structure InChI cannot encode (a chain of 1024 carbons is the
one found) have no key. They are never grouped in `species_stored_as_one`, and an idempotency key names them by
`pseudo:<label>` or `smiles:<the SMILES sent>`, which is what was done for every species the replica could not key.
No payload and no idempotency key changes for a species still sent: the replica's key and TCKDB's function agreed on every
SMILES tried that the adapter sends (TCKDB's own corpus of 2240 SMILES, and 3910 texts from the tests and docs). They
differed only for text with a hydrogen whose charge, bond or isotope-free form RDKit's default reading drops (23 of the
2240, 25 of the 3910): the replica keyed it, TCKDB's function returns `None`. The adapter already refused all of these
before the key was asked for, except the labelled-hydrogen charge above, and the species with an isotope that does not
exist had no replica key either. The species listed above are the only ones this release stops sending.

Tests. The comparisons with the backend's own functions (`test_identity_key_matches_the_tckdb_backend`,
`test_the_check_matches_the_tckdb_backend`, `test_the_donor_check_matches_the_tckdb_backend`,
`test_the_backend_accepts_exactly_what_the_adapter_sends`, the table of keys the backend produced) are removed: there is
no replica left to compare, and TCKDB tests its own functions against a corpus of its own. The tests that remain are of
what this adapter does with them (grouping, the key basis, which species have no key, what is refused and what is sent,
the idempotency keys).

The 0.223 contract adds `pyscf` to `tckdb_schemas.ess_software_detection.SoftwareName` (the program detector now returns it for a log whose own line is `PySCF version X.Y.Z`) and to the `software` and `observed_software` values of the deposit warnings; no schema, refusal code or warning code changed, and 0.222 was never released. This adapter uses neither, and `TCKDBClient.export_chemkin`, the call its README shows, has the same signature at client
0.297 as at 0.285 (and as at 0.287), so no output changes. The 0.226 contract changes the contract text only (repeated table text is printed once; nothing it lists is dropped). The 0.229 contract exports from `tckdb_schemas.chemistry` the rotor-bond and delocalised-scan helpers (`structural_rotor_bonds`, `resonance_multiple_bonds`, `geometry_atom_map`, `delocalised_pivots`), the 0.230 one adds `tckdb_schemas.symmetry_number` (the advisory warning `statmech_external_symmetry_disagrees_with_output_log`, never a refusal; `OUTPUT_LOG_NOT_READ` gains `point_group`), and the 0.231 one isolates a conformer whose primary `opt` states `constraints` in a conformer group of its own and skips the species-minimum imaginary-mode rule for a `freq` on it (new in `tckdb_schemas.bundle_source_rules`: `is_constrained_primary`, `anchored_calculations_by_conformer_key`, `minimum_rule_exempt_conformer_keys`, `minimum_rule_exempt_calculation_keys`); no schema shape, refusal code or warning code changed in any of them. This adapter uses none of them: no calculation, statmech or conformer is built here, and every CHEMKIN fixture output (payloads and idempotency keys, with and without `--json`) is byte-identical on 0.223 and on 0.231. The 0.232 and 0.233 contracts (three reaction families TCKDB defines; `tckdb_schemas.output_log_ending` and two advisory output-log warnings; the refusal `current_password_incorrect`) change nothing here: this adapter sends no `reaction_family` and no `output_log`, and `TCKDBClient.export_chemkin` is the same at client 0.306 as at 0.297.

## 0.7.22

Inputs that 0.7.21 read without saying what it dropped or guessed are refused, and the idempotency key of a
kinetics record names the colliders of its efficiency list.

Newly refused, completely:

- a reaction that names a species the SPECIES section does not declare: a reactant, a product, a named
  fall-off collider (`(+N2)`; `(+M)` needs no declaration) or a collider on an efficiency line. The message
  names the line and up to five of the names. A file whose SPECIES section declares no species, and a file
  with no SPECIES section, refuse every reaction, and the message says which. 0.7.21 read such a name as it
  stood and let the species map or the dictionary resolve it, so a typo in a reaction became a species. The
  lenient second reading of a side that has a stray `+` beside a declared ion name is gone with it:
  `UNDECL + A+` is refused as a side with no reading that uses only declared species. Names are matched
  exactly, including their case, everywhere (`M` and `m` are the same third body): an efficiency or fall-off
  collider that is undeclared, or written in another case than its declaration (`ar/0.7/` for a declared
  `AR`), is refused. 0.7.21 resolved such a collider from a built-in bath-gas table that covers only `AR`, `HE`,
  `NE` and `N2`; any other undeclared name needed a species-map row.
  A name such as `HV` (a photon) is refused unless the file declares it;
- a fall-off collider that is not one thing: a side with more than one group (`(+N2)(+XX)`), and two sides
  with different colliders (`H+O2(+N2)<=>HO2(+XX)`, `H+O2(+M)<=>HO2(+XX)`, `H+O2(+N2)<=>HO2(+AR)`). 0.7.21
  kept the first group and dropped the others without a word. A group on one side only
  (`H+O2(+M)<=>HO2`) is read as before, as a fall-off with that collider;
- an efficiency line whose last token has no efficiency after it (`H2/2.0/ XX`, `H2/2.0/ XX/`, or a list
  split as `H2/2.0/ H2O/` and `6.0/`), which 0.7.21 dropped, and a collider given twice for one reaction,
  on one line or two, whether the values differ or not (0.7.21 kept the last);
- a reaction equation on the `REACTIONS` line (`REACTIONS  H+O2=OH+O 1e13 0 0`, or after unit words). That
  line carries unit words only. 0.7.21 parsed the row as an ordinary reaction and sent it with the default
  units, or, after `KCAL/MOLE`, read `KCAL/MOLE H` as a reactant;
- a SMILES (or an adjacency list) that states a bond to a hydrogen other than a single bond when RDKit folds
  that hydrogen into a hydrogen count: `[H]->[Fe]` and `[Fe]<-[H]` were sent as `[FeH]`, `[H]->[Fe]<-[H]` as
  `[FeH2]` and `[H]->O` as `O`; `[H]:[Fe]` is refused too (on an RDKit that cannot read it with its hydrogens
  kept, the refusal says so instead). A hydrogen RDKit keeps as an atom (`[2H]->[Fe]`, `C[H]->[Fe]`,
  `[H-]->[Fe+]`, `[H][H]->[Fe]`) is read as stated and is accepted. An aromatic bond to a hydrogen that
  RDKit's own sanitisation already turns into a single bond (`c1ccccc1:[H]`) is not refused by this check;
  whether RDKit reads such a text at all depends on its version.

Idempotency keys change for every reaction that carries a third-body efficiency list: the key of a kinetics
record now names each collider of that list (its identity key, charge and multiplicity, in the order sent;
the efficiency values stay out, as the rates do). Before, two reactions that differed only in an
efficiency-list collider, or one reaction whose efficiency-list collider was mapped to another species, kept
one key. A named fall-off collider (`(+N2)`) is still not part of the key. A re-upload of a reaction with an
efficiency list is recorded as a new deposit. A reaction without an efficiency list has the identity it had,
but can also change key through its ordinal, which counts the reactions that share an identity: reactions
that differed only in an efficiency-list collider no longer share one.

## 0.7.21

Seven leftovers of the mechanism parser. Four of them refuse input that 0.7.20 accepted without saying
what it dropped or guessed; two read input that 0.7.20 refused (the thermo card of an ion, a line of
rule characters between cards), and one changes the text of a message.

Newly refused, completely:

- a reaction with `HIGH` (it was sent as a Lindemann rate with the wrong low-pressure limit), and a
  reaction with `LOW`, `TROE` or `SRI` and no `(+M)` or `(+species)` (the lines were dropped);
- a reaction with two of `PLOG`, a Chebyshev group and `LOW`, a repeated `LOW`, `TROE` or `SRI`, `TROE`
  with `SRI`, `TROE` or `SRI` without `LOW`, `PLOG` or a Chebyshev group with a plain `+M`, and `PLOG`
  with `(+M)`;
- on the `REACTIONS` line, a second energy word, a second quantity word and any word that is not one of
  the exact words listed below (so `CAL/MOLECULE`, `KJOULES/KMOL`, `KCALORIES`, `JOULE` and `MOLECS`
  are refused), and a units line after a bare `REACTIONS`;
- a second `ELEMENTS`, `SPECIES` or `REACTIONS` section;
- text after an `END` that shares its line with other words in a SPECIES or ELEMENTS section, on that
  line and on the lines up to the next section keyword, including an `END` line.

A mechanism that both versions accept parses to the same species, thermo and reactions, so its payloads
and idempotency keys do not change, with two exceptions: 0.7.20 declared species named `SPECIES` or `END`
where a name list shared a line with the keyword or with `END`, and a mechanism with a rule line in its
THERMO section gains a warning in the payload warnings. A one-line `ELEMENTS H C O N END` followed by
`SPECIES` is read as before.

What 0.7.20 did, found by running it:

- A cation's thermo card, `H   3O   1E  -1`, was refused as "a negative count". An anion's card,
  `O   1H   1E   1`, was read as three atoms and failed the formula check (`OH-: resolved=H1O1 vs
  thermo=E1H1O1`).
- A reaction with more than one form of its rate was accepted: `PLOG` with a Chebyshev group (sent as
  Chebyshev with the PLOG entries as well), `(+M)` with `LOW` and a Chebyshev group (`LOW` and `TROE`
  dropped), `(+M)` with `LOW` and `PLOG`, `LOW`, `TROE` or `SRI` with no `(+M)` (dropped), a plain `+M` with
  `LOW`, `PLOG` or a Chebyshev group, `TROE` with `SRI` (both sets of fields), a repeated `LOW` or `TROE`
  (the last won) and `HIGH`, which was stored as `LOW`, so a chemically activated rate was sent as a
  Lindemann rate with the wrong `k0`. `(+M)` with `PLOG` and no `LOW` was refused later with "has no LOW/
  block".
- `2 X++B` with `X+` undeclared reported `not declared: '2 X+'`, the coefficient inside the name.
- A line of `#` between thermo cards, with no `!` comment above it, made the whole file unreadable.
- `REACTIONS CAL/MOLE MOLE` gave the energy units `MOLE` and failed during normalisation without a line.
  Two energy words let the last win, and a units line after a bare `REACTIONS` was read as the header.
- With two SPECIES or two REACTIONS sections only the last was kept.
- `SPECIES H2 O2 END` declared species named `SPECIES` and `END`, and `H O OH END` declared `END`.

What 0.7.21 does:

- The electron `E` of a card may have a negative whole count (`E  -1`, `E -1.`, in either case), kept
  as written in the card's composition; any other negative count, and `E -.5` ("a count that is not a
  whole number"), are still refused. The formula comparison leaves `E` out, and a card that writes a
  non-zero `E` states the charge minus that count, compared with the charge of the resolved structure: a
  difference is a new section of the identity report, `Charge mismatches (structure vs thermo card
  electron count), N:` with lines such as `H3O+: charge 1 from the structure vs -1 from the thermo
  card (E 1)`. A charged species whose card writes no `E` (or `E   0`) and a pseudo species are not
  compared. A species named `E` is not mapped from its card.
- A reaction is refused, naming its line and the lines of the two keywords, when it states two of
  `PLOG`, a Chebyshev group (named by its first `TCHEB`, `PCHEB` or `CHEB`) and `LOW`; `HIGH` at all
  ("a chemically activated rate (HIGH) is not supported"); `LOW`, `TROE` or `SRI` more than once;
  `TROE` with `SRI`; `TROE` or `SRI` without `LOW`; `LOW`, `TROE` or `SRI` without `(+M)` or
  `(+species)`; `PLOG` or a Chebyshev group with a plain `+M`; or `PLOG` with `(+M)`. A `(+M)` reaction
  with a Chebyshev group, with `LOW` and `TROE`, or with `LOW` and `SRI` is read as before.
- The no-reading message names an undeclared species as written, without a coefficient that a blank
  separates from it (`2 X+` is `X+`; `2X+` and `13C4H6` keep their digits), and the "two in a row after"
  fragment names the item the same way. No side is accepted or refused differently.
- A line made only of `#`, `-`, `=`, `*`, `~` and `_` (and blanks and tabs) is skipped where a card's
  first line is expected: before the first card, between cards, after the last card and among the
  leading rows before the default temperatures. Newly accepted: such a line after a card, after a blank
  line or before the first card. A rule line that directly follows a `!` comment or a line skipped as
  its continuation stays part of that chain, as in 0.7.20: it is counted in the note about wrapped
  comments (`! c`, `=====`, `wraps here` between cards parses as before, with both lines in that note).
  A rule line elsewhere starts no chain, so the line after it is read as before, and it is refused
  inside a card. Nothing that 0.7.20 accepted is refused. A note, after the one about wrapped comments,
  lists the lines skipped by the rule (at most ten): `Thermo section: 1 line made only of the characters
  # - = * ~ _ was skipped where a card's first line belongs (line 3)`. It is in the parse warnings and
  so in the payload warnings.
- The unit words are read from the `REACTIONS` line only, and only these exact words, in either case.
  Quantity: `MOL`, `MOLE`, `MOLES` (moles) and `MOLEC`, `MOLECULE`, `MOLECULES` (molecules). Energy: the
  words the adapter converted before (`CAL/MOLE`, `CAL/MOL`, `KCAL/MOLE`, `KCAL/MOL`, `JOULES/MOLE`,
  `JOULES/MOL`, `JOUL/MOLE`, `KJOULES/MOLE`, `KJOULES/MOL`, `KJOU/MOLE`, `KELVIN`, `KELVINS`, `EVOLTS`,
  `EVOLT`, stored as written) and CHEMKIN's four-character forms `CAL/`, `KCAL`, `JOUL`, `KJOU`, `KELV`
  and `EVOL` (stored as `CAL/MOLE`, `KCAL/MOLE`, `JOULES/MOLE`, `KJOULES/MOLE`, `KELVINS` and `EVOLTS`).
  A word that only starts like one of these is refused. The line may hold one word of each kind, in either
  order; a kind it does not state keeps its default. A second word of a kind and any other word are
  refused naming the line, when the file is parsed (an unknown word used to surface when the mechanism
  was normalised, after the structure report). A units line after a bare `REACTIONS` is an auxiliary line
  before any reaction.
- A composition count that ends in a point at the edge of its five columns (`E -1.0`) and spills a digit
  into the next field is reported with a hint that the count of the field before may have run past its
  columns. What is accepted does not change.
- A second ELEMENTS, SPECIES or REACTIONS section is refused (`Line 4: a second SPECIES section (the first
  starts on line 1); tckdb-chemkin reads one SPECIES section`). Several THERMO sections are still merged.
- The names of a SPECIES section are read from the section body, not the raw line, and in SPECIES and
  ELEMENTS a whole-word `END` anywhere on a line closes the section (`SPECIES H2 O2 END`, `ELEMENTS H O
  END`). Text after `END` on the line is refused, and so is any text between an `END` that shares its
  line with other words and the next section keyword (blank lines and comments may stand there); an
  `END` alone on its line closes the section as before. A comment on the line still attaches to a
  single name.

## 0.7.20

A pseudo species no longer gets a charge and a multiplicity from the adapter: the species map states
them. A pseudo species is sent with the charge and multiplicity of its map row, so the payload of every
record that names it changes unless the row states charge 0 and multiplicity 1. The idempotency key
changes in the same case where the species is a participant of a reaction or the record's own species
(thermo, transport), and does not change where it is only a third-body collider, because a collider is
not part of the reaction key (unchanged).

What 0.7.19 sent, found by running it. With `--allow-pseudo`, a name no source resolved became
`{"molecule_kind": "pseudo", "smiles": "<name>", "charge": 0, "multiplicity": 1}` on every record that
names it (kinetics participants, third-body colliders, transport). No input stated the charge or the
multiplicity. Its idempotency keys carried `m1` and no `q` part. A species-map row with an empty SMILES
cell (`LUMP,,0,2`) was refused with "needs at least name,smiles", as were `LUMP,`, `LUMP,,` and `LUMP`.

What 0.7.20 does:

- A species-map row with an empty SMILES cell and a charge and a multiplicity declares a pseudo species:
  `LUMP,,0,2` is sent as `{"molecule_kind": "pseudo", "smiles": "LUMP", "charge": 0, "multiplicity": 2}`.
  The charge must be a whole number and the multiplicity a whole number of at least 1, with the messages
  of any other row. No electron count is checked, because there is no structure.
- With `--allow-pseudo`, a row with no SMILES and no charge or no multiplicity (`LUMP`, `LUMP,`,
  `LUMP,,`, `LUMP,,0`, `LUMP,,,2`) is a problem in the collected report: "a row with no SMILES is a
  pseudo species and must state its charge and multiplicity (name,,charge,multiplicity)." No value is
  filled in or suggested. Without the flag such a row keeps the message of 0.7.19, "needs at least
  name,smiles", because a user who left a SMILES out is not declaring a pseudo species.
- A pseudo row's values are sent as written and only checked to be whole numbers (the multiplicity at
  least 1). A row with the SMILES left out and both values filled in (`CH4,,0,1`) declares a pseudo
  species; with a thermo card that states a composition, the formula report now says that the species
  map declares the species pseudo (no structure) and the card states a composition, instead of
  `resolved= vs thermo=...`.
- `--allow-pseudo` stays the gate. A pseudo row used by the mechanism without the flag is a problem that
  names the flag. With the flag, a name that has no row stays unmapped (it was sent as a pseudo species
  before), is reported under "Unmapped species" and exits with code 2, and that section adds the line "a
  pseudo species needs a species-map row name,,charge,multiplicity".
- A pseudo row is a species-map row, so it keeps the species map's priority over the dictionary, a
  structure comment and the bath-gas table, and a `MULT=` in the species' comment without `SMILES=` must
  equal the row's multiplicity, as for any other row. A thermo card that states a composition for a
  pseudo species still fails the formula cross-check.
- The idempotency keys carry the stated values (`m2`, and `q1` for a nonzero charge) through the
  existing key code. A pseudo species stated as charge 0 and multiplicity 1 is sent as in 0.7.19.
- `parse_species_map_csv(text, problems=None, *, allow_pseudo=False)` takes a new keyword-only
  `allow_pseudo`, which the command sets from `--allow-pseudo`. With it, a row with no SMILES and a
  charge or multiplicity missing gets the pseudo-species message; without it, "needs at least
  name,smiles". A row that states both values is parsed as a pseudo species either way, and the
  resolver gates its use.
- The `--allow-pseudo` help and the README describe the row form.

## 0.7.19

The adapter refuses a species when the SMILES it would send is not the molecule the text states. No
accepted payload changes: every text accepted by 0.7.18 and still accepted is sent as the same
SMILES, charge and multiplicity, and no idempotency key changes. A species that 0.7.18 sent as another
molecule is now refused, and a re-import of a file that holds one stops at the identity report.

What 0.7.18 sent, found by running it. RDKit's default reading deletes some bracket hydrogen atoms,
and their charge, before it checks the structure:

- `C[H+]`, `C[H--]`, `C[H-2]`, `C[#1--]` and `C[H+:1]` were sent as `C` with charge 0.
- `C[HH9]` and `C[HH1]` were sent as `C`, `C([#1H9])O` as `CO` and `[H]=C` as `C`.
- `[Na+].C[H--]` was sent as `C.[Na+]` with charge +1, where the text states -1.
- Charged hydrogens whose charges cancel were sent as the molecule without them: `C([H+2])[H-2]` and
  `C([H++])[#1--]` as `C`, `S([H+2])([H--])` as `S`, and `S([H+:1])([H:1]).[Pt]([H-2])([#1+])` as
  `S.[PtH2]`; an RMG CH4 block with `4 H u0 p0 c+2` and `5 H u0 p1 c-2` as smiles `C`, charge 0.
- `[0C]` was sent as `[C]`: RDKit reads isotope 0 as unset (TCKDB's text check accepts `[0C]` too).
- In an RMG dictionary block, a CH3 block with `5 H u0 p1 c-2 {1,S}` was sent as smiles `C` with charge
  -2: the charge was read from the built molecule and the SMILES after the hydrogen was removed.
- With a CSV charge cell of `1`, `C[H+]` was refused, but the message said the cell "disagrees with
  the formal charge 0", which pointed at the cell and not at the SMILES.

What is refused now: a SMILES, or an RMG block, whose atoms differ from those of the SMILES RDKit
writes for it. Both are compared as the multiset of (element, formal charge, isotope) over all atoms
with every hydrogen an atom (the text read with its hydrogens kept as written, the SMILES sent read
as TCKDB reads it), per atom and not in total, so charges that cancel across two atoms are caught; a
SMILES RDKit cannot read with its hydrogens kept; a bracket isotope written as zero (`[0C]`,
`[0CH4]`, `C[0H]`, `[00C]`); and an RMG atom line with `i0`. The check is in `_read_smiles`, which
every SMILES passes (species-map rows with or without a multiplicity, comments and the bath-gas
table), and in the dictionary reader. It runs before the CSV charge is compared, so the message for
`C[H+]` with a charge cell is the same as without one. It names the species and the row, comment or
block, states the formula and charge the text states and those of RDKit's reading (and, when those
agree, the atoms whose charge or isotope differs), and ends "The species is not sent." It does not
print a SMILES to use. The check compares atoms, charges, isotopes and hydrogen counts, not bond
orders: `[H]->[Fe]` and `[Fe]<-[H]` are accepted and sent as `[FeH]`, as in 0.7.18. Unpaired
electrons are not compared (on a metal they depend on where a hydrogen is written: `[H][Fe+]` and
`[FeH+]`); the multiplicity is stated separately and checked against the electron count. `C[H-]`,
`C[2H-]`, `C[2H+]`, `[H]O[H]`, `[H][H]`, `[H+]`, `[OH-]`, `[NH4+]` and the other texts that state the
atoms RDKit sends are accepted and sent as before. TCKDB's own text check is mirrored by `species_smiles.py` and the identity
key and is unchanged: it still accepts `C[H+]` and `[0C]`, so these refusals are the adapter's.

Compared at 0.7.18 and 0.7.19 over 974 SMILES strings (every string in the identity tests plus the
list above) at three multiplicities, 2,922 results: 2,884 are identical (same SMILES, charge and
multiplicity, or refused both times) and the other 38 are the refusals named here (19 strings). A
fuzz of 12,000 strings with up to three bracket hydrogens each, checked against a graph isomorphism
of the atoms with their charges and isotopes, found no accepted string whose atoms, charges, isotopes or hydrogen counts differ (bond orders were
not compared).

## 0.7.18

Four parts of the parser stop reading a file in a way it does not state. Each statement below about
0.7.17 was checked by running it. Payload bodies and idempotency keys do not change for a file that
is read the same way; a file with ion names (the first item) is now read as written, so its reactions
change, and a re-import of it is a new deposit. Previously accepted files that are now refused are
listed under each item. On a set of 4,296 distinct `chem*.inp` files, 4,194 parsed and 102 failed with
0.7.17, and the same 4,194 parse and the same 102 fail with 0.7.18, with the same mechanisms and the
same messages: no difference. No file in that set declares a species name that contains `+`, has a
THERMO comment wrapped onto a line with no `!`, or has a `SITE` or `BULK` header of the forms this
release adds (the files that fail on a `SITE` header failed on it before), so the sweep shows
only that nothing else changed; the four fixes are covered by the tests alone.

Species names that contain a `+` (ions):

- 0.7.17 split a side of a reaction at every `+` and dropped the empty terms, so with `CH` and `HCO`
  declared `CH+ + O = HCO+ + E` was read as `CH + O = HCO + E` with no message, and a fall-off
  collider such as `(+H3O+)` was not recognised.
- 0.7.18 cuts a side at `+` characters only where the declared names say so. A term must read as a
  declared name (with or without a coefficient) or `M`, and may span as many `+` as the most
  plus-rich declared name has. One reading: it is used (`CH+ + O` and `CH++O` are `CH+` and `O` when
  `CH+` is declared). Two readings (`A++B` with `A`, `A+`, `B` and `+B` declared, or `A+B` with `A`,
  `B` and `A+B` declared): the line is refused with `Reaction section line N: the side 'A++B' can be
  read in more than one way as declared species (...)`. A candidate term that is itself ambiguous
  (`2 C+` with `C`, `C+` and `2C+` declared: 2 x `C+` or the species `2C+`) refuses the side with that
  term's message when a full reading of the side uses it (`2 C++B` with `C`, `C+`, `2C+`, `+B` and
  `B` declared is refused, not read as 2 x `C` + `+B`); a candidate that no full reading uses is
  ignored (`2 C+ + B` with `C`, `C+`, `2C` and `B` declared is 2 x `C+` + `B`). No reading: the side
  is read at every `+` as before, with the changes below. A candidate term refused for a specific
  reason (`0.5A++B` with `A+` declared: a decimal coefficient) reports that reason.
- When a side has a `+` beside a declared name that ends in `+`, no reading uses only declared
  species, and exactly one reading keeps the declared names that contain a `+` whole with every other
  term a single piece, that reading is used and its other terms are undeclared names, which go on to
  the identity stage like any undeclared species (`UNDECL + A+` is `UNDECL` and `A+`, and `A++X` is
  `A+` and `X`, with `A+` declared and the other names not). This assumes that an undeclared name
  contains no `+`: an ion must be declared in SPECIES to be read as one name.
- Now refused: a `+` with no name beside it (at the start or the end of a side, or two in a row)
  when the declared names give no reading, for example `AR+ + E => AR` with `AR+` undeclared, or
  `X++B` with `A+` declared and `X` not (and no single reading as in the previous item); the message
  says that no reading of the side uses only declared species, names the undeclared name as written
  (`'X+'`) or places the stray `+` (at the start or the end of the side, or two in a row after a
  name), and says that a species whose name ends in `+` must be declared in SPECIES. These
  forms were dropped before (`AR + E => AR`), and the refusal also applies to a file that declares no
  ion at all: `A + + B`, `A + B +`, `+A + B`, `A++B`, and a `+` directly before `(+M)` or before the
  arrow (`A + B + => C`, `A + B +(+M) <=> C`) are refused where 0.7.17 read them as `A + B`.
- A fall-off collider may end in `+` (`(+H3O+)`).
- A message that names the participants of a reaction (the kinetics line of a key error, a dry-run
  description) joins them with ` + ` instead of `+`, because `CH++O` is ambiguous with ions.

A `SITE` or `BULK` header that names no section:

- 0.7.17 refused `SITE/PT_SURFACE/` and `SITE   SDEN/2.4830E-09/` outside any section, but ignored
  `BULK C(D)/3.52/`, `BULK SI(D) END`, `BULK C(D) SI(D)` with an `END` on a later line,
  `SITE PT(S)/1/ H(S)`, `SITE PT(S) H(S)` with an `END` on a later line and
  `SITE PT(S) H(S) SDEN/2.7E-9/`, in any case, and went on to read the file as a gas-phase mechanism
  (exit code 0).
- 0.7.18 refuses them as surface sections, with the message of 0.7.15. Outside any section a line
  that starts with `SITE` or `BULK` is a header when it holds a slash group written like a number
  whose preceding token is a name, that is, not written as a number (`C(D)/3.52/`,
  `2C(D)/3.52/`, `_PT(S)/1/`, `SDEN/2.7E-9/`; not `1/2/2020`), when its
  last word is `END`, or when the first later line that starts with `END`, a section keyword, `SITE`
  or `BULK` starts with `END`. A title such as `Site mechanism for Pt/Rh/Al2O3` or
  `site measurements 1/2/2020` followed by `ELEMENTS` is still ignored, and inside a section the
  0.7.15 rule is unchanged.
- A title line without a comment mark that begins with the word `SITE` or `BULK` is now refused when
  it carries a `name/number/` group (`BULK MODULUS /1.0/`), ends in `END` (`Site of combustion END`)
  or is followed by an `END` line before any other section keyword (`Bulk flow reactor data`). Writing
  a `!` in front of the title avoids this.

Chebyshev blocks:

- 0.7.17 accepted without a message a non-integer `N` or `M` (`CHEB/2.5 2/`), one value on the first
  `CHEB` line, too few coefficients, extra coefficients (dropped), `N` of 0 and `M` of -1, a missing
  closing slash, text after the closing slash, `TCHEB` or `PCHEB` with no `CHEB` (the block was
  dropped and the reaction stayed a plain Arrhenius rate), a `TCHEB` with three values, a minimum
  above the maximum, a `TCHEB` given twice, and a `CHEB` with no `TCHEB` or `PCHEB`, which it filled
  with 300-2500 K and 0.001-100 atm.
- 0.7.18 refuses each of them. Every `TCHEB`, `PCHEB` and `CHEB` line is `KW/ values /` with at least
  one value and nothing else on the line. `TCHEB` and `PCHEB` hold exactly 2 values with
  0 < min < max, once per reaction. The first `CHEB` line holds `N` and `M`, whole numbers of at
  least 1 (`2.` and `2.0` are accepted), and the coefficients number `N` x `M`. `TCHEB`, `PCHEB` and
  `CHEB` are all required; no range is filled in. An error about one line names it; an error about
  the block says `Reaction section line <reaction line>:` and names the `CHEB` header line and the
  counts. Two groups on one line (`TCHEB/ .. / PCHEB/ .. /`) were not read before either (`'2000/' is
  not a number`) and are refused with a message about the line; no file found writes them.

A THERMO comment wrapped by hand:

- 0.7.17 refused a line that continued a `!` comment onto the next line without a `!` as not the first
  line of a card.
- 0.7.18 skips it where a card's first line is expected (before a card, between two cards, among the
  lines before the default temperatures), when the line above it holds a `!` or was itself skipped
  (and is not the `THERMO` header), the line holds no `!` of its own, and it has no shape a card line
  has: no card index, fewer than half numeric tokens, no numbers in columns 46-55 and 56-65, no
  element in the composition columns, no `&`, not `ALL`. A line after a blank line, after a card line
  with no comment, or inside a card is refused as before. The skipped lines are one note per THERMO
  section in `Mechanism.parse_warnings`, reported with the other warnings by the payload builder and
  for a `--thermo` file; for one line it reads `Thermo section: 1 line after a '!' comment, with no '!'
  of its own and not the shape of a card line, was read as a continuation of the comment and skipped
  (line 4)`. A sentence that ends in a lone `1` to `4`, holds `&`, is mostly numbers or puts an
  element-like token in columns 25-44 is refused as before, not skipped: of 12 plausible wrapped
  sentences, 11 are skipped and 1 (ending in ` 1`) refused.

## 0.7.17

The adapter now refuses every SMILES that TCKDB (commit `bf2f2cd9abdae190711bf8c62d78dcdc71a6a3be`)
refuses with `species_smiles_invalid`, and its copy of TCKDB's species identity key gives such text no
key. TCKDB refuses whitespace, a character outside the SMILES alphabet, a wildcard atom (`*` and
`[#0]`), an isotope of more than three digits, more than 99 hydrogens in a bracket atom and a charge
above 118 in magnitude. The rule is one copy, in `tckdb_chemkin/species_smiles.py`, used by both the
identity resolution and the key.

What 0.7.16 did with text TCKDB refuses, found by running it:

- A hydrogen count RDKit wraps was sent as another molecule: `[CH256]` as `[C]`, `[CH257]` as `[CH]`,
  `[CH260]` as `C`, `[NH256]` as `[N]` and `[OH258]` as `O`. The structure the file states and the
  structure sent differed, with no message.
- `[#0]` and `[#0]C` were sent as `*` and `*C`; `[1000C]`, `[9999C]` and `[65535C]` were sent as
  written; a charge of 119 to 127 (`[C+119].[U].[U].[U]`) was sent as written, because the adapter
  allowed charges up to 127 and TCKDB allows 118. TCKDB refuses each of these.
- An RMG dictionary block with a charge of `c+119` or an isotope of `i1000` or more produced such a
  SMILES, and it was sent.

What changes:

- Each of those is now an `IDENTITY ERROR` that names the species, the source (the species-map row,
  the structure comment, the dictionary block) and the problem with its position (for example "a
  hydrogen count above 99 at position 3"), and nothing is uploaded. The check runs on the SMILES the
  structure source states and on the SMILES RDKit writes from it, so a dictionary block is checked
  too. Whitespace and a character outside the alphabet keep their earlier message ("not part of
  SMILES"). The adapter still refuses the empty string and applies its own range checks first, so it
  refuses a superset of what TCKDB refuses.
- Payload bodies and idempotency keys of every species that was accepted before and is accepted now do
  not change. A mechanism that held refused text no longer uploads at all, so there is no new key for
  it.
- `one_species_warnings` reported two names drawn `[C+119].[U].[U].[U]` as one species at 0.7.16
  (it had a key for that text); it returns nothing for them now, because the key function has none.
  Such names cannot reach it in a run, since identity resolution refuses the text first.
- `--allow-pseudo` is unchanged: a name with no structure source is sent as a pseudo species, and its
  name is not read as SMILES. Text in a structure source that is refused stays refused and does not
  fall through to a pseudo species.
- Unchanged: `[C+118].[U].[U]`, `[999C]`, `[13CH4]` and `[CH3:1]` are accepted, and `[CH99]` is still
  refused, by RDKit (its valence), not by the hydrogen-count rule.

## 0.7.16

The adapter says which CHEMKIN names TCKDB stores as one species, idempotency keys no longer repeat
for different reactions, and a key problem is a reported input error. Payload bodies do not change;
idempotency keys do, so a re-import after this release is a new deposit. Each statement below about
0.7.15 was checked by running it.

TCKDB (commit `b4224054a96869f5e3a48dde736924aadd45307f`) keys a species on the FixedH InChI of a
bond-free skeleton of its drawing, plus charge and multiplicity, so two drawings of one delocalised
molecule (`C=C(C)[O]` and `[CH2]C(C)=O`) are one species. It keeps stereoisomers and isotopologues of
a species as separate entries of it.

What 0.7.15 did:

- Two CHEMKIN names for such a pair were sent as two species with two different keys, and nothing in
  the output said TCKDB would store them as one.
- The reaction key was the SMILES text of the participants with every character outside
  `A-Za-z0-9._:-` replaced by `-`, and the ordinal counted the unreplaced text. Different reactions
  got one key: `H+C3H4=CH3+C2H2` and `H+C3H6=CH3+C2H4` (propyne and propene, acetylene and ethylene)
  both got `mech-1:kinetics:-H--C-CC--CH3--C-C:arrhenius:0`, and so did a reversible and an
  irreversible reaction of the same species. Two requests with one key and different bodies cannot
  both be accepted. The key left out the multiplicity (the SMILES text carries the charge), so the
  singlet and the triplet reaction of one SMILES were told apart only by an ordinal that depends on
  the file order.
- A species key carried its CHEMKIN label only when another record of the run had the same structure
  and spin, so adding a second name to a mechanism changed the key of the first: `A` alone was
  `m:thermo:C-C-C--O-:m2`, and `A` beside `B` on that structure was `m:thermo:C-C-C--O-:m2:A`. Labels
  that differ only in punctuation (`X(1)` and `X[1]`) gave one key.
- On a set of 54 RMG mechanisms, 29 gave repeated reaction keys (at most 4 reactions on one key).
  Two stopped with `Idempotency key exceeds 200 characters: got 205` (and `got 201`) in the middle
  of a run: a request is sent before the key of a later record is built, so the thermo and
  transport records had already gone out.
- The command line did not catch that error: `--dry-run --mechanism-id <190 characters>` ended in a
  Python traceback with no warning printed.

What 0.7.16 does:

- One warning for each set of CHEMKIN names that TCKDB stores as one species, in the warnings of
  `build_all_payloads` (a `WARN:` line on the command line, `warnings` with `--json`), whether or not
  anything is uploaded. It names each label with its drawing, the charge, the multiplicity and the
  identity key. Nothing is merged, dropped or regrouped, and each record is sent with its own
  drawing. A pseudo species and a drawing InChI cannot encode are never reported. On the 54
  mechanisms, 4 contain such a set (6 sets), all of identical SMILES.
- The closing sentence says where the records are filed. For names that are the same drawing, or
  state no stereo and no isotopes, it says TCKDB files their records on that species together. For
  names that differ in stereo or isotopes (`C/C=C/C` and `C/C=C\C`, `C` and `[2H]C`) it says TCKDB
  keeps them as separate entries of that one species and lists the names by entry. When the drawings
  do not show whether two names are one entry (one states stereo and the other does not), it says
  TCKDB may keep them as separate entries. A backslash in a drawing is printed once.
- The key TCKDB uses is replicated in `tckdb_chemkin/identity_key.py`, used for the warning and for
  idempotency keys only. It refuses an isotope that does not exist for its element (`[5C]`) as the
  backend does, so that drawing has no key. `tests/test_identity_key.py` compares it with a table of
  keys the backend produced at that commit, and with the backend function itself when
  `TCKDB_BACKEND_PATH` is set.
- A thermo or transport key is `<mechanism id>:<kind>:<32 hex characters of sha256 of the identity
  key>:m<multiplicity>[:q<charge>]:<32 hex characters of sha256 of the CHEMKIN label>`, so it
  depends only on the mechanism id, the kind, the species' own identity and its own label. A reaction
  key is `<mechanism id>:kinetics:<digest of each participant's identity key, charge and multiplicity
  in the order sent, with reversible and the model kind>:<ordinal>`. Example (mechanism id `mech-1`):
  the allyl radical thermo record `ALLYL` was `mech-1:thermo:-CH2-C-C:m2` and is
  `mech-1:thermo:898c02829da81c9fbc53a83c48a80d29:m2:<digest of ALLYL>`. With the command's default
  mechanism id for a file named `chem_annotated.inp` (`chem_annotated`), no key of the 54 mechanisms
  repeats and the longest is 90 characters (a thermo key; a transport key is 3 characters longer).
  The keys do not depend on Python's hash seed.
- Every key is computed before the first request. Two records that would share a key, or a key
  longer than 200 characters, stop the run with a `ValueError` that names the records (a reaction by
  its source line and equation), in a dry run too, and nothing is sent. The command line prints
  the warnings, then one `INPUT ERROR:` line, and exits with code 2, on a dry run and on an upload.
- The warning that species were keyed by their CHEMKIN label is gone: every species key now carries
  its label, so there is no fallback to report.

## 0.7.15

A surface mechanism is refused, with a message that says so. The adapter reads gas-phase
mechanisms only; before (0.7.14) a surface mechanism was either refused for a reason that did not
say that or accepted. Each statement below about 0.7.14 was checked by running it.

What 0.7.14 did:

- A surface mechanism with reactions stopped at the first `STICK` line with
  `Unrecognised reaction aux line N: '    STICK'`. The message gives the line but does not say that
  surface mechanisms are unsupported. `MWON` and `MWOFF` lines stopped the same way.
- A `COV` line was taken for a list of collider efficiencies and stopped with a message about a
  value that is not a number (`'O*(11) 0 0 -57.500' is not a number`).
- Two kinds of surface file were accepted as gas-phase mechanisms. A `SITE` line is not a section
  the parser knew, so it and the species under it were skipped. A file with a `SITE` section, a
  THERMO section and no reactions (the sites only)
  was read as a mechanism with no species and no reactions: exit code 0 and
  `Parsed 0 species, 0 reactions.` on the command line. A file with a `SITE` section and reactions
  none of which carries a `STICK`, `COV`, `MWON` or `MWOFF` line was read as a mechanism whose
  reactions name species that no section declares (the sites and the adsorbates). A `SITE` or `BULK`
  header after a section that had no `END` was read as species names (`SITE/PT/SDEN/2.7E-9/` as
  one species, `BULK /PT_BULK/ DENSITY/2.0/` as three).

What 0.7.15 does:

- A `SITE` or `BULK` section header stops the read at its line (`Line N: ... starts a SITE section
  of a surface mechanism; tckdb-chemkin reads gas-phase mechanisms only`). What is a header
  depends on whether a section is open. The first word of the line, up to a blank or a slash and
  in any case, must be the keyword. Where no section is open (after an `END`, or before the first
  section) the line is a header when the keyword stands alone (`SITE`), or is followed directly
  by a name between slashes (`SITE/PT_SURFACE/`, `SITE/PT/SDEN/2.7E-9/`; the closing slash is
  required), or by blanks and then `SDEN` or a `/name/` group (`SITE   SDEN/2.4830E-09/`,
  `BULK /PT_BULK/`). Any other line there that starts with the word, such as a title line `Site
  mechanism for H2`, `Bulk gas mechanism` or `Bulk/gas mechanism`, is ignored as any line outside
  a section is. Inside an open section (a surface file whose previous section
  has no `END`) the keyword alone is not a header: it stays a species name in a SPECIES section, a
  card in a THERMO section and a species in a reaction, as before; a line is a header there when
  the keyword is followed directly by a `/name/` group or by blanks and a `/name/` group, or when
  the line has the word `SDEN` after its start, a blank or a slash (not after `-`, `(` or `.`), in
  any case. In a REACTIONS section a line that is a list of collider efficiencies (`SITE/2.0/`,
  `BULK/3.5/ H2O/6.0/`) is not a header, and neither is a line of the same shape (every group
  `name/value/` with a value written like a number) that has a value that is not a number:
  `SITE/1.0/ AR/0.7e/` is reported as `'0.7e' is not a number`, while `SITE/PT/SDEN/2.7E-9/` and
  `SITE/PT_SURFACE/` stay headers. A
  gas species named `SITE`, `SITEX` or `BULKY` elsewhere in a mechanism, and the word in a
  comment, are read as before. A thermo file read on its own (`therm.dat`) is not checked for the
  headers.
- A line that starts with `STICK`, `COV`, `MWON` or `MWOFF` after a reaction line stops the read
  with `Reaction section line N: STICK is a surface-reaction keyword; tckdb-chemkin reads gas-phase
  mechanisms only`, whatever its case. As with `LOW` and `TROE`, these words are reserved at the
  start of such a line, with one exception: a line that the reader of collider efficiencies takes
  for a list (`STICK/2.0/`, `STICK/2.0/ O2/6.0/ OH/.7`, each value a number) is still read as the
  efficiencies of a species of that name, so `COV/H/` and `COV/H_Pt 0.0 0.0 -6000.0/` are surface
  lines and `COV/2.0/` is not.
- On the command line each is one `INPUT ERROR:` line and exit code 2.

No payload changes for a mechanism that is read: every gas-phase mechanism that was read in 0.7.14
is read to the same result.

## 0.7.14

NASA-7 thermo cards are read by their layout, field by field, and every number of a thermo section
is read by the number grammar of the reaction lines. Before (0.7.13) the parser took any 4
consecutive non-blank lines of a THERMO section as a card, read the first line in fixed columns,
cut the species name to its first 18 characters, skipped blank fields, scanned the rest of a line
for numbers, and read every number with Python's own `float`. Each statement below about 0.7.13
was checked by running it.

What 0.7.13 did:

- RMG's and Arkane's writer puts a species name of more than 16 characters in front of the other
  fields of a card's first line, which moves every field to the right by the length of the name
  minus 16 columns (a 20-character name shifts the line by 4). Such a card stopped the run with
  Python's `could not convert string to float: '2G'` (the text varies with the card: `'G'`,
  `'9N'`, ...), which names no line and no species. A mechanism written by RMG with long species
  names could not be read.
- A species name of 19 to 24 characters in the standard columns was cut to its first 18:
  `PS_scission_tail_2_mu0` was read as `PS_scission_tail_2` and `PS_scission_tail_mu1` as
  `PS_scission_tail_m`. Those names matched no declared species, so no thermo was sent for the
  species, with no warning.
- A blank coefficient field closed up: a line 2 with the fields `1, 2, blank, 4, 5` read as
  `1, 2, 4, 5` and the card index `2` of column 80 as the fifth number; a line 2 with a blank
  fifth field read the index as the fifth coefficient; a line 4 with three fields read the
  index `4` as the fourth. A real card whose fifth coefficient is written one column too far to
  the right (its last digit in column 76) read `-0.50610280E-1` for `-0.50610280E-13`.
- A card index written without a blank against the last number was part of the number or was lost:
  a line 2 of 76 characters whose fifth field `5.50000000E+00` is followed by the index `2` in
  column 76 read `5.5` and dropped the `2`, and a whitespace-separated line ending `5.5E-14` and
  the index `2` with no blank read `5.5e-142`. A common temperature written in columns 73-78
  (`656.95`) was cut at column 73, because 0.7.13 read the temperatures from columns 46-73 (it
  read `6.0`), with no message.
- When columns 46-73 held fewer than two numbers, the rest of the line was scanned for them, so the
  card index or the fifth-element count was read as a temperature: a card with only a low
  temperature read `(300.0, 1.0, 1000.0)`, and a card with a blank high temperature read the
  common temperature as the high one (`(200.0, 1000.0, 1000.0)`) and the run went on. A common
  temperature written across column 73 (`1391.57` in columns 69-75) was cut to `1391.0`. A low
  temperature above the high one was accepted. A card with no common temperature and no default
  line after THERMO got 1000.0 K, a value no source states.
- A first line with no composition or with a phase column that holds a digit was read without an
  error: a line moved 4 columns to the left read composition `{}` and phase `'3'`, and a tab
  after a short name read composition `{}` and phase `'1'`.
- A line that is not part of a card (a row of `#`) was taken as the first line of a card and
  moved every later card by one line; it stopped the run with `a line is malformed (list index
  out of range)`. The card index in column 80 was never read. A first line that ends in `&`
  (extended composition) stopped the run the same way, or with `could not convert string to
  float: 'HE'` when the continuation line followed.
- A card cut short by the end of the section (fewer than 4 lines) was dropped with no message.
- `nan`, `inf`, `1_000` and digits of other scripts (Arabic-Indic or fullwidth digits) were read
  as coefficients and temperatures, and a count of another script in the composition columns was
  read as that number. The line after THERMO was taken for the default temperatures when it held
  three numbers, in any order, `nan` included; with two or four values, or commas, it was read as
  a card and stopped the run with an unrelated `list index out of range`.
- Two cards for one species: the last one won with no message.
- A composition field was read loosely, so a malformed one gave a wrong composition with no
  message: `C    H   4` was read as `{H: 4}`, `C 1000H   4` as `{C: 100}`, `C  1.5H   4` as
  `{C: 1}`, `C  ?1H   4` as `{H: 4}`, `H 4 7` as `{H: 47}`, `O E 1` as `{OE: 1}`, and `H  -4` as a
  count of -4.
- Default temperatures written on the header line (`THERMO ALL 300 1000 5000`) stopped the run with
  `list index out of range`, and so did a line of three numbers between two cards.
- A coefficient line was read by its fields, and when that failed in any way (a blank field
  included) by its whitespace-separated numbers: a free-format line 4 of three numbers and the
  index `4` read the `4` as the fourth coefficient, and a line 4 with a blank second field and a
  number in columns 61-75 read that number as the fourth coefficient.
- A stray line inside a card stopped the run with `could not convert string to float`.

What 0.7.14 does:

- The name of a card is the first token of columns 1 to 24 (the name field Cantera reads), so a
  name of 19 to 24 characters in the standard columns is read whole and its thermo is sent. An
  18-character name written directly against a date in columns 19 to 24 is now one longer token,
  as Cantera reads it; it matches no declared species, so its thermo is no longer sent where
  0.7.13 sent it. With that exception the payload of a species whose card was read before is
  unchanged.
- A first line shifted by a long name is read. It is taken as shifted only when all of these
  hold: its name begins in column 1 and is longer than 16 characters (`n` of them); the line,
  without trailing blanks, is `80 + (n - 16)` characters long and ends in the card index `1`;
  and exactly 8 blanks follow the name (the next 8 characters are blank and the one after them is
  not). The shift is then `n - 16`, fixed by the name alone, and the line from column
  `25 + (n - 16)` on is read as columns 25 onward of a standard line. Any other first line is read
  in the standard columns.
- Every first line, shifted or not, is checked before the card is read, and a line that fails is
  refused as `... is not the first line of a NASA-7 card` with what is wrong, each problem
  naming its field and columns: the composition (columns 25-44 and 74-78) must not be empty and
  each of its fields must be well formed (next item); column 45 must hold an ASCII letter (`G`,
  `L` and `S` in either case become gas, liquid and solid in the payload; any other letter is
  read, and the payload then declares no phase) or a blank, which some writers use; and the low
  and high temperature must each be a number in their own field (columns 46-55 and 56-65). A row of `#`, a first line moved 4 columns to
  the left, a tab after a short name, a first line with 7 or 9 blanks after the name, one with
  text after the name, and one that does not end in the card index are all refused this way or by
  their numbers; a first line that has a composition, a phase column and two temperatures in the
  standard columns is read as written. A comment that was wrapped onto further lines which do not
  start with `!` is such a line, and the message names that line. (Cantera's `ck2yaml` also
  refuses the same lines, unless it is run with `--permissive`.)
- The composition is read from its own fields: four of five columns in columns 25-44, and a fifth
  in columns 74-78 when a letter starts there (without one those columns hold the end of a
  common temperature). A field is blank, or an element symbol of one or two ASCII letters in its
  first two columns (either column, either case) and a whole-number count in its last three
  columns (`3`, `3.`, `3.0`, left- or right-justified). A field whose count is 0 (`0`, `00`,
  `0.`, anywhere in its three columns) is an absent element when its symbol columns are blank,
  hold only `0` characters (Konnov's thermo file pads an empty field as `0   0`, so hydrogen is
  written `H   10   00   00   0`, and 0.7.13 read those cards) or hold a letter symbol (`O   0`). A zero count
  beside any other symbol (`.   0`, as in Konnov's `CHX excited` card, `1   0`) is refused, and so is a
  `0` symbol with a count that is not 0. Refused, with the
  thermo-section line, the field number and its columns: a symbol with no count, a count with no
  symbol, a count that is not a whole number, a negative count, a symbol that is not letters (which
  is also how a count too wide for its three columns shows: `C 1250H 812` reads `0H` as the next
  symbol, and the message then says so; it says nothing of the kind for another field), and any other
  character, including digits of other scripts. Cantera's `ck2yaml` reads
  the same fields but drops what it cannot read: a symbol with no count or a count that is not a
  number is skipped, `1.5` becomes 1, a negative count is kept and a count with no symbol is
  skipped; it reads a fifth field only beyond column 80.
- A first line that meets the rule for a shifted line is also read in the standard columns. If
  only one reading is a first line, it is taken (a 17-character name followed by blanks and a
  composition that starts in column 26 is read in the standard columns: the shifted reading cuts
  `C  2H` into a symbol and a count). If both are and they give different results, the line is
  refused as ambiguous, naming both readings. (With a phase letter in column 45 at most one
  reading can be a first line, so the ambiguous lines are the ones that leave the phase blank.)
- The temperatures are read from their own fields and from nothing else: the low temperature
  from columns 46-55, the high one from columns 56-65 and the common one from columns 66-73, or
  from columns 66-75 when columns 74-78 hold no element symbol (so `1391.57` written across
  column 73 is read whole). The scan of the rest of the line is gone. The common temperature
  may be blank when a default temperature line follows THERMO; with neither the card is refused
  (`no common temperature on the card and no default temperature line after THERMO`) where
  0.7.13 used 1000.0 K. The temperatures must satisfy low < high and low <= common <= high.
  Nothing may be written past those fields. When columns 74-78 hold no fifth element, columns
  76-79 of a first line must be blank, except for one digit after a blank, which real files write
  (`1385.000    31`, `1000.00    0 1`, in Konnov's thermo file and in a hand-edited RMG file) and
  which is accepted and not read. When columns 74-78 hold a fifth element (and its count in
  columns 76-78), the common temperature field is columns 66-73 and column 79 must be blank, with no
  exception: a digit there may be the end of the count (`N  12` and a `3` would be 123, and `N   1`
  and a `2` is not `N:1`), so the line is refused and the message says so. A common temperature
  that runs past column 75 (`656.95` in columns 73-78) is refused where 0.7.13 cut it at column 73;
  Cantera's single-range `thermo_single_Tint.dat`, which holds a molecular weight in columns
  66-78, is refused for the same reason (0.7.13 read `26.0`, the weight cut at column 73, as the
  common temperature of `AL(cr)`).
- A coefficient line is either fixed-width or free-format, decided once from the line, and the two
  are never mixed. It is fixed-width when its numbers sit in the five 15-column fields of columns
  1-75 (every field is blank or one number, and no number runs across the edge of its field; a
  negative number may fill its field and touch the next one). Then each expected field must hold
  exactly one number: a blank field is refused with its number (`coefficient field 3 (columns
  31-45) is blank`), nothing is closed up into its place and there is no fallback to another
  reading, whatever else the line holds. Only columns 1-75 decide whether a line is fixed-width, and
  anything in columns 76-79 of a fixed-width line is refused (the index is in column 80), so an
  index written in column 76 against the last number is refused, where 0.7.13 dropped it, and the
  real HCOOCH3 card of Konnov's file, whose fifth coefficient ends in column 76, is refused at its
  line 2 (`columns 76-79 hold '3'`) where 0.7.13 read `-0.50610280E-1`. On line 4, columns 61-75 may hold a fifth number, as some writers put one there (a number
  such as `+0.00000000E+00`); it is not a coefficient and is ignored. Any other line is
  free-format: whitespace-separated numbers, exactly 5 (4 on line 4); a last token that is the
  single digit equal to the line's own number (2, 3 or 4) is the card index, wherever it sits, and
  is never a number. A line with another count is refused, including a free-format line 4 with a
  fifth number (a fifth token cannot be told from an index written in the wrong place). A number
  that begins before column 76 and ends in columns 76-80 is refused (`runs into columns 76-80`),
  and one that ends in column 80 with an exponent of more than two digits whose last digit is the
  line's own index (`5.5E-14` and the index `2` written as `5.5E-142`) is refused as ambiguous,
  and so is a number token that starts in column 76 or later and ends in column 80 with the
  line's own index as its last character, wherever it starts (`0.02` in columns 77-80 of a line 2
  is `0.0` and the index, or `0.02`; likewise `1.52`, `-1.52`, `1E-52`), while a lone index digit
  in column 80 after a blank is the index;
  three-digit exponents that end before column 76 (`E+100`) are read. A line that is neither
  (glued numbers that do not split at field edges) is refused with the token that is not a number;
  numbers glued by a sign (`E+00-2.0E+00`) are counted as the numbers they are, so such a line is
  reported as a coefficient line with unreadable fields and not as a stray line.
- The card index in column 80 of lines 2 to 4 (a `1`-`4` after a blank in column 79) must be the
  number of that line. A card with a line missing is refused at the line that does not fit:
  `Thermo section line N: expected line 3 of the NASA-7 card that starts on line M, found card
  index 4 in column 80: ...`. A card written without indices is read as before. The first line
  is read first, so a stray line between cards is reported as not being the first line of a card,
  not as a card. A line that is not part of a card, found inside a card, is refused at its own
  line, naming the card it interrupts (`... is not a coefficient line (...); it interrupts the
  NASA-7 card for 'X' that starts on line M`), when it holds text that is not numbers, or when
  a later line of the card carries the index of the position the stray line holds. A stray line
  that looks like a coefficient line, in a card whose lines carry no indices, is still read as the
  line it stands in for, unless the line after the card carries index 2, 3 or 4 where a card
  starts: that line is refused (`... carries card index 4 where a new card starts`), naming the
  card before it and, when exactly one of that card's lines 2-4 carries no index, that line as the
  one that may be an extra line (the card may be complete and the first line of the next card
  missing; the message names both), and saying that a card with no indices may have an extra or
  missing line.
- A card cut short by the end of the section is refused (`Thermo section line N: the NASA-7 card
  for 'X' has 3 of its 4 lines before the end of the section`), and so is a first line that ends
  in `&` (extended composition, which is not read).
- The default temperatures give the common temperature of a card that states none. They are
  looked for in two places only: after `THERMO` or `THERMO ALL` on the header line itself
  (`THERMO ALL 300 1000 5000`), or the first line after the header. They are exactly three
  numbers, low, common and high, with low <= common <= high. A line there made only of numbers
  or of numeric-looking tokens that is not three numbers (`300 1000`, `300 1000 5000 0`,
  `nan nan nan`, `300 1000 1_000`, `300,1000,5000`) is refused at that line with the offending
  text. Any other line (a card's first line, including one whose species is called `2`) is not a
  default line and is read as a card line. Nothing is looked for after the first card, so three
  numbers between two cards are refused as not being a first line.
- Two cards for one species must state the same thing (composition, phase, temperatures and the
  14 coefficients): identical duplicates, which real mechanisms contain, are accepted, and a
  second card that differs is refused with both lines, the species and the first value that
  differs in the order of the card (composition, phase, the three temperatures, the 7
  coefficients of the high-temperature range, the 7 of the low), with the relative size of a
  numeric difference and the number of other values that differ too (`Thermo section line 13: the
  NASA-7 card for 'He' differs from the card for 'He' on line 6: coefficient 3 of the
  low-temperature range: 1.0 on line 6, 1.1 on line 13 (relative difference 1.0E-01)`), so a
  rounding difference can be told from another fit. The same holds for two THERMO sections of one
  mechanism. Phase letters are compared without regard to case (`G` and `g` both map to gas), and
  the message of a differing card names the line of the first card of the species, however many
  identical cards follow it. A separate thermo file still replaces a card of the
  mechanism, as before.
- Every number of a thermo section is read by the number grammar of the reaction lines: an
  optional sign, ASCII digits with an optional point, an optional `E`, `e`, `D` or `d` exponent,
  and a finite value. `nan`, `inf`, `1_000`, digits of other scripts and a value beyond the float
  range are refused with the line, the species and the token. A digit that is not `0`-`9` in the
  composition columns refuses the card (`holds a digit that is not 0-9`); it is no longer read as
  a count. The shapes `0.11431418E 02` (a blank where the exponent sign goes) and `1.00000+100`
  are still not read.
- Every thermo error is a `ChemkinParseError` that names the thermo-section line (the line of the
  file) and, where it is known, the species, and echoes input through `ascii`. The bare
  `ValueError` and `IndexError` from the thermo reader are gone, so the command line prints
  `INPUT ERROR: cannot parse the mechanism file '...': Thermo section line N: ...` where it
  printed `could not convert string to float: '2G'` or `a line is malformed (list index out of
  range)`. An echoed input line, field or token is cut at 80 characters followed by `...`; an
  error in a coefficient line says `card line 2` (the line of the card) beside `Thermo section
  line N` (the line of the file); and a line that is not a card is never called a card for its
  first word.
- Thermo payloads now appear for species whose cards could not be read before: the species
  whose long names the standard columns cut short, and every species of a mechanism whose
  shifted cards stopped the run.

## 0.7.13

A stoichiometric coefficient above 1 is sent as repeated participants. Before, a reaction was
sent with one participant per term and the coefficient was ignored (`H+O2+H=>HO2` was sent as
`H`, `O2`, `H`, but `2H2+O2=>2H2O` as one `H2`, one `O2` and one `H2O`) while its A-units
(`cm6_mol2_s`) stayed those of a termolecular rate. TCKDB's
participant has no coefficient field and states a species that takes part n times by listing it
n times, so a reaction sent that way does not match its A-units (which count the reactants as
written) and does not balance, and is not the reaction the file states.

- Each side of a reaction lists one participant per occurrence, in the order written: `2H2+O2`
  is sent as `H2`, `H2`, `O2`, and `H+O2+H` as `H`, `O2`, `H`. The order is never sorted or
  regrouped. The third body (`M`, `(+M)`, a `(+X)` collider) is still never a participant. The
  A-units, the rate and every other field are unchanged. A reaction whose terms all have
  coefficient 1 is sent as before, except for the DUPLICATE grouping below.
- A DUPLICATE group is the reactions that have the same species the same number of times on each
  side and the same reversibility, whatever the order of the terms. Before, a group was the same
  names in the same order. So `2OH<=>H2O2` and `OH+OH<=>H2O2` are one group (before, two rows),
  and so are `A+B<=>C` and `B+A<=>C` (before, two rows). Multiples and swapped sides are not one
  group: `2A=>2B` and `A=>B` are two reactions, each with its own A-units (before, one
  `multi_arrhenius` payload with `cm3_mol_s` and `per_s` terms and the participants of the first
  line only), and `A<=>B` and `B<=>A` are two.
- A stoichiometric coefficient of 0 (`0H2`, `0 H2`, `00H2`) is refused with the line number and
  the term, because TCKDB cannot store a participant that takes part 0 times. It used to be read
  as 0 x `H2` and the reaction was sent with `H2` once, under the A-units of the remaining
  reactants. A term with a leading zero and a non-zero value (`02H2`) is still 2 x `H2`.
- A stoichiometric coefficient above 32767 (`A=>32768B`) is refused with the line number and the
  term, on either side of the reaction, because TCKDB stores the number of times a species takes
  part in a 16-bit signed integer. It used to be read and the species was sent once, and a
  coefficient of thousands of digits stopped the run with Python's own conversion error. A
  reactant coefficient up to 32767 that makes the rate order unsupported (4 and above) is still
  refused by the rate-order check (`Unsupported rate order`), before any name is repeated.
- `NormalizedReaction.reactant_names` and `product_names` are now `reactant_occurrences` and
  `product_occurrences`, one name per occurrence. `Reaction` gains the properties of the same
  names; its `reactant_names` and `product_names` still list each name once per term.
- The payload of a reaction with a coefficient above 1 changes, and so does its idempotency
  key, because the key is built from the participants: TCKDB records a re-upload of such a
  reaction as a new deposit. The ordinal that tells two rows with one key apart can change for
  another reaction written with the same species, and DUPLICATE pairs that now collapse change
  the number of payloads.
- The package's `test` extra includes `jsonschema`, which the tests use to validate every kinetics
  payload against the shipped contract.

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
  it); whitespace inside a term is not removed (`2 H2 O` is not `2 H2O`); where a zero-valued
  prefix and a longer prefix both leave a declared name, the zero-valued prefix is skipped here
  (`01A` is 1 x `A` when `A` and `1A` are both declared, `02H2` is 2 x `H2` when `H2` and `2H2`
  are) and taken by Cantera 3.2, which reads 0 x `1A` and 0 x `2H2` (RMG-Py was not run for this
  case). Where only one reading leaves a declared name, Cantera 3.2 agrees (`02H2` is 2 x `H2`
  and `0H2` is 0 x `H2`).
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
- The payload of a reaction with a species whose name starts with a digit changes, and so does
  its idempotency key, so a re-upload of such a mechanism is recorded by TCKDB as a new deposit.

## 0.7.11

The adapter no longer derives a multiplicity from a SMILES, and it checks the structure inputs
(species map, RMG dictionary, structure comments) instead of passing doubtful values on. One run
reports every problem it finds in them and uploads nothing.

### Multiplicity

- 0.7.10 sent unpaired electrons + 1 for a species-map row with no fourth column and for a
  `SMILES=` comment with no `MULT=`, so `O=O` became a singlet and `[C]=O` a triplet. Both are
  refused: one structure can be either spin state. The error lists every affected species, names
  the CSV row or the SPECIES entry, says where to add the value, and names no value. A row with no
  multiplicity for a species the mechanism does not use blocks nothing. A row with no
  multiplicity is refused when the mechanism uses the species, even if the RMG dictionary, a
  comment or the bath-gas table also knows the name.
- A stated multiplicity (a map row, `MULT=`, an RMG `multiplicity` line) must be a whole number
  written with ASCII digits, at least 1, whose parity fits the electron count at the charge that is
  sent, and not above the electron count + 1. 0.7.10 checked only `MULT=`, and only for a whole
  number and parity; a map row took any integer (`0`, `-1`, a wrong parity, a value above the
  electron count, `1_0` as 10), and `MULT=` took `MULT=5` on H2 and digits of other scripts.
- An RMG `multiplicity N` line is used. 0.7.10 ignored it and always took unpaired electrons + 1. The
  line must be one whole number, valid as above, and not above unpaired electrons + 1. A block with
  no line takes unpaired electrons + 1, the rule the RMG format defines.

### Species map (CSV)

- A charge cell must equal the formal charge of the row's SMILES (`X,[CH3],1,2` is refused; 0.7.10
  let the cell override the SMILES). The message does not say which of the two is wrong. A row
  with no multiplicity is checked too. An empty cell takes the formal charge. The cell takes an
  optional sign and ASCII digits (0.7.10 read `1_0` as 10, and digits of other scripts).
- A second row for a name is refused (in 0.7.10 the last row won).
- A non-empty cell after the fourth (`O2,O=O,0,3,extra`) is refused, naming the row and the cell
  position (0.7.10 ignored it). Trailing empty cells (`O2,O=O,0,3,,`) are accepted.
- A leading byte-order mark is ignored (in 0.7.10 it became part of the first species name, or
  made a header row fail with a bare `ValueError`).
- Every row is checked, including rows for species the mechanism does not use. Only a missing
  multiplicity is allowed on such a row.

### SMILES

- A SMILES (a map row, a `SMILES=` comment, `species_from_smiles`) may contain only ASCII letters
  and digits and `[ ] ( ) = # $ : / \ @ + - . % < >`. An empty SMILES and any other character are
  refused. 0.7.10 let RDKit read the start of the string and drop the rest: `CC xyz` became `CC`,
  a non-ASCII letter after `C` was dropped, and an empty string was accepted. `<` and `>` are allowed for RDKit's dative
  bond (`->`, `<-`). `~` (a SMARTS any-bond that RDKit also reads) is refused.
- A wildcard atom (`*`, `[*]`) is refused with the message that a wildcard atom is not a species
  (0.7.10 accepted it).
- The isotope of a bracket atom must be 0 to 65535 and its charge -128 to 127, checked on the text.
  0.7.10 let RDKit wrap the value: `[70000C]` became isotope 4464, `[1234567C]` isotope 54919,
  `[C+300]` charge 44 and `[C-129]` charge +127.

### RMG species dictionary

- Only the blocks the mechanism uses are checked, so a gas-phase mechanism can be given a
  dictionary that also holds surface species (element `X`); 0.7.10 read every block, and such a
  dictionary ended in a traceback with a C++ stack trace. A block is used when its label is a
  species name of the mechanism (declared in SPECIES, or used in a reaction, an efficiency list or
  as a fall-off collider) and the species map has no row for that name; a map row, valid or not,
  wins its name, so the dictionary block under it is not used. A block that is not used is not
  read: it is never a problem and never a species. The command counts the skipped blocks and, when
  there are any, prints one line on stderr after any report, on a successful run and on a failed
  one: `Species dictionary: 3 blocks the mechanism does not use were not checked.` (`1 block ...
  was not checked.` for one). The line is not a problem.
- A block the mechanism uses never falls through to a lower-priority source (a comment, the
  bath-gas table, a pseudo species). A block with a problem is not used, and its species is not
  also reported as unmapped.
- A label that names more than one block is refused when the mechanism uses it, identical blocks
  included, and skipped when it does not (in 0.7.10 the last block won silently). The one problem
  names the label and every block's starting line, and none of the blocks is used.
- A block with no label line (its first line is an atom line or a `multiplicity` line) is always a
  problem, because it cannot be tied to a name. 0.7.10 took the first line as the label whatever it
  was. An atom line became the label and that atom was lost (a bond to it raised `KeyError`, two
  unbonded atoms gave one, and a block of one atom gave no species). A `multiplicity 3` line became
  the label `'multiplicity 3'`; no atom was lost, and the species was stored under that name.
- A block with a label and no atom line (`AR` with a `multiplicity 3` line, a label alone, a title
  line, a stray `END`) was dropped in 0.7.10, so its name fell through to the bath-gas table (`AR`
  became a singlet) or, under `--allow-pseudo`, to a pseudo species. When the mechanism uses it,
  it is now a problem. In a whole-file parse (`parse_species_dictionary` without `names`) such a
  block is refused whether or not anything uses it, so the library refuses a title line or a stray
  `END`, where the command skips it as an unused block. A label-only block beside a real block
  with the same label is reported as two problems, its own "no atom lines" and the repeated label
  (which names both blocks' lines); in 0.7.10 the real block was used.
- A line after the label that is not an atom line, a `multiplicity N` line or a `metal`/`facet`
  line is refused. 0.7.10 ignored it, so a mistyped `mult 1` fell back to unpaired electrons + 1.
- The values of an atom line must fit an atom: unpaired electrons and lone pairs 0 to 8, formal
  charge -128 to 127, isotope 0 to 65535, and none of those four with more than six digits, leading
  zeros included. The atom index and the bond partner numbers are not range-checked (RDKit never
  sees them). In 0.7.10 RDKit raised `OverflowError` for `u-1` or a 23-digit number, and wrapped or
  took the rest: `u9` gave multiplicity 10, `c+300` charge 44, `i70000` isotope 4464, `i65536`
  isotope 0, `i0000002` isotope 2, and lone pairs were not read at all.
- An atom line is read with ASCII digits only. A digit of another script (an Arabic-Indic digit, for
  example) in the index, an atom label, `u`, `p`, `c`, `i` or a bond partner makes it a malformed
  atom line. 0.7.10 read such digits as their values (`u` and an Arabic-Indic four gave four
  unpaired electrons) and raised `KeyError` for a bond partner.
- An element that is not in the periodic table (`R`, `L`) is refused with that message (0.7.10
  raised `RuntimeError` with a C++ stack trace). A surface site (element `X`) is refused with
  "surface species are not supported", naming the species and the line the block starts on,
  whatever the atom's bond list looks like (RMG writes orders such as `vdW` on a surface site) and
  wherever the line sits in the block (RMG writes the adsorbate first and `X` last). 0.7.10 raised
  the same `RuntimeError` for a plain `X` and a generic "malformed atom line" for an `X` with `vdW`.
- On any other atom, a bond order outside `S`, `D`, `T`, `Q`, `B` is named in the message
  (`'vdW' is not supported`, or "is empty" for `{2,}`); 0.7.10 refused the line too but said only
  that it was malformed.
- The bond lists of a block must agree, as RMG's own reader requires. Refused, naming the species,
  the line the block starts on and the atoms: a bond listed by one atom and not by the other, a
  bond stated with two orders (`{2,S}` on atom 1, `{1,D}` on atom 2), an atom index used by two
  atom lines, the same partner listed twice on one atom, a bond to an atom that no line defines
  and a bond to the atom itself. 0.7.10 accepted the first, third and fourth, took the first order
  of two, and raised `KeyError` and `RuntimeError` for the last two.
- A block RDKit cannot build is a problem for that block: an impossible valence, a kekulisation
  failure, and any `OverflowError`, `RuntimeError`, `TypeError`, `ValueError` or Boost
  `ArgumentError` RDKit raises while the block is built (0.7.10 ended in a traceback). Only the
  calls into RDKit are guarded (including the ones inside the formula and electron-count helpers),
  so a bug in the adapter's own code, its counting included, is not reported as RDKit's.
  RDKit's own stderr output (parse errors, warnings, a C++ stack trace) is blocked while a
  structure is parsed.
- A problem in a block names the line the block starts on. A leading byte-order mark is ignored (in
  0.7.10 it became part of the first label).

### Structure comments

- `SMILES=` must be a whole token: `CANONICAL_SMILES=C` is not it (0.7.10 read it as `SMILES=C`).
- A comment with more than one `SMILES=` or more than one `MULT=` token is refused (0.7.10 used the
  first).
- A `MULT=<n>` with no `SMILES=` beside it was ignored in 0.7.10 (`AR ! MULT=3` was sent as a
  singlet). It still resolves nothing by itself: an otherwise unmapped species stays unmapped, or
  is sent as a pseudo species with `--allow-pseudo`, and the value is ignored in any form there.
  When a source resolves the species (the species map, the dictionary or the bath-gas table), the
  value must equal that source's multiplicity; a different one is refused, naming the species, the
  comment and the source, and not saying which is right. An equal value is accepted silently. A
  map row is a full statement and wins by priority: `AR,[Ar],0,3` is accepted and does not
  contradict the bath-gas table. Beside such a source, a `MULT=` that is not a whole number of at
  least 1, or a second `MULT=`, is a problem too. A species whose map row states no multiplicity,
  or whose entry is already a problem, is reported for that and its lone `MULT=` is not compared.

### Errors and the command line

- One run reports every problem in the structure inputs. `tckdb-chemkin-import` checks every row of
  the species map, the dictionary blocks the mechanism uses and the structure comments of the
  species resolved through a comment, prints one `IDENTITY ERROR:` report on stderr, exits with
  code 2 and uploads nothing. 0.7.10 stopped at the first invalid row or block, usually with a
  traceback, and never reported the unmapped species and the formula mismatches together: it
  raised for the unmapped species alone and checked formulas only when none was unmapped. The report
  gives the number of problems and groups them under headings in a fixed order (species map,
  dictionary, structure comments, multiplicity not stated, unmapped species, formula mismatches of
  the species that did resolve), in ASCII, and suggests no multiplicity or charge.
- An input file that cannot be used prints one `INPUT ERROR:` line on stderr and exits with code 2,
  with no traceback and nothing uploaded (0.7.10 ended in a traceback with exit code 1). It covers
  the mechanism, `--thermo`, `--transport`, `--species-map` and `--species-dict`: a file that is
  missing or unreadable, a file that is not valid UTF-8, and a file that does not parse. The line
  names the file, as Python writes its path, and the reason, in ASCII. Every file is read before any
  is parsed. Files are read as UTF-8; 0.7.10 used the locale's encoding, so a UTF-8 file failed to
  decode under a non-UTF-8 locale.
- A reaction-section keyword line with too few values (`LOW / 1 2 /`) is a `ChemkinParseError` that
  names the line number and the line (0.7.10 raised `IndexError`, a traceback).
- An unreadable value found while the mechanism is normalised (an unknown units token) prints an
  `INPUT ERROR:` line (0.7.10 ended in a traceback). The command resolves structure identity first,
  so that line cannot hide the structure report.
- Parser messages that quote the input (a reaction line, an auxiliary line, a species name on a
  thermo card) are ASCII: a non-ASCII character is written as an escape.
- The `--allow-pseudo` help states that a pseudo species is sent with charge 0 and multiplicity 1
  and that these are placeholders the adapter fills in, not properties of the lumped species. The
  behaviour is unchanged.

### Python API

- `species_from_smiles(name, smiles, charge=None, *, multiplicity, source="csv", where=None)`
  takes `multiplicity` as a required keyword argument (0.7.10: optional, derived from the SMILES)
  and validates it as above. `multiplicity` and `charge` must be Python `int` (not a `bool`, a float, a string or a numpy
  integer; 0.7.10 accepted `numpy.int64(2)`); anything else raises `StructureValueError` naming the
  species and the value (`multiplicity 2.0 is not an int`). A charge
  that differs from the SMILES' formal charge is refused (0.7.10 overrode it). The bath-gas table
  states its multiplicities.
- `parse_species_map_csv(text, problems=None)` and
  `parse_species_dictionary(text, problems=None, *, names=None)`. With no list, a file with any
  invalid row or block raises one `IdentityResolutionError` (a `ValueError`) that lists every one of
  them (0.7.10 raised at the first, as a `ValueError`, `KeyError`, `OverflowError` or `RuntimeError`). With a list,
  each invalid row or block is appended to it as a `StructureProblem` and stored in the returned
  map under its species name, and nothing is raised. The values of the species map can be
  `ResolvedSpecies`, `MissingMultiplicity` (a row with no multiplicity) or `StructureProblem`; the
  values of the dictionary map are `ResolvedSpecies` or `StructureProblem`.
- `names`, a collection of labels, makes `parse_species_dictionary` check only the blocks with
  those labels and skip the rest unread. Without `names` every block is checked.
  The result is a `SpeciesDictionary` (a `dict` subclass) whose `unchecked_blocks` is the number of
  skipped blocks, counted once per block (0 without `names`) and whose `unchecked_labels` is the set
  of their labels. `IdentityResolver` returns a problem for a name in `unchecked_labels` that the
  species map has no row for, instead of resolving it from a comment, the bath-gas table or a
  pseudo species: the dictionary has a block for it that nobody checked. A species-map row still
  wins its name, and a plain `dict` still works as `rmg_dict`. `dictionary_labels_in_use(mech,
  csv_map=None)` gives the labels a mechanism can use, which is what the command passes as `names`.
- `IdentityResolver` has a `problems` field for the list the parsers collected, and
  `resolve_mechanism` raises one `IdentityResolutionError` with everything. When it was not given
  the list, it still raises for a used species whose entry is a `StructureProblem`.
  `resolve_one` raises `IdentityResolutionError` for a map row or a comment with no multiplicity
  (0.7.10 returned a species with a derived multiplicity) and for an invalid entry (an invalid
  comment value raised a bare `ValueError`).
- `IdentityResolutionError(unmapped, mismatches, missing_multiplicity, problems)` has those four
  arguments and attributes, and a `count`. Its message is the grouped report (0.7.10 joined the
  groups with ` | `).
- `StructureProblem`, `MissingMultiplicity`, `StructureValueError` (a `ValueError`) and
  `SpeciesDictionary` are importable from `tckdb_chemkin.identity`.

### Payloads

- A species whose RMG `multiplicity` line differs from unpaired electrons + 1 is now sent with the
  stated multiplicity (0.7.10 ignored the line). The thermo and transport idempotency keys, which
  carry the multiplicity, change with it (`thermo:-O--O-:m3` becomes `m1`, and the transport key
  likewise), so TCKDB records a re-upload of those two records as new deposits. The kinetics keys do
  not change, because they are built from the SMILES alone, but the body of each reaction the
  species takes part in does (measured with O2 as a singlet: 4 of the 7 reactions of the mechanism),
  so a re-upload sends a different body under the same key.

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
