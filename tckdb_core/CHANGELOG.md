# Changelog: tckdb-adapters-core

Releases are listed newest first. Each `tckdb-arc` release names the core version it needs in its
own changelog.

## 0.5.24

Three defects of the shared core are fixed (they reach the ARC adapter and the Gaussian log reader; nothing else changes).

* `route_level`: a Gaussian route written with no space after the `#` (`#B3LYP/6-31G(d) Opt`) named its method `#B3LYP`, so
  `route_contradicts_level` reported a contradiction with the job's own level (the ARC adapter then left the calculation out with
  `level_contradicted_by_route`). The route's head is now read by one function, `route_level.route_head`, shared by
  `route_method_basis`, `route_contradicts_level`, `deck_spin` and `deck_qualifiers`: a `#` followed by `N`, `P` or `T` and a blank
  (or the end of the line) is a print level (the Gaussian manual, keyword `#`, "Alternate Forms"), a `#` with no print-level letter is taken off, and a `#` followed by `N`, `P` or `T` and more text (`#PBE1PBE/6-31G(d)`, `#TPSSTPSS/def2tzvp`) is read both ways, because the
  manual does not say whether Gaussian reads the letter as a print level or as the first letter of the method. Neither reading is
  chosen: `route_contradicts_level` reports a contradiction only when neither reading agrees with the level, `deck_spin` uses the
  reading whose method is the level's, `route_method_basis`, which has no level, keeps the letter in the method, and the log reader
  chooses by the log's SCF label (second round, below). The text of a contradiction no longer carries the `#` of such a route.
* `deck_spin`: the Gaussian reference prefix is now TCKDB's own reading of the route method (`method_families.spin_prefix_read`, built
  on `method_comparison_keys`), so a level whose method is itself written with the prefix gets the reference its route states.
  `spin_from_deck('gaussian', '#p ub3lyp/...', method='ub3lyp')` gave `restricted` for a singlet and nothing for a doublet; it gives
  `unrestricted` for both (`rob3lyp` gives `restricted_open` for a doublet, `rb3lyp` `restricted` for a singlet). A name TCKDB lists as
  not prefixed (`rpbe`, `r2scan`, `rscan`, `rocbs-qb3`) is a method of its own, so a level `pbe` no longer reads `rpbe` as `r` and
  `pbe` (a route `rpbe` states nothing for it), and a level's own method that starts like a prefix TCKDB does not read (`upw6b95d3`
  for the level method `upw6b95d3`) states nothing; for the level method `pw6b95d3` the route `upw6b95d3` is still `u` and the method, as ARC writes an open-shell route.
  `#PBE1PBE/...` (no space) is no longer read as a print level and `BE1PBE`: it states `restricted` for a singlet.
  The log reader's own workaround (`ess_logs.gaussian._spin_base`, `_route_pair`) is removed: `level_of_theory` gives the level's method
  as it names it and the reader of `deck_spin` does the rest.
* `kinetics_block.arrhenius_fields`: an integer too large for a float in `a`, `n`, `ea`, `tmin_k`, `tmax_k`, `n_uncertainty`, `d_ea` or
  `a_uncertainty` (a YAML `10**400`) raised `OverflowError` and aborted the bundle. It is reported as the same `MALFORMED` finding as
  any other value that is not a number: the field is left out (see the second round for `a`).

A second round of the same change (review of the pull request) adds:

* `ess_logs.gaussian.level_of_theory`: for a head with no blank after the print-level letter (`#pub3lyp/6-31g(d) opt freq`,
  `#PB3LYP/...`, `#THCTH/...`, `#NMP2/...`) it no longer keeps the letter in the method (which stated `restricted` for the singlet that ran
  `UB3LYP`). It takes the reading whose method is the one Gaussian's own `SCF Done` label names (`E(UB3LYP)`, with its `R`, `U` or `RO`
  read off), not the one TCKDB classifies (`#THCTH` is a real functional, tau-HCTH); `#pub3lyp` with `E(UB3LYP)` is now `b3lyp`, `unrestricted`.
  When the log has no label, or the label names neither reading or both (an MP2 job prints the Hartree-Fock label), the level is `None`.
* `kinetics_block.arrhenius_fields`: an integer too large for a float given as `a` is not finite, so the record is refused with
  `kinetics_arrhenius_a_not_positive` as it is for an infinite `a` (it was a `MALFORMED` finding that kept the rest of the record).
  The other seven fields stay `MALFORMED`.
* `deck_spin`: the stem of the route's method and the level's are compared with the rule the route comparison uses
  (`route_level.share_method_key`, new, shared with `_same_method`), so `camb3lyp` and `ucam-b3lyp`, `pbe0` and `upbe1pbe` or `pbe1pbe`,
  `wb97xd` and `uwb97x-d` read their reference; a core option on either name is dropped first
  (`tckdb_schemas.method_keys.strip_core_option`), so the route `uccsd(t,full)` for the level `uccsd(t)` and `ump2(full)` for `mp2` are
  `unrestricted` (the special case for `(` is gone).
* `deck_spin`: a Gaussian route with `Stable=Opt` (any spelling of the keyword, `Stable=(Opt,...)`, `RepOpt`) and no `NoOpt` states no
  restricted reference, because the G16 manual (Stable) says the wavefunction is then allowed to become unrestricted: an unprefixed, `r` or
  `ro` route gives no `spin_treatment` (was `restricted` for a singlet); a `u` route stays `unrestricted`. A bare `Stable` only tests (the
  default is not to re-optimize) and `Stable=(RExt,NoOpt)`, which ARC writes, are read as before.

What changes in a result, over the 0.5.23 core (a Gaussian level of theory; the payload hash is part of the idempotency key, so TCKDB records
a re-upload of such a run as a new deposit):

* a route that states a reference now gives it where the level's method is written with the prefix too: `#P UM06-2X/...` and
  `#P UwB97X-D/...` (the same for every method a `u` can precede) are `unrestricted` (were `restricted` for a singlet, nothing for an open
  shell, or ARC's rule `spin_treatment_from_arc_rule`); `rob3lyp` on a doublet is `restricted_open` (was ARC's rule `unrestricted`);
* a route with no prefix at a singlet states `restricted` when the level's method is the same method under another spelling or with a
  prefix (route `cam-b3lyp`, level `camb3lyp`; route `pbe0`, level `pbe1pbe`; route `b3lyp`, level `ub3lyp`), and `#PBE1PBE/...` (no
  blank) states `restricted` for the level `pbe1pbe` (was a method named `#PBE1PBE`, or nothing);
* a route `rpbe`, `r2scan`, `rscan` or `rocbs-qb3` no longer states a reference for the levels `pbe`, `2scan`, `scan` or `cbs-qb3` (was
  `restricted`, or `restricted_open` for `rocbs-qb3` on a doublet): it is a method of its own;
* a route head with no blank and a level named by the log reader, and the `Stable=Opt` and `a` cases above.

A route written with no space after the `#` that the adapter used to leave out is now built. ARC's own routes (`#P ... [u]<method>/<basis>`,
with the level's method unprefixed, and `stable=(rext,noopt)`) are read as before. Every ARC fixture and every local real ARC run, built to
payloads, sidecars and idempotency keys in each upload mode, and every payload the test suite writes, are byte-identical before and after
both rounds; the seven `tckdb-mess` fixture bundles are too, and every Gaussian log of the repository reads to the same level.

The Gaussian log reader (`ess_logs.gaussian`) reads the `%chk=` and `%oldchk=` Link 0 lines of the first job step into
`GaussianLog.checkpoint` and `.old_checkpoint` (new fields with a default of `None`, so no existing construction changes).

`config.parse_flag` reads a boolean key of a producer's `tckdb` block and refuses anything that is not `true` or `false`
(`bool("false")` is true). `config.parse_rights` and `config.parse_artifacts_config` are the `rights` and `artifacts` blocks of a producer's `tckdb`
block, read the same way by every producer (the top-level parser stays in the producer). `parse_artifacts_config` refuses a
value of the wrong type with a `ValueError` naming the key: a quoted `"false"` for `upload` (a non-empty string is not
false), a `kinds` that is not a kind name or a list of names, a `max_size_mb` that is not a whole number, a
`content_encoding` that is not a string. Not an addition to the payload: nothing a producer sends changes.

Tracks TCKDB 6272b80 (tckdb-schemas 0.233.1, tckdb-client 0.306.0). Requires
`tckdb-client>=0.306,<0.307` and `tckdb-schemas>=0.233,<0.234` (were `>=0.211,<0.212` and
`>=0.177,<0.178`). The contract kit's `TARGET_SCHEMAS_LINE` is 0.233.

The 0.223 contract adds `pyscf` to `tckdb_schemas.ess_software_detection.SoftwareName` (the program detector now returns it for a log whose own line is `PySCF version X.Y.Z`) and to the `software` and `observed_software` values of the deposit warnings; no schema, refusal code or warning code changed, and 0.222 was never released. The core imports neither `ess_software_detection` nor the deposit-warning vocabularies (its output-log
screen reads `tckdb_schemas.output_log_signature`, which is unchanged), so no payload, sidecar or key changes.

The 0.226 contract changes the contract text only (repeated table text is printed once; nothing it lists is dropped). The 0.229 contract exports from `tckdb_schemas.chemistry` the rotor-bond and delocalised-scan helpers (`structural_rotor_bonds`, `resonance_multiple_bonds`, `geometry_atom_map`, `delocalised_pivots`), the 0.230 one adds `tckdb_schemas.symmetry_number` (the advisory warning `statmech_external_symmetry_disagrees_with_output_log`, never a refusal; `OUTPUT_LOG_NOT_READ` gains `point_group`), and the 0.231 one isolates a conformer whose primary `opt` states `constraints` in a conformer group of its own and skips the species-minimum imaginary-mode rule for a `freq` on it (new in `tckdb_schemas.bundle_source_rules`: `is_constrained_primary`, `anchored_calculations_by_conformer_key`, `minimum_rule_exempt_conformer_keys`, `minimum_rule_exempt_calculation_keys`); no schema shape, refusal code or warning code changed in any of them. The core's one use of `bundle_source_rules` (`rules.geometry_anchor_refusals`) calls three assertions the new release leaves as they were, and the core imports none of the rest, so no payload, sidecar or key changes.

