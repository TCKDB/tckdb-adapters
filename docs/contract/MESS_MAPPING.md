# MESS adapter: what goes where

`tckdb_mess.bundle.build_barrierless_request(deposit)` (`build_barrierless_bundle` returns its payload and warnings)
turns a MESS deposit (a depositor's map, the MESS input and output, the VaReCoF files and the Gaussian logs the map
names) into one `ComputedReactionUploadRequest` for the `/uploads/computed-reaction` route. This page says where each field comes from, what is left out and why, and which two
things are the adapter's interpretation.

`tckdb_mess.uploader.TCKDBMessUploader.submit_barrierless` (the `tckdb-mess-upload` command) builds that request, runs
the pre-checks, writes the payload and its sidecar and posts it; [Uploading a deposit](../adapters/mess/upload.md) says
how. The contract is TCKDB's (tckdb-schemas 0.231.0): the barrierless block exists only on a computed-reaction bundle's
kinetics entry (`BundleKineticsIn.barrierless`).

**Variational deposits need a TCKDB server at 0.231.0 or later, and wait for the depositor's judgement.** From
tckdb-schemas 0.231.0 TCKDB isolates each path point's constrained `opt` in a conformer group of its own, so the points no
longer chain to the adduct's minimum; an earlier server counts each as a defining calculation of the minimum's group
("The path points" below). A path point still appears as an extra conformer in the adduct's conformer list. TCKDB knows
this; it is a TCKDB follow-up. Uploading a `variational_tst_scan` deposit waits for the depositor's own judgement on that
listing. The adapter builds and writes such a deposit (`--offline` is the way to look at it); no code stops an upload.

Methods built: `vrc_tst` (MESS `Core Rotd`), `phase_space_theory` (MESS `Core PhaseSpaceTheory`) and
`variational_tst_scan` (a MESS `Variational` barrier: "The path points" below). `capture` and `inverse_laplace_transform`
are refused with `barrierless_method_not_supported`.

## The rules this builder follows

1. Send only what a file or the map states. A field that no file or map entry states is left out and reported with
   `barrierless_field_not_stated`; nothing is defaulted.
2. Where the stated parts contradict TCKDB's rules, the part that would make TCKDB refuse the record is left out and
   reported with `barrierless_field_left_out`; the rest is sent.
3. An interpretation is sent only when it is marked in the payload and in the warnings. There are two (below).
4. Only a file this package parses with a reader is attached to the barrierless block, and it is sent verbatim.

## Request

| Field | Source |
|---|---|
| `software_release` | The Gaussian banner of the logs (`gaussian`, version, revision). Sent only when every log states the same release; otherwise each calculation carries its own. |
| `analysis_software_release` | `mess_version` of the map (`name: mess`). MESS writes its version nowhere; without the key the field is left out and `mess_analysis_release_not_stated` is reported. |
| `species` | One block per distinct (SMILES, log) of the fragments and the well. Two fragments the map points at the same species and log (`CH3_2: {same_as: CH3_1}`) are one block, listed twice in `reactant_keys`. |
| `reactant_keys`, `product_keys` | The `Barrier` of the MESS input: its bimolecular partner's two fragments are the reactants, its well is the product (recombination only; one record per channel). A MESS name the map does not map is refused. |
| `kinetics` | One entry: `modified_arrhenius`, `pressure_context: high_p_limit`, `scientific_origin: computed`. |

Never sent: `reaction_family` (and its flags), `reversible`, `direction`, `determination`, `applicability`,
`protocol`, `degeneracy`, `tunneling_*`, `bath_gas`, `pressure_bar`, `transition_state`, `atom_map`, `rights`,
`workflow_tool_release`, `literature`. No MESS or VaReCoF file states them.

## A species

