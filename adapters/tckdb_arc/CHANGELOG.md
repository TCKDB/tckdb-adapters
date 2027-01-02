# Changelog: tckdb-arc

Releases are listed newest first. A release that changes what a payload contains says so, because
a changed payload has a new hash and therefore a new idempotency key: TCKDB records a re-upload of
the same ARC run as a new deposit instead of replaying the old one.

Versions that are missing from the detailed list only moved the TCKDB pin; they are in the table
of tracked releases.

## Tracked TCKDB releases

`tools/tckdb_drift.py --bump` adds a line below the marker each time it moves the pin.

<!-- tckdb-drift:changelog -->
- Adapter 0.15.31: tracked TCKDB 6272b80 (schemas 0.233.1, client 0.306.0); no payload change.
- Adapter 0.15.30: the warning `kinetics_not_stated` for a reaction sent without a rate; no payload change; same pin as 0.15.26 (TCKDB 243a713).
- Adapter 0.15.29: the correction command `tckdb-arc-correct-output`; no payload change; same pin as 0.15.26 (TCKDB 243a713).
- Adapter 0.15.28: each calculation names the ARC that ran its job, or none; payloads change; same pin as 0.15.26 (TCKDB 243a713).
- Adapter 0.15.27: the `output.yml` upgrader, `tckdb-arc-upgrade-output`; no payload change; same pin as 0.15.26 (TCKDB 243a713).
- Adapter 0.15.26: tracked TCKDB 243a713 (schemas 0.231.0, client 0.297.0); requires tckdb-adapters-core>=0.5.24.
- Adapter 0.15.25: calculations no longer carry `quality`; same pin as 0.15.22 (TCKDB 67a812c).
- Adapter 0.15.22: tracked TCKDB 67a812c (schemas 0.177.3, client 0.211.0); requires tckdb-adapters-core>=0.5.21.
- Adapter 0.15.21: the package moved to `adapters/tckdb_arc/`; no payload change; same pin as 0.15.20 (TCKDB 292e647).
- Adapter 0.15.20: tracked TCKDB 292e647 (schemas 0.177.1, client 0.210.1); thermo and kinetics payloads change for a one-electron species under an `mrci+davidson` level (see 0.15.20 below).
- Adapter 0.15.19: ASCII refusal and log messages; same pin as 0.15.18 (TCKDB b129c88).
- Adapter 0.15.18: tracked TCKDB b129c88 (schemas 0.176.0, client 0.209.2); path searches state their coordinate unit.
- Adapter 0.15.17: documentation-text fix in the generated warning-codes page; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.16: the payload builders moved out of the adapter module; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.15: the adapter module split into sibling modules; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.14: artifact requests over 64 MiB are split by `tckdb-adapters-core` 0.5.15; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.13: retries transient failures through the client's retry policy, records the server's error code; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.12: pre-POST contract check, `validate_before_upload`; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.11: submit methods share one write-and-upload template in `tckdb_core`; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.10: artifact submit methods moved to `tckdb_core`; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.9: public names for core helpers and artifact kinds read from tckdb-schemas; same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.8: whole path-search paths (NEB images, GSM node energies); same pin as 0.15.7 (TCKDB d4d5346).
- Adapter 0.15.7: tracked TCKDB d4d5346 (schemas 0.175.2, client 0.208.2).
- Adapter 0.15.5: tracked TCKDB c20b16a (schemas 0.174.0, client 0.206.0).
- Adapter 0.15.4: tracked TCKDB f79e7f9 (schemas 0.173.0, client 0.205.0).
- Adapter 0.15.3: tracked TCKDB 5557ed9 (schemas 0.170.0, client 0.201.0).
- Adapter 0.15.2: ORCA routes are not compared with the level; same pin as 0.15.1 (TCKDB cd84fb6).
- Adapter 0.15.1: tracked TCKDB cd84fb6 (schemas 0.161.0, client 0.189.0).
- Adapter 0.15.0: tracked TCKDB 531f823 (schemas 0.158.0, client 0.187.0).
- Adapter 0.14.3: tracked TCKDB 6a91b38 (schemas 0.156.0, client 0.186.0).
- Adapter 0.14.1: Hessian method on the same pin (TCKDB c7c8df8, schemas 0.154.0, client 0.184.0); no new pin.
- Adapter 0.14.0: rules for tckdb-schemas 0.74 to 0.134 on the same pin (TCKDB c7c8df8, schemas 0.154.0, client 0.184.0); no new pin.
- Adapter 0.13.0: tracked TCKDB c7c8df8 (schemas 0.154.0, client 0.184.0). A Hessian now carries `parser: {name, version}` (schemas 0.130) instead of `parser_version`.
- Adapter 0.10.0: tracked TCKDB 96b71b0 (schemas 0.73.0, client 0.111.0).
- Adapter 0.6.9: tracked TCKDB f22d3a8 (schemas 0.64.0, client 0.102.0).
- Adapter 0.6.8: tracked TCKDB a515fb9 (schemas 0.58.0, client 0.98.0).

## 0.15.31

The pin is TCKDB 6272b80 (tckdb-schemas 0.233.1, tckdb-client 0.306.0; the bounds are `tckdb-client>=0.306,<0.307` and
`tckdb-schemas[chem]>=0.233,<0.234`). The adapter's code needs nothing of the 0.232 and 0.233 contracts. 0.232 lists
three reaction families TCKDB defines itself (`TCKDB_1,1_H2_elimination`, `TCKDB_1,2_H2_elimination`,
`TCKDB_1,2_H_shift`). With its default family set, ARC states only the names of RMG's family directories and of its own
three hydrolysis families, and none of those changes class: the RMG names stay listed and ARC's three stay not listed. A
`1,2_H_shift` or `1,2_H2_elimination` without the prefix was a near match before and still is, so it is still left out
with `reaction_family_near_match_omitted`; only the suggested names change. 0.233 adds the advisory warnings
`output_log_cut_off` and `output_log_ends_in_failure` for an output log that does not end as its program ends a finished
run; TCKDB stores the file, and the warning is recorded in the sidecar. The adapter does not judge a log's ending
itself. No payload changes.

## 0.15.30

New warning `kinetics_not_stated`. A computed-reaction bundle for which `output.yml` states no rate (`kinetics` null or
missing, empty, or not a record) was sent, or written, without a word about it: an ARC run whose rate step failed still
ends normally. The warning names the reaction and is recorded in the sidecar with the other build warnings; the upload is
not blocked. It is not reported when the adapter withheld the rate and said so, for a partial bundle, or when the run did
not ask for rates. `compute_rates` is read from `restart.yml` and, without one, from `input.yml`. The payload does not
change.

## 0.15.29

New command `tckdb-arc-correct-output <run_folder> [--source DIR] [--document PATH] [--write]`. ARC stated the output of
the coarse optimization as `coarse_opt_input_xyz`, and the adapter sends that as the input geometry of the coarse
optimization. The command reads the input geometries of a finished run from the jobs' input files, labels the jobs with
their ARC commits as `tckdb-arc-label-commits` does, and can write both into one new document.
`docs/adapters/arc/correct-output.md` describes it.

`tckdb-arc-label-commits` now also finds a job whose log path in the document is absolute or names another folder, when the
job's folder is in the run's `calcs/`.

The payload built from a document does not change. A corrected document gives another payload, so its upload is a new
deposit.

## 0.15.28

A calculation's `workflow_tool_release` is the ARC that ran its job. Until now every calculation carried the header's
`arc_version` and `arc_git_commit`, which are those of the ARC that wrote `output.yml`: after a restart under newer
code, calculations run by the older code were filed under the newer commit. It is now read from `job_arc_releases`
(and, for screened conformers, `conformer_arc_releases` and `conformer_energy_arc_releases`), which ARC's output
schema 1.4 gained with this change. Where a job's ARC is not stated, which is so for every document written before
that, the calculation carries no `workflow_tool_release` and the new warning `calculation_arc_release_not_stated`
lists it. The bundle's release, and the ARC named on a frequency scale factor, are still the header's.

**The payload of every upload changes**, so a re-upload is a new deposit.

New command `tckdb-arc-label-commits <run_folder> [--source DIR] [--document PATH] [--write]`: it works out the ARC
commit of the jobs of a finished run from the jobs ARC's logs list and the time each job's submit script was written,
and can write a copy of the document that states them. It labels nothing when the folder lost its file times or `TZ` is
wrong. `docs/adapters/arc/label-commits.md` describes it.

## 0.15.27

New command `tckdb-arc-upgrade-output <project_directory> <output_path> [--overwrite]`: it upgrades the schema 1.3
`output.yml` of a finished ARC run to 1.4, and adds to an earlier 1.4 one the keys its writer did not emit. It is the
upgrader ARC PR #1059 held as `arc/scripts/upgrade_output_yml.py`, moved here with its tests; the sections below that name
"ARC's upgrader" mean it. It needs an importable ARC that writes output schema 1.4 and says so when there is none; the
rest of the package still needs no ARC. `docs/adapters/arc/upgrade-output.md` describes it.

Two things differ from the ARC script. ARC's schema now describes only what a run writes, so the command itself allows
what only an upgraded document states: `upgraded_from: "1.3"`, and in a document with that marker a null source beside a
stated `optical_isomers` or `external_symmetry`, a null `ts_adapter_failures` and a null `identity_reaction`. And
completing a 1.4 document drops an `upgraded_from: null`, which pre-release 1.4 writers stated and current ARC does not.

The `native_program_log_not_recorded` message names the command where it advised "ARC's 1.3 to 1.4 upgrader". That text is
in the sidecar only: no payload changes.

## 0.15.26