The 0.232 contract adds three reaction families TCKDB defines itself (`TCKDB_1,1_H2_elimination`,
`TCKDB_1,2_H2_elimination`, `TCKDB_1,2_H_shift`, in the new `TCKDB_REACTION_FAMILIES`); every other listed name is
RMG's. `tckdb_core.reaction_family` holds no copy of the list, so it reads them as listed with no code change. A name
without the prefix (`1,2_H_shift`, `1,1_H2_elimination`, `1,2_H2_elimination`) was a near match before and still is;
TCKDB's suggestion now names the `TCKDB_` family first. The 0.233 contract adds `tckdb_schemas.output_log_ending`
(`judge_output_log_ending`) and the advisory warnings `output_log_cut_off` and `output_log_ends_in_failure`; the core
does not call it, and a warning TCKDB returns is recorded in the sidecar like any other. 0.233.1 adds the refusal
`current_password_incorrect` on a route no producer uses. No payload or idempotency key changes; a sidecar can differ in
those two server warnings and in the names suggested for a near match. The live-gate kit (`tckdb_core.testing.live`)
counts artifacts with `bytes_min=0` in place of `has_sha256=true`, which TCKDB removed from the artifact search (client
0.300.0) and now refuses with 422.

The 0.221 contract ships `tckdb_schemas.method_keys` (`method_comparison_keys`, the rule for when two spellings of a method
name are one method, which TCKDB's method warning and job binding also use), and the backend's private `_method_keys`
is gone, so the core's replica of it is removed. `method_families.strip_spin_prefix`, `BACKEND_SPIN_PREFIXES` and
`BACKEND_NOT_SPIN_PREFIXED` are replaced by `method_families.level_method_name`, which reads the spin prefix off
`method_comparison_keys` (the name minus a `ro`, `r` or `u` prefix exactly when that function adds it) and keeps no rule or table
of its own; `spin_prefix_in_doubt` imports `NOT_SPIN_PREFIXED` and `SPIN_PREFIXES`. The Gaussian log reader
(`ess_logs.gaussian`) names a level through it: over every name of TCKDB's method table with each prefix, dispersion suffix, core
option and RI form (about 17,000 spellings) the result is the one `strip_spin_prefix` gave, except `ROCBS-QB3`, which 0.221
no longer compares as `CBS-QB3` (a recipe of its own): `level_of_theory` names it `rocbs-qb3` (was `cbs-qb3`; its
`spin_treatment` is unchanged), and a log whose steps run at `ROCBS-QB3` and `CBS-QB3` is refused with
`log_steps_at_different_levels` (it was read as one level). `route_level.route_contradicts_level` read a `ro`, `u` or `r` prefix off any route method, so `rpbe/6-31g` agreed with a level `pbe`.
It now takes the two methods as one when their spellings fold to one (`norm_method`) or their `method_comparison_keys`, folded the same
way, intersect, and also when the route method starts with a prefix that is only in doubt (`spin_prefix_in_doubt`: the name is not in
TCKDB's table and not in `NOT_SPIN_PREFIXED`) and the rest folds to the level's method, because ARC writes an open-shell route as `u` plus the
level's method and TCKDB reads no prefix off a method its table lacks (`upw6b95d3` against `pw6b95d3`, and the like: `udsdpbep86`,
`uohse2pbe`, `uthcth`, `ump4sdq`; TCKDB only warns on such a mismatch). Which route and level pairs change, over every method of
TCKDB's table with each prefix, with and without hyphens: a route `rpbe` against a level `pbe`, `rscan` against `scan`, `r2scan` against
`2scan` and `rocbs-qb3` against `cbs-qb3`, which were accepted as a prefix, are now reported (their names are in `NOT_SPIN_PREFIXED`);
a route `pbe1pbe` against a level `pbe0`, a route with a core option or an RI form against the plain method, and a route prefix against a
level that carries the prefix, which were reported, are one method now, as TCKDB compares them. Every other pair, a method TCKDB's
table lacks included, is read as before. `testing.backend_import.backend_method_keys` and its parity tests are removed, and `tools/fetch_tckdb_backend.sh` no longer
fetches `app/services/parameter_reconciliation.py`, which nothing else read. No payload of a released adapter changes through these
(the ARC fixtures build to the same payloads, sidecars and keys); `tckdb-mess`, the one package that reads Gaussian logs for a level (`species.py` names the level with `level_of_theory`, and
`checks.py` reads each log with `read_gaussian_log`, which refuses steps at different levels), is not released, and the barrierless
bundles of its six fixture runs are byte-identical.

The 0.220 contract adds the optional calculation field `output_log_absence` (`OutputLogAbsence.not_produced`: the program wrote
no native output log) and the 422 `calculation_output_log_contradiction` for it beside an `output_log` artifact, or on an assembled
composite. It is provenance only and additive. The core never builds a calculation and states no `output_log_absence`, so a request it
sends omits the field and cannot raise the refusal; the new `tests/test_output_log_absence_not_sent.py` fails when any package source names it, until the repository owner decides whether an adapter states it for a program that writes no log. The 0.219 contract (the `barrierless` block of a computed-reaction kinetics fit, the
`reaction_path_point` and `reaction_path_scan` kinetics source roles, the `RateTreatment` names on a network channel
treatment and `tckdb_schemas.barrierless_symmetry`) is additive and changes nothing the core sends or checks: the
core builds no barrierless payload.

An `output_log` is checked with TCKDB's own banner function before it is sent. The 0.216 contract ships
`tckdb_schemas.output_log_signature` (`OUTPUT_LOG_SIGNATURES`, `OUTPUT_LOG_SIGNATURE_WINDOW` = 4096, `output_log_program`):
TCKDB refuses an `output_log` whose first 4096 bytes carry no program banner it knows (422
`output_log_signature_unrecognized`; inside a bundle that refuses the whole deposit), and it knows PySCF
(`PySCF version`, from 0.216) and TeraChem (`TeraChem v`, from 0.218; the core copies neither banner, so the pin is the only change). The new module `tckdb_core.artifact_signature` (`output_log_program_of_file`) imports that function; the core copies
no banner. `TCKDBUploaderBase._screen_output_log` is the check a producer runs when it plans a file: a file that fails it is
reported with the new code `output_log_signature_unrecognized` (a `CoreWarning`; context `action: sent_as_ancillary`, the
`program` the calculation is sent as, the `filename` and the name it is `sent_as`) and the producer sends it as an
`ancillary` artifact instead. `_prepare_artifact_upload`, which every posted artifact passes, is the last gate: an
`output_log` it finds unrecognised goes up as `ancillary` with the same finding in its sidecar, so a direct caller of
`submit_artifact_batch_for_calculation` is not refused either (the outcome's `kind` is then `ancillary`).
`coerce_artifact_filename` now coerces an `ancillary` name too: one with an extension that kind takes (`.txt`, `.csv`,
`.yml`, `.yaml`, `.json`, `.dat`) is kept, any other gets `.txt` appended (`pyscf.log` -> `pyscf.log.txt`; the content is
unchanged), because the `ancillary` kind does not take `.log`; `constants.ANCILLARY_ALLOWED_EXTS` is TCKDB's own list.
`_read_artifact_file` is split into resolving and `_encode_artifact_file`. A log that TCKDB recognises is sent exactly as
before, so no payload of a recognised log changes. `_screen_output_log` and the diversion of the `ancillary` file need
`artifact_kind_enabled` to allow `ancillary` where `output_log` is enabled, which it already does. The core's tests accept
every log (`conftest._every_log_is_recognised`) except `test_output_log_signature.py`, which runs the shipped function. The 0.214.1 contract makes TCKDB compare a
declared `spin_treatment` with the restricted reference of a Molpro coupled-cluster deck whose SCF step is `hf`/`rhf` or
absent; `deck_spin` already states exactly that value for an `hf`/`rhf` card and none for a deck with no SCF card, so
no value it returns can be reported (tests added in `test_deck_spin.py`). The 0.215 contract ships the species identity
key, the SMILES reading and the isotope helpers (`tckdb_schemas.chemistry`, which needs RDKit and so `tckdb-schemas[chem]`);
the core builds no species identity and does not depend on RDKit, so it keeps its own table of most abundant isotopes
(`isotopes.MOST_ABUNDANT_ISOTOPE`), now compared with TCKDB's `most_common_isotope` by
`tests/test_isotope_table_parity.py` wherever RDKit is installed. No code of the core changes. The 0.207 contract changes nothing the core
sends: a `rights.license` of `CC-BY-4.0` also covers `CC-BY-NC-4.0` (the core passes `config.rights` as stated, with
no matching of its own); the seven `network_table_*` refusals and the `tabulated` model kind belong to
`/uploads/networks/pdep`, which the core validates against the shipped schema and builds nothing for; and
`species_smiles_dative_acceptor_hydrogens` concerns a SMILES, which the core never builds. The 0.204 contract accepts a one-electron
Hartree-Fock energy that states no `ri_approximation` (or `none`), `aux_basis` or `cabs_basis` where the declared
kinetics level states them, one way only (a value the Hartree-Fock level states must equal the declared one), and adds the server
warning `one_electron_hf_ri_approximation`, which the core does not use. The 0.202 contract makes
`thermodynamic_target` and `enthalpy_reference_kind` optional on a thermo record (TCKDB accepts a record without
either, with the warning `thermo_target_not_stated` or `thermo_enthalpy_reference_not_stated`, and cannot approve
it until the field is stated) and drops `require_thermo_target`, `W_THERMO_TARGET_REQUIRED` and
`W_ENTHALPY_DECLARATION_ABSENT`; the core uses none of them and the 0.202 to 0.207 contracts change nothing else it sends
(see the ARC adapter's changelog for the rules that moved). The 0.208 contract (zstd artifacts) is the next paragraph.
The 0.213 contract ships the sum checks of a kinetics record to producers (`kinetics_sum_groups`, `ea_to_kj_mol` and the
table `EA_TO_KJ_MOL`, and `tckdb_schemas.fragments.kinetics_plog.kinetics_sum_refusal`; 0.214 adds `kinetics_sum_warnings`, the
warnings the server stores, in its order, with no schema change); the core builds no kinetics and
uses none of them, and the replicas of the repository's adapters were not in the core. The 0.212.1 contract stores a program
under its one canonical spelling (`Q-Chem` for `qchem`, `QChem` or `q-chem`), a server-side rewrite that changes no request
the core builds. The 0.209, 0.210, 0.211 and 0.212 contracts change nothing the core sends (0.211.2 adds the 422 `kinetics_additive_component_needs_group`, and 0.212 the model kind `multi_plog` with `plog_terms`, which the core, building no kinetics, does not use; a standalone kinetics request is validated against the shipped schema, which accepts it). 0.210 adds the 422 `kinetics_arrhenius_a_not_positive` (a
lone Arrhenius expression needs a finite A above zero; a term of a sum may have either finite sign), which a producer
checks with `tckdb_schemas.fragments.kinetics_arrhenius.arrhenius_a_refusal`: the core builds no kinetics, and
validates a standalone kinetics request against the shipped schema as before. 0.209 gives `EnergyTransferIn` an optional
`scientific_origin` and `literature`; the core builds no transport. TCKDB's Q-Chem log binding and Hessian reading, its
kinetics source-geometry rubric are server-side and change no request. Its `program_key` fold of a software banner
(0.210.5: `Q-Chem`, `QChem`, `Q_Chem` and `qchem` are one program) reaches `software_release.split_version_banner`
through the shared `SoftwareReleaseRef` rule, so `qchem` with the banner `Q-Chem 6.1` splits to the version `6.1` and
raises no `software_release_name_looks_wrong`; a banner that names another program is kept whole. A payload that carries
a Q-Chem banner therefore differs from one built from a tckdb-schemas before 0.210.5 (the splitter's output is in the
payload hash, and so in the idempotency key).
0.211 adds the sum checks of a rate (422 `kinetics_arrhenius_sum_not_positive` and `kinetics_arrhenius_sum_units_differ`, and the stored warnings `kinetics_arrhenius_sum_not_positive_in_window` and `kinetics_arrhenius_sum_near_cancellation`, judged by `tckdb_schemas.fragments.kinetics_arrhenius.judge_arrhenius_sums`) and a warning for a Hessian stored rotated into its geometry's frame (`hessian_frame_aligned_to_input_geometry`); the core builds no kinetics and sends no Hessian, and TCKDB's source-geometry rubric for a thermo, statmech or transport record (#1145) is server-side, so none of it changes a request.
TCKDB from df7b28e4 hashes each attached file as its raw content, so a resend that changes only the transport form
(identity against zstd, another zstd level) replays the stored response when that TCKDB stored the key.
`upload_idempotency_conflict` stays for older servers, and for any keyed request that carries a file (a bundle with an
inline log as much as an artifact post) stored before that deploy: such a key has no fallback, so every retry under it,
byte-identical or not, answers 409 until it expires after 30 days. The registry text and the finding's message say so
and no longer promise that a rerun replays.

Logs travel as zstd frames. TCKDB reads an artifact with `content_encoding: "zstd"` as one complete zstd frame of the
file in `content_base64`, with the raw file's `sha256` and `bytes` beside it, on every route that takes artifacts
(`/uploads/computed-species`, `/uploads/computed-reaction`, `/uploads/networks/pdep`, their `/jobs` counterparts and
`/calculations/{ref}/artifacts`), and stores and serves the raw file. `TCKDBArtifactConfig.content_encoding` is `"zstd"`
by default and `"identity"` sends the file as it is; any other value raises `ValueError`. Under `zstd` a file read inline
by `_read_artifact_file` and every file of an artifact request (`_artifact_batch_bodies`) is the client's `zstd_wire_fields`
at `DEFAULT_ZSTD_LEVEL` (the core compresses nothing itself), and `PreparedArtifactUpload` carries `content_encoding` and
`zstd_level`. `max_size_mb` and TCKDB's per-artifact and per-request caps are sizes of the raw files. A calculation's
files are cut into requests as `TCKDBClient.upload_artifacts(batch_by_calculation=True)` cuts them: a request ends when
the next file would take the frame bytes (decoded, not base64) past `INLINE_TOTAL_BUDGET_BYTES` or the raw bytes past
`MAX_TOTAL_UPLOAD_BYTES` (200 MiB), and a file sent as it is counts as its size on disk against both. A zstd file is
compressed once while the plan is cut, and its frame is held only until its request's body is built. The pre-POST check
of an artifact batch validates a zstd item in the form it is posted in, with the real frame (the published model decodes it
and compares the raw file with the declared `sha256` and `bytes`), so a file that changed after it was planned is a finding
before any request and, when the check is off, fails its request before the frame is sent. The contract kit's
`artifacts_request_bodies` builds the same bodies. The new module `artifact_wire` holds what the three share.
The refusals TCKDB adds (`artifact_decompression_failed`, `artifact_decompressed_too_large`,
`artifact_zstd_declaration_missing`) are recorded as the sidecar's `server_error_code` like any other; the core maps
no server code for them, so there is nothing to register (it does map 409 `idempotency_conflict`, below). TCKDB hashes a request body as sent, so the same idempotency key with a
body in the other encoding, or a frame made at another level, is 409 `idempotency_conflict`. The core keys on the raw
content, not on the transport form: `IdempotencyInputs.from_payload` hashes a copy of the payload in which every attached
file (`raw_content_view`: any mapping holding a `content_base64`, as an identity or a zstd entry) is reduced to its
`kind`, `filename` and the raw file's `sha256` and `bytes` (an identity entry that states neither has them taken from its
content). The key of the files posted after a bundle (`artifact_batch_digest`) is over the same raw facts. So the same
files have the same key under `zstd` and `identity`, at any level and from any `zstandard` release; a changed, renamed
or re-kinded file has another key. Bundle keys change with this release (the key of a bundle that carries an inline file
was over the file's base64 text before). A 409 `idempotency_conflict` (TCKDB holds a request under the key with another
body, keeps it and stores nothing from this one) is the new `CoreWarning` code `upload_idempotency_conflict`, with
`server_error_code` `idempotency_conflict`, in the sidecar of the refused request: a bundle or record, a batch of logs posted on
its own, or the bundle that a log was posted after (where it replaces `artifact_not_attached` for that file). It states no single
cause, and the text follows what the request carried. A request with an inline file has a key over the files' raw
`sha256` and size, so either an earlier run sent the same files in another `artifacts.content_encoding` or as another zstd frame
(a server that hashes the body as sent), or a client timeout let the request race its own replay and the other attempt was
stored; the text says to run the upload again, with the earlier `artifacts.content_encoding` if it was changed, which replays
the stored response and, for a bundle, then posts the logs this run did not (a refused bundle posts none, so the record it
stored stays reference tier until then). A request with no file has a key over the whole body, so the text names only the timeout race. The finding for a
posted log says "an earlier request under this key". Another 409 is unchanged, and strict mode still raises. A retry within one run resends the request
object it built, byte for byte, and a bundle's payload file holds the frames that were posted; the artifact batches have no
written body, a rerun compresses the files again and the frame is the client's own, so it is the same bytes for the same
client and `zstandard` build. The payload hash of a bundle with an inline log is that of the file's digest and size, so
TCKDB records a re-upload of an earlier run of it as a new deposit.

The pre-POST check of an artifact batch validates one item at a time (so one frame is held at a time, for the item's own
index in a finding, `artifacts/<i>`, counted within the calculation's group of files and prefixed with its handle when the plan
has more than one group), and a file that was deleted or cannot be read after it was
planned is a finding of its own (`could not be read after it was planned`) like one that changed. `pydantic>=2.7` is now
required (tckdb-schemas 0.208 needs it: the serialization context a decoded zstd artifact is dumped as its frame under).

TCKDB's reference-tier wall (a thermo, kinetics, statmech, transport or network solve record that no calculation with
an output log backs is left out of every default read, counted in `reference_tier.not_shown`, and answers a read by
id with 404 `record_is_reference_tier`) reaches the core only through the live-gate kit, `tckdb_core.testing.live`
(`LiveTCKDB`): `get` raises `TCKDBReferenceTierError` at once instead of waiting on the 404 as on a lagging commit,
and takes `include_reference="true"` to read such a record; `total` adds `reference_tier.not_shown` to a list's
`total`; `counts()` adds `species_entries_reference_only` and `reaction_entries_reference_only` (the entries a browse
leaves out, from `request.reference_tier.not_shown`). That kit is the only place the wall is read; the upload pipeline
reads no record back from TCKDB. The pipeline itself changes in this release as the next paragraph says (logs are posted
after a bundle, and an offline config stops an artifact request).

Calculation logs are uploaded by default. `TCKDBArtifactConfig.upload` is `True` (the kinds stay `("output_log",)` and
`max_size_mb` 50), so a config with no `artifacts` and one whose `artifacts` omit `upload` upload them; only an explicit
`upload=False` turns it off. A record whose calculations carry no output log is reference tier at TCKDB, so a run
uploaded with the defaults sends its logs. A producer may post a log after the bundle instead of inlining it: the bundle routes
(`/uploads/computed-species`, `/uploads/computed-reaction`, a body limit of 100 MiB behind TCKDB's proxy) would be
passed by a reaction of many large logs, and TCKDB stores a bundle's calculations and their logs as separate requests
anyway. What a producer inlines is the producer's choice (the ARC adapter keeps each freq calculation's log inline,
because TCKDB checks the Hessian method against an inline log at deposit and only warns for a later attach), and it is
part of the payload and so of the idempotency key. `_write_and_upload` takes
`artifacts=` (a list of `ArtifactPlanItem`: the bundle-local calculation key, the owner's label, the kind and the local
path) and `output_doc=`; when the bundle is `uploaded` it posts each calculation's files to
`/calculations/{calculation_ref}/artifacts` by the `calc_` ref the response returned (`calculation_key_refs` of a
computed-reaction response; the `calculation_ref` of each conformer's primary and additional calculations in a
computed-species response, read by the new `extract_bundle_calculation_refs`; `UploadOutcome.calculation_key_refs`
holds both now). One request per calculation, through the existing batch path, so a refusal of one calculation's files
does not stop the others; the outcome's new `artifact_outcomes` lists each file's `ArtifactUploadOutcome`. A file that
is not attached (the post failed or was refused, for example 409 on a calculation already approved or 403 on one the
caller does not own, or the response named no ref) is the new `CoreWarning` code `artifact_not_attached` in the bundle's
sidecar and a warning log line; the bundle stays `uploaded`, a record citing the calculation for an energy or frequency
role stays reference tier until the log is attached. A re-run retries it only within TCKDB's 30-day idempotency window
(`backend/app/services/idempotency.py`) and only when the failure was not a refusal: a 409 on an approved calculation and
a 403 are permanent. The finding carries the `calculation_ref`, so the log can be attached by that ref. The files posted
after a bundle go under keys built from the calculation ref and a digest of the files' calculation, kind, name, sha256 and size, and the payload and key of
the bundle do not depend on them. An unexpected error while posting one calculation's files (an unreadable file, a
sidecar that cannot be written) is handled the same way in both modes: that calculation's files are recorded as
`failed` with `artifact_not_attached`, the other calculations are still posted and the bundle stays `uploaded`; only
strict mode raises, after every calculation is recorded (non-strict mode used to raise it and lose the outcome). Each planned file is paired with the outcome made for it, not with the outcome at the same position
(the batch method lists the files it skipped in preparation before the ones it posted): a file with no outcome is
reported as not attached, never dropped, and a planned file that went missing or grew past the cap before the post
is a finding too. Nothing is posted for a partial bundle, a bundle that did not upload, or an offline
config. The top-level `TCKDBConfig.upload=False` still sends nothing and now also stops an artifact request itself:
`_prepare_artifact_upload` skips with `config.upload is False` (it checked only the artifact switch before, so a caller
that passed a calculation ref to an offline config would have posted). The suppression of the standalone artifact
upload in the bundle modes is gone (`_BUNDLE_MODES_WITH_INLINE_ARTIFACTS`): a bundle mode posts a calculation's file
by ref like conformer mode. `_read_artifact_file` (the inline form, for an input deck) and the new
`_resolve_artifact_file` (a file's path, or `None`) take `warnings=` and report a file that is missing or over
`max_size_mb` as a warning log and, when a list is passed, a sidecar finding with the new `CoreWarning` codes
`artifact_file_missing` and `artifact_over_size_cap` (`context.source` `tckdb_core_self_check`; the missing file was
logged at debug level and the oversize one had no finding before). Neither finding says the record is reference tier:
that holds only for a calculation cited for an energy or frequency role.

New modules (`reaction_family`, `thermo_target`), which the ARC adapter 0.15.26 calls, new names in `level_rules`
and the testing kit, and changes to existing functions in `level_rules` and `rules`:

- `reaction_family`: `classify_reaction_family(name)` sorts a name as TCKDB does, as a `ReactionFamilyStatus`
  whose `kind` is `ReactionFamilyKind.ABSENT`, `LISTED` (with the listed spelling in `canonical`), `NEAR_MATCH`
  (not listed and `suggest_reaction_families` returns names, the criterion of `reaction_family_near_match`;
  the names are in `suggestions`) or `NOT_LISTED`. `reaction_family_fields(family, source_note)` returns the
  `reaction_family`, `reaction_family_source_note` and `reaction_family_not_listed` fields of a reaction block:
  a listed name (any spelling or alias TCKDB reads as listed) as its listed name; a `NOT_LISTED` name with the flag and
  its note (raises `ValueError` without a note); nothing for a near match, because the flag would skip the check
  that exists to catch a misspelling and without it TCKDB refuses the name. The flag is never set for a listed
  name or a near match. `is_listed_reaction_family` and `suggested_reaction_families` expose the same list.
- `thermo_target`: `thermodynamic_target(kind, conformer_key=..., conformer_group_ref=..., declared_by=...)`
  builds the `thermodynamic_target` block of a thermo record and refuses a block `tckdb-schemas`' own rule
  refuses. A producer that states no target leaves the block out; TCKDB then records `thermo_target_not_stated`.
  The module docstring says so (it cited a refusal code TCKDB no longer has).
- `deck_qualifiers.stateable_qualifiers(method, values)` returns the qualifiers a level at `method` states and the
  fields read but not stated: `pno_truncation` is held back from a Hartree-Fock or density-functional method, which has
  no PNO-truncated step. `method_families` gains `is_hartree_fock(name)` (`hf`, `uhf`, `rhf`, `rohf`, a dispersion
  suffix read through; TCKDB's table gives all of them the family `wavefunction`, so the family alone cannot tell
  Hartree-Fock from a correlated method) and `pno_truncation_applies(name)`. `qualifiers_from_deck` reads syntax
  whatever the method; the method rule is `stateable_qualifiers`. A producer that passes its result to a level states
  no `pno_truncation` for such a level, so the hash of a payload that holds one is the hash of a level without it.
- `rules.kinetics_energy_level_assessment` (an existing function). A one-electron participant's Hartree-Fock link, and
  its stated level, may leave out `ri_approximation` (or state `none`), `aux_basis` and `cabs_basis` where the
  declared correlated level states them: an energy computed with exact integrals uses none of them. It runs one way:
  a value the Hartree-Fock level states must equal the declared one, so an `ri_approximation` it states that the
  declared level does not, or another one, declares nothing. The method, `pno_truncation` and `core_treatment`
  are ignored; the basis, dispersion, solvent and `relativistic_hamiltonian` are compared. Every correlation
  term vanishes for one electron, so HF with exact integrals equals the correlated energy in the same orbital basis;
  an F12 level's HF energy lacks the CABS singles correction (small: about 0.05 mEh for H in cc-pVTZ-F12), and an
  `ri_approximation` the Hartree-Fock level states leaves a nonzero two-electron energy for one electron (about
  0.7 mEh for H with RIJCOSX in cc-pVTZ-F12).
- `level_rules` gains `HF_OMISSIBLE_FIELDS` (TCKDB's constant of the same name; `tckdb-schemas` does not ship it, and a
  test compares it with the backend's source), `hf_omitted_fields(hf, declared)` (the fields a Hartree-Fock level
  leaves unstated and the declared level states) and `drop_hf_unstated(hf, declared)` (both levels without the
  omissible fields the Hartree-Fock level leaves unstated).
  `testing.backend_import.backend_level_rule_constants(*names)` reads tuple constants from the backend's
  `app/services/calculation_levels.py` as text. `tools/fetch_tckdb_backend.sh` fetches that file.
- `testing.contract_pin.assert_pyproject_bounds_schemas_to_the_targeted_line` takes `extras` (default none), the extras the
  `tckdb-schemas` dependency names: the ARC adapter's is `tckdb-schemas[chem]`. Core itself needs no RDKit.
- `level_rules.levels_agree` (an existing function): a method that names a Molpro energy line more closely
  (`mrci+q`, `mrci-f12+q`, `ccsd(t)-f12a`, `ccsd(t)-f12b`; new `METHOD_REFINEMENTS`) agrees with the method it
  refines (`mrci`, `mrci-f12`, `ccsd(t)-f12`) when it is the first argument; it does not agree the other way
  round, and any other difference is still one. A pair that agreed before agrees now; a pair that disagreed can
  now agree only in that one direction.
- `rules.kinetics_energy_level_assessment` (an existing function) compares each stated level with the declared
  one as `levels_agree(declared, stated)`, so a job level that names a refined method (`ccsd(t)-f12b`) is
  declared for a producer that stated the plain `ccsd(t)-f12`. The stated level is the second argument.
  `KineticsLevelAssessment` has a new field, `refinement_differing_calculations`: when no level is declared
  because a link's method refines the method of the level it is held against, or is refined by it (`mrci+q` beside
  `mrci`), the link is reported there and no longer in `qualifier_differing_calculations` (which keeps the links that
  differ in a typed qualifier alone). A link refined by the reference was reported in neither field before.

Code tidy-ups, no payload change. `tckdb_core.xyz` gains `normalize_xyz_text` (moved from the ARC adapter; it adds the
atom-count and comment header to an atom-only xyz text) and `packed_lower_triangle_length` (the length of the packed lower
triangle of a Cartesian Hessian); `tckdb_core.physical_constants` gains `KCAL_MOL_TO_KJ_MOL` (4.184).

New module `tckdb_core.deck_spin`: `spin_from_deck(program, text, *, multiplicity, method=None)` reads the SCF reference a
job's recorded input deck states (Q-Chem `UNRESTRICTED`, the method prefix of a Gaussian route, ORCA `RHF`/`UHF`/`ROHF`
keywords and `HFTyp`, the Molpro SCF command, the CFOUR `REF` keyword) as TCKDB's `spin_treatment`, with the program's
own semantics and the multiplicity applied; `restricted` is never returned for an open shell, and two different
statements state nothing. A Q-Chem block of a multi-job deck with no keyword takes the manual's default and must agree
with the others. A Molpro deck is read as the reference the method is built on: `hf`/`rhf`/`ks`/`rohf` give `restricted`
(singlet) or `restricted_open`, `uhf`/`uks` give `unrestricted` (and decide over an earlier `hf`), a `df-` or `ldf-` prefix is
dropped from every command, and a multireference command (`casscf`, `mrci`, `mrci-f12`, `rs2`, `caspt2`, `nevpt2`) or
`ump2` after a restricted card on an open shell (the manual is ambiguous) states nothing (`DeckSpin.not_stated`); the
mapping is the constants `MOLPRO_SCF_COMMANDS`, `MOLPRO_UNRESTRICTED_SCF_COMMANDS`, `MOLPRO_MP2_COMMANDS` and
`MOLPRO_MULTIREFERENCE_COMMANDS`. It reads program syntax and no producer's
key. Nothing in the core's own requests changes; the ARC adapter's payloads do (see its changelog).