| Field | Source |
|---|---|
| `species_entry.smiles` | The map. A SMILES is never read from a log, and none is checked against the log's atoms (no RDKit). |
| `species_entry.charge`, `.multiplicity` | The Gaussian log. |
| conformer geometry, `opt` output geometry | The log's final geometry. |
| `level_of_theory` of every calculation | The route's one `method/basis` token, through the core's `level_of_theory`; `spin_treatment` from the route's reference. A route that states a dispersion correction (`empiricaldispersion`, `emp=`), a solvent model (any `scrf`, with or without `=` or `(`; only the `SCRF=Check` Gaussian writes into the routes of the steps after the first is read as none), an ONIOM layering or no single token refuses the log (`ess_log_not_usable`): this version reads none of them into a level. |
| `software_release` of every calculation | The log's banner. |
| `opt` (the conformer's primary calculation) | The log, which must hold an optimisation step. |
| `freq` | The log's frequencies (`freq_frequencies_cm1`), the zero-point correction (`freq_zpe_hartree`), `freq_n_imag` 0 (a log with an imaginary frequency on a well or fragment is refused by the checks; a path point's `freq` states the count its log prints, see "The path points"). Depends on the `opt` (`freq_on`). The log is attached inline as an `output_log` (zstd frame). |
| `sp` | The log's last SCF energy (`sp_electronic_energy_hartree`), depending on the `opt` (`single_point_on`). **An interpretation: see "The reused single point".** |
| a single atom | No `opt` and no `freq`. Its one calculation is its own `sp`, which is the conformer's primary calculation (the contract requires that for a monatomic conformer), carrying the log's energy. It carries no reuse marker, because no other calculation of the log exists to reuse. |
| artifact plan | Every calculation that does not carry its log inline (the `opt`, the `sp`, an atom's `sp`) is listed in `BarrierlessBundle.artifact_plan` (calculation key, label, `output_log`, path). The uploader posts these after the bundle is accepted (and lists them in `<label>.artifact_plan.json`). A log whose first bytes carry no program banner TCKDB recognises is planned as `ancillary` instead, with `output_log_signature_unrecognized`. |

## The kinetics entry

| Field | Source |
|---|---|
| `a`, `a_units`, `n`, `reported_ea`, `reported_ea_units`, `tmin_k`, `tmax_k` | The depositor's fit when the map states one (`rate.fit`); otherwise the adapter's fit of the MESS table. See "The rate". `t0_k` is 1 K for the adapter's fit and is sent as nothing (1 K is TCKDB's default); a stated fit's `t0_k` is sent unless it is 1 K. |
| `source_calculations` | `reactant_energy` for each fragment's `sp`, `product_energy` for the well's `sp`; for `variational_tst_scan` also one `reaction_path_point` link per point ("The path points"). |
| `energy_level_of_theory` | The core's mirror of TCKDB's rule (`kinetics_energy_level_assessment`), with the level of each participant's own log as its stated level. Declined, with `kinetics_energy_level_not_declared`, when the participants' levels differ, an open shell is mixed, a qualifier is stated on one calculation only, or the declaration would rest on the one-electron Hartree-Fock exemption. |
| `note` | Only the closing sentence of the adapter's fit (below). |
| `barrierless` | See "The barrierless block". |

### The rate

MESS states the high-pressure-limit rate at each temperature of its input, printed to three significant figures, and no
fit. The bundle takes a modified Arrhenius expression, so one has to come from somewhere.

1. **A depositor's fit** (`rate.fit` of the map: `a`, `a_units`, `n`, `ea`, `ea_units`, `t0_k`, `tmin_k`, `tmax_k`) is a
   statement. It goes through the core's `arrhenius_fields` and is sent as stated, unmarked. It is compared with the MESS
   k-infinity table at the table's temperatures inside its range; where it differs by more than 10% the adapter reports
   `mess_rate_fit_deviates` and still sends it. The prefactor unit may be per molecule (`cm3_molecule_s`) or per mole
   (`cm3_mol_s`, `m3_mol_s`) for the bimolecular rate: it is sent as stated and converted (by the Avogadro constant)
   only for the comparison. It is refused when a unit is unknown, when the prefactor unit is of another molecularity than the MESS rate
   (`per_s` against a bimolecular rate, or the reverse) or when a value cannot be sent whole. When no table temperature lies in its range
   it cannot be compared; it is sent as stated and `mess_rate_fit_not_compared` names its range and the table's temperatures.
