# What the ARC adapter sends to TCKDB

This page describes the current mapping from an ARC project to TCKDB payloads: what is
read, what each value becomes, and what is left out. The history of how it got here is in
[`adapters/tckdb_arc/CHANGELOG.md`](../../adapters/tckdb_arc/CHANGELOG.md). The codes in `this form` that
end a rule are warning codes; [`WARNING_CODES.md`](WARNING_CODES.md) lists them all.

The contract itself is TCKDB's. Read it with `python -m tckdb_schemas.contract --print`.
This page records only how ARC's output is fitted to it.

## Rules the mapping follows

1. **A value ARC does not state is not sent.** The field is omitted and the omission is
   reported in the sidecar under a warning code. The exceptions are listed below.
2. **A record that cannot be built correctly is refused.** A species without a usable
   integer `charge` or `multiplicity` raises an error and that upload is not built.
3. **An interpretation is marked as one.** Where the adapter sends its reading of ARC's
   documented behaviour, the payload says so in a `note` or a `claim_origin`, and the
   sidecar carries a warning. The exceptions below are marked less fully.
4. **A minimum with an imaginary frequency is refused.** ARC rejects such species and the
   adapter does the same. TCKDB's tolerance for soft modes is not applied.

### Exceptions to rules 1 and 3

Five values are sent although the output being read does not state them. Each was a
deliberate decision, and each is described in full in its own section.

| Value | When | How it is marked |
|---|---|---|
| `enthalpy_reference_kind: formation_298k` | Output before 1.2, which records no atom-correction switch, when the heuristic checks under "Thermo" pass. | Not marked in the payload or the sidecar. A stripped enthalpy is reported; a kept one is not. |
| The opt level on an IRC calculation | The output states no IRC level. | `irc_level_assumed_opt_level` in the sidecar; nothing in the payload. |
| The `thermodynamic_target` of a thermo block, where ARC states no rotor counts that decide it, or only a pre-1.3 torsion label | When the `source` is `structure`, or (output before 1.3) the target is decided by a torsion `treatment` label ARC wrote on every successful rotor and that is read as Arkane's use (only when a freq Hessian was found): TCKDB's function `thermo_target_from_structure` decides from the SMILES, with the rotor facts when ARC states them (see "Thermodynamic target"). | `thermo_target_declared` in the sidecar, with the `source` and the facts passed; one sentence in the thermo `note` when the `source` is `structure` and another when a pre-1.3 label is read as use (`rotor_facts_note` says so in the sidecar). |
| The method of a Molpro single point in a document of schema below 1.4 (which has no `sp_energy_method_taken` key): `ccsd(t)-f12b` for a recorded `ccsd(t)-f12`, `mrci+q` / `mrci-f12+q` for a recorded `mrci` / `mrci-f12` (the `+q` one in a 1.4 or later document too, where nothing is stated for the energy) | A Molpro single point in a document of schema below 1.4: every `ccsd(t)-f12` one (the ARC parser that wrote such output ends on the F12b energy, which `output.yml` then does not say: the adapter knows it from ARC's source; this is right only for ARC writers from before ARC PR #1181, see below); an `mrci` / `mrci-f12` one, in any document where nothing is stated for the energy, whose recorded single-point energy equals the Davidson (relaxed reference) line of the log ARC exports for it and not its plain MRCI line. A method `output.yml` states is declared as stated and is not one of these values. A `ccsd(t)-f12` one in a 1.4 or later document with a null key, no key in its record, or an energy the key does not describe (a screened conformer's single point, a monoatomic's `opt_final_energy_hartree`) is not inferred: the recorded method is kept. See "Levels of theory". | `molpro_method_declared_as_taken` in the sidecar, with the recorded and declared method; the payload carries the declared method only. An `mrci` / `mrci-f12` the log cannot confirm, and a `ccsd(t)-f12` one in a 1.4 or later document with nothing stated, keep the recorded method and are reported as `molpro_method_not_confirmed`. |
| The `spin_treatment` of a calculation's level, for a species or transition state of multiplicity above 1 | The job's deck and `scf_reference` state no reference (ARC records no deck for a rotor scan, the coarse stage of an opt or a path search; a document before 1.3 records none at all), and the program is one of Gaussian, Q-Chem, ORCA (its NEB path search included), TeraChem or PySCF (ARC records `yaml` as the program of a PySCF job; it is PySCF where the header level's `software` is `pyscf`), whose ARC writers compose an open-shell job unrestricted (`is_species_restricted` through `is_restricted`; UKS in PySCF). The value is `unrestricted`, ARC's own rule. Nothing is sent at a force-field, composite or semi-empirical level or one of unknown method type, for a singlet with no statement, or for CFOUR, Molpro or any other program, which get no rule. | `spin_treatment_from_arc_rule` in the sidecar, naming the calculation; nothing in the payload. Where a program with no rule states nothing above multiplicity 1: `spin_treatment_not_stated`. |

The F12b inference, applied to documents of schema below 1.4, describes the ARC parser that wrote such output: before
ARC PR #1181 it ended on the F12b energy for every basis. PR #1181 makes the parser take the F12a energy for a vdz or
vtz basis. A document of schema 1.4 or later may come from a writer with PR #1181, so no F12b is inferred there. If PR
#1181 is merged into ARC before PR #1059 (the output that adds the key and schema 1.4), an `output.yml` of an earlier
schema will carry F12a energies for vdz and vtz, and the F12b inference is wrong for it. This is documented here and
nothing in the code accounts for it.

## What is read

| File | Use |
|---|---|
| `output/output.yml` | The source of every record. Schema versions 1.0 to 1.4 are read; keys added in a later version are read only from documents of that version. `tckdb-arc-upload --output-file PATH` reads another such document instead (`output_completed.yml`, say); the files below and every path inside the document are still resolved against the project directory, and no payload or sidecar records the name or path of the file read. |
| `output/parser_evidence.json` | Hessians, IRC trajectories and GSM paths. The older `tckdb_evidence.json` is also read. Its `output_schema_version` must be the document's `schema_version`, or `1.3` for a `1.4` document with `upgraded_from: "1.3"` (the [upgrader](../adapters/arc/upgrade-output.md) keeps the descriptor of the 1.3 run's sidecar); its `document_id` must be the one the document's descriptor names. |
| `restart.yml` | Only for output before 1.3: adaptive levels, the IRC level, the conformer level and IRC endpoint labels, none of which that output records. For every version: `compute_rates`, which only decides whether `kinetics_not_stated` is reported; no payload field depends on it. |
| `input.yml` | The `tckdb` block, and detection of `adaptive_levels` for output before 1.3. For every version, when there is no `restart.yml`: `compute_rates`, as above. |
| `calcs/statmech/kinetics/output.py` (the project's Arkane kinetics output) | Only for a kinetics record's `reversible`: whether Arkane reports a reverse rate for the reaction (see "Kinetics"). `output.yml` does not name the file, so it is looked for under the project directory. |
| Calculation logs and input decks | Uploaded as artifacts when artifact upload is on. Parsed only as a fallback when no evidence file exists and ARC is importable. The energy lines of the `sp_log` of a Molpro `mrci` / `mrci-f12` single point whose record states no `sp_energy_method_taken` are read to decide its method (see "Levels of theory"). |
| The deck text in `output.yml` 1.3 | `ess_input_options` (per job), `irc_log_input_options`, `conformer_input_options` and `conformer_energy_input_options` are read for the typed level qualifiers and the `spin_treatment` (see "Levels of theory"). The log echo of a job (`*_route`, `*_blocks`, `irc_log_routes`, `irc_log_blocks`) is read only to check that a qualifier the deck states is not contradicted. |

The adapter does not read keys that ARC's `output.yml` writer never writes. A key added to
a record by hand is ignored.

## Species and geometries

- `label`, `smiles`, `charge` and `multiplicity` become the species entry. Charge and
  multiplicity must be stated integers.
- `electronic_state_kind` is not sent. ARC computes the multiplicity it was asked for,
  which need not be the ground state, so TCKDB applies its own default.
- The record's `xyz` is the conformer geometry. Stated isotopes (`xyz_isotopes`, output
  1.3) travel on the geometry. A species whose stated isotopes contradict its SMILES is
  refused.
- A species that is an IRC endpoint of a transition state is not uploaded
  (`irc_endpoint_species_skipped`). Output 1.3 marks these with `irc_endpoint_of`; older
  projects are recognised through `restart.yml`.
- An atom's primary calculation is its single point: its own log, level, program and
  energy. It gets no `opt`, no `freq`, no rotor scans and no alternative conformers. An
  atom with no usable energy is refused.
- A species on both sides of a reaction, or repeated on one side, is deposited once. The
  reaction bundle repeats its key in `reactant_keys` or `product_keys`.

## Calculations

Each ARC job becomes a TCKDB calculation at the level and program ARC states for it.

| ARC | TCKDB | Notes |
|---|---|---|
| opt job | primary `opt` calculation with `opt_result` | A molecule with an sp or freq log and no opt job gets a placeholder opt at the header level (`primary_opt_placeholder_no_opt_job`). |
| freq job | `freq` calculation, frequencies, Hessian | The Hessian keeps its own coordinate frame and carries `parser: {name, version}`. `freq_hessian_method` is passed through when it is `analytic`, `finite_difference_gradient` or `finite_difference_energy`, and never derived from the deck. |
| sp job | `sp` calculation | When ARC reused the opt output for the energy (`sp_level` null or equal to `opt_level`), the sp is marked `reused_result`. `sp_t1_diagnostic` becomes `wavefunction_diagnostic`. |
| composite job | the primary calculation at the composite level, linked under the `composite` role | |
| rotor scans | `scan` calculations with `scan_result` | Each scan needs its own stated level and program; a scan without them is reported and not relabelled with the opt level. The scan's log is its `output_log` artifact. |
| IRC jobs | `irc` calculation with `irc_result` | See the transition-state section. |
| TS guess search | `path_search` calculation with `path_search_result` | NEB at `neb_level`, GSM at the header `gsm_level` (output 1.3). Without a stated level or program it is omitted (`ts_guess_level_not_stated`, `ts_guess_software_not_stated`). The points are described under "Path-search points" below. |
| screened conformers | bare `opt` calculations marked as screened-conformer anchors | Filed at `conformer_levels` with each conformer's own program. A conformer with no stated level or program is omitted (`conformer_level_not_stated`). Force-field geometries are not calculations. |

Other per-calculation values:

- **Software.** The program comes from `ess_software` for that job. Its banner in
  `ess_versions` (for example `Gaussian 16, Revision C.02`) is split into `version` and
  `revision` by TCKDB's own `SoftwareReleaseRef` normaliser. A banner of any other shape is
  sent unchanged. No job borrows another program's version.
  **PySCF.** ARC runs a PySCF job in its own process and writes an `output.yml` for it beside PySCF's own `pyscf.log`;
  ARC's `<job>_log` fields point at the `output.yml`. Output 1.4 states `ess_software.<job>` as `pyscf` (a hand-over file
  that names no program, ASE's and TorchANI's, stays `yaml`) and the banner `PySCF 2.13.1` in `ess_versions`, which
  becomes `software_release` `{name: pyscf, version: 2.13.1}`. Only the PySCF version is stated (gpu4pyscf is recorded
  nowhere), so no GPU information is sent. Output before 1.4 records `yaml` and no version for a PySCF job (as for ASE
  and TorchANI), and is sent as it states it: `yaml`, no version, and no program is inferred from a level (the level
  of an adaptive-level job need not name the program that ran it). The [1.3 to 1.4 upgrader](../adapters/arc/upgrade-output.md) rewrites the `yaml` to the
  program each job's `output.yml` names; to deposit PySCF provenance from older output, upgrade the document with it
  first. Any other program is
  sent as before: ARC records no `ess_native_logs` entry for a program's own log (`arc/output.py`
  `_get_ess_native_logs`: "A program's own log names none and contributes no key"; ARC's 1.4 schema describes the key as
  absent where "the log is the program's own log"), so a Gaussian, ORCA, Q-Chem or Molpro calculation changes in no way.