`ancillary` is an implemented artifact kind (`IMPLEMENTED_ARTIFACT_KINDS`): a file a producer records beside a
calculation that is not the program's own log, which TCKDB stores and parses nothing of. `config.artifact_kind_enabled(kinds,
kind)` says whether a producer's `artifacts.kinds` asks for a kind; an `ancillary` file is asked for by name or by
`output_log` or `input`, so it is sent wherever the log or the input deck is. No request the core builds on its own changes.

The sidecar of an `ancillary` artifact is named by the file too:
`{species}.{calculation}.ancillary.{filename}-{sha256[:8]}.artifact.meta.json` (the other kinds keep
`{species}.{calculation}.{kind}.artifact.meta.json`). A calculation can have several ancillary files (a producer's hand-over
document, a deck, a diverted log, two diverted IRC logs), and they used to overwrite one sidecar, losing the finding
`output_log_signature_unrecognized`. `submit_artifacts_for_calculation` and `submit_artifact_batch_for_calculation` take an
optional `calc_role`, which the last gate's finding names in its message and `field` (`calculation.<role>.artifacts`; without a
role, `calculation.artifacts`). `submit_standalone` runs every inline `output_log` entry of a finished request
(`artifact_signature.inline_output_log_findings`; a network request's `calculations[].artifacts`) through TCKDB's banner check and
raises `StandalonePayloadError` naming the entry before anything is written, because TCKDB refuses the whole deposit for one and a
finished request is not rebuilt (nothing is diverted).

New module `tckdb_core.kinetics_block`: the producer-agnostic pieces of a kinetics block, moved out of the ARC adapter, so a
second producer builds the same rate fields, source links and interpretation marks. No payload change: every payload, sidecar,
warning and idempotency key the ARC adapter builds is byte-identical. `arrhenius_fields(a=, a_units=, n=, t0_k=, ea=, ea_units=,
tmin_k=, tmax_k=, n_uncertainty=, d_ea=, d_ea_units=, a_uncertainty=, field=)` turns a rate's plain values and TCKDB unit enums
into the Arrhenius and modified-Arrhenius fields of `BundleKineticsIn` and returns `ArrheniusFields(fields, findings)`: the A sign
rule is TCKDB's own `arrhenius_a_refusal` (`fields` is `None` and the last finding is `a_not_positive`), `t0_k` is a required argument
with no default, bounded to (0, 10000] K, and `T0_NOT_STATED`, which a producer passes for a source with no reference
temperature, reads as 1 K, the Ea pair and a magnitude with no unit are left out together, `d_ea` is sent only in
the unit of the Ea sent, and `a_uncertainty` is a multiplicative factor of at least 1. What it leaves out comes back as
`ArrheniusFinding` values (kind `ArrheniusFindingKind`, the quantity in the contract's own names) that the producer words and
reports; they are not warning codes, so no code is added and no warning page changes. `source_calculation_links(reactant_energy_keys=,
product_energy_keys=, ts_energy_key=, ts_freq_key=, ts_irc_key=, path_points=)` builds `source_calculations` from calculation keys,
with the role names taken from `tckdb_schemas.enums.KineticsCalculationRole`; the new `path_points` parameter takes
`(calculation_key, path_ordinal, path_coordinate_angstrom)` and emits `reaction_path_point` links (a role and fields shipped in
tckdb-schemas 0.219). `mark_interpretation(block, sentence, code, sink, context, field=)` appends the producer's closing sentence to
the block's `note` and reports it through a `WarningSink`. `calculation_multiplicities(species_blocks, ts_block)` and
`reused_result_origin(calc_type, reason, producer)` complete the module.

New module `tckdb_core.barrierless` and `kinetics_block.fit_modified_arrhenius`: the producer-agnostic pieces of a barrierless
rate (a computed-reaction kinetics fit with no saddle point, the 0.219 contract). No payload change: nothing calls them yet, and
every payload, sidecar, warning and idempotency key the ARC adapter builds is byte-identical (an offline sweep of every ARC
fixture document in every upload mode, hashed before and after, is the proof). `BarrierlessFacts` is a frozen dataclass of plain
values, one field per field of the contract's `BarrierlessTreatmentIn` (the bond of a scan as `path_coordinate_atom_indices`),
every field `None` (not stated) until set. `barrierless_block(facts)` returns `BarrierlessBlock(block, findings)`: a `None` fact
is left out and nothing is defaulted; a fact or file that belongs to another method is left out and reported as
`FIELD_NOT_FOR_METHOD`; each fact is read into the type the contract states (an integral float is an `int`, a numpy number a Python one, `identical_fragments` a real `bool`, a pair a sequence of two integers; a string or a fraction where a number or integer belongs is a coded `BarrierlessError`, never guessed); and only the symmetry facts TCKDB refuses are left out, one finding per drop naming exactly the fields left out (the parts that agree stay, because the contract takes each alone): one facet count without the other drops that count and the factor, more facets sampled than exist drops both counts and the factor, identical fragments with unequal numbers drops the numbers, `identical_fragments` and the factor, and a factor whose parts are not all stated drops the factor, reported as `SYMMETRY_INCOMPLETE` or `SYMMETRY_CONTRADICTION` (returned `BarrierlessFinding` values for the producer to word, as
`ArrheniusFinding` is; no warning code is added and no warning page changes). The block is then run through TCKDB's own
`BarrierlessTreatmentIn`: a value that model refuses (a correction factor outside (0, 1], an exponent of 2), more than 16 files,
flux files naming two barriers, a method that is not barrierless or an enum value TCKDB does not know is a coded
`BarrierlessError` (`BarrierlessErrorCode`), never sent. `kinetics_artifact(path, kind, *, label=None, mess_barrier_label=None,
content_encoding="zstd")` builds one `KineticsArtifactIn` entry: the extension must be in TCKDB's own
`KIND_ALLOWED_EXTENSIONS` for the kind (a file is refused, never renamed), a `vrc_flux` file states its barrier label and no
other kind does, the file must be UTF-8 text under TCKDB's size limit, and the entry is the shared inline encoding
(`artifact_wire.file_entry`, the zstd frame at the client's default level, which refuses any encoding but `zstd` or `identity`
with a coded `ArtifactEncodingError`: the uploader passes the configuration's, which the configuration limits to those two; the uploader's private `_encode_artifact_file` now
calls the same function, with the same bytes out). `symmetry_findings(block)` takes the block that is sent (the `barrierless` dict or the `BarrierlessBlock`), as the
server judges what it stores, so a factor the builder left out cannot give a mismatch; it calls TCKDB's
`barrierless_symmetry_warnings` only when every part the method needs is in the block and returns its result as
`SYMMETRY_FACTOR_MISMATCH` findings with TCKDB's context (`stated`, `product`, `product_over_kappa`, `tolerance`, `method`); it
never refuses. `fit_modified_arrhenius(temperatures_k,
rate_values, *, t0_k=1.0)` is the unweighted linear least-squares fit of `ln k = ln a + n ln(T/t0) - ea/(R T)`, `R` =
8.314462618e-3 kJ/(mol K), returning `a`, `n`, `ea_kj_mol`, `t0_k`, `tmin_k`, `tmax_k`, the points used and the largest
`|k_fit/k - 1|`; it refuses fewer than three points, a non-finite or non-positive rate, fewer than three distinct
temperatures, temperatures too close together (condition number of the design matrix above `MAX_FIT_CONDITION_NUMBER`, 1e3,
measured on an intercept and the centred, unit-length ln T and 1/T columns, so the verdict does not depend on `t0_k`: 298, 299
and 300 K and 300, 301 and 302 K give 2.1e3, three points over 290 to 310 K 208, over 1000 to 1050 K 284, a 200 to 3000 K table 6)
and a fit whose
parameters or rates are not finite, each with a coded `KineticsFitError`, and marks nothing (a producer that sends the fit says so itself). In
`idempotency`, `mess_barrier_label` joins the fields that identify an attached file in a key (the contract's own field name, on
`vrc_flux` files only); no existing artifact has it, so no existing key moves. The producer-agnostic guard also forbids a
master-equation or sampler keyword or file name in core source. Error texts are ASCII whatever name or value they quote.

New module `tckdb_core.ess_logs` (Gaussian log reader, part 1 of the barrierless upload step). `read_gaussian_log(path_or_text)`
returns a frozen `GaussianLog`: the banner as Gaussian cites itself (`Gaussian 16, Revision C.01`) with its `version` and
`revision` from `software_release.split_version_banner`, the first step's route and charge/multiplicity, the count of `Normal
termination` lines, the final geometry (the last `Standard orientation` block, else the last `Input orientation` block, of the
last step that prints one; atomic numbers, symbols, Angstrom), the last `SCF Done` energy and label, every
`Frequencies --` value of the last step that prints any (the two-dash line only: `Freq=HPModes` prints the same values again in
`Frequencies ---` lines, which are not read, so nothing is counted twice), `Zero-point correction=`, `Rotational symmetry number`,
`Full point group`, the last `S**2 before annihilation` pair and the `B i j F` bond freezes of the echoed ModRedundant section. A
value the log does not print is `None` or an empty tuple, never a default. `job_steps` lists every step of the log (its route, whether
it terminated normally, its last `SCF Done`, whether it printed frequencies or a correlation energy). A log whose steps state
levels (a composite such as CBS-QB3, or a `--Link1--` job that changes the method or basis) is refused, because its values would
belong to different levels. Methods are compared through the routes' `method/basis` tokens, bases through the steps' `Standard
basis:` lines when both print one (a route's `CBSB7` and the generated step's `6-311G(2d,d,p)` are one basis) and through the
routes otherwise; a step whose route states no `method/basis` (the generated `Geom=AllCheck Guess=Read ... Freq` step) counts as the
same level. `require_normal_termination` means every step terminated normally.
`electronic_energy_hartree` is the last step's `SCF Done` energy only when that step printed no correlation energy (MP2 to MP4,
double hybrids, CC, QCI, CI, TD statements: a label then `=`, so the `E2`/`E2'` symmetry labels of a frequency row are not read; lines
before the charge line, the route and title, are not read either; a step with no charge line is read from after its route box) and the job is not ONIOM; it is `None` otherwise, because
`scf_energy_hartree` is the SCF energy and not the total of such a method, and an ONIOM `SCF Done` is a sub-calculation's (a
correlated total is not parsed here). `level_of_theory(log)` gives the route's `method`/`basis` through
`route_level.route_method_basis` and the `spin_treatment` through `deck_spin` (`UB3LYP` is `unrestricted`), or `None` where the route
cannot say (an ONIOM route, or a spin prefix in doubt; a route written `#B3LYP/6-31G(D)`, with no space after the `#`, names `b3lyp`, not `#b3lyp`); the method is named as TCKDB's level reading names it
(`tckdb_core.method_families.strip_spin_prefix`, a replica of the `_method_keys` rule of TCKDB's
`app/services/parameter_reconciliation.py`: a `u`/`r`/`ro` prefix is read through when the rest is a method in the table and the name is not
one of its `_NOT_SPIN_PREFIXED` functionals, so `ub3lyp` gives `b3lyp`, `uhf` and `rohf` give `hf`, `ub2plypd3` gives `b2plypd3` and `rpbe`
and `r2scan` stay; any other name is returned as written). The replica's constants are compared with the backend source and the rule
runs against the backend's own `_method_keys` over a corpus (`tests/test_method_families.py`; `tools/fetch_tckdb_backend.sh` now fetches
that module, which is parsed and never imported). It adds no rule to `deck_spin`. Errors are one `EssLogReadError` with an
`EssLogReadCode` (`not_a_gaussian_log`, `ess_log_file_unreadable`, `log_steps_at_different_levels`, `geometry_malformed`, and, only
when the caller passes `require_normal_termination` or `require_geometry`, `no_normal_termination` and `geometry_not_found`). The
codes are not on a documentation page yet; they are listed on the adapter pages when the barrierless upload step (PR4) surfaces
them. `tests/test_gaussian_log_reader.py` checks that every code is unique and raised by a case. The reader emits no warnings and nothing in the package
calls it yet, so no payload changes and no idempotency key moves. Six sanitised Gaussian 16 logs are the test fixtures
(`tests/fixtures/gaussian/`, guarded by `tests/test_gaussian_fixtures_clean.py`).