2. **The adapter's fit**, when the map states none. See the first interpretation below.

The rate is the cell of the MESS table from the bimolecular product to the well, at the input's temperatures. A
temperature MESS printed `***` for is left out of the fit and named in the warning. Units: `cm^3/sec` is
`cm3_molecule_s`, `1/sec` is `per_s`, anything else refuses. Ea is in kJ/mol.

### The barrierless block

Assembled by the core's `barrierless_block` from `BarrierlessFacts`; the core drops only the symmetry fields TCKDB
would refuse, and reports each as a finding.

| Field | `vrc_tst` | `phase_space_theory` |
|---|---|---|
| `method` | the barrier's core (the map may also state it; a contradiction refuses) | the same |
| `sampling_level_of_theory` | `vrc_tst.sampling_level` of the map | not for this method |
| `correction_level` | `vrc_tst.correction_level` of the map: a level or `none` | not for this method |
| `dynamical_correction_factor` | `vrc_tst.dynamical_correction_factor` of the map, within the contract's range | not for this method |
| `fragment_symmetry_numbers` | The `SymmetryFactor` of each fragment's `Core RigidRotor`; 1 for an `Atom`. A fragment with none states none: the numbers are left out, and the factor with them (it needs them). | the same |
| `identical_fragments` | Stated only when the map and the MESS input agree: `true` when the map gives both fragments one species and log (`same_as`) and the two `Fragment` blocks are equal in content; `false` when neither holds and the two SMILES differ. Otherwise (the two disagree, or the map gives one SMILES and two logs) it is left out, and the factor with it, with `mess_identical_fragments_undecided`. Nothing is refused. | the same |
| `facets_sampled` | `tst.inp` `face`/`face_symm` restricted to the faces of `mc_flux.inp`; sent only when both files are in the map (a flux file's faces are known only from the `mc_flux.inp` that made it) | not for this method |
| `facets_total` | Product of the pivot-point counts of `divsur.inp` | not for this method |
| `master_equation_symmetry_factor` | `Core Rotd` `SymmetryFactor`; left out when a part of the symmetry group or a facet count is missing (TCKDB refuses a lone factor) | `Core PhaseSpaceTheory` `SymmetryFactor` |
| `potential_prefactor_au`, `potential_exponent` | not for this method | `PotentialPrefactor[au]`, `PotentialPowerExponent` (an integer) |
| `tst_level` | not for this method | `TSTLevel` of the input, else the MESS log's `TST level` line when the map names the log |
| `prefactor_source` | not for this method | `phase_space_theory.prefactor_source` of the map (the 10.0 in a file is a placeholder, not a source) |
| `files` | below | below |

A `variational_tst_scan` block holds `method`, `path_coordinate` ("The path points") and the files, and no symmetry
group: the contract takes none for that method, so the builder reads none and reports none (no
`mess_symmetry_factor_not_stated`, no `barrierless_field_left_out` for it).

Not sent: `sampling_relative_error` (no single number exists), `capture_model`, `polarizability_angstrom3`,
`dipole_debye`, `high_pressure_kinetics_ref`.

**What is left out of the symmetry group, and when.** The core leaves out the fewest facts TCKDB would refuse, one
`barrierless_field_left_out` finding per drop (its `fields` and `kept` say what), and the stated rest is sent:

| Cause | Left out |
|---|---|
| one facet count without the other (`vrc_tst`) | that count and the factor |
| more facets sampled than exist | both counts and the factor |
| identical fragments with unequal symmetry numbers | the numbers, `identical_fragments` and the factor |
| the factor without a part it needs (the numbers, `identical_fragments`, and for `vrc_tst` both counts) | the factor |

A fragment with no symmetry number and an undecided `identical_fragments` (above) are the second and fourth rows' usual
causes. `facets_sampled` is not sent without the `mc_flux.inp` that made the flux file (`barrierless_field_not_stated`),
so a `vrc_tst` run without it sends no factor.

**The symmetry result.** The stated factor is given to TCKDB's own check (`tckdb_schemas.barrierless_symmetry`, through
the core). When it is not the product of its parts, the adapter reports `barrierless_symmetry_factor_mismatch` with the
stated and the expected value, and sends the factor as MESS states it. It is never a refusal and the factor is never
corrected. The original CH3 + H runs of the test fixtures (6 against 3 for VRC-TST, 3 against 6 for phase space theory)
show it; their reruns and CH3 + CH3 (18) do not.