- **The ARC that ran the job.** `workflow_tool_release` is `{name: ARC, version, git_commit}` from the entry of
  `job_arc_releases` under the log of the calculation's own job (output 1.4; read from a document of any version, since
  [`tckdb-arc-label-commits`](../adapters/arc/label-commits.md) adds the key to older ones). An opt with no log of its
  own takes the composite job's entry, and a reused sp the entry of the log its energy was read from. An sp with
  no `sp_log` counts as reused only when the document says so (`levels`, or before 1.3 the header levels) and names no sp
  level of its own; otherwise its ARC is not stated. An IRC calculation
  takes the release every one of its `irc_logs` states. A screened conformer's opt and sp take their entries of
  `conformer_arc_releases` and `conformer_energy_arc_releases`. When the release is missing, null or differs between the
  directions of an IRC, the calculation carries no `workflow_tool_release` and is listed in
  `calculation_arc_release_not_stated`; TCKDB's schema has the field optional there, and fills no calculation from the
  bundle. The header's `arc_version` and `arc_git_commit` are those of the ARC that wrote the document, which may be
  another one after a restart: they are sent on the bundle (and on a standalone conformer's statmech) only.
- **SCF stability.** `wavefunction_stability` becomes `scf_stability` on the primary opt,
  the job ARC's analysis tests. It is never set on freq or sp.
- **Deck and log echo.** Where the record also states what the job's log echoed
  (`*_route` and `*_blocks`, `irc_log_routes` and `irc_log_blocks`), that text is parsed like
  the deck and can only veto: a qualifier the deck states and the echo states differently is
  left out (`level_qualifiers_conflicting`). A qualifier only the echo states is not sent.
- **Route lines.** The observed `*_route` lines (output 1.3) become calculation
  `parameters`. For jobs that ran in Gaussian the route is compared with the stated level;
  a calculation whose route names another method or basis is omitted
  (`level_contradicted_by_route`). Two method names are one method when their spellings fold to one or
  TCKDB's `tckdb_schemas.method_keys.method_comparison_keys` (0.221) share a key, so a `u`, `ro` or `r` prefix
  on the route's method is read through only where TCKDB reads it (`ub3lyp` is `b3lyp`; `rpbe` is not `pbe`, and
  `rocbs-qb3` is not `cbs-qb3`). A prefix on a method TCKDB's table lacks (`upw6b95d3` for the level method `pw6b95d3`, as ARC
  writes an open-shell route) is in doubt, not a contradiction. ORCA keyword lines are not compared, because their
  auxiliary-basis tokens look like a `method/basis` pair. The route's head is read by `tckdb_core.route_level.route_head`, the one
  reading the route comparison, the spin reader and the qualifier reader share: a `#` followed by `N`, `P` or `T` and a blank is a print
  level (Gaussian manual, keyword `#`), a `#` followed by no such letter is taken off (`#B3LYP/6-31G(d)` names `B3LYP`), and a `#` followed by
  `N`, `P` or `T` and more text (`#PBE1PBE/6-31G(d)`) is read both ways, because the manual does not say whether Gaussian reads the letter as a
  print level. The route contradicts the level only when neither reading agrees with it, and the spin reader uses the reading that
  holds the level's method. The Gaussian log reader (`ess_logs.gaussian.level_of_theory`, which the MESS adapter uses) has no
  level to compare with, so for such a head it takes the reading whose method is the one Gaussian's own `SCF Done` label names
  (`E(UB3LYP)`, read with and without its `R`, `U` or `RO`); with no label, or a label that names neither reading or both (an MP2 job prints the
  Hartree-Fock label), it gives no level.
- **Frequency scale factor.** The factor is sent; `scale_kind` is not, because ARC's table
  mixes fundamental and harmonic factors without saying which. When the factor came from ARC's table its
  `workflow_tool_release` is the header's ARC, not the freq job's: the ARC that wrote the document looked it up, in its
  own copy of the table.
- **Input geometries.** A freq or sp whose declared `input_geometries` are not its
  conformer's own is sent without them (`calculation_input_geometry_not_declared`).
- **Isotopes on Hessians and path points.** A substituted species' Hessian and its scan or
  IRC points are labelled with the record's isotopes when the frame has the record's
  element sequence in order and the program is Gaussian or ORCA. Any other point has its
  geometry left out (`geometry_isotopes_not_stated`).

### Path-search points

A path search carries its whole path where the source holds it. Relative energies are
referenced to the lowest energy on the path.

**ORCA NEB.** Every image of the log's band `PATH SUMMARY` becomes a point
(`tckdb_arc.orca_neb`):

- `path_coordinate` from `Dist.(Ang.)`, with `path_coordinate_unit: angstrom`, the energy,
  and `max_force` and `rms_force` from `max(|Fp|)` and `RMS(Fp)` in Eh/Bohr. The force is the
  one perpendicular to the path, and the total force at the two end points.
- The climbing image is marked `is_climbing_image` and named by `climbing_image_index`. It
  is the only image with a geometry, taken with its full-precision energy from the log's
  saddle-point block. The other images' geometries are not in the log.
- `converged: true` is sent when ORCA printed `THE NEB OPTIMIZATION HAS CONVERGED`.
  Otherwise the field is omitted. ARC's own `success` flag is never used for it, because
  it means only that an output file exists.
- The summary is not read when it does not end the way ORCA ends it, or when its image
  count differs from the count the run states (or the input's `NImages` plus the two end
  points). The search then keeps a single point, the TS guess from `opt_input_xyz`.
- No image is marked as the TS guess. ARC takes its guess from the log's last coordinate
  block, which for its NEB-TS runs is the saddle point ORCA optimized from the climbing
  image and is not an image. That geometry (`opt_input_xyz`) is sent as the calculation's
  `final` output geometry, and the result's `note` says so. The saddle point's energy and
  forces are not sent; the result has no field for a point that is not an image.

**xtb GSM.** The points are the stringfile frames in ARC's parser evidence. A point
carries an xTB energy and gradient norm only where the evidence matches a node evaluation
to that frame's geometry. A frame with no match has no energy. A point's `path_coordinate`
is its cumulative displacement along the string in Angstrom, sent with
`path_coordinate_unit: angstrom`. Values are never attached
by node number, the stringfile's all-zero energy column is not read as energies, and
without an evidence file the archived node values are left out. GSM `converged` and
`is_climbing_image` are not sent: ARC keeps no GSM output that states convergence, and the
contract defines the climbing-image flag for NEB.

## Levels of theory

- For output 1.3, each record's `levels` object gives the level of its opt, freq, sp,
  composite and IRC jobs, including under `adaptive_levels`.
- For earlier output, the header levels (`opt_level`, `freq_level`, `sp_level`,
  `composite_method`) apply. A null `freq_level` is the opt level, as in ARC itself. Under
  `adaptive_levels` the adapter replays ARC's per-species choice from `restart.yml`. When
  that file or the species entry is missing, calculations whose level cannot be attributed
  are omitted (`<kind>_level_adaptive_not_attributable`), an unattributable opt refuses the
  upload, and thermo enthalpy is stripped (`enthalpy_adaptive_levels_unverifiable`).
- A level is ARC's `method`, `basis`, `auxiliary_basis` (TCKDB `aux_basis`), `cabs`
  (`cabs_basis`), `dispersion`, `solvent` and `solvation_method` (`solvent_model`), with
  `spin_treatment` (below). The program belongs to the calculation's
  `software_release` and is not part of the level.