## 0.5.23

The one-electron Hartree-Fock exemption in `kinetics_energy_level_assessment` now ignores
`pno_truncation` and `core_treatment` on both sides, for any value, because neither changes a
Hartree-Fock energy. `ri_approximation`, `relativistic_hamiltonian`, the bases, dispersion and solvent
are still compared, and a participant with more than one electron is unchanged. Such a record now gets a
declared level and `one_electron_hf_calculations` instead of `qualifier_differing_calculations`. The
core builds no payload, but a producer's kinetics payload of this shape now carries
`energy_level_of_theory`, which changes its idempotency key. A TCKDB server older than this rule refuses
such a payload (`kinetics_energy_level_contradiction`). New `level_rules.CORRELATION_ONLY_QUALIFIERS`.

## 0.5.22

New module `tckdb_core.deck_qualifiers`: `qualifiers_from_deck(program, text)` reads the four typed
level-of-theory qualifiers (`pno_truncation`, `ri_approximation`, `relativistic_hamiltonian`,
`core_treatment`) from the text of an ORCA or Gaussian input deck, and `agree_with_echo` lets the text
of a log echo veto a field the deck states. A value comes only from a token the deck states, a field
stated with two values is left out and listed, and a compound deck, a deck of the wrong shape and a
Gaussian route with a `!` comment are not read. Every mapped token is one TCKDB's own parsers read.
`DeckQualifiers` has a field, `overridden`, for a stated PNO preset that a numeric threshold overrides: any
key beginning with `TCut` in an ORCA `%mdci` or `%mp2` block. The Gaussian route is split into tokens the
way TCKDB splits it (a space outside parentheses only, after the `#P` prefix and `IOp(...)` are removed), so
a tab or an unbalanced parenthesis no longer states more than TCKDB reads. `NoCOSX` beside `RIJCOSX`, and a
bare `RI` beside another `ri_approximation` token, leave the field out and list it as conflicting; neither
is ever stated on its own. `DKH` and `DKH2` state `dkh2` only when every `%rel` `Order` is 2 or none is
given, and with another order they still contradict another relativistic token (`DKH2 ZORA`).
`tckdb_core.testing.backend_import.backend_deck_qualifier_parsers` loads those parsers for the
comparison test.