### The path points

A `Variational` barrier of the MESS input has an ordered list of `RRHO` points, each a constrained geometry of the
adduct (the well) with its projected frequencies. The map (`variational_tst_scan`) names, for every point, its
projected-frequency log (`points`) and its constrained optimisation log (`constrained_opt_logs`); both are required for
every point. A point with no mapped projected log, or with no constrained optimisation log, is refused
(`mess_species_not_mapped`, reason `path_point_not_in_map` or `constrained_opt_not_in_map`, with the ordinal): no `opt`
calculation is ever declared for a point without a log that states it.

**Why a conformer per point.** The contract has one place for a calculation's geometry on a species: a `freq` names it
by `geometry_key`, which must be the geometry of one of the species' own conformers, and a conformer's primary
calculation must be an `opt`. A `freq` that also lists `input_geometries` must list the `geometry_key` geometry among
them, so a point's geometry cannot be given to a `freq` of the equilibrium conformer (TCKDB refuses it with
`calculation_input_geometry_mismatch`). TCKDB's own test of a variational rate builds each point the same way.

| Item | Key | Source |
|---|---|---|
| conformer of the adduct | `<adduct>_point_<k>` (geometry `<adduct>_point_<k>_geom`) | the constrained optimisation log's final geometry |
| its primary `opt` | `<adduct>_point_<k>_opt` | the constrained optimisation log: level of theory and release from its route and banner, its final geometry as `output_geometries` (role `final`), and a `constraints` entry of kind `bond` for each `B i j F` line the log echoes (no `target_value`: the log states the frozen value only as the starting geometry). No `opt_converged`, no energy. The log is posted after the bundle (artifact plan). |
| `freq` | `<adduct>_point_<k>_freq` | the projected-frequency log: the frequencies exactly as printed (3N-7), `freq_n_imag` (the count of negative values; 0 on the real run), the printed zero-point correction (half the sum of the projected frequencies), level and release from that log, `geometry_key` the conformer's geometry. The log goes inline as `output_log` through the core's signature screen (an unrecognised one is sent as `ancillary` after the bundle). |
| `freq_on` edge, `opt` to `freq` | | sent only when the freq log states it: its first job step copies (`%oldchk=`) the checkpoint the constrained optimisation log wrote (`%chk=`), the same file name. Otherwise it is left out and `mess_path_point_freq_not_linked` says so (the real run states it for all 7 points). |
| link `reaction_path_point` | `calculation_key` the `freq` | `path_ordinal` is the point's position in the MESS `Variational` block (1-based, the contract's base); `path_coordinate_angstrom` is the distance between the two `path_coordinate` atoms in the geometry sent for that point (not the MESS comment, not a file name), to 8 decimals. |

**`path_coordinate.atom_indices`** (1-based, in the numbering of the point geometries, which is the log's atom order) is
the map's `path_coordinate` when it states one, else the one bond every constrained optimisation log freezes (each log
echoes exactly one `B i j F` and all name the same atoms; the checks refuse a map value that contradicts the logs or
lies beyond the adduct). When neither states it (the logs freeze different bonds or several, and the map is silent) the
adapter does not choose atoms from the geometry: `path_coordinate` is left out (`barrierless_field_not_stated`) and,
because a link cannot be given its coordinate, no point conformer, calculation or link is sent either
(`barrierless_field_left_out`, `kind: path_points_need_coordinate`); TCKDB then records the evidence gaps for the
missing coordinate and points.