- **`spin_treatment` is stated on every calculation** (opt, coarse opt, freq, sp, rotor scan, IRC, path search, screened
  conformer opt and energy, the transition state's own), because TCKDB stores it as declared and a missing value is
  another level row (`unknown`): a freq at `unrestricted` and an opt with none would land on two rows. It is the SCF
  reference the method was built on, as TCKDB defines it (the amplitude variant, `uccsd` against `rccsd`, belongs to the
  method name). The source, in order: (1) the job's own deck, where output 1.3 or later records one, chosen exactly as for the
  typed qualifiers and never copied from another job (an IRC reads every log's deck, which must agree); (2)
  `scf_reference` (`freq_reference` / `sp_reference`) for the record's own freq and sp, not read for Molpro; where a deck
  states a value too and the two differ, nothing is sent (`spin_treatment_conflicting`); (3) ARC's rule, the fifth
  exception above, for the programs listed there (`spin_treatment_from_arc_rule`). A restricted reference stated for
  multiplicity above 1 is not sent (`spin_treatment_restricted_on_open_shell`); a deck that shows a restricted
  open-shell reference states `restricted_open`. A job ARC did not run (the placeholder opt) states none. What a deck
  states, per program (`tckdb_core/deck_spin.py`; the multiplicity is the species'):
  - Q-Chem: `$rem` `UNRESTRICTED` true is `unrestricted`, false is `restricted` for a singlet and `restricted_open`
    above it. A block of a multi-job deck with no keyword takes the manual's default (restricted for a singlet,
    unrestricted above), and the blocks must agree.
  - Gaussian: the route method's prefix (`u`; `ro`; `r` or none for a singlet; an `r` or no prefix on an open shell is not
    stated). The prefix is TCKDB's reading of the name (`method_comparison_keys`), so it is found whether the level's method is
    written without it (`b3lyp`, route `ub3lyp`) or with it (`ub3lyp`: `unrestricted` for a singlet too), and a name TCKDB lists as
    not prefixed (`rpbe`, `r2scan`, `rscan`, `rocbs-qb3`) is a method of its own and states none. A method TCKDB's table lacks is in
    doubt: the route `upw6b95d3` for the level method `pw6b95d3` is `u` and that method (ARC writes an open-shell route so), and for
    the level method `upw6b95d3` states nothing. The route's method and the level's are the same when their stems share a
    `method_comparison_keys` key (`cam-b3lyp` and `camb3lyp`, `pbe0` and `pbe1pbe`, `wb97x-d` and `wb97xd`), the same rule the route
    comparison uses (`route_level.share_method_key`), and a core option on either side (`uccsd(t,full)`, `mp2(full)`) is dropped
    first (`tckdb_schemas.method_keys.strip_core_option`). `Stable=Opt` (or `RepOpt`, without `NoOpt`) on the route states no
    restricted reference, because the manual lets the wavefunction become unrestricted there (a `u` method stays `unrestricted`);
    a bare `Stable` only tests, and `Stable=(RExt,NoOpt)`, which ARC writes, changes nothing.
  - ORCA: `RHF`/`RKS`, `UHF`/`UKS`, `ROHF`/`ROKS` and `%scf HFTyp`, with the manual's default when none. Known grey area:
    ORCA reads `!UHF` as the reference of a DLPNO or CASSCF method too, and a deck that says so is read as written;
    whether the correlated method's own reference is the one the keyword names is not checked.
  - Molpro: the SCF reference the method is built on. A leading `df-` or `ldf-` is dropped from every command first
    (`df-hf` reads as `hf`, `df-casscf` as `casscf`). `hf`, `rhf`, `ks`, `rks` and `rohf` are `restricted` for a singlet
    and `restricted_open` above it, whatever correlated command follows (ARC writes `{hf; wf,spin=2S}` and then
    `uccsd(t)`, `rccsd(t)`, `rmp2`, `ump3` or `ump4` for an open shell: the manual runs the restricted open-shell variant
    after an RHF SCF; `ci` is single-reference CISD and follows the card). `uhf` and `uks` are `unrestricted`, and a
    `uhf;` / `uks;` card after an `hf` / `ks` card decides over it (ARC writes `{hf}` then `uhf;` for an open-shell
    Hartree-Fock or density-functional level). `ump2` after a restricted card on an open shell states nothing, because the
    manual says both that it is UHF-based and that the `u` codes run the restricted open-shell variant after an RHF SCF
    (ARC writes `rmp2`, never `ump2`); after `uhf` it is `unrestricted`. A deck with `casscf`, `mcscf`, `multi`, `mrci`,
    `mrci-f12`, `rs2`, `rs2c`, `rs3`, `caspt2` or `nevpt2` (a density-fitted `df-casscf_df-rs2` included) is built on a
    CASSCF reference, which is none of the three, and states nothing. Both cases are reported as
    `spin_treatment_not_stated`. ARC's `scf_reference` for a Molpro job only says that ARC chose the open-shell command,
    so it is not read, and a Molpro record with no deck (output before 1.3) states nothing. The mapping is
    `MOLPRO_SCF_COMMANDS`, `MOLPRO_UNRESTRICTED_SCF_COMMANDS`, `MOLPRO_MP2_COMMANDS` and `MOLPRO_MULTIREFERENCE_COMMANDS`
    in `deck_spin.py`.
  - CFOUR: the `REF` / `REFERENCE` keyword (`RHF`, `UHF`, `ROHF`); none stated, or `TCSCF` / `CASSCF`, states nothing (CFOUR's
    default is RHF, but an open shell has to state its reference).

  Two different statements in one deck state nothing. The kinetics `energy_level_of_theory` names the open-shell links'
  shared reference (`kinetics_energy_level_spin_mixed` where they differ), as before; it now sees a spin on the opt, scan
  and IRC links too, and none from a link whose spin is not stated (a Molpro single point, for one).
- A Molpro single point is declared at the method ARC's parser took its energy for, because TCKDB checks the
  energy against the line the declared method names (the F12a or F12b line for `ccsd(t)-f12a` or `ccsd(t)-f12b`, the
  Davidson line for `mrci+q`). Where the record states it, that is the method: `sp_energy_method_taken`
  (read from schema 1.4 documents, where ARC's schema lists it) is `ccsd(t)-f12a`, `ccsd(t)-f12b`, `mrci+q` or `mrci`,
  written by ARC from the code path that picked `sp_energy_hartree`. ARC writes null for: a log that is not Molpro's,
  a log in which a line names MRCI-F12, a closing `CCSD(T)-F12/<basis> energy=` line that equals neither or both of
  the log's F12a and F12b energy lines, any other line that does not name its method, an energy that differs from the
  log's (the energy was restarted or came from an input), a log that is missing or cannot be read, and a null
  `sp_energy_hartree`. The adapter declares the stated method on the record's own sp calculation (species and
  transition state, when the calculation carries `sp_energy_hartree`), without reading the log, if it fits the
  recorded method: `ccsd(t)-f12a` or `ccsd(t)-f12b` for a recorded `ccsd(t)-f12`, `mrci+q` or `mrci` for a recorded
  `mrci` (a stated `mrci` keeps `mrci` whatever the log shows), the recorded method itself for one already refined.
  The rename is reported as `molpro_method_declared_as_taken` with the reason `stated_by_output_yml`. A stated value
  that is none of the four, or contradicts the recorded method (`mrci+q` on a `ccsd(t)-f12`, or any value on an
  `mrci-f12`, for which ARC states none), is not sent: the recorded method is kept and `molpro_method_not_confirmed`
  names the value and the recorded method. A recorded method the adapter declares no refinement of (`uccsd(t)-f12`,
  `rccsd(t)-f12`, `casscf_mrci`, `ccsd(t)`, ...) is kept as recorded when a value is stated, and the warning says the
  adapter declares no refinement of that method, not that the value does not fit. A screened conformer's single point
  has no stated method (the key describes `sp_energy_hartree`, not that job's energy).
  A 1.4 or later document with nothing stated for the energy (a key that is present and null, a record with no key,
  a screened conformer's single point, a monoatomic's energy taken from `opt_final_energy_hartree`) states no method.
  For a recorded `ccsd(t)-f12` the recorded method is kept and `molpro_method_not_confirmed` says so (for a null key,
  that `sp_energy_method_taken` is null; otherwise that the document states no method for this energy): no F12b is
  declared, and TCKDB takes the F12 convention from the basis. For a recorded `mrci` or `mrci-f12` the log-match
  reading below applies, since it rests on the log. Any other recorded method is left as recorded. Where one reaction's links differ (one species states
  `ccsd(t)-f12a` and the transition state's key is null), the kinetics block declares no energy level and says so with
  `kinetics_energy_level_refinement_differs`. The rest of this item is the reading for a document of schema below 1.4
  (and, for `mrci`, one that states nothing for the energy). `mrci` or `mrci-f12` is then decided from the single-point energy
  `output.yml` records (`sp_energy_hartree`) and the log ARC exports for that job (`sp_log`), not from the deck:
  ARC's parser takes the Davidson energy or the plain MRCI energy by which line it reaches first when it scans the
  log from the end, which depends on the log's summary table, and a deck that requests `E_mrci_Davidson=energd`
  does not say which one ARC took. A recorded energy equal (within 1e-6 hartree) to the log's
  `Cluster corrected energies ... (Davidson, relaxed reference)` value and not to its plain value (`!MRCI STATE`
  or `MRCI/<basis> energy=`; `MRCI-F12/<basis> energy=` for `mrci-f12`) declares `mrci+q` or `mrci-f12+q`. An
  energy equal to the plain value (or to both, as for a one-electron atom) keeps `mrci`. For `mrci-f12` the plain
  value ARC records is the first column of the log's summary table, the MRCI-F12 energy without the singles
  correction (-55.80867173 in TCKDB's NH2 log), not the `MRCI-F12/<basis> energy=` line (-55.809235529505), so it
  equals no line the adapter compares: a plain `mrci-f12` is always reported as `molpro_method_not_confirmed` and
  no method is declared for it. With no log attached or
  readable, no recorded energy, or an energy equal to neither value (a screened conformer's single point has no
  log), the recorded method is kept and `molpro_method_not_confirmed` names the calculation and the reason.
  In a document of schema below 1.4 `ccsd(t)-f12` becomes `ccsd(t)-f12b`
  for every basis: ARC's `parse_e_elect` searches the log from the end and reaches the summary line
  `CCSD(T)-F12/<basis> energy=` first, through its `vtz`/`vdz` branch or, for a larger basis, through its generic
  `CCSD` / `energy=` fallback; it never reaches the `CCSD(T)-F12b` total-energy line above it. Molpro fills the
  summary line with the F12b energy. ARC's own test
  (`parser_test.py`, methylamine) asserts that value, and it is the F12b one on TCKDB's Molpro fixtures. The
  rename is the adapter's knowledge of that parser, which such an `output.yml` does not state, so it (and the `+q`
  inference) is one of the "Exceptions to rules 1 and 3"; a stated method is not. Any other case, an sp that is not Molpro's, a
  multireference method with a reference stage (`casscf_mrci`, left as recorded: the adapter declares no refinement
  of it, and a stated value for it is reported as such), keeps the method as ARC recorded it. The
  renamed method is the sp calculation's and the thermo and kinetics energy level declared from it; ARC's own stated
  level stays the plain method and agrees with it (`levels_agree`, first argument the job's level). Each inferred rename is
  reported as `molpro_method_declared_as_taken` on every output version, a kept screened-conformer single point
  included, and a kept method the log could not confirm as `molpro_method_not_confirmed`.
  TCKDB keys `mrci+q` to the Davidson level `mrci+davidson` and `mrci-f12+q` to `mrci-f12+davidson`, as it does
  `mrci(q)`, `mrci+q(davidson)` and the `mrcisd` forms (tckdb-schemas 0.195), so the declared method is one level with
  every other spelling of the Davidson-corrected method, stored as the first depositor wrote it. Plain `mrci` and
  `mrci-f12` are other levels.
- No level carries `keywords`; TCKDB removed that field. The typed qualifiers that replaced
  it (`pno_truncation`, `ri_approximation`, `relativistic_hamiltonian`, `core_treatment`) are
  stated on a calculation's level, and only there, when the input-deck text ARC recorded for
  that calculation's job carries the token:

    - The deck is `ess_input_options` at the job key the calculation's program is read from
      (so a composite run's calculations read the composite job's deck, and an sp whose energy
      came from the opt log reads the opt job's), `irc_log_input_options` for an IRC
      calculation, `conformer_input_options[i]` for a screened conformer's opt and
      `conformer_energy_input_options[i]` for its single point. The deck is parsed as the
      program of the calculation (`software_release.name`). A record without a deck, or
      without the key, states none: a missing key means the same as null.
    - A calculation ARC records no deck for states none, and no job's qualifiers are copied
      onto another level: the coarse stage of an optimization (the `opt` slot holds the fine
      opt's deck, not the coarse stage's), rotor scans, path searches, and an opt that is a
      placeholder for a job ARC did not run. A level that is no job's (a frequency scale
      factor's level, a correction scheme's level, the header levels) states none either. ARC's
      level `args` are never read.
    - An IRC calculation states a qualifier only when every IRC log has a recorded deck and
      all the decks state the same qualifiers; decks that differ state none
      (`level_qualifiers_conflicting`).
    - A value is read only from a token the deck states, as the lower-case enum value. A token
      ARC writes by default (`normalpno` for a DLPNO method) is read like any other. Absence is
      never a value, a program default is never inferred, and a method name (`RI-MP2`,
      `DLPNO-CCSD(T)`) states nothing. A field the deck states with two values is left out
      (`level_qualifiers_conflicting`); the others are kept. A negation or a value the adapter
      does not state counts as a value for this purpose only: `NoCOSX` beside `RIJCOSX`,
      `NoRI` or bare `RI` beside another `ri_approximation` token, Gaussian `NoDKH` or
      `NonRelativistic` beside a `DKH` option. None of them is ever sent.
    - A key beginning with `TCut` (`TCutPNO`, `TCutPairs`, `TCutDOij`, `TCutPNOSingles`, ...)
      in an ORCA `%mdci` or `%mp2` block is a numeric threshold that overrides the PNO preset,
      so a stated `pno_truncation` is not sent; the finding is reported under
      `level_qualifiers_conflicting` with the reason "a numeric threshold overrides the preset".
    - `pno_truncation` is stated only on a level whose method can carry it. A Hartree-Fock level
      (`hf`, `uhf`, `rhf`, `rohf`, a dispersion suffix read through) or a density-functional one (family
      `dft` on TCKDB's table) states none, whatever the deck says, because ORCA ignores `TightPNO`,
      `NormalPNO` and `LoosePNO` where there is no PNO-truncated correlation step: the H atom's
      Hartree-Fock job can carry `tightpno rijcosx` (ARC passes the level's `args` to every job at that
      level), and its level states `ri_approximation` alone. The other qualifiers are stated as the deck
      states them, and any other method (DLPNO, MP2, a composite, an unclassified name) keeps
      `pno_truncation`. The token that was read and not stated is reported as
      `level_qualifiers_not_applicable`. The rule is `stateable_qualifiers` in
      `tckdb_core/tckdb_core/deck_qualifiers.py`.
    - A deck is not read when it does not have the shape of its program (an ORCA deck starts
      with `!`, `%` or `$`, a Gaussian one with the `#` route), when it holds more than one job
      (`$new_job`, `--Link1--`) or when a Gaussian route has a `!` comment
      (`level_qualifiers_deck_not_read`). Programs other than ORCA and Gaussian are not read and
      nothing is reported for them.
    - Every token below is also read by TCKDB's own ORCA and Gaussian parameter parsers, and a
      test compares the two on the same deck text, so the adapter never states more than TCKDB
      reads from the same deck. The Gaussian route is split into tokens the way TCKDB splits
      it (on a space outside parentheses). The code is
      `tckdb_core/tckdb_core/deck_qualifiers.py`.

    | Program | Token | Field = value | Source |
    |---|---|---|---|
    | ORCA | `TightPNO`, `NormalPNO`, `LoosePNO` | `pno_truncation` = `tight`, `normal`, `loose` | ORCA 6.1 manual, "Local correlation (DLPNO)": "specifying TightPNO, NormalPNO or LoosePNO keywords" |
    | ORCA | `RIJCOSX`, `RIJK`, `RIJONX` | `ri_approximation` = the same, lower case | ORCA 6 manual, the RIJCOSX ("Basic Usage"), RIJK and RIJONX keywords |
    | ORCA | `DKH2`, `DKH` | `relativistic_hamiltonian` = `dkh2` | ORCA 6.1 manual, relativistic options: "DKH2, DKH: Activate the second-order DKH Hamiltonian". The Order condition below applies to both |
    | ORCA | `ZORA`, `IORA`, `X2C` | `relativistic_hamiltonian` = `zora`, `iora`, `x2c` | ORCA 6.1 manual, relativistic options (the `ZORA`, `IORA` and `X2C` keywords) |
    | ORCA | `%rel Method DKH`, `ZORA`, `IORA`, `X2C` | `relativistic_hamiltonian` as above | ORCA 6 manual, the `%rel` block (`Method`, `Order`) |
    | ORCA | `FrozenCore`, `NoFrozenCore` | `core_treatment` = `frozen_core`, `all_electron` | ORCA 6 manual, "Frozen Core Options" |
    | ORCA | `%method FrozenCore FC_EWIN`, `FC_ELECTRONS`, `FC_NONE` | `core_treatment` = `window`, `frozen_core`, `all_electron` | ORCA 6 manual, "Frozen Core Options"; ORCA 5.0.4 manual, the same section |
    | Gaussian | `Int(egral)=DKH`, `=DKH2`, `=DouglasKrollHess` (also `=(DKH2,...)`, `Int(DKH2)`) | `relativistic_hamiltonian` = `dkh2` | Gaussian 09 manual, Integral keyword, "Relativistic calculations": "DKH: second order ... DKH2 and DouglasKrollHess are synonyms" |
    | Gaussian | `Int(egral)=DKH0`, `DKHSO`, `RESC` (same option-list forms) | `relativistic_hamiltonian` = `dkh0`, `dkhso`, `resc` | Gaussian 09 manual, Integral keyword, "Relativistic calculations" (the manual of Gaussian 16 is not separately cited) |
    | Gaussian | `Full`, `FC` (or `FrozenCore`), `Window` as an option of a correlated method, as in `CCSD(T,Full)/cc-pVTZ`, `MP2(FC)` | `core_treatment` = `all_electron`, `frozen_core`, `window` | Gaussian manual, the MP2 and coupled-cluster keywords (frozen-core options); not `Pop=(Full)` |

    `DKH` and `DKH2` state `dkh2` only when every `Order` of the deck's `%rel` block is 2 or
    none is given; with another order the field is not sent.

    Not sent: bare ORCA `RI` alone (TCKDB reads it as `rij`; it only contradicts another
    `ri_approximation` token), `NoCOSX` alone, `DKH1`, `DLU-X2C`, numeric PNO thresholds,
    explicit negations (`none`), Gaussian density fitting, and every spelling outside the table.
- A method containing `//` names two levels. It is never sent, and a calculation at such a
  level is not built (`level_method_is_compound`).
- An Arkane level that is the name of a correction table (`cbs-qb3-paraskevas`) is sent as
  its method stem, with the table name as the correction scheme's `name`
  (`correction_table_method_split`).
- The IRC calculation uses the stated IRC level. For output that states none it keeps the
  opt level and reports `irc_level_assumed_opt_level`.
- Thermo, statmech and kinetics blocks declare `energy_level_of_theory` only when it is the
  level of the linked energy calculation. For kinetics the linked energies must agree on
  every identity field. Spin is judged per participant, as TCKDB does: closed-shell links
  never constrain it, and the open-shell links must share one reference
  (`kinetics_energy_level_spin_mixed` otherwise). A one-electron species computed at
  Hartree-Fock under a correlated level is accepted (`one_electron_hf_substitution`). Every
  correlation term vanishes for one electron, so HF with exact integrals equals the correlated energy in the
  same orbital basis. For an F12 level that HF energy lacks the F12 CABS singles correction, which is small
  (about 0.05 mEh for H in cc-pVTZ-F12). When the HF level states an `ri_approximation`, a density-fitting or
  chain-of-spheres approximation leaves a nonzero two-electron (self-interaction) energy for one electron, so the
  HF energy is not the exact one-electron energy (about 0.7 mEh for H with RIJCOSX in cc-pVTZ-F12). The warning
  says both; the acceptance does not depend on either. The HF level may also state no `ri_approximation`,
  `aux_basis` or `cabs_basis` where the correlated level states them (an energy computed with exact integrals,
  which uses none of them): that is accepted, and the warning names what the HF level left out. It runs one way
  only: a value the HF level states must equal the correlated level's, so an `ri_approximation` the HF level states
  and the correlated level does not, or a different one, declares nothing. The basis, dispersion, solvent and
  `relativistic_hamiltonian` are always compared.
- A declared `energy_level_of_theory` is the linked calculation's level as sent, qualifiers
  included, because TCKDB requires it to be that level's row. The comparison with ARC's
  stated (requested) energy level treats a qualifier stated on one side only as agreeing, and
  two different stated values as two levels. The linked energies of a kinetics block are
  compared with one another strictly, as TCKDB does, except that a one-electron
  Hartree-Fock link ignores the correlation-only qualifiers `pno_truncation` and
  `core_treatment` (a one-electron HF atom, whose level states no `pno_truncation`, beside DLPNO
  participants whose levels do, is accepted as `one_electron_hf_substitution`) and may leave out
  `ri_approximation`, `aux_basis` and `cabs_basis` where the others state them (a one-electron HF atom
  whose deck names no RI token, beside participants at RIJCOSX, is accepted the same way and the declared
  level carries the `ri_approximation`). Links that differ
  in another qualifier declare nothing and say so (`kinetics_energy_level_qualifiers_differ`). Links that differ
  only in the refinement of a Molpro method (`mrci+q` beside `mrci`: one single point's log shows the Davidson
  energy and another's the plain one) also declare nothing, and say so with
  `kinetics_energy_level_refinement_differs`, whichever of the two the reference level is.
  The adapter reports nothing about a qualifier stated on a calculation and not on a requested
  (stated) level.

## Thermo

`H298`, `S298`, the NASA polynomials and the Cp/H/S/G points become the thermo block, with
source-calculation links to the species' opt, freq, sp and composite calculations.
Computed-species thermo and statmech name Arkane (`arkane_version`, `arkane_git_commit`)
as their `software_release`. The block is assembled by the adapter and never through
`tckdb_client.builders`, whose defaults would declare an enthalpy reference on ARC's
behalf.

### Thermodynamic target

A thermo block states `thermodynamic_target`: `equilibrium_ensemble`
(the values describe the thermally equilibrated ensemble of the species' conformers) or
`single_conformer` naming a conformer of the same upload. ARC states none. TCKDB accepts a thermo record that
states no target, with the warning `thermo_target_not_stated`, and cannot approve it until one is stated. The adapter does not
keep a rule of its own: it calls TCKDB's function, `tckdb_schemas.chemistry.thermo_target_from_structure`
(`tckdb-schemas` 0.198, with the rotor-count rule of 0.200, behind the `chem` extra, so `tckdb-arc` needs RDKit), the one TCKDB's server and its own ARC
builder run. A single-conformer target names the conformer the species upload is built from
(`<key>_conf0` in a reaction bundle).

TCKDB's order, which the adapter does not reimplement:

| Order | What decides | Target | TCKDB's `branch` |
|---|---|---|---|
| 1 | The statistical mechanics used a rotor (`rotors_used` above 0), delocalised or not | `equilibrium_ensemble` | `rotor scan used by the statmech` |
| 2 | None used, and `rotor_scans - delocalised_scans` (succeeded scans only) is above 0 | `single_conformer` | `rotors, none used by the statmech` |
| 3 | The species' structure: a rotor counted over its resonance forms | `single_conformer` | `rotors, none used by the statmech` (source `structure`) |
| 3 | The structure: a ring and no rotor | `single_conformer` | `ring and no rotor` |
| 3 | The structure: no rotor and no ring | `equilibrium_ensemble` | `no rotor and no ring` |

Rows 1 and 2 have `source` `producer_facts`, row 3 `structure`.

What ARC passes:

- The species' `smiles` as `output.yml` records it. A species with no SMILES, or one RDKit does not
  parse, gets its thermo block without `thermodynamic_target`: TCKDB's function has nothing to read, and the
  adapter makes up no target and adds no default or note. The adapter reports `thermo_target_not_decidable` as
  a warning that says the target is left out, so TCKDB records `thermo_target_not_stated` and holds the
  record back from approval; the sidecar entry carries `action: thermodynamic_target_omitted` and the facts read.
  The rest of the species and of its bundle is uploaded. (A species with no SMILES at all still stops at its
  species entry, which TCKDB requires a SMILES for, before its thermo block is built, and a blank SMILES fails
  the upload schema; the omission is reached in practice by a SMILES RDKit cannot read.)
- The rotors the statistical mechanics used (`rotors_used`), from a document of any schema version:
  - From 1.3 on it is the largest of: the `statmech.torsions` entries whose `treatment` is in TCKDB's
    `ROTOR_TREATMENTS` (`hindered_rotor`, `free_rotor`, `hindered_rotor_dos`; a `treatment` that is not a string
    is none); `statmech.arkane_rotors_applied`; and 1 when `statmech.arkane_treatment` is `rrho_1d`, `rrho_nd`
    or `rrho_1d_nd`. A torsion's `treatment` is null when Arkane used a multi-dimensional rotor, kept a
    different number of rotors than ARC lists, or its output was not parsed, so the two Arkane keys state the
    use then. Use is stated as none by `arkane_rotors_applied` 0, `arkane_treatment` `rrho`, or every listed
    torsion having a treatment outside `ROTOR_TREATMENTS`, and it is 0 when no rotor succeeded and none is
    listed (`succeeded` 0 with `failed` N counts as none used because ARC hands Arkane no failed rotor).
    **When rotors were scanned and nothing states whether Arkane used them** (every treatment null or absent,
    `arkane_rotors_applied` and `arkane_treatment` null or absent, or `statmech` missing), 0 is not passed as a
    fact: no facts are passed and the structure decides (`rotor_facts_note` says why).
  - **Before 1.3** the Arkane keys do not exist and `treatment` is a label ARC puts on every rotor whose scan
    succeeded, not only those Arkane applied. It is read as use all the same, the way TCKDB's own script
    reads it, but only when a freq Hessian was found: without one the statmech block sends no
    `treatment_kind` (Arkane ignores every rotor without a force-constant matrix), the label is not read, and
    `rotor_facts_note` says so. The reading is an interpretation: when it decides the target the sidecar's
    `rotor_facts_note` says the label was read as Arkane's use, and the thermo `note` gets one sentence
    ("thermodynamic_target read the pre-1.3 torsion treatment label as Arkane having used the rotor, which ARC
    wrote on every successful rotor, not only those Arkane applied.").
- `RotorFacts(rotors_used, rotor_scans, delocalised_scans)`, only from a document of schema 1.4 or
  later whose `internal_rotors.searched` is true, with `rotors_used` as above:
  - `rotor_scans` is `internal_rotors.succeeded`, the scans that succeeded. TCKDB counts only the succeeded
    rotor scans a deposit carries for the species (`tckdb-schemas` 0.200): a `failed` scan is not counted, and a
    `not_run` rotor was never scanned (the three counts sum to `identified`, the species' `rotors_dict`
    entries). A species whose scans all failed passes 0 scans, and the structure says whether a rotor exists.
    When the three counts are all null ARC ran no scans (the rotors counted were found on the 2D graph), so 0
    scans and 0 delocalised scans are passed and the structure decides.
  - `delocalised_scans` is the number of those succeeded scans whose per-entry `delocalised` mark (1.4) is
    true, counted over `statmech.torsions` (the succeeded scans). `statmech.rejected_torsions` (the failed
    scans) and its marks are not read. A mark is true when the pivot bond is a multiple bond in at least one RMG
    resonance structure (allyl 1 of 1, benzyl 1 of 1, ethane 0 of 1, 1,3-butadiene 0 of 1). When
    `statmech.torsions` does not hold a boolean mark for each succeeded scan (an ion, or a document written
    before ARC stated the marks) the count cannot be made and no scan count is passed.
    `internal_rotors.delocalised`, which also counts failed and `not_run` rotors, is checked (an integer, not
    above `identified`) and not used for the count.
- Otherwise (a document older than 1.4, `searched` false, a delocalised count that cannot be made, or
  nothing stating use) no scan count is passed. The one fact still kept is a used rotor: when the statements
  above give `n` used rotors, `RotorFacts(n, n, 0)` is passed (each used rotor is a scanned rotor), because
  the function decides on `rotors_used` alone and the structure cannot see a used rotor. With no used rotor
  stated, `None` is passed and the structure decides.

The refusals are facts that contradict each other, checked before the SMILES, so they refuse whether or not
the SMILES is usable: a `delocalised` that is negative, not an
integer or above `identified`; `succeeded`, `failed` and `not_run` partly null (ARC nulls them together);
`succeeded + failed + not_run` that is not `identified`; more used rotors than succeeded scans; a rotor
treatment beside `arkane_rotors_applied` 0 or `arkane_treatment` `rrho`; or `arkane_rotors_applied` above 0
beside `rrho`. Such a species is refused with `thermo_target_not_decidable` and is not uploaded (a
`ValueError` naming the species and the contradiction; no payload is written), and a computed-reaction bundle
fails when any participant with thermo is refused. A species without a thermo block needs no target, and no RDKit.

This is TCKDB's own published rule applied to the species' SMILES and ARC's rotor counts, not a rule of this
repository. Where ARC's facts do not decide, the structure decides, which is the function's documented
fallback and a value the source does not state. It is listed under "Exceptions to rules 1 and 3" and
reported as `thermo_target_declared`, whose context carries the kind, TCKDB's branch, the `source`
(`producer_facts` or `structure`) and every fact passed (`rotor_facts`) or why none was (`rotor_facts_note`).
When the `source` is `structure`, the thermo `note` also carries one sentence saying so ("thermodynamic_target
was decided by TCKDB's thermo_target_from_structure from the species' SMILES, because the rotor facts
output.yml states, if any, do not decide it."), appended to any note there, so the deposit shows the target
is an interpretation. Importing `tckdb_arc` loads no RDKit: `tckdb_schemas.chemistry` is imported when a
species with a thermo block is decided.

### Reference pressure

Blocks with entropy content carry `reference_pressure_bar` only when ARC recorded
`thermo.standard_state_pressure_pa` as a number between 0.5 and 2 bar. Otherwise the field
is omitted, TCKDB stores the pressure as not stated, and the sidecar reports
`thermo_reference_pressure_not_stated`. The rest of the block is still sent.

### When an enthalpy is declared a formation enthalpy

Blocks with enthalpy content declare `enthalpy_reference_kind: formation_298k`, because
Arkane's corrected H298 and NASA fit are formation enthalpies at 298.15 K. That holds only
if Arkane applied atom-energy corrections at the species' own energy level. When it cannot
be shown, the enthalpy content (H298, the NASA fit, point H and G) is stripped and S298 and
the S and Cp points are kept. Each strip is reported with action `thermo_enthalpy_omitted`,
or `thermo_omitted` when nothing is left.

The finished block is also checked with TCKDB's own `enthalpy_reference_error`. A block
that rule refuses is omitted whole, with the rule's code, and the rest of the upload is
sent. A block with only Cp content carries neither `enthalpy_reference_kind` nor
`reference_pressure_bar`.

Output 1.2 and later record whether Arkane applied the corrections
(`thermo.atom_corrections_applied`) and at which level (`thermo.atom_corrections_level`).
The enthalpy is stripped when:

- the switch was off (`enthalpy_atom_corrections_not_applied`);
- the corrections level is not the species' energy level
  (`enthalpy_atom_corrections_level_mismatch`). The two are compared by method, with its
  dispersion folded in, and basis, normalised as ARC's own level matching does: case,
  hyphens, spaces and a trailing refit year are ignored, `ccsd(t)` and `ccsdt` stay
  distinct, and the program is ignored. One exception: a one-electron species at
  Hartree-Fock under a wavefunction or multireference corrections level that is otherwise
  identical keeps its enthalpy (`one_electron_hf_substitution`); its energy level may also
  state no auxiliary or CABS basis where the corrections level states one, but not state one
  the corrections level lacks or another one;
- either level sets `dispersion` or `solvation_method`, which ARC's atom-energy matching
  ignores, so a match proves nothing (`enthalpy_atom_corrections_level_unverifiable`);
- a value is not finite (`enthalpy_not_finite`), or H298, a point H or the NASA H at
  298.15 K lies outside ±2.0e4 kJ/mol (`enthalpy_not_formation_magnitude`).

Output before 1.2, and thermo that Arkane loaded from its own YAML file, record no switch.
Declaring `formation_298k` for them is a deliberate interpretation: Arkane's corrected H298
is a formation enthalpy by construction. It is made only after the non-finite and
magnitude checks above and these three, applied in order:

- the header `arkane_level_of_theory`, when it names a method, must be the energy level
  (`enthalpy_atom_corrections_level_mismatch`);
- neither that level nor the energy level may set `dispersion` or `solvation_method`
  (`enthalpy_atom_corrections_level_unverifiable`);
- the species must be heavy enough for the magnitude check to mean something. The raw
  total energy of a species made only of H, He and Li is estimated from its composition
  at 0.50, 2.90 and 7.43 hartree per atom. When that estimate is within ±2.0e4 kJ/mol
  (H15, He2, HeH and the Li atom are, for example), an uncorrected enthalpy cannot be told
  from a formation enthalpy and it is stripped
  (`enthalpy_formation_unverifiable_light_species`). A species with any heavier atom is
  not subject to this check. The composition is read from the record's xyz, else from its
  `formula`, which ARC 1.0 keeps for single atoms that it writes with `xyz: null`.

These checks are heuristics. They make an uncorrected or wrong-level enthalpy very unlikely
to pass; they do not prove that the corrections ran at the right level. The recorded switch
and level of output 1.2 replace them whenever present.

Two limits remain. Under `adaptive_levels`, output before 1.3 records one `sp_level` for
the run although species differ, so the level comparison can pass wrongly when
`restart.yml` is unavailable. For 1.2 species whose thermo Arkane loaded from its own YAML,
the header level describes this run and not the YAML's origin, so a foreign level cannot
be detected.

### G4 and G4MP2 on Gaussian 16 Revision A.03

ARC's energy for such a composite run is the shifted 298 K value. The record's sp energy,
the thermo content derived from E0 (H298, NASA, point H and G), the statmech energy links
and any kinetics built on it are withheld
(`g4_energy_loader_shifted_label_gaussian16_a03`). S298 and Cp are kept.

## Statmech

- `statmech_treatment` is `statmech.arkane_treatment` (output 1.3), the treatment Arkane
  applied. For earlier output a rotor-aware treatment is sent only when a freq Hessian was
  found for the species, because Arkane ignores every rotor without a force-constant
  matrix; otherwise it is omitted (`statmech_treatment_not_stated`).
- Torsions are sent with the treatment ARC records for each. ARC's rejected rotors are
  sent as torsions with `invalidated_reason`.
- The rigid-rotor kind is sent as stated.
- Statmech `electronic_levels` are not sent; ARC exports no electronic level data.
- A species' recorded `statmech` that is not a mapping is read as absent and reported as `statmech_record_not_read`
  (field `species[...].statmech`, or `statmech`): no symmetry, treatment, torsions or frequency list come from it.

### Transition-state statmech

A reaction bundle's transition state carries a `statmech` block (`BundleTransitionStateIn.statmech`, tckdb-schemas
0.64; the standalone `/uploads/transition-states` request has no such field and gets none). It is the block a
species carries on the computed-species route, written through the same code with the same rules, and the adapter
builds it with the same builder from the TS record's `statmech` (`output.yml` gives each `transition_states[]` entry the
keys a species' has). What follows from that, and where a saddle point differs:

- **Sources are the saddle point's own.** `source_calculations` name the TS's `ts_opt`, `ts_freq` and `ts_sp`
  (roles `opt`, `freq`, `sp`), and a torsion's `source_scan_calculation_key` names the TS's own scan calculation
  (`ts_<scan key>`, from the TS record's `rotor_scans`, never a species' scan). TCKDB refuses a cited calculation that
  another subject owns. A scan the adapter cannot build leaves its torsion without the link
  (`torsion_scan_not_built`, field `transition_state.statmech`).
- **No frequency list and no E0.** The block has no field for either, as a species' has none. The harmonic
  frequencies reach TCKDB through the TS freq calculation the block cites under the role `freq`: its `freq_result`
  lists the imaginary mode first and ARC's real modes (`statmech.harmonic_frequencies_cm1`, which excludes the
  imaginary mode) after it, with `freq_imag_freq_cm1` and the reaction-coordinate mode, which is what TCKDB's
  `transition_state_frequency_findings` judges (see "Transition states"). Nothing about the frequencies changes with
  the block. ARC's `e0_kj_mol` and `e0_*_corrections_applied` are read nowhere, for a saddle point as for a species.
- **The three energy levels follow the species rule.** `energy_level_of_theory` is the level ARC states for the
  record's energy job (the same reading as a species' energy level, here with no thermo to carry it), declared only
  when it is the level of a linked energy calculation (the single point, or the opt where none is linked): TCKDB's
  `assert_role_consistency`, read through `tckdb_core.rules.energy_level_declaration`. When ARC states no energy
  level for the record (an adaptive run it cannot attribute), none is declared.
- **Torsions and the treatment** are ARC's own for the saddle point: `statmech_treatment` is `arkane_treatment`
  (output 1.3 on; before it a rotor-aware treatment needs a freq Hessian, `statmech_treatment_not_stated`), torsions
  come from `statmech.torsions` and ARC's `rejected_torsions` are sent with `invalidated_reason`. A saddle point's
  scan is often rejected (a program that cannot scan a TS); such a rotor is sent as a torsion with
  `invalidated_reason` and no scan link, and it does not count toward the treatment, which then states `rrho`.
- **Nothing species-only.** A saddle point has no thermo, so no `thermodynamic_target` and no rotor facts; no
  `electronic_levels` (ARC exports none). The frequency scale factor, `software_release` and
  `workflow_tool_release` follow the species rule (TCKDB fills the Arkane release from the bundle's).
- **No block, with `ts_statmech_not_sent`** (field `transition_state.statmech`, the reason in its context), when ARC
  records no `statmech` for the TS, one that is not a mapping or is empty, or one from which the adapter takes no
  field (a block of only the run's scale factor and the calculation links would say nothing about the saddle point).
  The TS and the rest of the reaction are sent as before; nothing is filled in.

## Energy corrections

- Atom-energy, Petersson and Melius corrections become `applied_energy_corrections`, each
  with a scheme.
- A Petersson `bac_total` is sent with its bond components. Output 1.3 lists the bonds
  Arkane applied and the ones it skipped; the applied ones are sent as `components` and the
  skipped ones go in the correction's note. For earlier output, a total with no or partly
  null components is omitted (`bac_correction_omitted_components_incomplete`), because
  TCKDB refuses a total without components.
- `scheme.software` is the program named in the record's `matched_arkane_key`. It is
  omitted when the key names none, and omitted with
  `energy_correction_scheme_software_conflict` when it disagrees with the correction
  level's software.
- `scheme.data_revision` is the RMG-database revision Arkane read: the git commit, else
  the package version, else the SHA-256 of the data file. It is part of the scheme's
  identity. The Arkane build is `scheme.workflow_tool_release`, which is provenance only.
- An `atom_energy` scheme carries `atom_params` from ARC's `reference_atom_energies`, with
  the table's own unit and `atom_params_applied_as: subtracted`. A table with a missing or
  unknown unit is not sent.
- `frequency_level_of_theory` is sent only for a Petersson or Melius scheme whose Arkane
  key is a composite of a freq level and an energy level. It is omitted with
  `bac_frequency_level_conflict` when ARC's stated freq level disagrees with the key.
- Literature is not sent. ARC records no citation, and the adapter does not build one from
  a table name.

## Kinetics

- ARC's `A`, `n` and `Ea` become the modified Arrhenius fields, with `t0_k` equal to ARC's
  `T0_k` (omitted when it is 1 K, the contract default). `A` is sent as ARC states it. A
  `T0_k` that is null, invalid or outside 0 to 10000 K omits `a` and `a_units`.
- The A ARC states must be a finite number above zero: TCKDB refuses a lone Arrhenius expression
  whose A is zero, negative or not finite (422 `kinetics_arrhenius_a_not_positive`, context `field`, `a`,
  `expression`, `reason`). The adapter asks tckdb-schemas' own `arrhenius_a_refusal` (`alone=True`) about the
  stated value, whether or not `a` would be sent (a missing unit or an unusable `T0_k` omits `a`, and the stated
  A is judged all the same; A is never converted), and a refusal withholds the whole kinetics record
  (a fit with such an A is a failed fit or a unit or sign slip, so its `n` and `Ea` are not a rate either). The
  sidecar finding is `kinetics_not_sent_a_not_positive`, field `kinetics[0].a`, with the server's code
  (`server_code`) and its `field`, `a` (`nan` or `inf` as text), `expression` and `reason` (`not_positive`,
  `not_finite`) in the context. The reaction's species, transition state, atom map and other records are sent as
  before. A positive stated A whose `a` is omitted for a unit or `T0_k` keeps the rest of the record, as above. ARC records one fit
  per reaction, so no term of a sum arises here.
- A computed-reaction bundle sent without a rate that `output.yml` does not state is reported as
  `kinetics_not_stated`, field `kinetics`. The context's `kinetics_record` is `absent` (`kinetics` null or
  missing), `empty` (no `A`, `n`, `Ea`, `Tmin_k` or `Tmax_k`) or `unreadable` (not a record). The payload is
  the same with or without the warning, and the upload is not blocked. It is not reported when the adapter
  withheld the rate and reported that (`kinetics_not_sent_a_not_positive`, the G4 A.03 guard), for a partial
  bundle, or when `compute_rates` is stated false: `restart.yml` decides (a missing key means true, as ARC
  writes it only when false); without it, the caller's input dict and then `input.yml`, where a missing key
  states nothing. A value other than a boolean or the integer 0 or 1 states nothing.
- A value is never sent without a mapped unit. An unresolvable unit drops that one field
  and keeps the reaction.
- `dA` becomes a multiplicative uncertainty. `Tmin_k` and `Tmax_k` become the bounds.
- `tunneling` becomes `tunneling_model` as the contract's lowercase token (`eckart`;
  unknown methods `other`).
- The `note` carries Arkane's comment, ARC's `ts_validation` text and the kinetics run's
  atom-correction switch.
- No reaction-level `reversible` is sent: TCKDB refuses it on a reaction (computed-reaction bundle
  and standalone transition state), and `direction` is `forward`. The kinetics record's own
  `reversible` is sent as `true` only when Arkane's kinetics
  `output.py` holds a reverse rate for the reaction, and is otherwise omitted:

  | Case | Kinetics `reversible` | Sidecar |
  |---|---|---|
  | The fit is stamped and `output.py` has a `k_rev (TST+T)` Arrhenius fit for the reaction's label | `true` | `kinetics_reversible_read_from_arkane_output`, naming the file, the field and the fit |
  | The fit has no Arkane `tunneling` stamp (the file is not read: it may be left from an earlier run) | omitted | `kinetics_reversible_not_stated`, reason `fit_not_from_arkane_run` |
  | `output.py` is not found, or has no reverse fit for the label (a supplied rate) | omitted | `kinetics_reversible_not_stated`, reason `arkane_output_not_found` or `no_reverse_rate_for_reaction` |
  | The reaction states `reversible: false` and `output.py` has a reverse fit | omitted | `kinetics_reversible_not_stated`, reason `reaction_states_one_way` |

  A reaction is not sent as reversible on the strength of ARC's general treatment of
  reactions. The reverse rate Arkane reports (a table of `Kc`, `k_rev (TST)` and
  `k_rev (TST+T)`, and an Arrhenius fit of each as a comment line) is not uploaded.
- Source calculations link the reactants', products' and transition state's energies, the
  TS freq and the IRC.

### Declarations for a fit Arkane produced

A kinetics record can declare its `direction`, `determination` and `applicability`. ARC
states none of these as fields. The adapter sends them only for a fit whose `tunneling` is
a string, which `output.yml` documents as stamped by ARC's Arkane kinetics run:

| Field | Sent | Basis |
|---|---|---|
| `direction` | `forward` | ARC writes the kinetics run on the reaction as reactants to products; the `kinetics` record of `output.yml` is that forward fit. |
| `determination` | whole reaction, complete, with a key built from the project, the TS label and a digest of the fit, the levels and the energies in `output.yml` | The `tunneling` stamp. Two different fits of the same energies get different keys. |
| `applicability` | rate coefficient, elementary coefficient, high-pressure limit, `claim_origin: depositor_interpretation` | ARC's kinetics job is its high-pressure-limit rate calculation. |
| `phase` | `gas`, only when no level states solvation | Arkane's statistical mechanics is gas phase. Every level is read: the built calculations', the header levels, the levels inside `adaptive_levels` and each participant's own `levels` entry. A level states solvation when it sets `solvent`, `solvation_method` or `solvation_scheme_level`, or when its free-form `args` contain `scrf`, `cpcm`, `smd`, `pcm`, `cosmo`, `solvent` or `solvation` in any letter case. |

These are the adapter's interpretation of ARC's documented provenance and not values read
from `output.yml`. The kinetics `note` therefore ends with a sentence that says so, and the
sidecar carries `kinetics_declarations_interpreted`. A fit without the stamp declares
nothing. The reaction order, the rate-progress convention and every `protocol` field are
not sent, because ARC states none of them.

### Reaction family

`reactions[].family` becomes `reaction_family` on the reaction block of a computed-reaction bundle and of a
standalone transition state. The name is checked against the list `tckdb-schemas` ships (the list TCKDB
validates with; `tckdb_core.reaction_family`):

- A listed name is sent as the listed name (`find_canonical_reaction_family`), with no source note and no
  `reaction_family_not_listed`. TCKDB reads a name as listed when it matches a listed name or one of its
  aliases once case, spaces, hyphens and underscores are ignored, so `h abstraction` goes as `H_Abstraction`
  and the alias `Surface_Proton_Reduction_Beta` as `Surface_Proton_Electron_Reduction_Beta`.
- A name that is not listed but for which TCKDB's suggestion function
  (`tckdb_schemas.reaction_family.suggest_reaction_families`) returns names is a near match, the criterion
  TCKDB's `reaction_family_near_match` refusal uses. The adapter sends no `reaction_family`, no
  `reaction_family_source_note` and no `reaction_family_not_listed` for it, uploads the rest of the
  reaction, and the sidecar reports `reaction_family_near_match_omitted` with the reaction, the name as
  `output.yml` states it and the suggestions. `reaction_family_not_listed: true` is a person's deliberate way
  out for a genuinely new family and skips the near-match check, so it is not set for a name that may be a
  misspelling; the name is not rewritten to a suggestion either. The decision is
  `tckdb_core.reaction_family.classify_reaction_family`.
- A name that is not listed and near no listed name is sent as stated with `reaction_family_not_listed: true`
  and a `reaction_family_source_note` saying it is the name `output.yml` states (`reactions[].family`, with
  `family_source` when stated). The sidecar reports `reaction_family_not_listed`.
- A blank or absent family sends none of the three fields.

The flag is never set for a listed name or a near match. Every family in the repository's fixtures
(`H_Abstraction`, `intra_H_migration`, `R_Recombination`) is listed.

## Transition states

- The TS record becomes the transition state of a reaction bundle, or a standalone upload
  in `computed_ts` mode. The standalone request carries rotor scans and applied energy
  corrections too. Only the bundle's transition state carries a `statmech` block (see
  "Transition-state statmech").
- Modes are the frequencies in ESS order. The reaction-coordinate mode is the one ARC's
  normal-mode displacement check validated (`reaction_coordinate_mode_index`). When none is
  stated, TCKDB's 50 cm-1 noise floor picks the one mode above it. Two or more above it
  refuse the record.
- The reaction of a standalone TS states no `reversible`; TCKDB refuses it there.
- An `irc_result` is sent only when every contributing log's direction is stated.
  Otherwise the result is withheld (`irc_direction_not_stated`) and the `irc` calculation
  is still sent.

Validation evidence is built only from verdicts ARC states in `ts_checks`:

| ARC | Evidence | Notes |
|---|---|---|
| `ts_checks['IRC']` | `irc` | `passed` is ARC's verdict. `irc_converged` is never used; it means only that the IRC jobs finished. No verdict sends no evidence. |
| `ts_checks['freq']` | `imaginary_mode` | Count and frequency are read from the TS freq result in the same upload. `mode_displacement_agrees` is true only when ARC states the reaction-coordinate index, false for a failed or forced displacement check, and otherwise omitted. |
| `ts_checks['e_elect']` | `energy_ordering`, reaction bundle only | Each participant's `sp_energy_hartree` is cited to its sp calculation. A passing verdict that the stated energies contradict is not sent (`ts_energy_ordering_evidence_not_sent`). |

Atom maps:

- `ts_atom_map` (output 1.3) becomes TCKDB's `atom_map`, participant atom to TS atom, with
  `source: inferred` and a note naming ARC's method. It is sent after checks on block
  lengths, TS index coverage, element conservation and agreement with the IRC participant
  mapping. Otherwise no map is sent (`reaction_ts_atom_map_not_sent`).
- ARC's reactant-to-product `atom_map` is not sent. TCKDB's map is a different relation.
- `irc_participant_mapping` becomes the IRC evidence's participant mappings when ARC
  states that the IRC endpoints follow the TS atom order
  (`ts_irc_participant_mapping_not_sent` otherwise).
- `reactant_species_labels` and `product_species_labels` give the order and repeats of the
  reaction's participants. A contradiction with the other label lists refuses the reaction
  (`reaction_species_labels_contradicted`).

## Artifacts

With `artifacts.upload` on, which is the default (no `artifacts` block, or a block that omits `upload`), a
calculation's log (`output_log`) is sent, and its input deck (`input`) when `kinds` lists it. A calculation whose log is ARC's
hand-over `output.yml` (PySCF, ASE, TorchANI) is sorted differently (below); that file is an `ancillary` artifact, which
`output_log` or `input` in `kinds` asks for (it has no entry of its own to add). `artifacts: {upload: false}`
sends none. The top-level `upload: false` (offline) sends nothing: the offline payload file holds only the logs that travel
in the bundle (the `freq` calculations', below) and no request is made. How the files go depends on the upload mode:

| Mode | Artifacts |
|---|---|
| `computed_species`, `computed_reaction` | Posted to `/calculations/{calculation_ref}/artifacts` after the bundle is accepted, by the `calc_` ref the bundle response returns for each calculation (`calculation_key_refs` of a computed-reaction response; each conformer's primary and additional calculations in a computed-species response): one request per calculation, or several when its files total more than 64 MiB on the wire (frame bytes) or 200 MiB raw. Every output log is posted this way except a `freq` calculation's (species and transition state), which travels inline in the bundle: TCKDB's Hessian-method check ranks an inline log first and refuses a contradiction with the recorded `freq.hessian_method` (422 `hessian_method_contradicts_input_deck`, `stated_in: output_log`), while a log attached later only warns. A freq log is small (at most 0.28 MB on the recorded runs), so the bundle stays far below the body limit. The bundle's payload hash, and so its idempotency key, depend on each inline log's raw SHA-256 and size (not on its encoding) and on no posted log. The posted logs of a calculation go under `<namespace>:<project>:<species>:artifact:<calc_ref>-<plan digest>:artifact-batch` (`...:artifact-batch-2`, `-3` for the later requests of a calculation), the plan digest being over the files' calculation, kind, name, raw SHA-256 and raw size. An `input` deck (opt-in kind) also stays inline, under the same check. The size cap and the missing-file finding apply to an inline freq log as to a posted one. An output log TCKDB would refuse (no recognised program banner) is neither: it is sent as an `ancillary` artifact after the bundle, never inline (below). |
| `conformer` | Posted to `/calculations/{calculation_ref}/artifacts` after the conformer upload is accepted, one request per calculation, or several when its files total more than 64 MiB on the wire (frame bytes) or 200 MiB raw (the first under the plain key, the rest under `artifact-batch-2`, `-3`). |
| `computed_ts` | Not sent. The transition-state route has no artifact field and the sweep makes no artifact request in this mode. While `artifacts.upload` is on, each request's sidecar says so (`ts_artifacts_not_uploaded`) and one log line per run says that the TS calculations are deposited without logs and cannot be given any, so a kinetics record citing them cannot reach `calculations_with_outputs`; `computed_reaction` mode uploads the TS with its logs and the kinetics. An explicit `upload: false` stays quiet. |

**Hand-over files (PySCF, ASE, TorchANI).** ARC runs these programs in its own process and writes an `output.yml` for
each job; the `<job>_log` field of the project `output.yml` names that file (any `.yml` or `.yaml` log path), not a log the
program wrote. Whatever the program, the adapter sends that file as an `ancillary` artifact and never as the
`output_log`: TCKDB's `output_log` kind accepts `.log`, `.out` and `.orca` names only (an `output.yml` posted as one is
refused when the request is built, `artifact_not_attached`, and one inline in a freq calculation made the whole bundle
invalid), TCKDB parses nothing ancillary, and the energies in that file are kJ/mol. The `output_log` is the native log ARC
records beside it: output 1.4 `ess_native_logs.<job>` (PySCF's `pyscf.log`), or for a screened conformer
`conformer_ess_native_log`. A native log is taken only from the folder of the hand-over file it belongs to (the rule
of ARC's `parse_native_log`), so the coarse stage of an optimization, which runs in a folder of its own and has no entry
(ARC records one native log per job type, the fine stage's), does not get the fine stage's log. A conformer has no
`output.yml` recorded, so it gets its native log alone. The `ancillary` kind is asked for by `output_log` or `input` in `kinds`
(it has no entry of its own; `kinds: [ancillary]` alone sends nothing and is warned about at configuration time).

The input deck follows the same rule. ARC 1.4 records `<job>_input` as the job's `input.yml` for PySCF and ASE (`arc/output.py`
`_derive_input_path`, from `settings.input_filenames`), and TCKDB's `input` kind takes `.gjf` and `.in` names only, so an
inline `.yml` deck fails the whole bundle's own validation (`filename extension '.yml' is not allowed for kind 'input'`).
With `input` in `kinds`, a `.yml` or `.yaml` input deck of any calculation is sent as an `ancillary` artifact, posted after the
bundle with the hand-over file and never as an `input` and never inline; a Gaussian, ORCA or other deck (`.gjf`, `.in`) is sent
as before. This changes the artifacts of every PySCF and ASE calculation when `input` is enabled.

A native log is sent like any other program's log: a freq calculation's travels inline in the bundle (TCKDB checks the
recorded Hessian method against it at deposit) and every other calculation's is posted to `/calculations/{ref}/artifacts`
after the bundle. TCKDB 0.216 recognises PySCF: its `OUTPUT_LOG_SIGNATURES` has the entry `pyscf` (the banner
`PySCF version`, which a log written at PySCF verbose 4 or above carries in its system-information block), and `pyscf`
is a canonical program name. TCKDB has no PySCF reader, so a stored PySCF log earns the server's
`output_log_not_fully_read` (program `pyscf`) and nothing is read from it. No other artifact kind stands in for it. (TCKDB 0.218
adds the same for TeraChem; see the signature check below.)

An `output_log` is checked against TCKDB's signature before it is sent, whatever the program. The adapter imports
`tckdb_schemas.output_log_signature.output_log_program` and runs it over the first `OUTPUT_LOG_SIGNATURE_WINDOW` (4096) bytes
of the file (`tckdb_core.artifact_signature`; the table is never copied, so a program TCKDB learns is recognised at the
next pin). The rule, exactly: if `output_log_program(first 4096 bytes)` is `None`, the file is not sent as an `output_log`.
It is sent as an `ancillary` artifact instead, under its own name with `.txt` appended (`pyscf.log` becomes
`pyscf.log.txt`: the `ancillary` kind takes `.txt`, `.csv`, `.yml`, `.yaml`, `.json` and `.dat` and not `.log`; a name that
already ends in one of those is kept), its content unchanged, posted after the bundle and never inline (a log TCKDB
refuses inside a bundle would refuse the whole deposit). The calculation then has no `output_log` from that file, and
the sidecar says so with the finding `output_log_signature_unrecognized`, one per file, naming the `program` the
calculation is sent as, the `filename`, the name it is `sent_as` and `action: sent_as_ancillary`. A record that cites the
calculation for an energy or frequency role is reference tier at TCKDB, as for any calculation without an output log; the
finding takes the place of `required_role_log_not_recorded` for it. The check applies to the logs of every calculation (a
freq calculation's, the screened conformers' native logs, IRC and rotor-scan logs, the conformer sweep's) and to every
program. A file that is not a program log at all, a Python traceback written before PySCF printed its banner (the case
TCKDB names in its change note), or a PySCF log that opens with a dumped input script longer than the window, is sent this
way. No fixture log of any program in this repository is diverted (`tests/test_arc_output_log_signature.py`); a program that
TCKDB's table has no entry for has all its logs sent this way, which is what TCKDB would otherwise refuse. TeraChem was
such a program until TCKDB 0.218 added the entry `terachem` (the banner `TeraChem v`, as in `TeraChem v1.9-2018.07-dev`): since
this pin a TeraChem log is sent as an `output_log` like any other program's (the fixture `tests/fixtures/terachem/output.out`
is recognised as `terachem`; a freq calculation's travels inline in the bundle). TCKDB has no TeraChem reader, so a stored
TeraChem log earns the server's `output_log_not_fully_read` (program `terachem`) and nothing is read from it. A freq calculation whose log is not recognised is not inline in
the bundle: its log is posted after the bundle as `ancillary`, which changes the bundle's payload and key (TCKDB refused such a
bundle whole; now it deposits).

Where the hand-over file has no native log beside it (a null or missing entry, a document before 1.4, the coarse stage,
a rotor scan, for which ARC records no native log in any version), the calculation is deposited with no `output_log`
and the sidecar says so (`native_program_log_not_recorded`, one finding per such calculation, naming the program it is
sent as and the coarse stage where it is one, and advising `tckdb-arc-upgrade-output` only where a PySCF job's native log can be
added (an ASE or TorchANI job writes none); it also covers the "log not recorded" report of a record that cites it for a
required role); nothing in the payload says that no log was produced, because TCKDB has no such statement yet. A native
log that is named but not on disk is `artifact_file_missing`, as for any log. The conformer sweep (`conformer` mode) sorts
the files the same way.

An IRC calculation carries each of the TS record's `irc_logs` (one per direction) as an `output_log`.
Rotor scans carry `rotor_scans[].source_log`, and a path search its NEB or GSM log, where ARC states one
and the backend accepts that log (GSM logs are not sent). A calculation whose log path the output does not state,
or whose file is not on disk, goes without; TCKDB's evidence label `calculations_with_outputs` needs an
`output_log` on the calculation cited for each energy and frequency role, so such a record stays reference tier:
TCKDB's reads and exports leave a reference-tier record out by default (counted in `reference_tier.not_shown`, listed
apart under `include_reference=true`) and refuse to approve it. The adapter attaches a log by the path ARC
recorded and the extension TCKDB accepts, whatever the program; a Q-Chem log (banner `Welcome to Q-Chem`) is read
by TCKDB in full like the others.

Every file travels as one zstd frame (`tckdb.artifacts.content_encoding`, `zstd` by default): the artifact carries
`content_encoding: "zstd"`, `content_base64` is the frame, and `sha256` and `bytes` are the raw file's. TCKDB decodes
the frame once, while it validates the request, and from then on handles the raw file, so what it stores, serves and
searches by (the SHA-256) is the file. `content_encoding: identity` sends the file base64-encoded as it is, with
`sha256` and `bytes` as before. The frame and its level are the client's (`zstd_wire_fields`, `DEFAULT_ZSTD_LEVEL`); the
adapter compresses nothing itself. The limits are on raw sizes: `max_size_mb`, TCKDB's 64 MiB per artifact and its
200 MiB for the raw files of one request. The 64 MiB at which a calculation's files are cut into several requests is
the client's inline budget and counts the frame bytes, so more of a calculation's files fit one request than the same
files sent as they are.

TCKDB from df7b28e4 hashes each attached file as its raw content (raw SHA-256 and size; identity decoded, a zstd frame by
its declared values), and the adapter keys on the raw content, not on the transport form. A bundle's
idempotency key hashes its payload with every inline file reduced to its kind, name, raw SHA-256 and raw size, and the key
of a posted batch (`<namespace>:<project>:<species>:artifact:<calc_ref>-<plan digest>:artifact-batch`) is over the same raw
facts. So the same files give the same key under `zstd` and `identity`, at any level and from any `zstandard` release, and a
changed file gives another key. A current server therefore replays a rerun that changes only the transport form (identity
against zstd, another zstd level) when the key was stored by it. An older server, which hashes the body as sent, answers that
rerun with 409 `idempotency_conflict`: it holds a request under the key that does not match this one, keeps it and stores nothing from
the rerun. A current server compares the stored hash with the new raw-content hash and has no fallback, so it answers 409 to
every retry under a key stored before df7b28e4 by any request that carries a file (a bundle with an inline log as much as a
post to a calculation's artifacts), even a byte-identical one, until the key expires after 30 days; the rerun cannot replay
it, and only a new key (which TCKDB records as a new deposit) avoids the wait.
The same 409 arises when a client timeout lets a request race its own replay ("Retry notes" in the ARC README); the other
attempt is then stored. The adapter records either as the sidecar finding `upload_idempotency_conflict` (with
`server_error_code: idempotency_conflict`; for a posted log it replaces `artifact_not_attached`) and names no single cause.
For a request that carries a file the text gives all three: an earlier run sent the same files in another `artifacts.content_encoding`
or as another zstd frame (older server), the request raced its own replay, or the key was stored before df7b28e4 (above). For a
request with no file (the key covers the whole body) only the race. Run the upload again (with the earlier
`artifacts.content_encoding` if you changed it); it replays the stored response and, for a bundle, then posts the logs this
run did not, except for a key stored before df7b28e4, which keeps answering 409 until it expires. A bundle that was refused with the 409
posted none of its logs in that run, so the record it stored stays reference tier until the rerun posts them.

A bundle's payload file in `tckdb_payloads/` is the request body that was posted, frames included, and the client's replays
within a run carry that same body byte for byte. The artifact batches posted after a bundle have no written body: each run
builds them and compresses the files again, and the frame is the client's own for a given client and `zstandard` build, so
the same file gives the same bytes. A server that predates `content_encoding` answers 422 `extra_forbidden` to a
frame: set `content_encoding: identity` for it. The refusals TCKDB adds for a frame (`artifact_decompression_failed`,
`artifact_decompressed_too_large`, `artifact_zstd_declaration_missing`) are recorded as the sidecar's
`server_error_code` and cannot arise from a frame the client made.

A file larger than `max_size_mb` is skipped in every mode, and so is a file named in the output but missing from disk.
Each skip is a log warning and, in a bundle, a sidecar finding (`artifact_over_size_cap`, `artifact_file_missing`);
in `conformer` mode it is an `artifact skipped:` line of the sweep's summary and the artifact's skip reason. Neither
finding says the record is reference tier: that follows only when the calculation is one the record cites for an energy
or frequency role. A calculation whose record names no log is left without one; in a bundle the adapter reports it
(`required_role_log_not_recorded`) only for a calculation that thermo, statmech or kinetics cite for the role `sp`,
`composite`, `freq`, `ts_energy`, `reactant_energy` or `product_energy` (TCKDB's `calculations_with_outputs`), and attaches
nothing ARC did not record. In a bundle mode a log that is not attached because its post failed or was refused (409 on
a calculation already approved, 403 on one the caller does not own) or because the response carried no ref for the
calculation is the sidecar finding `artifact_not_attached`; the sweep counts it `failed` in its `artifacts:` line, lists
it on an `artifact not attached:` line and says that the records citing it stay reference tier until the logs are attached
and what a re-run does (below). The bundle itself stays `uploaded`. A re-run retries a log only within TCKDB's 30-day
idempotency window and only when the failure was not a refusal; a 409 on an approved calculation and a 403 are permanent.
The finding carries the `calculation_ref`, so the log can be attached by that ref. A local error while posting one
calculation's files (an unreadable file, a sidecar that cannot be written) is the same finding for that calculation; the
other calculations are still posted, and only strict mode raises, after every finding is recorded. In `conformer` mode a response
that carries no `calculation_ref` leaves that calculation's artifacts unposted
(`calculation_ref_not_returned`), and each artifact has its own sidecar; its request is posted under the batch key above.

## Not sent

| Data | Why |
|---|---|
| Transport properties | ARC exports none. |
| Dipole moment and polarizability | The routes this adapter uses have no field for them. |
| `tunneling_application`, `interpretation_assignments`, `network_kinetics_ref` | Each cites a record deposited earlier, and a bundle cannot cite what it is creating. |
| Typed level-of-theory qualifiers outside the table under "Levels of theory" | An unmapped token, an explicit negation, a program other than ORCA and Gaussian, a deck that cannot be read, a calculation ARC records no deck for (scans, path searches, the coarse opt stage, a placeholder opt) or a level that is no job's (scale-factor and correction-scheme levels, header levels). |
| Literature on correction schemes | ARC records no citation. |
| `scale_kind`, `electronic_state_kind` | ARC does not state them. |
| GSM `converged` and `is_climbing_image`; the geometries of NEB images other than the climbing image; the NEB-TS saddle point's energy and forces | The files ARC keeps do not hold them, or the contract has no field. See "Path-search points". |
| The `composite` calculation type | ARC does not export what it needs. |
| Rights | Sent only when the `tckdb` block has a `rights` block. No licence is inferred. |