New `level_rules.levels_agree(a, b, *, ignore=("spin_treatment",))`: two levels agree when every
field outside the four typed qualifiers is equal and each qualifier is equal or stated on one side
only. `rules.energy_level_declaration` and the stated-level checks of
`rules.kinetics_energy_level_assessment` use it, so a calculation level that carries qualifiers is
still declared against a requested level that states none. The comparison of the links with one
another stays strict, as TCKDB resolves each link to a row. `KineticsLevelAssessment` has a new
field, `qualifier_differing_calculations`: the keys of links that match the others' level (or the
one-electron Hartree-Fock exemption's) except for a qualifier stated on some of them only; such a
record declares nothing, as before. With no qualifier on any level the result is unchanged, and the
core builds no payload of its own, so no payload, idempotency key or sidecar changes.

## 0.5.21

Tracks TCKDB 67a812c (tckdb-schemas 0.177.3, tckdb-client 0.211.0). Requires
`tckdb-client>=0.211,<0.212` (was `>=0.210,<0.211`). The contract kit's `TARGET_SCHEMAS_LINE` is
0.177. Package code is unchanged.

## 0.5.20

No code, payload, idempotency key or sidecar change. The adapters moved from the repository root
into `adapters/`; the core stays at `tckdb_core/`. `NOTICE` now names the ARC adapter's files by
their new paths (`adapters/tckdb_arc/...`).