**The geometry of a point.** The projected-frequency job reads its structure from the constrained optimisation's
checkpoint, so the two logs must end at one geometry: when a point's frequency log and constrained optimisation log
differ in element sequence or in any pairwise distance by more than 1e-3 Angstrom the deposit is refused
(`mess_geometry_differs_from_log`, `point_differs_from_constrained_opt`). A point log must be the projected job (3N-7
frequencies, `Freq=Projected` on the step that printed them); an opt+freq log used as a point is refused
(`log_not_projected`). The minimum rule does not apply to a point: the constrained optimisation log's own, unprojected
frequency step has an imaginary mode along the frozen bond and is never read for frequencies, and the well and fragment
rule (`mess_imaginary_frequency`) covers the well and fragment logs only. An imaginary value among a point's projected
frequencies is sent as the log prints it, negative, and `freq_n_imag` is the count of negative values the log states:
a path point is not a minimum, and TCKDB 0.231.0 and later take a `freq` on a constrained conformer as exempt from the
species-minimum imaginary-mode rule (it stores the modes as deposited). **This needs a TCKDB server at 0.231.0 or
later**: an older server refuses such a `freq` under the minimum rule (`n_imag_contradicts_minimum` at or above its
30 cm-1 soft-mode tolerance, `minimum_imaginary_modes_below_tau` below it). The frequencies are compared with MESS's
as signed values, like any other: MESS's own `RRHO` reader accepts only positive values under `Frequencies[1/cm]`
(`Model::RRHO`, model.cc L25961 at the tag named in `mess_input`), so a MESS input that states a negative value is not one
MESS itself reads, and a positive MESS value is never taken as the magnitude of a negative one in the log (a sign the
two do not share is refused as `mess_frequencies_differ_from_log`). A minimum with an imaginary frequency stays refused:
only the well and the fragments are held to it.

**The `freq_on` edge.** The projected-frequency job's first step copies (`%oldchk=`) the checkpoint that the
constrained optimisation wrote (`%chk=`). The two names are compared by basename, a missing `.chk` extension
normalised, and the edge is sent when they agree. The evidence that the freq ran on the optimisation's structure is the
geometry match (1e-3 Angstrom, above); the checkpoint name only decides whether `depends_on` is stated. Where the names
differ or one is missing the edge is left out and `mess_path_point_freq_not_linked` is reported with the two basenames.

**What TCKDB will say.** One warning per point, `freq_list_incomplete_for_geometry` (8 modes where a 5-atom geometry
has at least 9): expected, since the frequencies are projected.

**The conformer groups (TCKDB 0.231.0 or later).** Each point is a conformer of the adduct whose primary calculation is a
constrained `opt` (it states `constraints`: the frozen bond). From tckdb-schemas 0.231.0 such a conformer defines no
basin and joins none: it sits alone in a conformer group of its own and is that group's representative, it is not the
adduct's representative geometry, and it earns no `conformer_basin_wide` warning. A `freq` on it is not judged against
the species-minimum imaginary-mode rule (`n_imag_contradicts_minimum` and the other kind findings); its imaginary count is
stored as deposited, and `hessian_method_refined` and the frequency-completeness findings are still raised. There is no
contract change; the adapter sends `constraints` exactly as before, and no longer refuses an imaginary projected
frequency of a point (see "The geometry of a point"). Two things remain. A server below 0.231.0 chains the 7 points of `variational_ch4` to the CH4 minimum as
one conformer group (RMSD matching, 0.5 Angstrom), makes the medoid, a stretched structure (`W1_point_3`), the adduct's
representative geometry and emits `conformer_basin_wide` for each member, so a variational deposit needs 0.231.0 or later.
And on 0.231.0 every path point's group still appears as an extra conformer in the adduct's conformer list (7 more for
`variational_ch4`); TCKDB knows, and listing them differently is a TCKDB follow-up. The adapter cannot leave the point
conformers out: a `freq` calculation's geometry must be a conformer geometry of its species with an `opt` primary, and
`opt_converged: false` is not stated by the logs, so it is not sent. Uploading waits for the depositor's own judgement on
that listing.

