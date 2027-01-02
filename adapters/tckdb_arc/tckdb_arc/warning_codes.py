"""The registry of warning codes the ARC adapter emits.

Each member is the ``code`` string a sidecar's ``warnings`` entry carries plus a one-line
description. The adapter emits them through :func:`tckdb_arc.self_check._self_check`, which
renders an ``AdapterWarning`` into the dict the sidecar has always held::

    {"code": ..., "message": ..., "field": ..., "context": {"source": "tckdb_arc_self_check", ...}}

Codes the shared upload code emits (every producer inherits them) are
:class:`tckdb_core.warning_codes.CoreWarning`. Codes that come from tckdb-schemas' shared
rules (for example the enthalpy-declaration refusals of
``tckdb_schemas.enthalpy_reference``) pass through the adapter unchanged and are owned
there, not here.

``docs/contract/WARNING_CODES.md`` is generated from this registry and the core's:
``python tools/gen_warning_codes.py`` regenerates it, and a test fails when it is stale.
"""

from __future__ import annotations

from tckdb_core.warning_codes import CodedEnum, CoreWarning, registry


class ArcWarning(CodedEnum):
    """Codes emitted by the ARC adapter, grouped by what they report."""

    # --- species and calculation levels -------------------------------------------------
    IRC_ENDPOINT_SPECIES_SKIPPED = (
        "irc_endpoint_species_skipped",
        "A species is an IRC endpoint of a transition state, not a stationary species of the run, so it is not uploaded.",
    )
    LEVEL_CONTRADICTED_BY_ROUTE = (
        "level_contradicted_by_route",
        "The observed route line names another method or basis than the stated level, so the calculation is omitted.",
    )
    COMPOSITE_GEOMETRY_LEVEL_NOT_STATED = (
        "composite_geometry_level_not_stated",
        "The geometry came from a composite job whose level is not stated, so the placeholder optimisation is not filed.",
    )
    PRIMARY_OPT_PLACEHOLDER_NO_OPT_JOB = (
        "primary_opt_placeholder_no_opt_job",
        "An sp or freq log is exported but no optimisation job, so the primary optimisation is a placeholder at the header level.",
    )
    LEVEL_QUALIFIERS_CONFLICTING = (
        "level_qualifiers_conflicting",
        "A typed level qualifier is left out of a calculation's level because the job's deck states two values for it or a negation contradicts it, the log's echo of the job states another value, a numeric threshold overrides the PNO preset, or the decks of an IRC pair disagree.",
    )
    LEVEL_QUALIFIERS_DECK_NOT_READ = (
        "level_qualifiers_deck_not_read",
        "A job's recorded deck was not read for typed level qualifiers because its shape does not match the job's program, it holds several jobs, or it is a Gaussian route with a ! comment; the calculation's level states none.",
    )
    LEVEL_QUALIFIERS_NOT_APPLICABLE = (
        "level_qualifiers_not_applicable",
        "A typed level qualifier the job's deck states is read and not stated on the calculation's level because the level's method cannot carry it: a PNO truncation (TightPNO, NormalPNO, LoosePNO) on a Hartree-Fock or density-functional level, where ORCA ignores it; the other qualifiers the deck states are kept.",
    )
    SPIN_TREATMENT_FROM_ARC_RULE = (
        "spin_treatment_from_arc_rule",
        "A calculation's level declares spin_treatment unrestricted by ARC's rule, not from a statement about that job: the species or transition state has multiplicity above 1, the job's recorded deck states no SCF reference (or ARC records no deck for the job: a rotor scan, a path search, the coarse optimisation, a pre-1.3 document) and scf_reference states none for it. For Gaussian, Q-Chem, ORCA, TeraChem and PySCF, ARC runs every job of a multiplicity above 1 unrestricted (is_species_restricted; UKS in PySCF), except at a force-field, composite or semi-empirical level, which gets none from this rule, and neither does a level whose method type is unknown; Molpro, CFOUR and any other program get no rule (spin_treatment_not_stated). The sidecar records the calculation. This is a documented exception to sending only what the source states; a singlet with no deck states none.",
    )
    SPIN_TREATMENT_CONFLICTING = (
        "spin_treatment_conflicting",
        "A calculation's level states no spin_treatment because its sources disagree: the job's deck states two SCF references (two $rem blocks, two route methods, a keyword and HFTyp, the decks of an IRC pair), or the deck states one and ARC's scf_reference for the job another.",
    )
    SPIN_TREATMENT_RESTRICTED_ON_OPEN_SHELL = (
        "spin_treatment_restricted_on_open_shell",
        "A calculation's level states no spin_treatment because the job's deck (an r-prefixed Gaussian method, ORCA RHF or RKS) or ARC's scf_reference states a restricted reference for a species of multiplicity above 1; restricted is never sent for an open shell. A deck that shows a restricted open-shell reference (Q-Chem UNRESTRICTED false, ORCA ROHF or ROKS, Gaussian RO, Molpro hf or rhf, CFOUR REF=ROHF) states restricted_open instead.",
    )
    SPIN_TREATMENT_NOT_STATED = (
        "spin_treatment_not_stated",
        "A calculation's level states no spin_treatment, and says why: either the job's deck is built on a multireference (CASSCF) reference (a Molpro mrci, mrci-f12, rs2, casscf, caspt2 or nevpt2, density-fitted or not), which is neither restricted, restricted open-shell nor unrestricted, or a Molpro ump2 after a restricted SCF card on an open shell, which the manual leaves ambiguous, or the species has multiplicity above 1, the job's deck states no SCF reference (or ARC records none: a pre-1.3 document) and the program is one ARC's multiplicity rule does not describe (Molpro, whose scf_reference only says that ARC chose the open-shell command; CFOUR; any program the adapter does not know). A singlet with no statement is not reported.",
    )
    MOLPRO_METHOD_DECLARED_AS_TAKEN = (
        "molpro_method_declared_as_taken",
        "A Molpro single point is sent with the method ARC's parser took the energy for (ccsd(t)-f12a, ccsd(t)-f12b, mrci+q or mrci-f12+q) rather than the method string ARC recorded. The reason in the message names the source: stated_by_output_yml (output.yml states the method in sp_energy_method_taken and it fits the recorded method), davidson_energy_found_in_the_log (output.yml states none, and the single-point energy it records equals the Davidson (relaxed reference) line of the attached log and not its plain MRCI line) or f12b_energy_taken_by_the_parser (output.yml states none, and ARC's parser ends on the F12b energy, which the adapter knows from ARC's source).",
    )
    MOLPRO_METHOD_NOT_CONFIRMED = (
        "molpro_method_not_confirmed",
        "A Molpro single point keeps the method string ARC recorded because the method of its energy could not be confirmed. For an mrci or mrci-f12 single point with no method stated in output.yml: no log is attached or it cannot be read, output.yml records no energy, or the recorded energy equals neither the Davidson nor the plain MRCI line of the log. For any Molpro single point: the method output.yml states in sp_energy_method_taken is not one the adapter knows, does not fit the recorded method, or is stated for a method the adapter declares no refinement of (the recorded method is kept); or, for a ccsd(t)-f12 single point in a schema 1.4 or later document, output.yml states no method for the energy (the key is null, missing from the record, or describes another energy, as for a screened conformer's single point), so the adapter does not infer one (TCKDB then takes the F12 convention from the basis). TCKDB checks the energy against the line the declared method names, so the record may be refused or flagged; the message names the calculation and the reason.",
    )
    LEVEL_METHOD_IS_COMPOUND = (
        "level_method_is_compound",
        "A level's method contains '//' (two levels of theory), so the level is not sent and the calculation is not built.",
    )
    OPT_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE = (
        "opt_level_adaptive_not_attributable",
        "Under adaptive levels the optimisation level cannot be attributed to this record, so the calculation is omitted.",
    )
    FREQ_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE = (
        "freq_level_adaptive_not_attributable",
        "Under adaptive levels the frequency level cannot be attributed to this record, so the calculation is omitted.",
    )
    SP_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE = (
        "sp_level_adaptive_not_attributable",
        "Under adaptive levels the single-point level cannot be attributed to this record, so the calculation is omitted.",
    )
    SCAN_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE = (
        "scan_level_adaptive_not_attributable",
        "Under adaptive levels the scan level cannot be attributed to this record, so the calculation is omitted.",
    )
    IRC_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE = (
        "irc_level_adaptive_not_attributable",
        "Under adaptive levels the IRC level cannot be attributed to this record, so the calculation is omitted.",
    )

    # --- conformers and geometry --------------------------------------------------------
    CONFORMER_NOT_ESS_OPTIMIZED = (
        "conformer_geometry_not_esss_optimized",
        "Screened conformers were not uploaded: their geometries were not optimised by an ESS at a stated level.",
    )
    CONFORMER_PROGRAM_NOT_STATED = (
        "conformer_program_not_stated",
        "Screened conformers were not uploaded: the level of their optimisation is stated but not the program.",
    )
    CONFORMER_LEVEL_NOT_STATED = (
        "conformer_level_not_stated",
        "Screened conformers were not uploaded: the level they were screened at is not stated.",
    )
    GEOMETRY_ISOTOPES_NOT_STATED = (
        "geometry_isotopes_not_stated",
        "A geometry of an isotopically substituted species (a conformer, Hessian, scan point or IRC point) was left out: no isotope list matches the species' own geometry.",
    )

    CALCULATION_INPUT_GEOMETRY_NOT_DECLARED = (
        "calculation_input_geometry_not_declared",
        "A freq or sp declared an input geometry other than its conformer's own, which TCKDB refuses, so the declaration was left out.",
    )

    # --- thermo: enthalpy declaration and standard state --------------------------------
    ENTHALPY_ATOM_CORRECTIONS_NOT_APPLIED = (
        "enthalpy_atom_corrections_not_applied",
        "The atom energy corrections were not applied to the enthalpies, so they are stripped from the thermo block.",
    )
    ENTHALPY_ATOM_CORRECTIONS_LEVEL_MISMATCH = (
        "enthalpy_atom_corrections_level_mismatch",
        "The atom energies applied were from another level than the energy level, so the enthalpies are stripped.",
    )
    ENTHALPY_ATOM_CORRECTIONS_LEVEL_UNVERIFIABLE = (
        "enthalpy_atom_corrections_level_unverifiable",
        "The level the atom energies were applied at cannot be checked against the energy level, so the enthalpies are stripped.",
    )
    ENTHALPY_NOT_FINITE = (
        "enthalpy_not_finite",
        "An enthalpy value is not a finite number, so the enthalpy content of the thermo block is stripped.",
    )
    ENTHALPY_NOT_FORMATION_MAGNITUDE = (
        "enthalpy_not_formation_magnitude",
        "An enthalpy is too large to be a formation enthalpy (it looks like a raw absolute energy), so it is stripped.",
    )
    ENTHALPY_FORMATION_UNVERIFIABLE_LIGHT_SPECIES = (
        "enthalpy_formation_unverifiable_light_species",
        "A light species' raw energy is small enough to pass the magnitude guard, so its enthalpy cannot be verified without the flag.",
    )
    ENTHALPY_ADAPTIVE_LEVELS_UNVERIFIABLE = (
        "enthalpy_adaptive_levels_unverifiable",
        "Under adaptive levels the energy level behind the enthalpies cannot be verified, so they are stripped.",
    )
    THERMO_REFERENCE_PRESSURE_NOT_STATED = (
        "thermo_reference_pressure_not_stated",
        "The standard-state pressure of the entropies is not recorded or unusable, so reference_pressure_bar is omitted, never defaulted.",
    )

    # --- thermo: target ------------------------------------------------------------------
    THERMO_TARGET_DECLARED = (
        "thermo_target_declared",
        "A thermo record's thermodynamic_target is TCKDB's own rule (thermo_target_from_structure) applied to the species' SMILES and the rotor facts output.yml states; the sidecar entry names the kind, TCKDB's branch, the source (producer_facts or structure) and the facts passed, or why none were. When the source is structure the thermo note says so. For output before 1.3 a torsion treatment label is read as Arkane's use only when a freq Hessian was found, and when it decides the target the sidecar and the thermo note say it was read as an interpretation.",
    )
    THERMO_TARGET_NOT_DECIDABLE = (
        "thermo_target_not_decidable",
        "The adapter cannot ask TCKDB's rule for a species' thermodynamic_target, and the cause decides what is sent. When the SMILES is missing or RDKit cannot read it, the thermo block is sent without thermodynamic_target (no default, no note), so TCKDB records thermo_target_not_stated and holds the record back from approval. When the rotor counts or Arkane use statements output.yml makes contradict each other (a rotor treatment beside arkane_rotors_applied 0 or an rrho arkane_treatment, partly null scan counts, more used rotors than succeeded scans, a delocalised count above identified), the species is not uploaded.",
    )

    # --- kinetics energy level ----------------------------------------------------------
    KINETICS_ENERGY_LEVEL_SPIN_MIXED = (
        "kinetics_energy_level_spin_mixed",
        "The open-shell participants' energies were computed with different spin treatments (unrestricted and restricted-open), which TCKDB refuses for a declared kinetics level, so none is declared.",
    )

    KINETICS_ENERGY_LEVEL_QUALIFIERS_DIFFER = (
        "kinetics_energy_level_qualifiers_differ",
        "The participants' energy levels differ only in a typed level qualifier (pno_truncation, ri_approximation, relativistic_hamiltonian or core_treatment) that their job decks state on some and not on others, which TCKDB resolves as different levels, so none is declared.",
    )

    KINETICS_ENERGY_LEVEL_REFINEMENT_DIFFERS = (
        "kinetics_energy_level_refinement_differs",
        "The participants' energy levels differ only in the method's refinement (for example mrci+q beside mrci, where one single point's log shows the Davidson energy and another's the plain MRCI energy), which TCKDB resolves as different levels, so none is declared.",
    )

    KINETICS_DECLARATIONS_INTERPRETED = (
        "kinetics_declarations_interpreted",
        "The kinetics direction (forward), pressure dependence (high-pressure limit) and, when sent, phase (gas) and the determination (one complete determination of the whole reaction) are the adapter's interpretation of ARC's Arkane kinetics run and are not fields of output.yml.",
    )

    KINETICS_REVERSIBLE_READ_FROM_ARKANE_OUTPUT = (
        "kinetics_reversible_read_from_arkane_output",
        "The kinetics record states reversible true because Arkane's kinetics output.py reports a reverse rate (the k_rev (TST+T) fit) for the reaction; the reverse rate itself is not uploaded.",
    )
    KINETICS_REVERSIBLE_NOT_STATED = (
        "kinetics_reversible_not_stated",
        "The kinetics record states no reversible: the fit does not carry ARC's Arkane tunneling stamp, the run's Arkane kinetics output.py was not found, it reports no reverse rate for the reaction, or output.yml states the reaction one-way.",
    )
    KINETICS_NOT_SENT_A_NOT_POSITIVE = (
        "kinetics_not_sent_a_not_positive",
        "The kinetics record is not sent because its pre-exponential factor A is zero, negative or not finite (NaN or infinite): TCKDB refuses a lone Arrhenius expression with A not above zero or not finite (422 kinetics_arrhenius_a_not_positive, checked here with tckdb-schemas' own arrhenius_a_refusal). A zero or negative A is a failed fit or a unit or sign slip, never a rate constant. The reaction's other records are sent as before. The context carries the server's code and its field, a, expression and reason.",
    )

    KINETICS_NOT_STATED = (
        "kinetics_not_stated",
        "A computed-reaction bundle is sent without a kinetics record because output.yml states no rate for the reaction: its kinetics is null or missing (absent), holds no A, n, Ea or temperature range (empty), or is not a record (unreadable). ARC writes no rate when a species or the transition state did not converge, when its rate step failed or when it discarded the rate it computed; arc.log says which. The rest of the reaction is sent as before and the upload is not blocked. Not reported when the adapter itself withheld the rate and reported that (kinetics_not_sent_a_not_positive, g4_energy_loader_shifted_label_gaussian16_a03), for a partial bundle, or when the run did not ask for rates: compute_rates false in restart.yml or, without a restart.yml, in input.yml. The context names the reaction, its TS and the case (kinetics_record).",
    )

    ONE_ELECTRON_HF_SUBSTITUTION = (
        "one_electron_hf_substitution",
        "A one-electron species' energy was computed at Hartree-Fock in the same basis and is accepted under the correlated level (the kinetics energy level, or the thermo atom-corrections level). Every correlation term vanishes for one electron, so HF with exact integrals equals the correlated energy in the same orbital basis; for an F12 level that HF energy lacks the F12 CABS singles correction, which is small (about 0.05 mEh for H in cc-pVTZ-F12). When the HF level states an ri_approximation, a density-fitting or chain-of-spheres approximation leaves a nonzero two-electron (self-interaction) energy for one electron, so the HF energy is not the exact one-electron energy (about 0.7 mEh for H with RIJCOSX in cc-pVTZ-F12), and the message says so. The HF level may also state no ri_approximation, aux_basis or cabs_basis where the correlated level states them (an energy computed with exact integrals); TCKDB accepts that one way only, and the message names what the HF level left out.",
    )

    # --- energy corrections -------------------------------------------------------------
    CORRECTION_TABLE_METHOD_SPLIT = (
        "correction_table_method_split",
        "An Arkane level string names a correction table, not a method; the scheme is sent with the table's stem as method.",
    )
    BAC_FREQUENCY_LEVEL_CONFLICT = (
        "bac_frequency_level_conflict",
        "A bond-additivity table's key and the stated frequency job disagree on the frequency level, so none is sent.",
    )
    ENERGY_CORRECTION_SCHEME_SOFTWARE_CONFLICT = (
        "energy_correction_scheme_software_conflict",
        "A correction table's Arkane key and the correction level name different software, so the scheme is omitted.",
    )
    ATOM_ENERGY_RECORD_NOT_DEPOSITED_AEC_YML = (
        "atom_energy_record_not_deposited_aec_yml",
        "The atom energies came from ARC's own AEC.yml and cannot be deposited as a database record, so the correction is omitted.",
    )
    BAC_CORRECTION_OMITTED_COMPONENTS_INCOMPLETE = (
        "bac_correction_omitted_components_incomplete",
        "A Petersson bac_total was not sent: its bond decomposition is missing or does not sum to the total.",
    )
    BAC_TYPE_NOT_STATED = (
        "bac_type_not_stated",
        "Bond corrections are applied but the header bac_type is not 'p' or 'm'; the scheme is taken from the record's corrections.",
    )

    # --- statmech and torsions ----------------------------------------------------------
    FREQ_SCALE_FACTOR_FITTED_FOR_OTHER_LEVEL = (
        "freq_scale_factor_fitted_for_other_level",
        "The run-wide frequency scale factor was fitted for another level than this record's frequencies.",
    )
    STATMECH_TREATMENT_NOT_STATED = (
        "statmech_treatment_not_stated",
        "The treatment Arkane applied to the rotors cannot be told from the output, so the statmech treatment is omitted.",
    )
    TORSION_SCAN_NOT_BUILT = (
        "torsion_scan_not_built",
        "A torsion's scan was exported but could not be built, so the torsion is kept without its source scan.",
    )
    TORSION_NOT_SENT = (
        "torsion_not_sent",
        "A torsion has no usable atom indices and the upload refuses a torsion without coordinates, so it is not sent.",
    )
    TORSION_WITHOUT_COORDINATES = (
        "torsion_without_coordinates",
        "A torsion is sent without dihedral coordinates because its atom indices are missing or unusable.",
    )
    REJECTED_TORSION_NOT_SENT = (
        "rejected_torsion_not_sent",
        "A rejected rotor has no usable atom indices, so it is not sent as a torsion.",
    )
    STATMECH_RECORD_NOT_READ = (
        "statmech_record_not_read",
        "ARC's statmech record for a species is not a mapping, so none of it is read: no symmetry, treatment, torsions or frequency list is sent from it.",
    )
    TS_STATMECH_NOT_SENT = (
        "ts_statmech_not_sent",
        "A transition state is sent without a statmech block because ARC recorded none, or none the adapter can send.",
    )

    # --- composite energies -------------------------------------------------------------
    G4_LOADER_SHIFTED_LABEL_GAUSSIAN16_A03 = (
        "g4_energy_loader_shifted_label_gaussian16_a03",
        "A G4-family composite run on Gaussian 16 A.03 has its 0 K label shifted by one entry, so its energies are withheld.",
    )

    # --- transition states: guesses, IRC, reaction coordinate ---------------------------
    TS_GUESS_LEVEL_NOT_STATED = (
        "ts_guess_level_not_stated",
        "A TS guess's path-search calculation was not uploaded: no level of theory is exported for it.",
    )
    TS_GUESS_SOFTWARE_NOT_STATED = (
        "ts_guess_software_not_stated",
        "A TS guess's path-search calculation was not uploaded: no program is exported for it.",
    )
    IRC_SOFTWARE_NOT_STATED = (
        "irc_software_not_stated",
        "The IRC calculation was not uploaded: no program is stated for its logs.",
    )
    IRC_LEVEL_NOT_STATED = (
        "irc_level_not_stated",
        "The IRC calculation was not uploaded: its level is not stated and cannot be attributed.",
    )
    IRC_LEVEL_ASSUMED_OPT_LEVEL = (
        "irc_level_assumed_opt_level",
        "The IRC level is not exported and is assumed equal to the optimisation level.",
    )
    IRC_DIRECTION_NOT_STATED = (
        "irc_direction_not_stated",
        "Some IRC points have no stated direction, so they are sent without one.",
    )
    TS_REACTION_COORDINATE_NOT_DESIGNATED = (
        "ts_reaction_coordinate_not_designated",
        "A transition state's reaction coordinate can be designated neither from the output nor by TCKDB's tau, so the record is refused.",
    )

    # --- transition states: validation evidence -----------------------------------------
    TS_IRC_EVIDENCE_WITHOUT_IRC_CALCULATION = (
        "ts_irc_evidence_without_irc_calculation",
        "An IRC verdict is stated but the upload has no IRC calculation to bind it to, so the evidence is not sent.",
    )
    TS_ENERGY_ORDERING_NOT_SENT = (
        "ts_energy_ordering_evidence_not_sent",
        "The energy_ordering evidence is not sent: a participant energy or calculation is missing, or the numbers contradict the verdict.",
    )
    TS_IMAGINARY_MODE_NOT_SENT = (
        "ts_imaginary_mode_evidence_not_sent",
        "The imaginary_mode evidence is not sent: its frequency calculation or designation is missing or contradicts the verdict.",
    )
    TS_NMD_FORCED_CONTRADICTS_INDEX = (
        "ts_nmd_forced_contradicts_reaction_coordinate_index",
        "A reaction-coordinate index is stated beside a forced normal-mode-displacement pass, so the index is not used.",
    )
    IRC_PARTICIPANT_MAPPING_NOT_SENT = (
        "ts_irc_participant_mapping_not_sent",
        "A stated IRC participant mapping cannot be sent as TCKDB participant mappings, so neither side is sent.",
    )

    # --- reactions ----------------------------------------------------------------------
    ATOM_MAP_TS_ORDER_NOT_STATED = (
        "reaction_atom_map_ts_order_not_stated",
        "A reactant-to-product atom map is stated but the TS atom order is not, so no atom_map is sent.",
    )
    REACTION_TS_ATOM_MAP_NOT_SENT = (
        "reaction_ts_atom_map_not_sent",
        "No atom_map was sent for a reaction's transition state; TCKDB will report reaction_atom_map_absent.",
    )
    REACTION_STOICHIOMETRY_NOT_STATED = (
        "reaction_stoichiometry_not_stated",
        "A reaction's collapsed (sorted, de-duplicated) participant labels are not atom-balanced and no stoichiometry is stated, so the reaction is not uploaded.",
    )
    REACTION_FAMILY_NOT_LISTED = (
        "reaction_family_not_listed",
        "The reaction family ARC states is not on TCKDB's list of reaction families and is close to none of them, so it is sent with reaction_family_not_listed true and a source note.",
    )
    REACTION_FAMILY_NEAR_MATCH_OMITTED = (
        "reaction_family_near_match_omitted",
        "The reaction family ARC states is not on TCKDB's list of reaction families but is close to listed ones (TCKDB would refuse it as a near match), so no reaction_family, source note or not-listed flag is sent for it; the rest of the reaction is uploaded and the sidecar entry names the suggestions.",
    )
    REACTION_SPECIES_LABELS_CONTRADICTED = (
        "reaction_species_labels_contradicted",
        "The reaction's stated species labels contradict its reactant or product labels, so the reaction is not uploaded.",
    )

    # --- artifacts ----------------------------------------------------------------------
    TS_ARTIFACTS_NOT_UPLOADED = (
        "ts_artifacts_not_uploaded",
        "A standalone transition-state upload (`computed_ts` mode) deposits the TS calculations without output logs and cannot be given any afterwards: `/uploads/transition-states` has no artifact slot and returns no calculation refs, so a kinetics record that cites those calculations cannot reach the basis `calculations_with_outputs` (it stays reference tier). The TS entry itself is not a product record. `computed_reaction` mode uploads the TS with its logs and the kinetics. Emitted while `artifacts.upload` is on, which is the default.",
    )
    CALCULATION_ARC_RELEASE_NOT_STATED = (
        "calculation_arc_release_not_stated",
        "ARC does not state which ARC ran some calculations' jobs (an `output.yml` without `job_arc_releases`, a null entry in it, or the directions of an IRC run by different ARCs), so those calculations carry no `workflow_tool_release`. The bundle's own `workflow_tool_release` is the ARC that wrote `output.yml` and is not used for them.",
    )
    REQUIRED_ROLE_LOG_NOT_RECORDED = (
        "required_role_log_not_recorded",
        "A calculation that the thermo, statmech or kinetics block of a bundle cites for an energy or frequency role (`sp`, `composite`, `freq`, `ts_energy`, `reactant_energy`, `product_energy`) has no output log recorded by ARC (for example a reused single point, `sp_log: null`), so none is sent and the record is reference tier at TCKDB (left out of default reads, not approvable). Nothing is attached that ARC did not record for that calculation.",
    )
    NATIVE_PROGRAM_LOG_NOT_RECORDED = (
        "native_program_log_not_recorded",
        "A calculation whose log ARC recorded as the `output.yml` it handed the job's results over in (PySCF, ASE, TorchANI; a `.yml` or `.yaml` file) has no native program log to send as its `output_log`: output.yml 1.4 states a null or missing `ess_native_logs` entry (or a null `conformer_ess_native_log` entry of a PySCF conformer) for it, the document is older than 1.4 and records none, or the native log ARC names is not beside this stage's `output.yml` (the coarse stage of an optimization takes none of the fine stage's). It is deposited as it is. The `output.yml` goes up as an `ancillary` artifact, never as the `output_log` (TCKDB's `output_log` kind takes `.log`, `.out` and `.orca` names only, nothing ancillary is parsed, and the energies in that file are kJ/mol); nothing is sent to say that no log was produced. A record that cites the calculation for an energy or frequency role has no `output_log` for it and is reference tier at TCKDB (left out of default reads, not approvable). The context names the `program` the calculation is sent as (`yaml` for a job a document before 1.4 records). Emitted while `artifacts.upload` is on and `output_log` is among the kinds.",
    )