Three defects of the core that reach this adapter are fixed (with a review round, below) (the core's 0.5.24 changelog has the detail; the adapter's code is unchanged).
A Gaussian route written with no space after the `#` (`#B3LYP/def2tzvp`) was read as method `#B3LYP`, so the calculation was left out with
a false `level_contradicted_by_route`; it is now compared as `B3LYP`, and `#PBE1PBE/...` is read both ways (the Gaussian manual does not
say whether a blank must follow a `#P`) and contradicts a level only when neither reading agrees with it. A Gaussian level whose method is
written with its prefix (`ub3lyp`, `rob3lyp`) gets the `spin_treatment` its route states (`ub3lyp` was `restricted` for a singlet, and for a
doublet was left to ARC's rule, `spin_treatment_from_arc_rule`; `rob3lyp` on a doublet was `unrestricted` by that rule and is `restricted_open`
from the deck), and a route `rpbe`, `r2scan`, `rscan` or `rocbs-qb3` is no longer read as a prefix on `pbe`, `2scan`, `scan` or `cbs-qb3`. An integer
too large for a float in a kinetics record (`A`, `n`, `Ea`, `Tmin_k`, `Tmax_k`, `dn`, `dEa`, `dA`) is reported as a malformed number (logged,
the field left out) where it used to abort the run with `OverflowError`. These change a payload only for the inputs named: ARC's own routes
(`#P ... [u]<method>/<basis>`, with the level's method unprefixed) are read as before. Every ARC fixture and every local real ARC run, built to
payloads, sidecars and idempotency keys in each upload mode, and every payload the test suite writes, are byte-identical before and after.
A payload that does change (a prefixed level's `spin_treatment`) has a new hash and therefore a new idempotency key: TCKDB records a re-upload of
such a run as a new deposit. The changed results are listed in the core's 0.5.24 changelog: `#P UM06-2X` and `#P UwB97X-D` (any `u` method) are
`unrestricted`; a route and a level that are one method under two spellings (`cam-b3lyp`/`camb3lyp`, `pbe0`/`pbe1pbe`) state `restricted` for a
singlet; `rpbe`, `r2scan`, `rscan` and `rocbs-qb3` against the levels `pbe`, `2scan`, `scan` and `cbs-qb3` state nothing; a core option on the
route (`uccsd(t,full)`, `mp2(full)`) is read; `Stable=Opt` on a route states no restricted reference (ARC writes `stable=(rext,noopt)`, which is
unchanged); and an integer too large for a float as `A` withholds the kinetics record with `kinetics_not_sent_a_not_positive`, as an infinite `A`
does, where the other fields stay malformed numbers.

`tckdb-arc-upload` takes `--output-file PATH`: it reads that ARC output document (any schema version the adapter reads,
for example `output_completed.yml`) instead of `<project>/output/output.yml`, and `run_upload_sweep` takes an optional
`output_path` for it (ARC's in-process call is unchanged). A relative path is resolved against the working directory; a
missing file, or one that is not a supported ARC output document, is an error with exit code 2, not the skip of the default
path. Paths inside the document (logs, `restart.yml`, the Arkane files, `parser_evidence.json`) still resolve against the
project directory. No payload or sidecar records the document's name or path, so no payload changes. The command logged when
the server is not ready names the file (`--output-file <abs path>`), so re-running it reads the same document.
The pin is TCKDB 243a713 (tckdb-schemas 0.231.0, tckdb-client 0.297.0; the bounds are `tckdb-client>=0.297,<0.298` and
`tckdb-schemas[chem]>=0.231,<0.232`), and the adapter's code needs nothing of the 0.220, 0.221, 0.223, 0.226, 0.229, 0.230 and 0.231 contracts. The 0.220 contract adds the
optional calculation field `output_log_absence` and the refusal `calculation_output_log_contradiction` for it beside an `output_log`
artifact; the adapter states no `output_log_absence` (whether to state it for a program that writes no log is not decided), so no
payload carries it and none can raise the refusal. The 0.221 contract ships `tckdb_schemas.method_keys`; the adapter's one method
comparison between a route and a level (`level_contradicted_by_route`, in the core's `route_level`) now reads it, so a route
`rpbe/...` is no longer one method with a level `pbe`: a Gaussian route and the level's method are one method when
their spellings fold to one or TCKDB's comparison keys, folded the same way, intersect, or when the route's `u`, `ro` or `r` is only in doubt
(the method is in no table of TCKDB's: ARC writes an open-shell route as `u` plus the level's method, so `upw6b95d3` against
`pw6b95d3`, `udsdpbep86`, `uohse2pbe` and the like are not contradictions, as before). The pairs that change: a route `rpbe`, `rscan`, `r2scan` or
`rocbs-qb3` against a level `pbe`, `scan`, `2scan` or `cbs-qb3`, which were accepted as a prefix, are now reported; a route `pbe1pbe` against a
level `pbe0`, a route with a core option or an RI form against the plain method, and a route prefix against a level that carries the prefix,
which were reported, are no longer. No other pair changes, over every method of TCKDB's table with each prefix, with and without hyphens. Every ARC fixture, built to payloads, sidecars and idempotency keys in each upload mode, is
byte-identical before and after, and the test suite's payloads are too, so no payload changes. The two corrections of 0.221 (`ROCBS-QB3`
against `CBS-QB3`, refitted dispersion functionals against their base) change nothing the adapter sends: it compares levels by TCKDB's
level identity (`method_identity_key` and the level hash, both unchanged and compared with TCKDB's own code by the suite), not by these keys.
The 0.223 contract adds `pyscf` to `tckdb_schemas.ess_software_detection.SoftwareName` (the program detector now returns it for a log whose own line is `PySCF version X.Y.Z`) and to the `software` and `observed_software` values of the deposit warnings; no schema, refusal code or warning code changed, and 0.222 was never released. The adapter imports none of them (it decides whether TCKDB takes a log as an `output_log` from
`tckdb_schemas.output_log_signature`, unchanged, which has recognised the PySCF banner since 0.216). Every ARC fixture, built to payloads, sidecars and idempotency keys
in each upload mode, is byte-identical on 0.221 and on 0.223, and again on 0.223 and on 0.231, so no payload changes.
The 0.226 contract changes the contract text only (repeated table text is printed once; nothing it lists is dropped). The 0.229 contract exports from `tckdb_schemas.chemistry` the rotor-bond and delocalised-scan helpers (`structural_rotor_bonds`, `resonance_multiple_bonds`, `geometry_atom_map`, `delocalised_pivots`), the 0.230 one adds `tckdb_schemas.symmetry_number` (the advisory warning `statmech_external_symmetry_disagrees_with_output_log`, never a refusal; `OUTPUT_LOG_NOT_READ` gains `point_group`), and the 0.231 one isolates a conformer whose primary `opt` states `constraints` in a conformer group of its own and skips the species-minimum imaginary-mode rule for a `freq` on it (new in `tckdb_schemas.bundle_source_rules`: `is_constrained_primary`, `anchored_calculations_by_conformer_key`, `minimum_rule_exempt_conformer_keys`, `minimum_rule_exempt_calculation_keys`); no schema shape, refusal code or warning code changed in any of them. The adapter adopts none of the 0.229 helpers: it still counts the delocalised scans from ARC's per-entry `delocalised` mark, and whether it should count them with TCKDB's rule is not decided. Where an ARC fixture states a mark and a geometry the two counts agree (a document with no mark passes its used rotors alone, as scans of their own), so the `thermodynamic_target` of no fixture species would change. The 0.230 check needs an `output_log` of Gaussian or Q-Chem: no ARC fixture ships such a log, so none attaches one and TCKDB has nothing to compare; the statmech `external_symmetry` and `point_group` the fixtures state agree with each other wherever both are stated and the group is a finite one TCKDB tabulates.
A document ARC's upgrader wrote (schema 1.4, `upgraded_from: "1.3"`) keeps the `parser_evidence` descriptor of the 1.3 run,
whose sidecar states `output_schema_version` 1.3: the evidence is now accepted when the sidecar states the document's version
or its `upgraded_from`, with the `document_id` still binding sidecar to document (before, the Hessians and the IRC result of
such a document were dropped as a version mismatch).

Tracks TCKDB 0827264 (tckdb-schemas 0.219.0, tckdb-client 0.283.0). Requires `tckdb-adapters-core>=0.5.24,<0.6`.
The 0.219 contract (the optional `barrierless` block of a computed-reaction kinetics fit, the `reaction_path_point` and
`reaction_path_scan` kinetics source roles, the `RateTreatment` names on a network channel treatment) is additive and
changes no payload of this adapter: it sends no `barrierless` block, no path-point link and no channel treatment, and the
new fields on a kinetics source link default to absent. The barrierless upload is not part of this release.
The 0.216 contract ships `tckdb_schemas.output_log_signature`: TCKDB refuses an `output_log` whose first 4096 bytes carry no
program banner it knows (`output_log_signature_unrecognized`), and recognises PySCF (`PySCF version`; 0.218 adds TeraChem,
`TeraChem v`); a stored PySCF or TeraChem log earns the server's `output_log_not_fully_read` (no reader reads it). Every `output_log` the adapter would send is now checked with
that function (imported, never copied; `TCKDBUploaderBase._screen_output_log`) before it is planned or inlined, whatever the
program. A file TCKDB would refuse (a log cut before its banner, a traceback written before PySCF printed one, a PySCF log
that opens with a dumped script longer than the window, a text file named `.log`) is sent as an `ancillary` artifact under
its name with `.txt` appended (`pyscf.log` -> `pyscf.log.txt`; the `ancillary` kind does not take `.log`), content unchanged,
posted after the bundle and never inline, and the calculation gets no `output_log` from it; the new sidecar finding
`output_log_signature_unrecognized` names the `program` the calculation is sent as, the file and the action. It is a core code
(the gate lives in `tckdb_core`). This changes the artifacts (kind and filename, so the artifact idempotency key) of a
calculation whose log TCKDB does not recognise, and only of those: every recognised log, of every program, is sent as before.
A freq calculation with an unrecognised log leaves the inline bundle (its log is posted after the bundle as `ancillary`), which
changes the bundle payload and so its idempotency key; before, TCKDB refused such a bundle whole, now it deposits. TeraChem
is recognised since TCKDB 0.218 (`OUTPUT_LOG_SIGNATURES["terachem"]` is `b"TeraChem v"`), so a TeraChem log is sent as an
`output_log` like any other program's (a freq calculation's inline in the bundle), with no
`output_log_signature_unrecognized` finding; the 0.217 contract (`tckdb_schemas.selection_ordering`, stored selection orderings)
changes nothing a producer sends. A TeraChem log's fixture (`tests/fixtures/terachem/output.out`, sanitised) is recognised by the
shipped function. Programs whose jobs ARC hands over
in an `output.yml` and that write no native log (ASE, TorchANI) have no log to check.
A conformer-mode upload copies the finding `output_log_signature_unrecognized` of a diverted log from the artifact's sidecar into
the conformer upload's own sidecar, and the finding names the calculation's role (`calculation.freq.artifacts`). The artifact sidecars
of one calculation's ancillary files are now one per file (see the core changelog), so a diverted log and the hand-over `output.yml`
no longer overwrite each other's.
A traceback-only `pyscf.log` is the case the server's own change note names. The `pyscf.log` of a recognised PySCF job is
`output_log` again, sent like any other program's: a freq calculation's travels inline in the bundle (TCKDB checks it at
deposit), the others are posted after it. This reverses the rule below that a native log is always posted (TCKDB did not
recognise a PySCF log before 0.216), and changes the bundle, and so its payload hash and idempotency key, of every PySCF
freq calculation.
The 0.214 contract adds `kinetics_sum_warnings` (the sum warnings the server stores with a kinetics record); this adapter
sends no sum and uses none of it. The 0.214.1 contract makes TCKDB compare a declared `spin_treatment` with the SCF
reference of a Molpro coupled-cluster deck whose SCF step is `hf`/`rhf` or absent (`restricted` for a singlet,
`restricted_open` above it; `level_of_theory_disagrees_with_artifact`, `component: spin_treatment`). The adapter never
draws it: for a deck with an `hf`/`rhf` card it states exactly that value (`tckdb_core.deck_spin`), for one with no SCF
card it states none (nothing is declared, so nothing is compared), and for a `uhf` card, which TCKDB cannot determine
and does not compare, it states `unrestricted`; Molpro takes nothing from `scf_reference` or from ARC's multiplicity
rule. Tests pin each case (`test_deck_spin.py`, `test_spin_treatment.py`). The 0.215 contract ships the species identity
key and the SMILES reading (`tckdb_schemas.chemistry`); this adapter computes neither (the thermodynamic target reads the
SMILES through `thermo_target_from_structure`, as before). No payload changes.
The 0.213 contract ships the sum checks of a kinetics record (`kinetics_sum_groups`, `ea_to_kj_mol`, `kinetics_sum_refusal`);
this adapter sends one rate per record and never a sum of terms, so it uses none of them and holds no replica of them (its
A check is `arrhenius_a_refusal`, as before). The 0.212.1 contract stores a program under its one canonical spelling (`Q-Chem`
for `qchem`, `QChem` or `q-chem`), a server-side rewrite that changes no payload built here. No payload changes.
The 0.207 contract changes no payload this adapter builds. The adapter reads nothing from TCKDB, so the reference-tier
wall (a record that no calculation with an output log backs is left out of TCKDB's default reads and cannot be approved)
touches it only through the logs it attaches: a log is attached by the path ARC records and the extension TCKDB
accepts, whatever the program, so a Q-Chem log (which TCKDB now reads in full) goes up like an ORCA, Gaussian or Molpro
log; with `artifacts: {upload: false}`, a log ARC does not record or a file that is not on disk, the record is reference
tier (see "Calculation logs" below). The live gate reads
a thermo or kinetics record back with `include_reference=true`. A SMILES in `output.yml` is the one RMG writes, which
has no dative bond, so `species_smiles_dative_acceptor_hydrogens` and `species_smiles_hydrogen_dative_donor` cannot arise;
the adapter sends no network record, so none of the `network_table_*` refusals can; and no rights matching of its
own existed for the `CC-BY-4.0` attestation to change.
The 0.209 contract (`EnergyTransferIn` fields) and the server-side work of 0.210 (Q-Chem log binding and Hessian
reading) change no payload (the `program_key` fold of a software banner changes one: see the Q-Chem item below); TCKDB's kinetics source-geometry rubric credits a
species-owned energy source only when it is an opt or reaches one through `freq_on` or `single_point_on`, which every
reactant and product single point this adapter sends does (a monatomic's own single point is a single-atom source, which
the rubric leaves out; `tests/test_reaction_bundle_source_links.py` pins it). TCKDB #1145 (in this pin)
judges the sources of a thermo, statmech or transport record the same way; the payload already meets it: every freq and sp this adapter links from a species' thermo or statmech block
has its `freq_on` or `single_point_on` edge to the species' own opt in the two bundle routes, and the conformer route
(which has no `depends_on`) sends the opt as its primary calculation, from which TCKDB infers the edges
(`tests/test_species_record_source_edges.py`); no payload changes for it. The 0.210 contract's new refusal is the
kinetics item below. The 0.211 sum checks (`kinetics_arrhenius_sum_not_positive`, `kinetics_arrhenius_sum_units_differ` and two stored warnings) judge a DUPLICATE set or the PLOG entries at one pressure; this adapter sends one modified-Arrhenius expression per kinetics record, so they cannot arise. The 0.211.2 refusal `kinetics_additive_component_needs_group` concerns a standalone kinetics upload that states a determination with `representation_role` `additive_component`; this adapter states `complete`, so it cannot arise. The 0.212 model kind `multi_plog` (a sum of PLOG tables, with `plog_terms`) is one this adapter never builds: an ARC fit is one modified-Arrhenius expression, so no payload changes. TCKDB 0.211 stores a Hessian whose frame is a rigid rotation of its geometry's, rotated into that frame, with the warning `hessian_frame_aligned_to_input_geometry` (it used to leave it unstored with `hessian_not_stored_geometry_mismatch`): a server-side outcome that changes no request. TCKDB from df7b28e4 replays a resend that changes only an artifact's transport form, for a key it
stored itself (see the zstd item).
A payload changes where one of the items below applies to it: it declares `spin_treatment` on every calculation it
uploads, not only on freq and sp (see the spin item below), it carries no kinetics block for a fit whose A is not a
finite number above zero, a calculation's `software_release.version` is the Q-Chem banner ARC recorded, it carries a kinetics block whose one-electron
Hartree-Fock link leaves out an RI approximation the others state (the block declares its `energy_level_of_theory`),
a reaction bundle whose transition state records a statmech (the transition state gains a `statmech` block),
a reaction block (no `reversible`, the
family fields), a kinetics block (`reversible`), a thermo block (`thermodynamic_target`, and none for a species
with no usable SMILES), a Molpro `mrci`,
`mrci-f12` or `ccsd(t)-f12` single point (the declared method) or a calculation at a Hartree-Fock or density-functional
level whose deck states a PNO truncation (the level carries no `pno_truncation`). Such a payload has a new hash, so a re-upload of an
earlier run of it is a new deposit. A conformer-route payload (it has no thermo slot) without such a single point is
unchanged, and so is a computed-species payload with neither a thermo block nor such a single point.

Payload changes:

- `spin_treatment` on every calculation. The level of theory of every calculation the adapter uploads (opt, coarse opt,
  freq, sp, rotor scans, IRC, path searches, screened conformer opts and energies, the transition state's own) declares
  `spin_treatment`, not only freq and sp. TCKDB stores it as declared and a missing value is another level row, so one
  ARC job's opt (no value) and freq (`unrestricted`) were two level rows (seen for a doublet in a Q-Chem run). It is the SCF
  reference the method was built on, as TCKDB defines it. The source, in order: the job's own recorded deck (output 1.3
  or later; chosen as for the typed qualifiers, never copied from another job; read by the core's `tckdb_core.deck_spin`
  per program), `scf_reference` for the record's own freq and sp (a deck and `scf_reference` that differ send none,
  `spin_treatment_conflicting`; not read for Molpro), then ARC's own rule for a multiplicity above 1, `unrestricted`, as
  the fifth documented exception (`spin_treatment_from_arc_rule`). The rule is applied only to the programs whose ARC
  writer composes an open-shell job unrestricted: Gaussian, Q-Chem, ORCA (NEB included), TeraChem and PySCF (UKS). CFOUR,
  Molpro and any other program get no rule, and nothing at a force-field, composite or semi-empirical level, for a
  singlet with no statement or for an unknown method type. A restricted reference stated for an open shell is not sent
  (`spin_treatment_restricted_on_open_shell`). A calculation that states nothing for a reason worth knowing is reported
  as `spin_treatment_not_stated` (a Molpro or CFOUR open-shell job whose deck states no reference or whose output has
  no deck; a Molpro `casscf`, `mrci`, `mrci-f12`, `rs2`, `caspt2` or `nevpt2` deck, density-fitted or not, built on a CASSCF
  reference). PySCF jobs, which ARC records as program `yaml`, get the rule through the header level's `software`.
  **Molpro open-shell single points move from `unrestricted` to `restricted_open`** (or to nothing): the earlier
  reading took ARC's `scf_reference` `unrestricted` as the reference, but it only says ARC chose the open-shell
  command (`{hf; wf,spin=2S}`, then `uccsd(t)`, `rccsd(t)` or `rmp2` on that ROHF reference). A Molpro deck's `hf`, `rhf`,
  `rohf` or `ks` is `restricted_open` above multiplicity 1 and `restricted` for a singlet (a `df-` or `ldf-` prefix is
  dropped first), `uhf` and `uks` are `unrestricted` (also after an `hf` card), `ump2` after `hf` on an open shell is not
  stated (the manual is ambiguous), and a Molpro single point with no deck (output before 1.3) states none. `scf_reference` is read for the
  record's own freq and sp only (a screened conformer's single point no longer inherits it). The kinetics
  `energy_level_of_theory` logic is unchanged; it sees a spin on more links, so a reaction whose open-shell links now
  state one reference declares it on the block, and a link whose spin is not stated (a Molpro single point) adds none.
  This changes the payload of every record with an open-shell calculation, of a singlet whose deck states a reference, and
  of every Molpro open-shell single point (new hash, new idempotency key; TCKDB records a re-upload as a new
  deposit). Details: `docs/contract/ARC_MAPPING.md`, "Levels of theory" and "Exceptions to rules 1 and 3".
- Transition-state statmech. The reaction bundle's transition state carries a `statmech` block
  (`BundleTransitionStateIn.statmech`, tckdb-schemas 0.64, in the 0.211 pin; TCKDB stores it as the saddle point's own statmech and answers
  `transition_state_statmech_id`, which was null before). It is built by the species statmech builder from the TS
  record's `statmech`, so the species rules apply: the treatment is `arkane_treatment` (output 1.3), the rigid-rotor
  kind, symmetries, point group and linearity are sent as ARC states them, torsions are ARC's (with its rejected
  rotors as `invalidated_reason`), and the declared `energy_level_of_theory` is the level of the linked energy
  calculation. `source_calculations` are the TS's own `ts_opt`, `ts_freq` and `ts_sp`, and a torsion's scan is the TS's own
  `ts_<scan key>` calculation (never a species'). The block has no field for a frequency list or for E0: the
  saddle point's frequencies still reach TCKDB through the TS freq calculation, which the block cites. A TS record with
  no `statmech`, one that is not a mapping or is empty, or one the adapter takes no field from is sent without the
  block, with the new code `ts_statmech_not_sent` (field `transition_state.statmech`); the TS and the rest of
  the reaction are sent as before. The standalone transition-state request has no statmech field and is unchanged.
  This changes the payload of every reaction bundle whose TS records a statmech (new hash, new idempotency key; TCKDB
  records a re-upload as a new deposit). A species whose recorded `statmech` is not a mapping no longer
  raises while its frequency calculation is built: it is read as absent and reported with the new code
  `statmech_record_not_read` (so it is built without its symmetry, treatment, torsions and frequency list). Details: `docs/contract/ARC_MAPPING.md`, "Transition-state statmech".
- A Q-Chem calculation's `software_release.version` is the bare version. ARC records Q-Chem's banner (`Q-Chem 6.1`) and
  the adapter splits it with the shared `SoftwareReleaseRef` rule, which from tckdb-schemas 0.210.5 reads `Q-Chem`,
  `QChem`, `Q_Chem` and `qchem` as one program: a Q-Chem banner is sent as `{name: qchem, version: "6.1"}` and raises no
  `software_release_name_looks_wrong`. A banner that names another program is sent whole. A Q-Chem payload therefore has a
  different hash, and so a different idempotency key, from one built from a tckdb-schemas before 0.210.5, and TCKDB records
  a re-upload of an earlier run as a new deposit.
- A kinetics fit whose A is zero, negative or not finite is not sent (TCKDB 0.210 refuses a lone Arrhenius expression
  with 422 `kinetics_arrhenius_a_not_positive`). The adapter asks tckdb-schemas' `arrhenius_a_refusal` about the A ARC
  states (also when `a` is omitted for a missing unit or an unusable `T0_k`), withholds the whole kinetics record and reports the new code
  `kinetics_not_sent_a_not_positive`, with the server's code and its `field`, `a`, `expression` and `reason` in the
  context. The reaction's other records are sent as before; a fit with a finite positive A is unchanged. Details:
  `docs/contract/ARC_MAPPING.md`, "Kinetics".
- Logs travel as zstd frames (TCKDB 0.208). Each log sent, inline in a bundle (a `freq` calculation's) or posted to its
  calculation afterwards, is one zstd frame of the file: `content_encoding: "zstd"`, `content_base64` the frame, and
  `sha256` and `bytes` the raw file's (TCKDB stores and serves the raw file, and finds it by the raw digest).
  `tckdb.artifacts.content_encoding` is `zstd` by default; `identity` sends the files as they were. The config key is
  validated when the `tckdb` block is read (any other value raises `ValueError`). `max_size_mb` is the size of the raw
  file, so a file over it is skipped whatever it compresses to. Keys are over the raw content, not the transport form: a
  bundle's key hashes its payload with every inline file reduced to its kind, name, raw sha256 and raw size, and a posted
  batch's key (`<namespace>:<project>:<species>:artifact:<calc ref>-<plan digest>:artifact-batch`) is over the same raw
  facts, so neither depends on the encoding, the level or the `zstandard` release. A rerun that changes only the encoding
  is a replay on TCKDB from df7b28e4, which hashes each attached file as its raw content; a server that hashes the body as
  sent (an older one) answers 409 `idempotency_conflict`, keeps the earlier upload and stores nothing from the rerun. A
  current server has no fallback for a key an older one stored: any keyed request that carries a file (a bundle with an
  inline log as much as a post to a calculation's artifacts) stored before df7b28e4 answers 409 to every retry under that
  key, even a byte-identical one, until the key expires after 30 days, so a rerun does not replay it and only a new key
  (a new deposit) avoids the wait. A 409 is the core's `upload_idempotency_conflict` finding in the
  sidecar (with `server_error_code`; for a posted log it replaces `artifact_not_attached`). It states no single cause: with
  a file in the request the other body is an earlier run's other encoding or frame (older server), this request's own other
  attempt after a client timeout, or the key was stored before df7b28e4; with no file only the second. Run the upload again (with the earlier `artifacts.content_encoding` if you
  changed it): it replays the stored response (not for a key stored before df7b28e4) and, for a bundle, posts the logs this run did not. Bundle
  keys change with this release (a bundle with an inline freq log hashed the file's base64 text before). The payload file
  in `tckdb_payloads/` holds the frames that were posted, and a retry within a run resends them byte for byte; the batches
  posted after a bundle are built and compressed again on every run (the frame is the client's own, so the same file
  gives the same bytes for a given client and `zstandard` build). Details: `docs/contract/ARC_MAPPING.md`, "Artifacts".
- Calculation logs. The default upload includes them: `artifacts.upload` is true when the `tckdb` block has no
  `artifacts` key and when its `artifacts` block omits `upload`, and only an explicit `upload: false` turns it off. The
  other defaults stay (`kinds: [output_log]`, `max_size_mb: 50`, under TCKDB's 64 MiB per-artifact cap). A record
  whose calculations carry no output log is reference tier at TCKDB (its default reads leave it out and it cannot be
  approved), so a run uploaded with the defaults sends its logs. In `computed_species` and `computed_reaction` mode
  the output log of each `freq` calculation (species and transition state) is part of the bundle, and every other log is
  posted to `/calculations/{calculation_ref}/artifacts` after the bundle is accepted, by the `calc_` ref the response
  returns, one request per calculation (a reaction bundle of 17 recorded ARC projects holds up to 75 MB of logs and would
  be 100 MB in one request, the limit of TCKDB's upload routes behind its proxy; its freq logs are at most 0.28 MB each).
  A freq log travels inline because TCKDB's Hessian-method check ranks an inline log first and refuses a contradiction
  with the recorded `freq.hessian_method` (422 `hessian_method_contradicts_input_deck`), while a log attached later only
  warns. The bundle payload therefore holds the freq logs and no other log, and its payload hash and idempotency key
  depend on the freq logs' bytes: a bundle with freq logs has a different key from one without, so TCKDB records its
  re-upload as a new deposit; the posted logs do not enter the key. An `input` deck (opt-in kind) stays inline in the
  bundle, under the same check. The size cap and the missing-file finding apply to an inline freq log as to a posted one. A
  `conformer` run posts the logs after the upload as before; a `computed_ts` payload carries none. The top-level
  `upload: false` (and `tckdb-arc-upload --offline`) still sends nothing, and an offline sweep prints no artifact line.
  Reports: a log that is named but not on disk, or over `max_size_mb`, is skipped and reported (a warning log and the
  sidecar finding `artifact_file_missing` or `artifact_over_size_cap`, core 0.5.24); a log whose post fails or is refused
  (409 on a calculation already approved, 403 on one the caller does not own, a response with no ref) is the sidecar
  finding `artifact_not_attached` (core 0.5.24), is counted `failed` in the sweep's `artifacts:` line and is listed on
  an `artifact not attached:` line, followed by a line saying the records citing those calculations stay reference
  tier until the logs are attached and what a re-run does: it retries a log only within TCKDB's 30-day idempotency
  window and only when the failure was not a refusal (a 409 on an approved calculation and a 403 are permanent), and the
  finding carries the `calculation_ref` so the log can be attached by it. A local error while posting one calculation's
  files is the same finding, in both modes, and the others are still posted. A calculation that thermo, statmech or kinetics cite for an energy or frequency role
  (`sp`, `composite`, `freq`, `ts_energy`, `reactant_energy`, `product_energy`) and for which ARC records no log is
  reported with the new code `required_role_log_not_recorded`; nothing is attached that ARC did not record, and a
  calculation cited for no such role (opt, scan, IRC, coarse opt, path search, alternative) is not reported. A
  standalone transition state (`computed_ts`) cannot carry logs and cannot be given any afterwards
  (`/uploads/transition-states` has no artifact slot and returns no calculation refs), so a kinetics record that
  cites those calculations cannot reach the basis `calculations_with_outputs`: while `artifacts.upload` is on each
  request's sidecar gets the new code `ts_artifacts_not_uploaded` and one log line per adapter says so, and that
  `computed_reaction` mode uploads the TS with its logs and the kinetics; an explicit `upload: false` stays quiet.
- Reversibility. No reaction block carries `reversible` any more (computed-reaction bundle and standalone
  transition state); `direction: forward` stays. A kinetics block carries `reversible: true` when the
  project's Arkane kinetics `output.py` (`calcs/statmech/kinetics/output.py`) reports a reverse rate for the
  reaction (`tckdb_arc.arkane_kinetics`). `output.yml` names the file nowhere, so it is looked for under the project
  directory. The file is read only for a fit that carries ARC's Arkane `tunneling` stamp. A reaction with no
  such fit, a run with no such file, a fit without the stamp, and a reaction `output.yml` states one-way are sent
  without it. The reverse rate is not uploaded. New codes `kinetics_reversible_read_from_arkane_output` and
  `kinetics_reversible_not_stated`.
- Thermodynamic target. A thermo block carries `thermodynamic_target`, decided by TCKDB's own function,
  `tckdb_schemas.chemistry.thermo_target_from_structure` (tckdb-schemas 0.198), not by a rule of the adapter. It gets
  the species' SMILES as `output.yml` records it and, where the document states them, `RotorFacts`:
  `rotors_used` is the largest of the `statmech.torsions` entries whose `treatment` is in TCKDB's `ROTOR_TREATMENTS`,
  `statmech.arkane_rotors_applied`, and 1 for an `rrho_1d`, `rrho_nd` or `rrho_1d_nd` `arkane_treatment` (read from 1.3
  on; a 1.3 or later torsion's `treatment` is null when Arkane used a multi-dimensional rotor, so the two Arkane keys
  state that use). A document before 1.3 states no Arkane keys, and its torsion `treatment` is a label ARC puts on
  every rotor whose scan succeeded, not only those Arkane applied; it is read as use all the same, as TCKDB's own
  script reads it, but only when a freq Hessian was found (without one the statmech block sends no treatment kind,
  because Arkane ignores every rotor without a force-constant matrix, so the label is not read). The reading is
  recorded in the sidecar's `rotor_facts_note` and by one sentence in the thermo `note`, so the payload hash of such a
  thermo block changes. `rotor_scans` is the succeeded scans, `internal_rotors.succeeded`: TCKDB's rule (tckdb-schemas
  0.200) counts only the succeeded rotor scans a deposit carries for the species, so a failed scan is not counted and
  a `not_run` rotor was never scanned; `delocalised_scans` is the number of those succeeded scans whose per-entry
  `delocalised` mark is true, read from `statmech.torsions` alone (output 1.4, ARC PR 1059: the rotors whose pivot
  bond is a multiple bond in some resonance structure, such as the C-C bond of the allyl radical);
  `rejected_torsions` and its marks are not read. A species whose scans all failed passes 0 scans, and the structure
  says whether a rotor exists. The function's order
  is a used rotor (`equilibrium_ensemble`), then a scan on a bond that is not delocalised (`single_conformer`, naming
  the species' conformer), then the structure (rotors over resonance forms, then a ring). Facts are passed only for a
  1.4 document whose `searched` is true; with scans not run (`succeeded`, `failed` and `not_run` null) 0 scans are
  passed; when the delocalised scans cannot be counted (an ion, a missing mark) no scan count is passed and a used
  rotor is passed alone; when rotors were scanned and nothing states whether Arkane used them (no torsion
  treatment, `arkane_rotors_applied` or `arkane_treatment`) no rotor use is passed, because 0 would state a fact
  the source does not, and the structure decides. `thermo_target_not_decidable` has two causes, handled differently.
  A species with no SMILES, or one RDKit cannot read, has TCKDB's function nothing to read: its thermo block is
  sent without `thermodynamic_target` (no default, no note), TCKDB records `thermo_target_not_stated` and holds the
  record back from approval, and the warning says the target is left out (its sidecar entry has `action:
  thermodynamic_target_omitted`). The thermo payload of such a species therefore differs from one that carries a
  target, and so does the idempotency key built from it. Counts or use statements that contradict each other (a
  `delocalised` negative, not an integer or above `identified`; `succeeded`, `failed` and `not_run` partly null;
  their sum not `identified`; more used rotors than succeeded scans; a rotor treatment beside
  `arkane_rotors_applied` 0 or `rrho`) refuse the species, whatever its SMILES: the species is not uploaded, and a
  computed-reaction bundle fails when one participant is refused. `thermo_target_declared` records the kind, TCKDB's branch, the source
  (`producer_facts` or `structure`) and every fact passed, or why none was. When the source is `structure` the thermo
  `note` gets one sentence saying the target was decided by TCKDB's function from the SMILES (the thermo `note` of
  such a payload changes, so its hash does, as every thermo payload's already does for the target). This replaces the
  adapter's own rule, which read `is_cyclic` (no longer read), `internal_rotors`, `arkane_rotors_applied` and
  `arkane_treatment` (all still read, as above), and so changes thermo payloads: a species of a document older than
  1.4, or whose rotors ARC states no counts for, now gets a target from its pre-1.3 torsion label or its structure
  where it was refused, and `hindered_rotor_dos` counts as a used rotor. `tckdb-arc` now needs RDKit, through `tckdb-schemas[chem]`; importing the package still loads none, and
  a species with no thermo block loads none either (the function is imported when a species with thermo is decided).
  New code `thermo_target_declared` (the branch, source and facts) and `thermo_target_not_decidable`. The mapping is in
  `docs/contract/ARC_MAPPING.md`, "Thermodynamic target".
- Reaction family. A family on TCKDB's list is sent alone, as the listed name (a spelling variant such as
  `h abstraction` goes as `H_Abstraction`, and an alias TCKDB maps, `Surface_Proton_Reduction_Beta`, as
  `Surface_Proton_Electron_Reduction_Beta`). A name that is not listed but for which TCKDB's suggestion function
  returns names (a near match, the criterion of `reaction_family_near_match`) sends no `reaction_family`, no
  source note and no `reaction_family_not_listed`; the rest of the reaction is uploaded and the new code
  `reaction_family_near_match_omitted` reports the reaction, the name and the suggestions. Only a name near no
  listed name is sent with `reaction_family_not_listed: true` and a source note saying it is `reactions[].family` of
  `output.yml`, reported as `reaction_family_not_listed`. A listed name no longer carries the source note
  `ARC-reported family`.
- Molpro single points. The sp calculation is declared at the method ARC states for its energy. A Molpro record's
  `sp_energy_method_taken` (output.yml 1.4: `ccsd(t)-f12a`, `ccsd(t)-f12b`, `mrci+q` or `mrci`, written by ARC from the
  code path that picked `sp_energy_hartree`) is declared as stated where it fits the recorded method
  (`ccsd(t)-f12a` or `ccsd(t)-f12b` for a recorded `ccsd(t)-f12`, `mrci+q` or `mrci` for a recorded `mrci`); the log and
  the basis are not consulted, a stated `mrci` stays `mrci` whatever the log shows, and the rename is reported as
  `molpro_method_declared_as_taken` with the reason `stated_by_output_yml`. A value that is none of the four, or
  contradicts the recorded method, is not sent: the recorded method is kept and `molpro_method_not_confirmed` names
  the reason; for a recorded method the adapter declares no refinement of (`uccsd(t)-f12`, `casscf_mrci`, ...) the
  message says so and keeps the method. In a 1.4 or later document, nothing stated for the energy (a null key, no key in the record, a screened
  conformer's single point, a monoatomic's energy taken from `opt_final_energy_hartree`) states no method: a
  `ccsd(t)-f12` single point keeps its recorded method and is reported as `molpro_method_not_confirmed` (TCKDB takes the
  F12 convention from the basis), and an `mrci` or `mrci-f12` one is read against the log as below. The key is read
  for the record's own sp calculation only (species and transition state), when the energy the calculation carries is
  `sp_energy_hartree`. TCKDB checks the energy against the F12a or F12b line the
  declared method names (it reads the F12a energy of a log for `ccsd(t)-f12a`, the F12b energy for `ccsd(t)-f12b`).
  In a document of schema below 1.4, `ccsd(t)-f12b` is declared for every `ccsd(t)-f12` single point (the ARC parser
  that wrote such output ends on the F12b energy whatever the basis: it scans from the end and reaches the summary line
  `CCSD(T)-F12/<basis> energy=` first, which Molpro fills with it), and `mrci+q` or `mrci-f12+q` is declared for an
  `mrci` or `mrci-f12` one (in any document where nothing is stated for the energy) when the single-point energy `output.yml` records equals the Davidson
  (relaxed reference) line of the log ARC exports for it and not its plain MRCI line (the deck's request for
  `E_mrci_Davidson=energd` does not say which energy ARC took; an energy equal to the plain line, or to both, keeps
  `mrci`; with no log, an unreadable log, no recorded energy or no matching line the recorded method is kept and
  `molpro_method_not_confirmed` names the calculation and the reason; for `mrci-f12` the plain value ARC records is the
  first column of the log's summary table, the energy without the singles correction, which equals no line compared,
  so a plain `mrci-f12` is always reported, never confirmed). The thermo and kinetics energy levels declared from the
  sp follow; a reaction whose links differ (one species at `ccsd(t)-f12a`, the transition state at the recorded method)
  gets no kinetics energy level and `kinetics_energy_level_refinement_differs`. The payload of a Molpro `ccsd(t)-f12`,
  `mrci` or `mrci-f12` single point carries the declared method, so the payload hash and idempotency key of a run with
  such a single point change. The inferred rename is reported on every output version and for a kept
  screened-conformer single point as `molpro_method_declared_as_taken`. New codes
  `molpro_method_declared_as_taken`, `molpro_method_not_confirmed` and `kinetics_energy_level_refinement_differs` (a
  kinetics block left without an energy level because its links are at a method and its refinement, `mrci` and `mrci+q`;
  the core reported such a refinement-only difference as `kinetics_energy_level_qualifiers_differ`, and did not report
  a link the reference level refines at all).
  TCKDB (tckdb-schemas 0.195) reads `mrci+q` and `mrci-f12+q` as the Davidson levels `mrci+davidson` and
  `mrci-f12+davidson`, one level with every other spelling of the method; the payload is unchanged.
- Output logs. An IRC calculation carries each IRC log of the transition state as an `output_log`.
- Output schema 1.4 is accepted by the sweep. A 1.4 document gets every reading a 1.3 one gets (the version
  checks compare numerically), and `internal_rotors` is read from 1.4 documents only (`is_cyclic` is not read).
- Level qualifiers. A level whose method is Hartree-Fock (`hf`, `uhf`, `rhf`, `rohf`, with or without a dispersion
  suffix) or a density functional (family `dft` on TCKDB's table) states no `pno_truncation`, whatever its job's deck
  says: ORCA ignores `TightPNO` there, because there is no PNO-truncated correlation step. ARC passes a level's `args`
  to every job at that level, so the deck of an H atom's Hartree-Fock job can carry `tightpno rijcosx`; its level is
  sent with `ri_approximation: rijcosx` alone. `ri_approximation`, the other qualifiers and the bases are stated as
  the deck states them, and a level at any other method (a DLPNO level, MP2, a composite or an unclassified name, a
  double hybrid TCKDB does not classify) states the `pno_truncation` its deck states. The token that was read and not
  stated is reported as the new code `level_qualifiers_not_applicable`, which names the calculation, the field and the
  value. The rule is `tckdb_core.deck_qualifiers.stateable_qualifiers` (core 0.5.24). It decides the level of every
  calculation at a Hartree-Fock or density-functional level whose deck states a PNO truncation, so the payload hash,
  and the idempotency key with it, of a payload that holds such a calculation is the hash of a level without
  `pno_truncation`; TCKDB records a re-upload of an earlier run of it as a new deposit. A payload with no such
  calculation is not affected. The one-electron Hartree-Fock acceptance ignores `pno_truncation` on the
  Hartree-Fock side, so it does not depend on the rule.
- One-electron Hartree-Fock text. The warning `one_electron_hf_substitution` (kinetics and thermo) says that every
  correlation term vanishes for one electron, so HF with exact integrals equals the correlated energy in the same
  orbital basis; that for an F12 level this HF energy lacks the F12 CABS singles correction, which is small (about
  0.05 mEh for H in cc-pVTZ-F12, an example for that basis and not a bound); and, when the HF level states an
  `ri_approximation`, that a density-fitting or chain-of-spheres approximation leaves a nonzero two-electron
  (self-interaction) energy for one electron, so the HF energy is not the exact one-electron energy (about 0.7 mEh
  for H with RIJCOSX in cc-pVTZ-F12). The basis of those figures is an ORCA log of the H atom at
  `uHF hf cc-pvtz-f12 aug-cc-pvtz/c cc-pvtz-f12-cabs tightpno rijcosx defgrid3 uno tightscf`: its two-electron energy is
  -0.000718 Eh (exactly 0 for one electron) and E is -0.499243 Eh, against -0.4999456 Eh with exact integrals and the
  same basis. The warning's `ri_approximation` sentence reads the value from the substituted calculations' own levels
  (kinetics) or from the declared energy level (thermo). The message, the registry description and the context keys
  are text.
- One-electron Hartree-Fock energy with exact integrals. A one-electron participant's Hartree-Fock link may state no
  `ri_approximation` (or `none`), `aux_basis` or `cabs_basis` where the correlated level the others share states it:
  an energy computed with exact integrals uses none of them, and TCKDB 0.204 accepts that one way only (a value the
  Hartree-Fock level states must equal the declared one). A kinetics block whose H atom ran at Hartree-Fock with no RI
  token in its deck, beside participants at DLPNO-CCSD(T)-F12 with RIJCOSX, declares `energy_level_of_theory` (the
  correlated level, with its `ri_approximation`, and the open-shell spin treatment) and reports
  `one_electron_hf_substitution`.
  A thermo block applies the same one-way omission of `aux_basis` and `cabs_basis` to the comparison of its energy
  level with its atom-corrections level (ARC's levels carry no `ri_approximation`). The warning names what the
  Hartree-Fock level left out. An H atom whose HF deck states an RI approximation that the others do not, or another
  one, declares nothing, and a two-electron participant at HF is not accepted. The H atom's own level never
  takes the declared level's `ri_approximation`: it states none. This changes the payload of such a kinetics block
  (a new `energy_level_of_theory`), so the payload hash and idempotency key change; a payload without such a block is not affected.
  The rule is `tckdb_core.rules.kinetics_energy_level_assessment` (core 0.5.24).
- Error and warning text. The refusal "no level of theory available for ... calculation" and the
  `*_level_adaptive_not_attributable` warnings named "output.yml 1.3" for every document that states levels; they now
  name the document's own `schema_version` (`output.yml 1.4` for a 1.4 document, `output.yml 1.2` for a 1.2 one), or
  plain "output.yml" when it cannot be read. This changes message text only, no payload and no idempotency key.

Code tidy-ups, no payload change. The xyz text normaliser, the kcal/mol to kJ/mol factor and the packed-Hessian length
check come from `tckdb_core` (`xyz.normalize_xyz_text`, `physical_constants.KCAL_MOL_TO_KJ_MOL`,
`xyz.packed_lower_triangle_length`); the values and results are the same.

Kinetics block builders moved into the core, no payload change. The producer-agnostic parts of the kinetics block moved into
`tckdb_core.kinetics_block` (core 0.5.24): the Arrhenius and modified-Arrhenius fields (`arrhenius_fields`: the A sign rule, the
T0 bound, the Ea pair, the dEa and dA policies), the `source_calculations` links, the interpretation mark on the note,
`calculation_multiplicities` and the reused-result `tckdb_origin`. ARC keeps reading `output.yml`, the unit aliases, the Arkane
note parts, the declarations and their sentence, reversibility, tunneling and solvation, and words what the core leaves out.
Every payload, sidecar, warning and idempotency key is byte-identical (checked over the fixtures and an 80,000-record grid of
kinetics records), and so are the warning codes, their messages and the WARNING log lines, with two exceptions that are log
lines only: the DEBUG lines of the unit-alias lookup are now made before the core is called (one can appear for a record that is
refused, or in another order), and when an integer too large for a float raises `OverflowError` (as before), the unit WARNING lines
that were logged before it are no longer logged, because the findings are logged after the core returns.

PySCF provenance (output 1.4, ARC PR #1059; `tckdb_arc/native_logs.py`). ARC runs a PySCF job (and ASE and TorchANI jobs)
in its own process and writes an `output.yml` for it; the `<job>_log` fields name that hand-over file, and for PySCF it
sits beside PySCF's own `pyscf.log`. Output 1.4 states `ess_software.<job>` as `pyscf`, the banner `PySCF 2.13.1` in
`ess_versions`, the `pyscf.log` in `ess_native_logs` and, per screened conformer, in `conformer_ess_native_log`. This
changes the payload and the artifacts of the calculations below, so their payload hash and idempotency key change and
TCKDB records a re-upload as a new deposit:
- `software_release` is `{name: pyscf, version: 2.13.1}` for a 1.4 document's PySCF job (was `{name: yaml}`). A document
  before 1.4 records `yaml` and no version for a PySCF job, and is sent as it states it: no program is inferred from a
  level (an adaptive-level job's level need not name the program that ran it). ARC's own 1.3 to 1.4 upgrader rewrites
  the `yaml` to the program each job's `output.yml` names; upgrade an older document with it to deposit PySCF
  provenance. A `yaml` that ARC keeps (ASE, TorchANI) stays `yaml`.
- A `<job>_log` that is a hand-over `output.yml` (a `.yml` or `.yaml` file) goes up as an `ancillary` artifact, never as
  the `output_log`, for every program (PySCF, ASE, TorchANI and a pre-1.4 `yaml`), inline or posted. It was registered as
  the `output_log`, which TCKDB's `output_log` kind refuses a `.yml` name for: a posted one was refused when the request
  was built (`artifact_not_attached`) and an inline freq one made the bundle invalid. This changes the artifacts of
  every ASE and TorchANI calculation; the `ancillary` file is asked for by `output_log` in `artifacts.kinds`.
- The `output_log` of such a calculation is the native log ARC records beside the hand-over file (`ess_native_logs.<job>`,
  a screened conformer's `conformer_ess_native_log`), taken only from the folder of that file (ARC's `parse_native_log`
  rule): the coarse stage of an optimization, which has no entry of its own, no longer takes the fine stage's log.
  A native log is sent like any other program's log: a freq calculation's inline in the bundle, the others posted after
  it (TCKDB 0.216 recognises the banner `PySCF version`; see the 0.216 paragraph above for a log it does not recognise).
- A calculation with a hand-over file and no native log (a null or missing entry, a coarse stage, a document before 1.4,
  an ASE or TorchANI job) gets no `output_log`, and the new sidecar finding `native_program_log_not_recorded` says so,
  with the `program` the calculation is sent as; nothing in the payload does (TCKDB has no such statement). The record
  that cites it for an energy or frequency role is reference tier, as for any calculation without a log; the finding
  takes the place of `required_role_log_not_recorded` for it.
- An input deck that is a `.yml` or `.yaml` file (ARC 1.4 records `<job>_input` as the job's `input.yml` for PySCF and ASE)
  goes up as an `ancillary` artifact, posted after the bundle, never as an `input` and never inline: TCKDB's `input`
  kind takes `.gjf` and `.in` names only, and an inline `.yml` deck failed the whole bundle's validation when `input`
  was in `artifacts.kinds`. This changes the artifacts of every PySCF and ASE calculation when `input` is enabled; a
  `.gjf` or `.in` deck is sent as before.
- `artifacts.kinds: [ancillary]` without `output_log` or `input` sends nothing (the file is found through the log or
  input field those kinds ask for); the configuration now warns about it.
- The `native_program_log_not_recorded` message advises ARC's 1.3 to 1.4 upgrader only where a PySCF job's native log can
  be added; for an ASE or TorchANI job it says the program writes none.
- No other program changes: ARC records no `ess_native_logs` entry for a program's own log (`arc/output.py`
  `_get_ess_native_logs`), so a Gaussian, ORCA, Q-Chem or Molpro calculation is sent as before.
- The conformer sweep (`conformer` mode) sorts the files the same way.
Requires the core's `ancillary` artifact kind (`tckdb-adapters-core` 0.5.24).

The `rights` and `artifacts` blocks of the `tckdb` configuration are read by the core's `parse_rights` and
`parse_artifacts_config`, the pieces `tckdb-mess` reads its own blocks with; `TCKDBConfig.from_dict` stays here and the
payloads are unchanged. A configuration that quotes a boolean is now refused. `enabled`, `upload`, `preflight`, `strict`,
`validate_before_upload`, `allow_partial_uploads` and `artifacts.upload` must be `true` or `false`; the core's `parse_flag`
raises an error that names the key (`tckdb.strict must be true or false; got 'false'.`) and `tckdb-arc-upload` exits 2 with it,
like any invalid configuration. They were read with `bool(...)`, so `enabled: "false"` or `strict: "false"` (a non-empty
string) was read as true, and `enabled: "false"` could start a real upload. A number or an empty value in their place is
refused too. `artifacts.max_size_mb` must be a whole number (`25`, `25.0` or `"25"`; `25.5` was cut to 25 and is now an
error), and `artifacts.kinds` a kind name or a list of names.

## 0.15.25

Payload change: a calculation no longer carries `quality: "raw"`. TCKDB removes the calculation
quality field and refuses a payload that sends it with 422; the payload stays valid on the pinned
`tckdb-schemas`, where the field was optional. Every calculation's hash changes, so a re-upload of
an earlier run is a new deposit.

## 0.15.24

Payload change: a kinetics block now declares `energy_level_of_theory` when a one-electron
Hartree-Fock atom's deck differs from the other links only in `pno_truncation` or `core_treatment`,
and reports `one_electron_hf_substitution`. Requires `tckdb-adapters-core>=0.5.23,<0.6`.

## 0.15.23

Payload change: a calculation's level of theory states `pno_truncation`, `ri_approximation`,
`relativistic_hamiltonian` or `core_treatment` when the job's recorded deck carries the token, so such
levels have a new identity and a re-upload is a new deposit. Requires `tckdb-adapters-core>=0.5.22,<0.6`.

- The decks are the ones output.yml 1.3 records per job: `ess_input_options` for an opt, freq, sp or
  composite calculation (at the job key its program is read from), `irc_log_input_options` for an IRC
  calculation, `conformer_input_options` and `conformer_energy_input_options` for a screened conformer's
  opt and single point. They are parsed as the program of the calculation (ORCA and Gaussian only) by
  `tckdb_core.deck_qualifiers`, and the log echo (`*_route`, `*_blocks`) can only veto a field the deck
  states. A missing key is the same as null: no qualifier.
- A calculation ARC records no deck for states none and nothing is copied onto it: the coarse stage of an
  optimization, rotor scans, path searches and a placeholder opt. A level that is no job's (a frequency
  scale factor's, a correction scheme's, the header levels) states none either. ARC's level `args` are not
  read.
- A declared `energy_level_of_theory` is the linked calculation's level as sent, qualifiers included; the
  comparison with ARC's stated energy level treats a qualifier stated on one side only as agreeing. A
  kinetics block whose links differ only in a qualifier (a one-electron Hartree-Fock atom whose deck has
  no PNO keyword beside DLPNO participants whose decks do) declares no energy level, where it declared
  one before, and reports `kinetics_energy_level_qualifiers_differ`.
- New warning codes: `level_qualifiers_conflicting` (a field left out because the deck states two values or
  a negation contradicts it, the log echo states another, a numeric `TCut*` threshold overrides the PNO
  preset, or the decks of an IRC pair disagree), `level_qualifiers_deck_not_read`
  (a deck whose shape does not match the program, that holds several jobs or is a Gaussian route with a
  `!` comment) and `kinetics_energy_level_qualifiers_differ`.

## 0.15.22

No payload change. Tracks TCKDB 67a812c (tckdb-schemas 0.177.3, tckdb-client 0.211.0): requires
`tckdb-client>=0.211,<0.212` (was `>=0.210,<0.211`) and `tckdb-adapters-core>=0.5.21,<0.6`. The
client release adds `delete_record` and the admin record-deletion rejection codes, which the
adapter does not use. No mapping or builder changed.

## 0.15.21

No payload change. The package moved from `tckdb_arc/` to `adapters/tckdb_arc/` in the
repository. The `Changelog` project URL and the README's changelog links name the new path (the
package sets no `Source` URL), the README's test install reads the core from `../../tckdb_core`,
and so does the package's pytest `pythonpath`. No mapping or builder changed, so every payload and
idempotency key is the same as under 0.15.20. The TCKDB pin and the `tckdb-adapters-core` bound
are unchanged.

## 0.15.20

Payload change under an `mrci+davidson` level. `tckdb-schemas` 0.177 classifies `mrci+davidson` as
`multireference` (it was not classified), so the one-electron Hartree-Fock exemption, which the
core grants only beside a `wavefunction` or `multireference` level, now applies to it. The code of
the adapter is unchanged; two payloads differ, and a re-upload of an affected record has a new
idempotency key, so TCKDB records it as a new deposit. Every other payload is unchanged.

- Thermo: a one-electron species computed at Hartree-Fock whose `atom_corrections_level` method is
  `mrci+davidson` (every other identity field of the two levels equal) used to be refused with
  `enthalpy_atom_corrections_level_mismatch` and sent without its enthalpy. It now passes
  `_one_electron_hf_substitution`: the enthalpy and `enthalpy_reference_kind: formation_298k`
  are sent (with `reference_pressure_bar` when ARC states one), and the sidecar carries
  `one_electron_hf_substitution`.
- Kinetics: the energy-level assessment declared no level when a one-electron participant at
  Hartree-Fock sat beside correlated participants at `mrci+davidson`. It now declares the shared
  correlated level on the kinetics block's `energy_level_of_theory` and reports
  `one_electron_hf_substitution`.
- `gfn2` is now `semiempirical` and `wb97xd3` is `dft`, where both were unclassified
  (method-family classification version 2). Neither family gets the exemption, as before, so no
  payload changes for them.
- Requires `tckdb-client>=0.210,<0.211`, `tckdb-schemas>=0.177,<0.178` and
  `tckdb-adapters-core>=0.5.19,<0.6`; the TCKDB pin is 292e647.

## 0.15.19

No payload change. Three refusal messages of the freq builder and three log messages use `--`
where they had an em dash, so every string the adapter raises, logs or records as a warning is
ASCII (`tools/check_runtime_ascii.py`). The refusals fire exactly as before.

## 0.15.18

Payload change for path searches. A `path_search_result` whose points carry a `path_coordinate`
now also sends `path_coordinate_unit: "angstrom"`, so its request body and idempotency key differ
from 0.15.17's, and TCKDB records a re-upload as a new deposit. Every other payload is unchanged.

- ORCA NEB: the coordinate is the band summary's `Dist.(Ang.)` column.
- xtb GSM: the coordinate is the cumulative displacement along the string in Angstrom, from ARC's
  parser evidence or the Kabsch-aligned arc length.
- A search that falls back to the single TS-guess point has no coordinate and sends no unit.
- The token is `tckdb_schemas.fragments.calculation.PathCoordinateUnit.angstrom`, which
  `tckdb-schemas` 0.176.0 ships; earlier releases refuse the field.
- Requires `tckdb-client>=0.209,<0.210`, `tckdb-schemas>=0.176,<0.177` and
  `tckdb-adapters-core>=0.5.16,<0.6`; the TCKDB pin is b129c88.

## 0.15.17

No payload change: every payload, idempotency key, sidecar and log record is byte-identical.

- `docs/contract/WARNING_CODES.md` (rendered by `render_markdown()` in `tckdb_arc/warning_codes.py`)
  said that the `source` of the shared upload code's codes "is then the producer's". It is not:
  the core writes `payload_failed_local_validation` and `payload_local_validation_unavailable`
  to a sidecar with the `source` `tckdb_core_self_check`, whichever adapter runs the upload. The
  page also now says that `calculation_ref_not_returned` is not written to a sidecar: it goes to a
  log line and to the `skip_reason` of each skipped artifact outcome. Only the generated text changed.

## 0.15.16

No payload change: every payload, idempotency key, sidecar and log record (logger name, level and
message) is byte-identical.

- The module-level payload builders moved out of `tckdb_arc/adapter.py` into sibling modules, with
  their code unchanged: `core_aliases` (the core's unit maps, reaction-flattening tables and rule
  helpers under the adapter's names, and the unit, NASA and thermo-point wrappers),
  `level_payloads` (ARC's level as a TCKDB level reference, the energy-level declaration, the levels
  a conformer states), `calculation_payloads` (frequency, single-point and monatomic result
  payloads, constraints, Hessian and point geometry anchoring), `thermo_payloads` (applied energy
  corrections, the thermo block, the withholding of G4-shifted energies), `statmech_payloads`,
  `kinetics_payloads`, `path_payloads` (IRC and path-search result payloads),
  `ts_evidence_payloads`, `reaction_payloads` (stated participants, the reaction atom map) and
  `finding_warnings` (the `_warn_*` functions). `adapter.py` keeps `TCKDBAdapter`, the tables only
  the class reads, and the re-exports.
- `tckdb_arc.adapter` still exports every name it exported, as the same object, so
  `from tckdb_arc.adapter import ...` and the CLI work as before.
- The adapter module and the modules split out of it log through the one `tckdb_arc` logger
  object in `_logging.py`; `adaptive.py` and `orca_neb.py` keep their own
  `logging.getLogger(__name__)` child loggers (`tckdb_arc.adaptive`, `tckdb_arc.orca_neb`).
  Replacing the `logger` name on `tckdb_arc.adapter` still redirects the `TCKDBAdapter` class and
  the upload pipeline, but no longer reaches the moved functions; to intercept every record, patch
  the methods of the logger object. The tests that replaced the name
  (`test_upload_warnings.py`, `test_ts_upload.py`, `test_warning_registry.py`) now patch
  `tckdb_arc._logging.logger.warning` (and `.debug`).
- `TSReactionCoordinateNotDesignated.__module__` is now `tckdb_arc.calculation_payloads`, which
  shows in tracebacks; the class is still importable from `tckdb_arc.adapter`.
- A test that patches `_THERMO_ENTHALPY_REFERENCE_KIND` patches it on `thermo_payloads`; one that
  patches `_thermo_energy_level` patches it on `adapter` and on `kinetics_payloads`.

## 0.15.15

No payload change: every payload, idempotency key and sidecar is byte-identical.

- The ARC adapter's helpers moved out of `tckdb_arc/adapter.py` into sibling modules, with their
  code unchanged: `self_check` (the sidecar warning dict), `geometry` (xyz text, isotopes, element
  and formula tables), `levels` (level resolution, level identity, adaptive and restart markers),
  `calculations` (calculation keys, small result-payload builders, route and reuse provenance),
  `path_search` (transition-state guess log fields, xTB and GSM node outputs, IRC level and
  direction), `thermo` (enthalpy checks, applied-energy-correction helpers, composite-energy
  checks), `provenance` (output-schema checks, record indexes, software releases and data
  revisions), `statmech`, `kinetics` (including `_kinetics_declarations`) and `reactions`.
  `adapter.py` keeps `TCKDBAdapter` and every function that looks up a name tests patch on
  `tckdb_arc.adapter` (`logger` among them).
- `tckdb_arc.adapter` still exports every name it exported, as the same object, so
  `from tckdb_arc.adapter import ...`, `mock.patch("tckdb_arc.adapter.<name>")` and the CLI work as
  before. `tests/test_adapter_module_surface.py` pins that surface.
- The source scans in `test_warning_registry.py` and the Hartree-constant guard in `test_adapter.py`
  read `adapter.py` and the new modules.

## 0.15.14

Needs `tckdb-adapters-core` `>=0.5.15,<0.6`. No ARC code change and no payload change: every
payload is byte-identical, so no idempotency key moves.

- With core 0.5.15 a calculation whose artifacts total more than 64 MiB goes out as several
  requests instead of one, the first under the old key and the rest under new keys (see the core
  changelog, including the 409 `idempotency_conflict` a re-upload of such a calculation can meet).
  ARC sends only `output_log` and `input` artifacts, each capped by `max_size_mb`, so this is
  reached only with large logs.

## 0.15.13

Needs `tckdb-adapters-core` `>=0.5.14,<0.6`. No payload change: every payload is byte-identical,
so no idempotency key moves.

- New `tckdb` config keys `retry_max_attempts` (default `3`) and `retry_backoff_seconds` (default
  `1.0`). An upload that meets a connection failure, a timeout, or a 429, 502, 503 or 504 is now
  attempted up to three times, with the same idempotency key each time, instead of failing at the
  first. Set `retry_max_attempts: 1` to turn retrying off. A refusal (a 4xx other than 429) is
  never replayed. The readiness probe is not retried by the client; it keeps its own attempts.
  `retry_max_attempts` is an integer from 1 to 10. `timeout_seconds` applies to each phase of a
  request (connect, each read), not to the whole request. A request that makes no progress is given
  up after `timeout_seconds`, so with the defaults one upload can then take about three such
  timeouts plus the waits; a slow but progressing large upload can run longer on each attempt. Each
  wait is jittered separately and capped at 30 s: the first is between 0.5 and 1 times
  `retry_backoff_seconds`, and the un-jittered wait doubles each time. When the server sends
  `Retry-After` the client waits at least that long, up to 120 s per wait, and does not replay at
  all above 120 s. The readiness probe runs once per uploader, so a server that degrades mid-run
  costs this on every remaining upload. TCKDB does not lock an idempotency key while a request is in
  progress. After a client-side timeout both the original request and the replay can run, and
  whichever commits second is refused with `409 idempotency_conflict` and rolled back, so no
  duplicate record is created. Either the original or the replay can be the one refused, so the
  sidecar can be `failed` with `server_error_code: idempotency_conflict` although the data was
  stored. Running the upload again later returns the stored response when the server stored a
  receipt for the write; a response that carries `Idempotency-Receipt: failed` means it did not, and
  a later run executes the write again.
- A failed upload's sidecar and outcome now record the server's error `code` as
  `server_error_code`, when the response had one.

## 0.15.12

Needs `tckdb-adapters-core` `>=0.5.13,<0.6`. No payload change.

- New `tckdb` config key `validate_before_upload` (default `true`). Every request is now checked
  against the shipped tckdb-schemas contract just before it is posted (the published model where there is one, as the server runs it); a request that fails is not
  posted and its sidecar is `failed` with `payload_failed_local_validation` (see the core's 0.5.13
  entry). `false` posts whatever was built. ARC's own payloads all pass: the whole suite built and
  checked them with no change to a builder.
## 0.15.11

Needs `tckdb-adapters-core` `>=0.5.12,<0.6`. No payload change.

- `submit_from_output`, `submit_computed_species_from_output`,
  `submit_computed_reaction_from_output` and `submit_computed_ts_from_output` keep their names and
  signatures and end in `TCKDBUploaderBase._write_and_upload`, which holds the rights, key, write,
  log and upload steps they each repeated. Request bodies, endpoints, idempotency keys, file
  names, sidecars, warnings, log records, outcomes and exceptions are unchanged.

## 0.15.10

Needs `tckdb-adapters-core` `>=0.5.10,<0.6`. No payload change.

- `submit_artifacts_for_calculation` and `submit_artifact_batch_for_calculation` keep their names
  and signatures and now delegate to `TCKDBUploaderBase`, which holds the upload logic. The ARC
  adapter supplies the species label from the record and the project label from the output
  document. Request bodies, idempotency keys, sidecars, warnings and skip rules are unchanged.

## 0.15.9

Needs `tckdb-adapters-core` `>=0.5.9,<0.6`. No payload change.

- The `tckdb` block's `artifacts.kinds` accepts `hessian`. The list of valid kinds is now
  tckdb-schemas' own `ArtifactKind` enum; the hand-kept copy had fallen behind it. `hessian` is
  valid but not implemented, so it is reported at parse time like `checkpoint` and nothing is
  uploaded for it.
- Three warning messages (`conformer_level_not_stated`, `ts_guess_level_not_stated` and the
  adaptive-level omission) no longer end with a reference to an internal planning document. The
  codes and every other field are unchanged.

## 0.15.8

Ships with core 0.5.8; needs `tckdb-adapters-core` `>=0.5.8,<0.6`.

**A path-search calculation carries its whole path.** An ORCA NEB guess sends every image of the log's band `PATH SUMMARY` (`tckdb_arc.orca_neb`): `path_coordinate` from `Dist.(Ang.)`, the energy, `max_force`/`rms_force` from `max(|Fp|)`/`RMS(Fp)` in Eh/Bohr (perpendicular to the path, total at the two end points), the climbing image as `is_climbing_image` and `climbing_image_index` with its geometry and full-precision energy from the log's saddle-point block, and `converged: true` when ORCA printed `THE NEB OPTIMIZATION HAS CONVERGED`. A summary that does not end the way ORCA ends it, or whose image count differs from the run's stated count (or `NImages` + 2), is not read. No image is marked as the TS guess: ARC takes the guess from the log's last coordinate block, which for its NEB-TS runs is the saddle point ORCA optimized from the climbing image, not an image. That geometry (`opt_input_xyz`) is sent as the path search's `final` output geometry, and `note` says so; an unparseable log keeps the single guess point. An xtb GSM guess sends the per-node xTB energies and gradient norms from ARC's `parser_evidence.json`, which attaches a node evaluation to a stringfile frame only when their geometries match; a frame with no match has no energy, and the stringfile's all-zero energy column is still not read as energies. GSM `converged` stays unsent: ARC keeps no GSM output that states it. Relative energies are referenced to the lowest energy on the path, as before. Evidence: `tests/test_path_search_points.py` and its fixtures in `tests/fixtures/path_search`.

## 0.15.7

Ships with core 0.5.7; needs `tckdb-adapters-core` `>=0.5.7,<0.6`.

**A kinetics fit that ARC's Arkane run produced (output.yml states a `tunneling` for it) now sends `direction: forward`, a `determination` (whole reaction, complete, keyed within the bundle's workflow tool release and scoped to the computation) and an `applicability` (rate coefficient, elementary coefficient, high-pressure limit; claim origin `depositor_interpretation`)**, so a selection no longer reports `determination_not_declared`, `direction_not_recorded`, `applicability_not_declared` or `pressure_dependence_not_declared` for it. The phase is sent as `gas` only when no level states solvation (built calculations, header levels and each participant's own output.yml `levels` entry are all read); the determination key digests output.yml values (the fit, the links, the levels and energies), so two different fits of the same energies get different keys; direction, determination, pressure dependence and phase are the adapter's interpretation of ARC's documented Arkane provenance, not output.yml fields, so the kinetics `note` ends with one sentence saying so and the sidecar carries `kinetics_declarations_interpreted` (the schema gives `direction` and `determination` no origin field; only the applicability's `claim_origin` marks the rest). The reaction order and the whole `protocol` are not sent because ARC states none of them. **A one-electron species computed at Hartree-Fock keeps its enthalpy** when the atom-corrections level is a wavefunction or multireference level that is otherwise the same (the free H atom under DLPNO-CCSD(T)-F12 corrections), reported as `one_electron_hf_substitution`; every other level mismatch is still refused. What is and is not sent is listed in `docs/contract/ARC_MAPPING.md`.

## 0.15.6

Ships with core 0.5.6; needs `tckdb-adapters-core` `>=0.5.6,<0.6`.

**A `rights` block in the `tckdb` block is sent as the upload's `rights` fragment** on every upload kind (conformer, computed species, computed reaction, transition state), validated against `tckdb_schemas.rights.DepositRights` when the config is read (a block it refuses is a config error). Without the block no `rights` fragment is sent, as before.

## 0.15.5

Tracks tckdb-schemas 0.174 / client 0.206, TCKDB c20b16a; ships with core 0.5.5.

The adapter imports TCKDB's method-family classifier and method identity key from `tckdb_schemas` instead of replicating them; no behaviour change.

## 0.15.4

Tracks tckdb-schemas 0.173 / client 0.205, TCKDB f79e7f9; ships with core 0.5.4.

**A one-electron participant's HF energy no longer blocks the kinetics energy level.** ORCA cannot run a correlated method on one electron, so ARC runs a free H atom at HF in the same basis; the block now declares the correlated level the other participants share and reports `one_electron_hf_substitution` (with `cabs_singles_correction: absent` for an F12 level). The adapter mirrors the server rule of TCKDB #915 (tckdb-schemas 0.173), which the pin now carries; against a TCKDB without it (including the pinned mirror until it carries f79e7f9) a live server refuses such a payload (`kinetics_energy_level_contradiction`).

## 0.15.3

Tracks tckdb-schemas 0.170 / client 0.201, TCKDB 5557ed9, the mirror's head; ships with core 0.5.3; needs `tckdb-adapters-core` `>=0.5,<0.6`.

**No mapping change.** Ten releases (0.162 to 0.171) are read (0.171 is read ahead, not in this pin). Two matter to an ARC upload: 0.165 now accepts a recorded `finite_difference_gradient` against a `NumFreq` deck of a method with no analytic gradient (stored as `finite_difference_energy`, with the server warning `hessian_method_refined`; `analytic` against `NumFreq` is still refused), and 0.162 refuses a re-deposit of a reaction under a different `reaction_family` (from ARC's reaction `family`) with the code `reaction_family_conflict`.

## 0.15.2

Same pin; ships with core 0.5.2.

**An ORCA route is never compared with the level.** `level_contradicted_by_route` read the auxiliary basis of an ORCA DLPNO-CCSD(T)-F12 single point (`aug-cc-pvtz/c`) as a Gaussian `method/basis` pair, so the sp calculation was dropped and, when it was an atom's primary sp, the whole computed-reaction upload failed (`rotor_scan_rmg_rxn_1142`). The check now runs only for jobs the record states ran in Gaussian (`ess_software`). A participant's primary calculation that cannot be built still refuses the reaction, and the error now names the participant; its freq, sp and scan calculations are skipped with a warning.

## 0.15.1

Tracks tckdb-schemas 0.161 / client 0.189, TCKDB cd84fb6; needs `tckdb-adapters-core` `>=0.5,<0.6`, core 0.5.1.

**A kinetics block declares its energy level when the participants' spin treatments differ.** TCKDB 0.161 (#870) judges spin per participant: closed-shell links (multiplicity 1, restricted or restricted-open, or unrestricted with a stored `<S**2>` of at most 0.1) never constrain it, and the open-shell links must share one reference, which a stated spin treatment names. The adapter mirrors the rule (`tckdb_core.rules.kinetics_energy_level_assessment`): a reaction that mixes radicals computed unrestricted with restricted singlets (the `r3_04_h_abstraction` shape) now declares `{method, basis, spin_treatment: "unrestricted"}` and no longer draws `missing_level_of_theory_provenance`. When the open-shell links disagree (unrestricted against restricted-open) nothing is declared and the new `kinetics_energy_level_spin_mixed` warning says so. The adapter never invents a spin treatment or an `<S**2>`: an unrestricted singlet is exempt only if ARC states `sp_spin_diagnostic` for it. Releases 0.159 and 0.160 add server refusal codes only (`anonymous_body_too_large` 413, `server_response_invalid` 500). Literature on correction schemes: TCKDB kept `missing_literature_provenance`; the adapter keeps sending none.

## 0.15.0

Tracks tckdb-schemas 0.158 / client 0.187, TCKDB 531f823; needs `tckdb-adapters-core` `>=0.5,<0.6`.

**No level of theory carries `keywords` any more.** TCKDB 0.157/0.158 (#865, ADR 0024) removed `LevelOfTheoryRef.keywords`; its upload schemas forbid unknown fields, so a level with `keywords`, even `null`, is refused 422. The adapter used to flatten ARC's `args` into that field (`_arc_args_to_keywords`, deleted); it now sends nothing for them, on every projection (per-job, scheme, correction-scheme, kinetics/thermo energy and header levels). The ESS options live in the input deck and log, which TCKDB reads as calculation parameters; the route line stays a parameter (`_route_parameters`). The hash replica in `tckdb_core` follows (core 0.5.0). The typed qualifiers TCKDB added (`relativistic_hamiltonian`, `pno_truncation`, `ri_approximation`, `core_treatment: window`) are **not sent yet**: ARC's `args` do not reliably describe the deck a job ran with (`docs/contract/ARC_MAPPING.md`, "Levels of theory").

## 0.14.3

Tracks tckdb-schemas 0.156 / client 0.186, TCKDB 6a91b38; needs `tckdb-adapters-core` 0.4.3.

No payload or behaviour change; 0.155 is packaging only and 0.156 changes the whitespace set trimmed from electronic-state labels, which the adapter never sends.

## 0.14.2

Readiness failure reason; needs `tckdb-adapters-core` 0.4.2 behaviour.

A `/readyz` failure with no HTTP response (connect timeout, refused) now names the exception type chain, host and timeout in the sidecar `last_error`, the `strict=False` warning and the sweep summary; no payload change.

## 0.14.1

Hessian method; tckdb-schemas 0.154 / client 0.184, the pin of 0.14.0; needs `tckdb-adapters-core` `>=0.4,<0.5`.

The freq `hessian_method` ARC states is still
passed through unchanged (only `analytic`, `finite_difference_gradient`, `finite_difference_energy`, else omitted; never derived from the
deck). Tests pin that it agrees with the shipped input deck (TCKDB refuses a contradiction, 422
`hessian_method_contradicts_input_deck`), and that the refusal reaches the sidecar, the log and the sweep output by its code. In strict mode the
sweep's `failed:` line now carries the server's refusal code.

## 0.14.0

Needs `tckdb-adapters-core` `>=0.4,<0.5`.

The tested contract line is 0.154 / client 0.184
(the pin from 0.13.0); the yes/no table covers 0.74 to 0.134 (0.135 to 0.154 follow in adapter 0.14.1):

- **Hessian parser stamp (0.130).** A Hessian carries `parser: {name, version}` instead of `parser_version`. ARC's token
  `arc-hessian-1` is split at its own trailing version (`arc-hessian`, `1`); a stamp without that shape sends no `parser`.
  Payload hashes of documents with a Hessian change; nothing else in them does.
- **Geometry and conformer agree (0.121).** The built computed-reaction payload is checked with the shipped
  `bundle_source_rules` helpers before it is written (a finding refuses the build), and a freq/sp whose declared
  `input_geometries` are not its conformer's own is sent without them, with `calculation_input_geometry_not_declared`.
- **Isotopes on Hessian and path points (0.94).** A substituted species' Hessian is labelled with ARC's `xyz_isotopes` (omitted,
  with `geometry_isotopes_not_stated` in the sidecar, if its frame is not the record's atoms in order). A scan or IRC point under a
  substituted subject is labelled the same way when its frame has the record's element sequence in order and the calculation's
  program is Gaussian or ORCA (they keep the input atom order); any other point (path search, another element order, another
  program) has its geometry left out with `geometry_isotopes_not_stated`. Matching the element sequence does not prove which of
  several identical atoms is the substituted one.
- **Artifacts need a `calc_` ref (0.116).** A response without `calculation_ref` leaves its artifacts unposted (`skipped`,
  `calculation_ref_not_returned` in the reason); the integer-id fallback is gone, since the server refuses it.
- **Kinetics energy level (0.99).** `energy_level_of_theory` is declared on a kinetics block when every linked energy shares one
  level and ARC states it; the server warning `missing_level_of_theory_provenance` no longer fires on these corpora.
- Not changed: thermo is mapped by the adapter, never through `tckdb_client.builders` (pinned by a test, so a client default for
  `enthalpy_reference_kind` cannot change what is declared).

## 0.12.0

Core extraction; no behaviour change; needs `tckdb-adapters-core` `>=0.2,<0.3`.

- Moved to `tckdb_core` 0.2.0, each still resolvable from `tckdb_arc.adapter` / `.arc13` / `._vendor`: the NASA and
  thermo-point builders, the RMG unit tables (`arc_to_tckdb_a_units` / `arc_to_tckdb_ea_units` are thin wrappers over
  `tckdb_core.rmg_units`), the reaction-route result flattening, the element, formula and xyz helpers with `E_h_kJmol`,
  the isotope and route-line rules, the software-banner split, and the TCKDB rule pre-checks (energy-level
  declaration, reaction-coordinate window and tau rules, evidence record shapes, the offline evidence-rule replica).
  Anything that reads an ARC key (`ts_checks`, `xyz_isotopes`, `thermo.*`, level dicts) stays here and passes its
  facts to them.
- The `_W_*` constants and the inline `irc_software_not_stated` code are a documented registry,
  `tckdb_arc/warning_codes.py` (`ArcWarning`, one line each); `docs/contract/WARNING_CODES.md` is generated from it and
  the core's registry (`python tools/gen_warning_codes.py`; a test fails when it is stale). Every warning dict is built
  by `AdapterWarning`, so the sidecar shape (`code`, `message`, `field`, `context.source == "tckdb_arc_self_check"`)
  is unchanged.
- Logging: the shared pipeline logs through the adapter instance and the moved functions take the adapter module's
  `logger`, so `mock.patch("tckdb_arc.adapter.logger")` intercepts them; the core's process-global `set_logger_name`
  is gone.
- The contract test kit moved to `tckdb_core.testing` (`tests/_contract.py` is a re-export;
  `tests/conftest.py` registers the contract hook against this adapter's builders; the live gate's guards and fixture
  come from `tckdb_core.testing.live`). `TARGET_SCHEMAS_LINE` is the single line in
  `tckdb_core/tckdb_core/testing/contract.py`; `tools/tckdb_drift.py` rewrites it there.
- Deprecated: `tckdb_arc.level_rules` and `tckdb_arc.payload_writer` now forward their old public names to the
  `tckdb_core` modules of the same name with a `DeprecationWarning` (`level_rules`: `method_identity_key`, `level_hash`,
  `level_payload`, `level_identity_keys`, `basis_identity_key`, `component_identity_key`, `dispersion_identity_key`,
  `same_level`, `NAME_ALIASES`, `SUFFIX_ALIASES`, `DISPERSION_ALIASES`, `FOLDED_SUFFIXES`, `FOLDED_STEMS`;
  `payload_writer`: `PayloadWriter`, `SidecarMetadata`, `ArtifactSidecarMetadata`, `WrittenPayload`, `WrittenArtifact`,
  `BUNDLE_FORMAT_VERSION`, `should_replay_sidecar`). `tckdb_arc.constraints` keeps its whole public API
  (`TCKDBCalculationConstraint`, `serialize_constraints`) without a warning. Their private names (`_SAFE_LABEL`,
  `_utcnow_iso`, `_validate`, `_coerce`, `_HYPHEN_RULES`, `_SUFFIX_COMPILED`, ...) are gone: import them from
  `tckdb_core`. `tckdb_arc.config` and `tckdb_arc.idempotency` (and `TCKDBAdapter`, `TCKDBConfig`, `run_upload_sweep`,
  which ARC's own repository imports) are unchanged.

## 0.11.0

Core extraction; no behaviour change.

- The producer-agnostic half moved to the new `tckdb-adapters-core` package (`tckdb_core/`, import name
  `tckdb_core`; `tckdb-arc` depended on it, `>=0.1,<0.2`): the payload writer and sidecar types, idempotency-key
  composition (the key namespace is a parameter; ARC binds `"arc"`), constraints, the TCKDB level-identity replica, the
  config fields and API-key resolution, and the upload / sidecar / readiness / artifact-batch pipeline
  (`TCKDBUploaderBase`, which `TCKDBAdapter` inherits), with its outcome types and endpoint constants.
- Every payload, sidecar file, warning, idempotency key and log line is byte-identical to 0.10.0 (checked by building
  every route over eight fixtures, in all three upload modes, against both packages and diffing the JSON). Each name
  that moved is still importable from where it was (`tckdb_arc.adapter`, `.config`, `.payload_writer`, `.idempotency`,
  `.constraints`, `.level_rules`), so callers and tests are unchanged.
- ARC-specific code stays here: reading `output.yml`, the payload builders, `TCKDBConfig.from_dict` (a thin subclass of
  the core config) and the CLI/sweep. Install `tckdb_core` before `tckdb_arc` when working from the checkout
  (`pip install -e tckdb_core -e tckdb_arc`).

## 0.10.0

Tracks tckdb-schemas 0.73 / client 0.111.

- **Public refs.** Artifacts are posted to `/calculations/{calc_ref}/artifacts`, and the sweep names a
  calculation by the response's `primary_calculation.calculation_ref`. (Since 0.14.0 there is no integer-id fallback.) `UploadOutcome.submission_ref` and
  `.calculation_key_refs` carry the response's `sub_` ref and (computed-reaction) key-to-`calc_` map. The adapter makes no
  rights-attestation call.
- **Artifact sidecars and idempotency.** The artifact idempotency key is built from
  `(calculation_ref, artifact_kind, artifact_sha256)` (it was the integer id before), and the sidecar records
  `calculation_ref` beside `calculation_id` and is named after the ref. **A project uploaded before 0.10 holds integer-id
  keys, so a re-run would re-post each artifact under a new key, and TCKDB keeps one `calculation_artifact` row per upload
  even for identical bytes (it would duplicate the row).** The adapter therefore looks for the pre-0.10 sidecar
  (`<species>.calc<int>.<kind>.artifact.meta.json`, the response still carries the integer id) before building a
  ref-keyed upload; if its status is `uploaded`, its sha256 is the artifact's and it was posted to the same server, the
  artifact is skipped as already uploaded. Otherwise (no sidecar, pending or failed, changed bytes) it uploads under the
  ref key. Nothing needs deleting.
- **BAC frequency level.** Only a `bac_petersson` / `bac_melius` scheme whose record's `matched_arkane_key` is a
  `CompositeLevelOfTheory(freq=..., energy=...)` carries `frequency_level_of_theory`, taken from the key's freq half
  (tckdb-schemas 0.66: a scheme keyed on one level sends none; in RMG-database only 4 of 47 Petersson keys are composite).
  A single-level key, no key or an unparseable one sends none. If ARC's stated freq-job level disagrees with the key's
  freq half the field is omitted with a `bac_frequency_level_conflict` warning. It joins scheme identity, so a composite-keyed
  BAC is one new scheme row. Atom-energy schemes send none, and the adapter never sends `application_role: composite_delta`.
- **Method guards.** No `//` ever reaches a `level_of_theory.method` (a compound level is refused with a log line
  `level_method_is_compound`). An Arkane level that is a correction-table name (`cbs-qb3-paraskevas`, `cbsqb32023`) is sent
  as its method stem with the table name as the scheme `name` (warning `correction_table_method_split`). A calculation whose
  level method is a table name (ARC runs `cbs-qb3-paraskevas` as CBS-QB3) is sent with the stem too (logged with the original
  string). A calculation level with `//` is not built; its skip reason starts with `level_method_is_compound`.
- **G4 / G4MP2 on Gaussian 16 Revision A.03.** ARC's energy for such a composite run is the shifted 298 K value, so the
  record's sp energy, the E0-derived thermo content (H298, NASA, point H and G), statmech energy links and the kinetics
  built on it are withheld, with `g4_energy_loader_shifted_label_gaussian16_a03`, until ARC exports a correct E0. S298 and
  Cp (from statmech) are kept. Only output 1.3 records carry `ess_versions.composite`, so the guard cannot fire on an
  earlier document.
- **Identity replica.** `tckdb_arc.level_rules` replicates TCKDB's level-of-theory hash (aliases, folded dispersion,
  `core_treatment` only when stated). Run `test_hash_matches_the_backend_payload_rules` (and, in the TCKDB environment, `test_hash_matches_the_real_backend_function`; see `tckdb_core/README.md`) with `TCKDB_BACKEND_PATH` set to a TCKDB
  `backend/` (CI does).
- Not in this release: the `composite` calculation type (waits on an ARC export), transport, core extraction.

## 0.9.0

The adapter consumes ARC output schema 1.3 at PR #1059 head `ebc88ec8`. Documents from the earlier 1.3 draft
take the previous paths unchanged.

- **Reaction species labels.** `reactant_species_labels` / `product_species_labels` (one entry per occurrence) are the
  order and repeats of `reactant_keys` / `product_keys` on both routes; a contradiction with `atom_map_*_labels` or
  `reactant_labels` refuses the reaction (`reaction_species_labels_contradicted`).
- **Reaction `atom_map` on both routes.** `ts_atom_map` becomes TCKDB's `atom_map` (`atom_to_ts` per participant,
  `source: inferred`, a `note` naming ARC's method and its symmetry-equivalent-atom convention) after checking block
  lengths, TS index coverage, element conservation, `atom_map` consistency and consistency with the IRC participant
  mapping that is sent; otherwise no map and `reaction_ts_atom_map_not_sent` (with `ts_atom_map_unavailable_reason`
  in the context when ARC states `null`).
- **`nmd_forced`.** A forced NMD pass gives `mode_displacement_agrees: False` (the check ran and failed), never `True`; an index stated beside it is
  reported (`ts_nmd_forced_contradicts_reaction_coordinate_index`) and not used as the NMD designation.
- **Conformer programs.** `conformer_ess_software` / `conformer_ess_version` give each screened conformer's program
  and banner; conformers with a null program are still not filed. `conformer_energies` null entries send no energy.
- **`bac_type`.** `bond_corrections_applied: true` with a null header `bac_type` warns (`bac_type_not_stated`); the
  BAC scheme is still built from the record's `energy_corrections`. `reference_pressure_bar` is still omitted, never
  defaulted, when `standard_state_pressure_pa` is null (ARC 1.3 final always states 101325).

## 0.8.1

The adapter sends the two other TS validation evidence kinds tckdb-schemas 0.64 added, only from
what ARC states:

- **`imaginary_mode`** (both TS routes) from `ts_checks['freq']`: `imaginary_frequency_count` and
  `imaginary_frequency_cm1` (the designated reaction-coordinate mode, written negative) are read from the TS
  frequency result sent in the same upload, so TCKDB's cross-check against it passes; `mode_displacement_agrees`
  is `True` only when ARC 1.3 states `reaction_coordinate_mode_index`, `False` only for a failed
  `ts_checks['NMD']` with no index, otherwise omitted. A passing record with several imaginary modes and no
  designated coordinate is not sent (`ts_imaginary_mode_evidence_not_sent`).
- **`energy_ordering`** (reaction bundle only; the standalone route refuses it) from `ts_checks['e_elect']`,
  with every participant's own `sp_energy_hartree` cited to its `sp` calculation (`reactant:N` / `product:N` in
  the declared order, a repeated species repeated). Electronic energies only: `e0` is never sent. A `True`
  verdict the stated numbers contradict (ARC's 1 kJ/mol margin), or a participant with no usable energy or `sp`,
  leaves the record out (`ts_energy_ordering_evidence_not_sent`). ARC leaves `e_elect` unset when its `E0`
  check passed, and then nothing is sent.

## 0.8.0

The adapter reads output.yml 1.3 (ARC PR #1059): each record's `levels` (the level of its
opt, freq, sp, composite and IRC jobs, also under `adaptive_levels`) replaces the `restart.yml`
replay, programs come from `ess_software` (including `composite`, `irc` and the xtb GSM) and
each rotor scan's own program, the header `gsm_level` files the GSM path search again, screened
conformers are filed at their `conformer_levels` (force-field geometries are not calculations),
IRC endpoint species are skipped by `irc_endpoint_of`, a composite run's job is filed as the
primary calculation at the composite level and linked under the `composite` role, stated
isotopes ride on the geometries (a species whose stated isotopes contradict its SMILES is
refused), and the observed `*_route` lines become `parameters`. Pre-1.3 output behaves as
before.

The adapter reads ARC output schema 1.3's reaction atom map and IRC participant mapping.
`irc_participant_mapping` becomes the IRC validation evidence's `reactant_participant_mapping`
/ `product_participant_mapping` (1-based TS atoms, participants matched by label and
occurrence), and only when ARC states that the IRC endpoints follow the TS atom order and the
sides are distinguishable; otherwise neither side is sent
(`ts_irc_participant_mapping_not_sent`). ARC's reactant-to-product `atom_map` is **not** sent:
TCKDB's `atom_map` is participant atom to TS atom and the bc731fb4 draft of ARC 1.3 states no relation to the TS atom
order, so the adapter reports `reaction_atom_map_ts_order_not_stated` for a document without `ts_atom_map` (TCKDB
then warns `reaction_atom_map_absent`); adapter 0.9.0 sends it from ARC's `ts_atom_map`.

The adapter reads ARC output schema 1.3 (the keys are read from 1.3 documents
only, and a document before 1.3 gives the payload it gave before):

- A partial Petersson BAC is sent with the bonds Arkane applied (`components`, which must
  sum to the total) and its skipped bonds in the correction's note, instead of being omitted.
- `statmech_treatment` is `statmech.arkane_treatment`, the treatment Arkane applied, with no
  Hessian gate; a torsion's `treatment` is sent as recorded and a null one sends the torsion
  without a treatment. The rigid-rotor kind (now including symmetric and spherical tops) is
  sent as stated.
- The kinetics `note` carries Arkane's comment, the `ts_validation` text and the kinetics run's
  atom-correction switch; the reaction's `reversible` is sent as stated.
- A correction scheme names the RMG-database table Arkane loaded. A first draft did that with a
  `RMG-database` `workflow_tool_release` (commit, package version or `sha256:`); that stand-in is
  replaced by `scheme.data_revision` (tckdb-schemas 0.62).
- A TS's modes are its frequencies in ESS order and its reaction-coordinate mode is the one ARC's
  normal mode displacement check validated; with none stated, TCKDB's 50 cm-1 noise floor picks the one
  mode above it (the others `unassigned`), and two or more above it refuse the record.
- `sp_t1_diagnostic` becomes the sp calculation's `wavefunction_diagnostic`. The dipole moment
  and polarizability have no home on these routes (TCKDB holds them only on the standalone
  transport record), and the E0 switches gate nothing since no E0 is deposited.

Upgrading changes the payload hash, and so the idempotency key, of 1.3 uploads that gain any of
the above.

The adapter uses what tckdb-schemas 0.59 to 0.64 added:

- **Atoms (0.59).** A conformer whose own XYZ has exactly one atom sends `type: "sp"` as its
  primary calculation (computed-species, computed-reaction and conformer routes): the atom's own
  log, level, program and energy (`sp_energy_hartree`, else the `opt_final_energy_hartree` ARC
  parsed from the same one log), no `opt`, no `converged` (an sp result has none), no placeholder, no
  warning, no `freq`, no coarse opt, no rotor scans and no alternative conformers. Thermo and statmech
  link that one sp once (`thermo_role_duplicate` / `statmech_role_duplicate` need two on one
  geometry). An atom with neither energy is refused (`ValueError`), never relabelled as an opt. The
  placeholder opt stays only for a molecule with no opt job (`primary_opt_placeholder_no_opt_job`) or
  a composite run (`composite_geometry_level_not_stated`).
- **Scheme provenance (0.62).** `scheme.data_revision` is the RMG-database revision Arkane read:
  the git commit for `path_kind: git`, else the package version, else the `data.py` SHA-256 as a
  plain hex string. It joins the scheme's identity, so the Arkane build (still stamped as
  `scheme.workflow_tool_release`, provenance only) stops splitting schemes. The `RMG-database`
  tool-release identity set of the first draft was never deposited (it existed only on an
  unmerged branch), so no deposited scheme has it; a scheme deposited with a revision never
  matches one without, so the first upload of each table under 0.8.0 makes a new row. An
  `atom_energy` scheme with `atom_params` also sends `atom_params_applied_as` as ARC states it
  (`subtracted`); the scheme note keeps only Arkane's per-atom addend (`atom_hf - atom_thermal`),
  which that field does not cover.
- **Kinetics (0.63).** ARC's `A` is sent as it is with `t0_k` = ARC's `T0_k` (omitted when 1 K,
  the contract default), instead of `A / T0**n`; a `T0_k` that is null, invalid or outside
  `0 < t0_k <= 10000` omits `a`/`a_units`. `tunneling_application`, `interpretation_assignments`
  and `network_kinetics_ref` are not sent: every reference in them is a record deposited earlier,
  and the bundle cannot cite the transition state or statmech it is itself creating. The tunnelling
  label is still ARC's `tunneling` as `tunneling_model`.
- **Rejected rotors (0.61).** ARC's rejected rotors go out as torsions with `invalidated_reason` on the bundle
  routes too (they were conformer-route only).
- **Standalone transition-state route (0.64).** Rotor scans (with `scan_result`) and
  `applied_energy_corrections` (without source keys) are now sent; its `atom_map` slot was left unset
  until ARC stated `ts_atom_map` (adapter 0.9.0 sends it).
- Not built, no source in ARC or a decision needed: statmech `electronic_levels` (ARC 1.3 exports no
  electronic level, term or spin-orbit data), bundle `transport` (ARC's dipole and polarizability keys
  could feed it) and TS `statmech` on the reaction bundle. An IRC result whose
  direction ARC does not state is still withheld although 0.64 made `direction` and the flags optional.

## 0.6.7

- A species on both sides of a reaction (or repeated on one side) is deposited once; the
  computed-reaction bundle repeats its key in `reactant_keys` / `product_keys`, and the
  kinetics `reactant_energy` / `product_energy` links point at its sp once per role.
- A single-atom species was uploaded with a placeholder primary opt and a
  `monatomic_species_primary_opt_placeholder` warning (TCKDB#600). Superseded later in 0.8.0: an atom
  now sends its real `sp` as its primary calculation (TCKDB#610, tckdb-schemas 0.59), with no
  placeholder and no warning.
- Each calculation's artifact batch is sent through `TCKDBClient.request_json`, so the
  artifact sidecar (and `ArtifactUploadOutcome.warnings`) carries the server's warnings,
  the HTTP status, the request id and the replay flag.
- A rotor scan calculation carries its log (`rotor_scans[].source_log`) as an
  `output_log` artifact, and a reaction species' conformer carries `label`.
- IRC endpoint species (`IRC_<ts>_<n>`) are skipped, with `irc_endpoint_species_skipped`,
  when the project's `restart.yml` records them (`irc_label`); without `restart.yml` they
  are uploaded as before.
- The adapter no longer reads keys ARC does not export (`unmapped_smiles`,
  `reactions[].reversible`, `kinetics.degeneracy`, `kinetics.note`, `irc_final_settings`,
  `sp_spin_diagnostic.note`, `electronic_energy_hartree`), except that for output.yml 1.0
  documents `thermo.cp_data` and the atom-energy `parameter_table` are still read.

Upgrading changes the payload hash, and so the idempotency key, of reaction uploads that
had a repeated species or gained conformer labels or scan logs.

## 0.6.6

Thermo and statmech declare `energy_level_of_theory`, the linked sp's own
level with its `spin_treatment` (TCKDB hashes it into the level identity, so ARC's bare level
would be refused); it is omitted when ARC's energy level is not that calculation's (a composite
method, an unattributable adaptive level). ARC's `wavefunction_stability` becomes the
primary opt's `scf_stability`, the job ARC's analysis tests (not when ARC re-optimized at a
derived reference; `stable` only for ARC's `stable` verdict; never on freq/sp). Conformer mode now also sends `statmech` and
`applied_energy_corrections`, built by the computed-species builders, with ARC's rejected
rotors as torsions carrying `invalidated_reason`; it sends no rotor scan (the route accepts
only freq and sp as additional calculations).

## 0.6.5

The adapter targets tckdb-schemas 0.54 (no wire model change; only the
bundles dry-run route, which the adapter never calls, gained rules) and states
Arkane's full atom-energy convention in the `atom_energy` scheme note: the atomic
energies are subtracted and each atom's gas-phase formation enthalpy less its
thermal correction is added.

## 0.6.4

The adapter states a level only when ARC's output or the project's `restart.yml`
supports it. Under `adaptive_levels`, `restart.yml` (adaptive spec, each species'
`adaptive_lot_n_heavy`, rotor scan types) lets the adapter replay ARC's per-species
choice exactly (`opt`, `freq`, `sp`, `composite`, `irc`, `scan`, `directed_scan`, matched
case-sensitively); a species' attributed sp/composite level is the energy level its
enthalpy is checked against, so formation enthalpies survive. When `restart.yml` or the
species entry is missing, or only `input.yml` is available, an `opt` in the spec refuses
the upload, named `sp`/`freq`/`scan`/`irc` calculations are omitted
(`<kind>_level_adaptive_not_attributable`) and a named `sp` or composite level strips
thermo enthalpy (`enthalpy_adaptive_levels_unverifiable`); with only `output.yml` an
adaptive run cannot be detected. The IRC uses the `irc_level` `restart.yml` records;
without one it keeps `opt_level` under `irc_level_assumed_opt_level` (the run's settings
default, unreadable here, assumed equal). Screened alternative conformers are filed at
`restart.yml`'s `conformer_opt_level` (with its program) when `conf_opt` ran and the spec
does not name it, otherwise omitted (`conformer_level_not_stated`). The TS-guess path
search is filed only for NEB, at `neb_level` and the observed NEB program
(`ess_software.neb`); a GSM guess, NEB without `neb_level` or without an observed program
is omitted (`ts_guess_level_not_stated`, `ts_guess_software_not_stated`).
`ts_checks['IRC']`, ARC's IRC verdict, becomes TS `validation_evidence` (`passed` is that
verdict, never `irc_converged`; the rationale is `ARC ts_checks['IRC'] = <verdict>`); no
verdict sends none. Upgrading changes the payload hash, and so the idempotency key, of TS
uploads with a GSM guess and of species uploads whose level attribution changed.

## 0.6.3

The adapter sends corrections and a statmech treatment only as far as the
evidence goes. A Petersson `bac_total` is sent only with a complete bond
decomposition: TCKDB refuses the whole upload for one with no `bond`
component (`bac_total_requires_components`, except on a monatomic species) and
does not check that a partial decomposition sums to the total. ARC drops every
component when any bond lacks a parameter, so a componentless or partly null
Petersson BAC is omitted, with a `bac_correction_omitted_components_incomplete`
warning (reason `no_components`, `component_unusable` or `no_bond_component`);
the AEC correction and the rest of the payload are still sent. This holds for
species, reaction participants and the reaction's TS block. A rotor-aware `statmech_treatment`
and each torsion's `treatment_kind` are sent only when a freq Hessian was found
for the species (Arkane ignores every rotor without a force-constant matrix);
otherwise they are omitted with `statmech_treatment_not_stated` (torsions are
still sent; plain `rrho` needs no Hessian). An omitted BAC is noted on the
thermo record according to `thermo.bond_corrections_applied` (true: Arkane
applied it, not deposited; false: no note; absent: the note states only that
ARC exported a Petersson BAC total that is not deposited). Atom-energy,
Petersson and Melius schemes carry Arkane as `workflow_tool_release`. Its
`git_commit` is the RMG-Py commit Arkane ran from; the correction tables come
from RMG-database, whose commit output 1.3 records (since adapter 0.8.0,
it travels as `scheme.data_revision`, which stops the Arkane build from splitting
schemes). Before output 1.3 a database-only
revision of a table value for the same key still conflicts with the stored
scheme (a parameter-conflict 422), and each new RMG-Py commit makes a new
scheme row even when the tables are unchanged. The first 0.6.3 upload of an
already-deposited scheme also creates a new row (identity now includes the
workflow tool; the older null-tool row remains). An `atom_energy` scheme now carries
`scheme.atom_params` from ARC's `reference_atom_energies` (Arkane's per-element
atomic energies) with `scheme.units` set to that table's own unit; a table with
a missing or unrecognized unit, or unusable values, is not sent.

## 0.6.1

The adapter passes ARC's software provenance through. Each calculation's
ESS banner (`ess_versions`, e.g. `Gaussian 16, Revision C.02`) is split into
`version` `16` and `revision` `C.02` by TCKDB's own shared
`SoftwareReleaseRef` normaliser; a banner naming another program, or of any
other shape, is sent unchanged. Computed-species thermo and statmech name
Arkane (`arkane_version`, `arkane_git_commit`) as their `software_release`.
Each energy-correction scheme names the program its parameters come from as
`scheme.software`: the `software='<name>'` in the record's
`matched_arkane_key` (Arkane's database entry, e.g. `gaussian`), with no
release. It is omitted when the key is absent or names no software, and
omitted with an `energy_correction_scheme_software_conflict` warning when it
disagrees with the correction level's software. Literature is not sent: ARC
records no citation.

Upgrading to 0.6.1 changes the payload hash, and so the idempotency key, of
every ARC upload whose ESS banner is composite (e.g. `Gaussian 16, Revision
C.02`), and of every species upload that now carries Arkane or scheme
software. Replaying a sidecar written before 0.6.1 posts under a new key, so
TCKDB records it as a new deposit rather than replaying the old one.

## 0.6.0

The adapter conforms to the tckdb-schemas 0.52 producer contract where ARC does not state a value:
it omits `reference_pressure_bar` without a recorded pressure, omits
`path_search_result.converged` (ARC's TS-guess `success` means only that the
output file exists), GSM `is_climbing_image` (an NEB-CI flag the contract
says string methods ignore), `freq_scale_factor.scale_kind` and
`species_entry.electronic_state_kind` (ARC states neither; TCKDB applies its
own default), and refuses an IRC result when any log's direction is unstated
(`irc_direction_not_stated`, action `irc_result_omitted`; the `irc`
calculation is still sent) instead of claiming `both`. A species or TS record
without a usable integer `charge` or `multiplicity` is refused (the upload is
not built; the sweep reports it) instead of becoming charge 0 or a singlet.
ARC does not export `irc_level`, so the IRC calculation keeps `opt_level` and
every one reports `irc_level_assumed_opt_level`. Kinetics `tunneling_model` is
sent as the contract's lowercase token (`eckart`, unknown methods `other`),
the value TCKDB stored anyway.