**Not sent in v1.** `reaction_path_scan` and the relaxed-scan log (`ch4_scan.log`: MESS does not use it, and the map has
no key for it) and the MESS log. The constrained optimisation logs are attached, as `output_log` of each point's `opt`
(posted after the bundle); no log is attached to the barrierless block, which takes only the MESS files and the
VaReCoF kinds. The files of a `variational_tst_scan` rate are the MESS input and output.

**Files.** Each is a `KineticsArtifactIn`, zstd framed, sent verbatim with its SHA-256, at most 16 (the builder refuses
more). A file is never changed. Each attached file is scanned for text that looks like an absolute path (a Unix path of two or
more directories, a Windows drive path or a network path), and the lines are named, not the text, in
`mess_file_contains_absolute_path`; the depositor can check the file before it is uploaded. The Gaussian logs are sent
verbatim too and are not scanned.

| Kind | File | When |
|---|---|---|
| `mess_input` | the MESS input | always |
| `mess_output` | the MESS `.out` | always |
| `vrc_flux` | the file `Core Rotd` names, with `mess_barrier_label` the barrier's name | `vrc_tst`, read by the flux reader first; when it is not on disk it is named in `mess_file_not_attached` (`not_on_disk`). A map `flux_file` whose name differs from the file MESS reads is refused. |
| `vrc_tst_input` | `tst.inp` | `vrc_tst`, when the map names it |
| `vrc_dividing_surfaces` | `divsur.inp` | the same |
| `vrc_structure_input` | `structure.inp` | the same |

Named by the deposit and not sent, each with `mess_file_not_attached` and a reason: `mc_flux.inp` (`no_kind`: TCKDB has
no kind for it), the MESS log (`no_kind`), a raw flux file and a sampling template (`no_reader`: TCKDB has kinds for
them but this package has no reader, and only a file it parses is attached), a Gaussian input deck (`no_reader`).

## The two interpretations

Both are marked in the payload and in the sidecar-shaped warnings. Both were approved by the repository owner. A third
is not added without asking.

### The adapter's rate fit

When the map states no fit, `a`, `n` and `reported_ea` are the adapter's modified Arrhenius fit of the MESS
high-pressure-limit table: least squares on ln k over every printed temperature, `t0 = 1 K`, Ea in kJ/mol. The fit needs
three points. It is refused (`mess_no_usable_rate`) when it deviates from a tabulated rate by more than 10%, and the
deposit must then state a fit. When it is sent, the kinetics `note` ends with a sentence that says the parameters were
made by the adapter, not stated by MESS or the depositor, and names the procedure, the temperatures (and any a `***` left out) and the largest
deviation; the `kinetics_fit_by_adapter` warning carries the temperatures used and left out, `t0_k` and the deviation.

### The reused single point

A molecule's log is an opt+freq job, and the rate's energy roles must point to `sp` calculations. The `sp` calculation
carries the log's last SCF energy and is not the result of a separate job: it is marked with
`parameters_json.tckdb_origin` (the core's `reused_result_origin`: `origin_kind: reused_result`, `reused_from`
`opt`, `independent_ess_job: false`, `producer: tckdb-mess`, and the reason in words). A single atom's `sp` is a real
job (the log is a single point), so it carries no marker.

## Findings

Every finding is a registered code in `docs/contract/MESS_WARNING_CODES.md` and goes into the sink in the sidecar shape
(`code`, `message`, `field`, `context` with `source: tckdb_mess_self_check`). The reader findings
(`varecof_keyword_not_read_by_multi`, `mess_keyword_not_read` and the others) and the deposit checks' findings are in the
sink too. A refusal is a `MessReadError` with its code and detail.