#: The adaptive-level code by calculation kind (``opt``, ``freq``, ``sp``, ``scan``, ``irc``).
ADAPTIVE_LEVEL_NOT_ATTRIBUTABLE = {
    "opt": ArcWarning.OPT_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE.value,
    "freq": ArcWarning.FREQ_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE.value,
    "sp": ArcWarning.SP_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE.value,
    "scan": ArcWarning.SCAN_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE.value,
    "irc": ArcWarning.IRC_LEVEL_ADAPTIVE_NOT_ATTRIBUTABLE.value,
}


# ---------------------------------------------------------------------------
# docs/contract/WARNING_CODES.md
# ---------------------------------------------------------------------------

DOC_RELATIVE_PATH = "docs/contract/WARNING_CODES.md"


def render_markdown() -> str:
    """``docs/contract/WARNING_CODES.md``, generated from the core and ARC registries."""
    lines = [
        "# Warning codes",
        "",
        "<!-- generated by `python tools/gen_warning_codes.py`; do not edit by hand -->",
        "",
        "Every self-check finding the ARC adapter writes to a sidecar's `warnings` list has the",
        "server's shape, `{code, message, field, context}`, with `context.source` set to",
        "`tckdb_arc_self_check`. The `code` is registered below: the ARC adapter's own codes",
        "(`tckdb_arc/warning_codes.py`, `ArcWarning`) and the codes the shared upload code emits",
        "(`tckdb_core/warning_codes.py`, `CoreWarning`). The shared code writes six of its codes to a",
        "sidecar (`payload_failed_local_validation`, `payload_local_validation_unavailable`,",
        "`artifact_file_missing`, `artifact_over_size_cap`, `artifact_not_attached`, `upload_idempotency_conflict`); they carry the `source`",
        "`tckdb_core_self_check`, whichever adapter runs the upload, and the three artifact codes also go",
        "to a log line. `calculation_ref_not_returned` is not written to a sidecar: it goes to a log line and to the",
        "`skip_reason` of each skipped artifact outcome.",
        "",
        "The adapter is not the only emitter of warnings: the thermo enthalpy guard also passes",
        "through the refusal codes of `tckdb_schemas.enthalpy_reference` (owned by tckdb-schemas),",
        "and the sidecar carries the server's own warnings beside these.",
        "",
    ]
    for title, enum_cls in (("ARC adapter (`ArcWarning`)", ArcWarning),
                            ("Shared upload code (`CoreWarning`)", CoreWarning)):
        lines += [f"## {title}", "", "| Code | Meaning |", "|------|---------|"]
        lines += [f"| `{code}` | {description} |" for code, description, _ in registry(enum_cls)]
        lines.append("")
    return "\n".join(lines)