## 0.5.19

Tracks TCKDB 292e647 (tckdb-schemas 0.177.1, tckdb-client 0.210.1). Requires
`tckdb-client>=0.210,<0.211` and `tckdb-schemas>=0.177,<0.178` (were `>=0.209,<0.210` and
`>=0.176,<0.177`). The contract kit's `TARGET_SCHEMAS_LINE` is 0.177. The core's code is unchanged, but
`method_families.method_family` takes its answer from
`tckdb_schemas.method_families.classify_method`, whose table is version 2 in `tckdb-schemas` 0.177: `gfn2` is `semiempirical`, `wb97xd3` is `dft`
and `mrci+davidson` is `multireference`.

One result changes. The one-electron Hartree-Fock exemption (`ONE_ELECTRON_EXEMPT_FAMILIES`) now
applies under an `mrci+davidson` level, so `rules.kinetics_energy_level_assessment` returns a
declared level, and `one_electron_hf_calculations`, for a one-electron Hartree-Fock participant
beside `mrci+davidson` participants, where it returned none. A payload built from that
declaration (the ARC adapter's kinetics block) differs from the one built before, so its
idempotency key differs and TCKDB records a re-upload of the same record as a new deposit. The
core builds no payload of its own.

## 0.5.18

No payload, idempotency key or sidecar change. Comment and README wording only: the
`PRODUCER_TAG` comment and the README example no longer say every sidecar self-check warning
carries the producer's tag. The producer's own warnings do, when it passes the tag to
`WarningSink`; the core's pre-POST check writes its two codes with `tckdb_core_self_check`.

## 0.5.17

No payload, idempotency key or sidecar change. Log messages from the thermo numerics and the
constraint builder use `--` where they had an em dash, so every string the core raises or logs is
ASCII (`tools/check_runtime_ascii.py`).

## 0.5.16

Requires `tckdb-client>=0.209,<0.210` and `tckdb-schemas>=0.176,<0.177` (were `>=0.208,<0.209`
and `>=0.175,<0.176`), and the contract kit's `TARGET_SCHEMAS_LINE` is 0.176. No payload,
idempotency key or sidecar changes.

## 0.5.15

A calculation's artifacts are cut into several requests when its files total more than 64 MiB,
the way `tckdb-client` cuts them. For a calculation whose files total 64 MiB or less, and a plan
of one calculation (what every public submit method sends), the request, body, key and sidecar
are unchanged. A calculation over 64 MiB now goes out as several requests, the first under the
old idempotency key and the rest under new keys. Atomicity is per request, not per calculation.

Two consequences of how the keys are made, the same as in `TCKDBClient.upload_artifacts`. Only
the first request's key carries the digest of the whole plan
(`<prefix>:<calculation ref>-<digest>:artifact-batch`); a later request's key is
`<prefix>:<kind>-<first 16 hex of its first file's sha256>:artifact-batch-N`. So if a later run
sends a different set of files in a later request whose first file is unchanged, the key repeats
with a different body and TCKDB answers 409 `idempotency_conflict` for that request. Likewise a
calculation over 64 MiB that an earlier core version stored as one request now sends its first
request under the same key with a smaller body, and gets 409 `idempotency_conflict`.

- The request plan (`uploader._artifact_batch_requests`) groups a plan's items by calculation, in
  first-seen order, and starts a new request when adding the next file would take the running
  total of file sizes on disk past `tckdb_client.builders.artifact.INLINE_TOTAL_BUDGET_BYTES`,
  read from the client at call time (the number is not copied here). A file over the budget on its
  own is sent alone. Item order is kept. `_artifact_batch_bodies` yields one `(handle, group, body)`
  per request and builds each body only when it is posted.
- The first request of a calculation keeps its key, `<prefix>:<first calculation key>:artifact-batch`;
  later requests end in `artifact-batch-2`, `artifact-batch-3`, and so on, each through
  `validate_idempotency_key`. The key prefix and `artifact_batch_digest` are unchanged and are still
  computed over every item of the submit call.
- When request k of N fails, the items of the requests before it are recorded as `uploaded` with
  their own request's response, status, request id and warnings; the items of the failed request
  are recorded as `failed` with the error; the items of the requests never sent are recorded as
  `failed` with a `last_error` that says they were not sent because an earlier request failed.
  Strict mode raises after every sidecar is written, so a caller that counts on the exception
  treats the whole calculation as failed although the sidecars of the earlier requests say
  `uploaded`. Before, a failure marked every item failed, which was true while a calculation was
  one request.
- A plan that spans several calculations is reachable only through the private
  `_upload_artifact_batch`. For it, a sidecar's `response_body` and `public_refs` now describe its
  own request, not every request of the plan, and calculations sent before a failure stay
  `uploaded`.
- A file that has gone missing or cannot be read when its request is made fails the request it
  would have joined (the files already waiting for it included, since the request's cut is not
  known without its size); requests that closed before it stay `uploaded` and the later ones are
  recorded as not sent. File sizes are read from disk when the request is made, not taken from the
  prepared `bytes`.
- The pre-upload validation still checks every item before the first request is sent.
- `_post_artifact_batches` returns `(sent, failure)` instead of a list and no longer raises for a
  failed request; its docstring says what `TCKDBClient.upload_artifacts` returns (the body with the
  status, request id and replay flag, but not the headers) and why the core sends through
  `request_json`. `testing.contract.artifacts_request_bodies` cuts a plan the same way.
- `calculation_id` may still be `None`: a calculation is addressed by its `calc_` ref.

## 0.5.14

A failed upload is retried when the failure is transient, and records the server's error code.
No payload any route builds changes, so no idempotency key changes.

- The client `TCKDBUploaderBase._make_client` builds now carries a `tckdb_client.retry.RetryPolicy`.
  New config fields `retry_max_attempts` (default 3, the first attempt included) and
  `retry_backoff_seconds` (default 1.0, the client's `backoff_base`); the first must be an integer
  from 1 to 10 (`config.MAX_RETRY_ATTEMPTS`) and the second a finite number of at least 0, or `TCKDBConfig` raises
  `ValueError`. An upload therefore now makes up to three attempts when it meets a connection
  failure, a timeout, or a 429, 502, 503 or 504, and each replay carries the same
  `Idempotency-Key`. Which requests, statuses and error codes are replayed, the jitter, the cap and
  the `Retry-After` handling are the client's own defaults and are not set here.
  `retry_max_attempts = 1` sends no policy and restores the earlier behaviour.
- A `client_factory` still builds the whole client; the core passes it no policy.
- `timeout_seconds` applies to each phase of a request (connect, each read), not to the whole
  request. A request that makes no progress is given up after `timeout_seconds`, so with the
  defaults one upload can then take about three such timeouts plus the waits; a slow but progressing
  large upload can run longer on each attempt. Each wait is jittered separately and capped at 30 s:
  the first is between 0.5 and 1 times `retry_backoff_seconds`, and the un-jittered wait doubles
  each time. When the server sends `Retry-After` the client waits at least that long, up to 120 s
  per wait, and does not replay at all above 120 s. The readiness probe runs once per uploader, so a
  server that degrades mid-run costs this on every remaining upload.
- TCKDB does not lock an idempotency key while a request is in progress. After a client-side timeout
  both the original request and the replay can run, and whichever commits second is refused with
  `409 idempotency_conflict` and rolled back, so no duplicate record is created. Either the original
  or the replay can be the one refused, so the sidecar can be `failed` with `server_error_code:
  idempotency_conflict` although the data was stored. Running the upload again later returns the
  stored response when the server stored a receipt for the write; a response that carries
  `Idempotency-Receipt: failed` means it did not, and a later run executes the write again.
- The readiness probe is not retried by the client: it keeps its own five attempts and its own
  waits, so its worst case is what it was. When the core builds the client and a policy is set,
  the probe goes through a second client without one (same URL, key and timeout), closed when the
  probe ends; with a `client_factory`, a subclass that overrides `_make_client`, or `retry_max_attempts = 1`,
  the probe uses the one client. The API key is resolved once and handed to the probe client.
- `TCKDBUploaderBase._sleep_between_retries(seconds)` (backed by `uploader.retry_sleep`) is the
  wait between the client's replays; a test rebinds it, as it does `_sleep_between_probes`.
- When a failed upload's exception carries a `code` string (`TCKDBHTTPError.code`), the sidecar
  records it as `server_error_code` and `UploadOutcome` and `ArtifactUploadOutcome` carry the same
  field, for every route and for artifact batches. It is `null` for a connection failure, a
  readiness failure, a locally refused request and a success. Every sidecar now has this key (a
  `null` when unset); other keys are unchanged. `last_error` is unchanged. The number of attempts
  is not recorded: the client does not report it.

## 0.5.13

Checks every request against the shipped contract before it is posted. No payload any route builds
changes, and no idempotency key changes; a request the contract refuses is no longer posted.

- New module `tckdb_core.validation`: `ROUTE_SCHEMAS` (endpoint to contract surface, now the one
  table for all twelve routes; `tckdb_core.testing.contract` and `tckdb_core.standalone` read it
  instead of keeping their own), the cached `Draft202012Validator` per schema, the published
  pydantic models (`request_models()`, `REQUEST_MODELS`, `ARTIFACT_ITEM_MODEL`),
  `request_findings` / `schema_findings` and `PayloadContractError`. Each finding is one line,
  `"<path>: <message>"`: JSON Schema messages are cut at 200 characters (they echo the value),
  a model's prose at 2000, at most 200 findings. jsonschema, the shipped schemas and the models are
  imported on the first check, not by `import tckdb_core.uploader`.
- Public names. Every name `testing.contract` and `standalone` exposed before still resolves
  (`ROUTE_SCHEMAS`, `REQUEST_MODELS`, the four request models and `ArtifactIn` in the kit,
  `MAX_FINDING_CHARS`, `_clip`, `_validator`, `StandalonePayloadError`, ...). Only incidental imports
  are gone: `json` from the kit, and `json`, `lru_cache`, `Draft202012Validator` and `contract`
  from `standalone`. `StandalonePayloadError` is now a subclass of `PayloadContractError`.
- Which check runs. At run time the published model alone decides for a route that has one (the
  conformer, computed-species, computed-reaction and transition-state routes, and each item of an
  artifact batch), because the server runs that model in pydantic's lax mode: `species_entry.charge:
  "0"` is accepted by the server and by the model, and refused by the JSON Schema ("not of type
  integer"). A route with no published model (the seven standalone record routes) is checked
  against its shipped JSON Schema. The test kit's `assert_request_is_accepted` is unchanged and
  stricter (model, then schema), so a builder stays held to the schema in tests.
- `TCKDBUploaderBase._upload` and the artifact batch upload check the request first, before the
  API-key lookup, the readiness probe and the POST. A request that fails is not posted. The payload
  file stays on disk; the sidecar is `failed` with `last_error` starting `payload_failed_local_validation:`
  and the first finding (so the one line a sweep prints says what disagreed, the model's own wording
  and remedy included, without pydantic's `Value error, ` prefix), and a warning with that code
  (new `CoreWarning`; `source` is `tckdb_core_self_check`) carrying the endpoint, the contract, the
  stable refusal codes found in the findings (`refusal_codes`) and the first 20 findings in full.
  `response_status_code` stays empty, so it cannot be read as a server refusal. The outcome is
  `failed`; strict mode raises `PayloadContractError` after the sidecar is written.
- An artifact plan is checked whole before any of its batches is posted, from the prepared metadata
  (kind, filename, sha256, byte count, non-empty content) with `ArtifactIn`: no file is read or
  base64-encoded a second time.
- A bug in the checker never blocks an upload: if it raises, the error is logged, the sidecar gains
  a `payload_local_validation_unavailable` warning (new `CoreWarning`), and the request is posted
  unchecked, strict mode included.
- New config field `TCKDBConfig.validate_before_upload` (default `True`); `False` posts whatever was
  built, as before. Turn it off when the installed tckdb-schemas is not the one the server runs.
- `pydantic>=2.6` is now declared (tckdb-schemas already requires it).
- `submit_standalone` still validates before it writes anything and raises regardless of the switch.
- The check shares the limits of the test kit: no route-handler rules, no `format` keywords.
  Cost: building a validator takes 2 to 300 ms per schema, once per process; a check of the
  largest golden payload (a 78 KB computed-reaction request) takes about 11 ms.

## 0.5.12

The submit sequence every route shares moves into the base class. No payload, endpoint,
idempotency key, file name or sidecar changes.

- `TCKDBUploaderBase._write_and_upload(*, payload, kind, endpoint, label, project_label,
  species_label, conformer_label, log_name="", subdir=None, warnings=None, is_partial=False,
  attach_rights=True)`: sets `config.rights` on the payload (overwriting a `rights` it has),
  builds the idempotency key from the finished payload in the producer's namespace, writes the
  payload and a `pending` sidecar, logs the write, and finishes as `skipped` when upload is off
  (always, for a partial record) or uploads through `_upload`. A producer's submit method builds
  and checks the payload, then returns this call.
- `TCKDBUploaderBase._attach_rights(payload)` and `_idempotency_key(payload, *, kind,
  project_label, species_label, conformer_label)` are now methods of the core class.
- `submit_standalone` ends in `_write_and_upload`. Its "payload written" log line has the same
  message as before, but the record's `msg` now carries the route kind (`TCKDB thermo payload
  written: %s (key=%s)`) and its `args` are `(path, key)` instead of `(kind, path, key)`.

## 0.5.11

Adds the standalone record routes. No payload an existing route sends changes, and no existing
idempotency key changes.

- `tckdb_core.standalone` and `TCKDBUploaderBase.submit_standalone(kind, payload, *, label,
  qualifier=None, project_label=None, warnings=None)`: post a request a producer already built to
  `POST /uploads/thermo`, `/uploads/kinetics`, `/uploads/statmech`, `/uploads/transport`,
  `/uploads/reactions`, `/uploads/networks` or `/uploads/networks/pdep`. It adds `config.rights`
  (a request stating different rights is refused), validates the request against the route's shipped
  JSON Schema and raises `StandalonePayloadError` before anything is written when it fails, then
  writes the payload and sidecar and uploads with the same readiness probe, idempotency key,
  sidecar bookkeeping and strict mode as the other routes. The core builds none of these requests.
  The schema checks shape only; the route handlers' rules are not run. tckdb-schemas publishes no
  pydantic model for these requests.
- New constants for each route (`THERMO_ENDPOINT`/`THERMO_KIND`, `KINETICS_*`, `STATMECH_*`,
  `TRANSPORT_*`, `REACTION_*`, `NETWORK_*`, `NETWORK_PDEP_*`), a `PayloadWriter` subdirectory for
  each, and `standalone.STANDALONE_ROUTES`. Sidecars carry the kind as `payload_kind`. As with
  every sidecar the core writes, `tckdb-client` 0.208 replay does not replay them (it accepts only an
  integer `bundle_format_version` of 1; the core writes `"0"`).
- Test kit: `ROUTE_SCHEMAS` gains the seven routes. `assert_request_is_accepted` runs the pydantic
  model only for a route that has one in `REQUEST_MODELS`, then the JSON Schema. An adapter's own
  pin test, which names its routes, is unaffected; the core's pin test requires an endpoint constant
  for each entry.
- `jsonschema>=4.18` is now a runtime dependency (it was in the `[test]` extra, which no longer lists it).
- A `qualifier` is part of the payload's file name as well as its key, so two records under one label do not overwrite each other. A finding's message is cut at 200 characters, and a label that makes the key exceed 200 characters raises `StandalonePayloadError`.
- Not added: `POST /uploads/thermoml` (a ThermoML document ingest), the contribution bundle routes, the
  submission rights-attestation and supersede routes, and `/jobs/*`.

## 0.5.10

No behaviour change for existing callers; released with adapter 0.15.10.

- `TCKDBUploaderBase` gains `submit_artifacts_for_calculation` and
  `submit_artifact_batch_for_calculation`, the standalone artifact submit path
  (`POST /calculations/{calculation_ref}/artifacts`). They take the species label, the
  calculation's `calculation_ref` (and optionally its integer id) and `(kind, file_path)` pairs;
  the project label comes from the config or from `_project_label_for(output_doc)`. The skip
  rules, sidecars, batch grouping and idempotency keys are those the pipeline already used.

## 0.5.9

No behaviour change for existing callers; released with adapter 0.15.9.

- Helpers that a producer package imports now have public names. The underscore names remain as
  aliases of the same objects: `keys.safe_key_part`, `keys.local_key_for_actor`,
  `keys.calc_prefix_for_actor`, `keys.KEY_PART_RE`, `isotopes.xyz_symbols`,
  `isotopes.SMILES_ISOTOPE_RE`, `payload_writer.utcnow_iso`, `outcomes.PreparedArtifactUpload`,
  `outcomes.ArtifactBatchResult`, `constants.OUTPUT_LOG_ALLOWED_EXTS`,
  `uploader.coerce_artifact_filename`, `uploader.artifact_batch_digest`,
  `uploader.artifact_batch_idempotency_prefix` and `uploader.preflight_sleep`. The two classes'
  `__name__` changed with them.
- `config.VALID_ARTIFACT_KINDS` is read from `tckdb_schemas.enums.ArtifactKind` and so gains
  `hessian`, which the hand-kept copy lacked. `constants.VALID_TCKDB_ORIGIN_KINDS` and
  `constants.OUTPUT_LOG_ALLOWED_EXTS` are read from tckdb-schemas too; their values are unchanged.
- Test kit: `tckdb_core.testing.stubs` (`StubClient`, `StubResponse`, `SequencedReadyzClient`,
  `upload_calls`) and `tckdb_core.testing.contract_pin` (the four assertions of a package's
  contract-pin test; the route assertion checks the routes an adapter names, which can be a
  subset of the kit's table).
- The core calls its helpers by their public names, so patching the public name in a test
  takes effect.
- The packages ship a `NOTICE` that attributes the code and data ported from ARC.

## 0.5.8

No behaviour change in this package; released with adapter 0.15.8.

## 0.5.7

No behaviour change in this package; released with adapter 0.15.7. The tckdb-schemas and client bounds and `TARGET_SCHEMAS_LINE` moved to 0.175 / 0.208.

## 0.5.6

`TCKDBConfig.rights` holds the upload's `rights` fragment (license, the depositor's attestation, optional source terms); `None` (the default) sends none.

## 0.5.5

Tracks tckdb-schemas 0.174 / client 0.206 (TCKDB c20b16a9). The method-family classifier is imported from `tckdb_schemas.method_families` (the stop-gap replica is deleted; `tckdb_core.method_families` keeps `method_family` and `ONE_ELECTRON_EXEMPT_FAMILIES` as a thin surface), and `level_rules.method_identity_key` is `tckdb_schemas.method_names.method_identity_key`. No behaviour change. `TARGET_SCHEMAS_LINE` moves to `(0, 174)`.

## 0.5.4

`rules.kinetics_energy_level_assessment` accepts a one-electron participant's Hartree-Fock energy under a correlated kinetics level (method differs, every other identity field equal; `electron_counts` and `stated_electron_counts` are new optional arguments, and `KineticsLevelAssessment.one_electron_hf_calculations` names the substituted links), and `composition.electron_count` computes a species' electrons from its symbols and charge. With no electron counts passed the behaviour is unchanged. Mirrors a TCKDB rule not in the current pin (5557ed9a); do not pin this release before a TCKDB revision that carries it.

## 0.5.3

Tracks tckdb-schemas 0.170 / client 0.201 (TCKDB 5557ed9, the mirror's head). No behaviour change: the nine releases 0.162 to 0.170 in this pin (0.171 is read ahead) add refusal and warning codes, a Hessian-method refinement and read-side fields, none of which this package builds. `TARGET_SCHEMAS_LINE` moves to `(0, 170)`.

## 0.5.2

No contract change (same pin). `route_level` documents that its parser is Gaussian-only: callers compare a route with a level only when the record states the job ran in Gaussian, because an ORCA keyword line carries auxiliary-basis tokens with a slash (`aug-cc-pvtz/c`, `def2/J`) that are not a `method/basis` pair. The functions are unchanged.

## 0.5.1

Tracks tckdb-schemas 0.161 / client 0.189 (TCKDB cd84fb6, #870). `rules.kinetics_energy_level_assessment` (and `kinetics_energy_level_declaration`, which returns its `level`) now mirrors TCKDB's per-participant spin rule instead of requiring every linked energy at one identical level: the links must agree on every identity field except `spin_treatment`; closed-shell links never constrain spin; the open-shell links name the declared `spin_treatment`, and open-shell links with different references declare nothing and are reported in `mixed_spin_calculations`. It needs two more facts per call, `multiplicities` (calculation key to the owning participant's multiplicity) and each calculation's own `spin_diagnostic.s_squared`. Breaking for direct callers: `multiplicities` is a required argument.

## 0.5.0

Tracks tckdb-schemas 0.158 / client 0.187 (TCKDB 531f823, #865 typed method qualifiers). The level-identity replica (`level_rules`) follows TCKDB's hash: the `keywords` key is gone (free-text keywords left `LevelOfTheoryRef`, so every level hashes differently from before, as on the server), and `relativistic_hamiltonian`, `pno_truncation` and `ri_approximation` join the payload only when stated, as `core_treatment` does (which now also accepts `window`); an explicit `none` is a stated value. `tckdb_core.testing.backend_import.backend_level_hash` builds the same payload. A level that states no qualifier hashes as the server does (pinned to TCKDB's own literals in `tests/test_level_rules.py`).

## 0.4.3

Tracks tckdb-schemas 0.156 / client 0.186 (TCKDB 6a91b38); no behaviour change in this package.

## 0.4.2

A `/readyz` preflight that fails without an HTTP response (connect timeout, connection refused) now says why: the exception text, its type chain, the `base_url` host and the request timeout, instead of nothing after the colon; HTTP-level messages are unchanged.

## 0.4.1

Tracks tckdb-schemas 0.154 / client 0.184 (the pin of 0.4.0); no behaviour change in this package.

## 0.4.0

New rules written against the tckdb-schemas 0.74 to 0.134 contract (the tested line is 0.154 / client 0.184). New pre-checks in `tckdb_core.rules`: `geometry_anchor_refusals` (the
0.121 key rules, run through the shipped `bundle_source_rules` helpers), `undeclarable_input_geometries` (a replica of
`calculation_input_geometry_mismatch`) and `kinetics_energy_level_declaration` (0.99); in `tckdb_core.isotopes`:
`subject_isotope_multiset` and `unlabelled_point_geometries` (0.94). The uploader no longer posts artifacts for a
calculation without a `calc_` ref (0.116), and `CoreWarning.CALCULATION_REF_NOT_RETURNED` now says so; the
`_calculation_ref_not_returned_warning` helper is gone. `TARGET_SCHEMAS_LINE` is `(0, 154)` (set by the 0.3.0 pin bump).

## 0.2.0

From the ARC adapter, with no behaviour change: the thermo numerics, the RMG unit tables, the
reaction-route result flattening, the element/formula/xyz helpers and the energy constant, the isotope
and route-line rules, the software-banner split, the TCKDB rule pre-checks (energy-level declaration,
reaction-coordinate designation, evidence shapes and their offline replica), the contract test kit and
the live-gate scaffolding, the warning-code registry type, and per-producer logging. What reads one of a
producer's own keys (ARC's `ts_checks`, `xyz_isotopes`, `thermo.*` fields, level dicts) stayed in
`tckdb_arc` and calls these with its facts as arguments.
