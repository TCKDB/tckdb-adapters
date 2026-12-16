"""The registry of codes the MESS adapter's readers emit.

Two registries, both :class:`tckdb_core.warning_codes.CodedEnum`:

* :class:`MessReadErrorCode`: the code of a :class:`~tckdb_mess.errors.MessReadError`, and of a refusal the
  deposit checks return (:class:`tckdb_mess.checks.Refusal`). A reader raises one when a file is malformed,
  naming the file and the line; it never returns a partial read of such a file. A check refuses a deposit
  whose map, MESS files and ESS logs do not agree.
* :class:`MessWarning`: a finding a reader or a check returns beside a successful result, in the sidecar
  shape (:class:`tckdb_core.adapter_warnings.AdapterWarning`). An unknown or unread keyword is
  kept raw and reported here.

The checks read Gaussian logs through the core's reader, so a refusal for an unusable log carries the core's
own :class:`tckdb_core.ess_logs.EssLogReadCode` as ``context.reader_code``; the page lists those codes after
the core's.

``docs/contract/MESS_WARNING_CODES.md`` is generated from these registries and the core's:
``python tools/gen_warning_codes.py`` regenerates it, and a test fails when it is stale.
"""

from __future__ import annotations

from tckdb_core.ess_logs import EssLogReadCode
from tckdb_core.warning_codes import CodedEnum, CoreWarning, registry

__all__ = ["CodedEnum", "MessReadErrorCode", "MessWarning", "DOC_RELATIVE_PATH", "render_markdown"]


class MessReadErrorCode(CodedEnum):
    """Why a reader refused a file."""

    FILE_UNREADABLE = (
        "mess_file_unreadable",
        "The file cannot be read: it does not exist, is not a file, or is not UTF-8 text.",
    )
    INPUT_SYNTAX = (
        "mess_input_syntax",
        "A line of a MESS input cannot be read where it stands: a first token that is not a keyword, a stray data "
        "line, text after a count, a count that the data lines after it do not match, a keyword given twice in one "
        "block, or a keyword that carries the wrong number of values.",
    )
    INPUT_VALUE_INVALID = (
        "mess_input_value_invalid",
        "A value in a MESS input is not a finite number, or is out of the range MESS accepts for that keyword "
        "(for example a SymmetryFactor that is not positive).",
    )
    INPUT_BLOCK_NOT_CLOSED = (
        "mess_input_block_not_closed",
        "A MESS input ends inside a block: a block keyword (Model, Well, Bimolecular, RRHO, Core, ...) has no "
        "matching End.",
    )
    INPUT_STRUCTURE_INVALID = (
        "mess_input_structure_invalid",
        "A MESS input breaks a structural rule MESS itself enforces: no Model block, a Well without a Species, a "
        "Bimolecular without exactly two Fragment blocks or without a GroundEnergy, a Barrier line that does not name "
        "a barrier, a well and a bimolecular, or a name used twice.",
    )
    INPUT_CONSTRUCT_NOT_SUPPORTED = (
        "mess_input_construct_not_supported",
        "A MESS input uses a construct that opens a block or changes the model and that this reader does not "
        "read (hindered Rotor, Tunneling, Union, Read, Escape, a Core other than RigidRotor, Rotd and "
        "PhaseSpaceTheory such as MultiRotor, or a misspelled Core kind). The file is refused rather than read in part.",
    )
    INPUT_TEXT_AFTER_MODEL_END = (
        "mess_input_text_after_model_end",
        "A MESS input has text other than a bare End after the End that closes Model. MESS stops reading there "
        "and ignores it, so the text did not affect the run; this reader refuses the file instead of reading it in "
        "part without saying so. A lone extra End is common and is counted in `trailing_end_count`.",
    )
    OUTPUT_MALFORMED = (
        "mess_output_malformed",
        "A MESS output file is not the layout MESS writes: no rate-units line, a table whose header and rows "
        "disagree, a cell that is neither a number nor `***`, or a table title that does not parse.",
    )
    OUTPUT_DUPLICATE_CONDITIONS = (
        "mess_output_duplicate_conditions",
        "Two Species-Species tables of a MESS output have the same printed temperature and pressure. MESS prints "
        "OutPrecision significant digits (3 by default), so distinct conditions such as 1000 K and 1004 K can print "
        "alike and the tables cannot be told apart. Pass the run's MESS input to map them by order.",
    )
    OUTPUT_CONDITIONS_MISMATCH = (
        "mess_output_conditions_mismatch",
        "A table of a MESS output prints a temperature or pressure that does not round to the number at the same "
        "position of the MESS input's TemperatureList or PressureList, so the output and the input are not of the "
        "same run.",
    )
    TST_INPUT_MALFORMED = (
        "varecof_tst_input_malformed",
        "A VaReCoF tst.inp line cannot be read as multi reads it: a value that is not a number, a grid with the "
        "wrong number of fields, an unknown unit string, a keyword given twice, or `face` and `face_symm` of "
        "different lengths.",
    )
    DIVSUR_INPUT_MALFORMED = (
        "varecof_divsur_input_malformed",
        "A VaReCoF divsur.inp does not follow the grammar of the program's surf_init: an unknown keyword, a "
        "PivotPoints block not followed by Frame, a wrong number of pivot coordinates or distances, a cycle that "
        "does not read, a Conditions count above zero (not read here), or text after the last EndSurface.",
    )
    MC_FLUX_INPUT_MALFORMED = (
        "varecof_mc_flux_input_malformed",
        "A VaReCoF mc_flux.inp line cannot be read as mc_flux reads it: a keyword it does not know (the program stops "
        "on one), a keyword given twice, a wrong number of values, or a value that is not a number.",
    )
    FACE_SELECTION_INCONSISTENT = (
        "varecof_face_selection_inconsistent",
        "mc_flux.inp selects a face (a position among the flux file's face blocks) that tst.inp did not sample, so "
        "the number of facets the flux file covers cannot be stated.",
    )
    FLUX_FILE_MALFORMED = (
        "mess_flux_file_malformed",
        "A flux file (the file a MESS `Core Rotd` names) has a line that is not two numbers, or has no line at all.",
    )
    BARRIER_NOT_FOUND = (
        "mess_barrier_not_found",
        "A barrier name was asked for that the MESS input does not define.",
    )
    STRUCTURE_INPUT_MALFORMED = (
        "varecof_structure_input_malformed",
        "A VaReCoF structure.inp does not follow the layout the sampler reads: a block that is not Nonlinear, Linear "
        "or Monoatomic, an atom count that the lines after it do not match, an atom line that is not "
        "`symbol mass x y z`, a block with no End, or text outside a block.",
    )
    DEPOSIT_SYNTAX = (
        "mess_deposit_syntax",
        "A deposit map is not YAML this reader accepts: the text does not parse, a key is given twice in one "
        "mapping, the top level is not a mapping, or a value is of the wrong kind (a list where a mapping goes).",
    )
    DEPOSIT_KEY_UNKNOWN = (
        "mess_deposit_key_unknown",
        "A deposit map has a key this reader does not know, at the top level or inside one of its blocks. It is "
        "refused, not ignored, so that a misspelled key cannot silently drop a statement.",
    )
    DEPOSIT_KEY_MISSING = (
        "mess_deposit_key_missing",
        "A deposit map lacks a key that is required: `mess_input`, `mess_output` or `species` at the top level, "
        "or a required key of a rate fit, a level or a path point list.",
    )
    DEPOSIT_VALUE_INVALID = (
        "mess_deposit_value_invalid",
        "A value in a deposit map is out of range or of the wrong type: a path that is not text, a number that is "
        "not finite or not positive where it must be, a method name that is not one of the five, a prefactor "
        "source TCKDB does not list, a species name YAML read as a boolean or a number (quote it), or, when the "
        "bundle is built, a stated rate fit that cannot be sent whole (a unit TCKDB has no name for, a value the "
        "contract refuses, or a prefactor unit of another molecularity than the MESS rate: `per_s` against a bimolecular "
        "rate, or the reverse; per-mole and per-molecule bimolecular units are both accepted), "
        "a file or block TCKDB's contract refuses (an extension no file kind takes, a block its model refuses) or a "
        "`TSTLevel` printed in the MESS log that is not one of EJ, E, T and J=0.",
    )
    DEPOSIT_SPECIES_INVALID = (
        "mess_deposit_species_invalid",
        "A species entry of a deposit map is not usable: it states neither `smiles` with `log` nor `same_as`, "
        "mixes `same_as` with `smiles` or `log`, or its `same_as` names an entry that is missing, is itself a "
        "`same_as` or is the entry itself.",
    )
    DEPOSIT_METHOD_CONTRADICTS = (
        "mess_deposit_method_contradicts",
        "A deposit map gives a method block that contradicts its `method` (a `vrc_tst` block with `method: "
        "phase_space_theory`, any block with `capture` or `inverse_laplace_transform`), or gives two method blocks.",
    )
    SPECIES_NOT_MAPPED = (
        "mess_species_not_mapped",
        "The deposit map and the MESS input do not line up: the well, a fragment of the barrier's bimolecular "
        "product or a path point of the barrier has no entry in the map, or the map names a species or a path "
        "point that is not one of the barrier's. `context.reason` says which.",
    )
    LOG_NOT_USABLE = (
        "ess_log_not_usable",
        "An ESS log the map names cannot be used: it cannot be read, is not a Gaussian log (the only reader in "
        "this version), has a job step with no normal termination, runs its steps at different levels, or has no "
        "geometry. `context.reader_code` is the core reader's own code (`EssLogReadCode`). When the bundle is "
        "built, a log that states no charge or multiplicity, no single level of theory (a route without exactly one "
        "method/basis token, an ONIOM route), or no optimisation step or no frequencies for a species of more than "
        "one atom, or states a dispersion correction or a solvent model in its route (not read into a level of theory "
        "in this version), is refused the same way; the detail names the reason.",
    )
    LOG_ENERGY_NOT_USABLE = (
        "mess_log_energy_not_usable",
        "A species' log states no usable electronic energy: the last step printed a correlation energy line "
        "(a double hybrid or a correlated method), is an ONIOM job, or printed no SCF Done line, so the "
        "reader gives no total electronic energy and the species has no energy to reuse as a single point.",
    )
    GEOMETRY_DIFFERS = (
        "mess_geometry_differs_from_log",
        "A geometry in the MESS input (a species, a PST FragmentGeometry or a path point) differs from the final "
        "geometry of the species' log: the element sequence differs, or a pairwise distance differs by more than "
        "1e-3 Angstrom. Atom order is not searched.",
    )
    FREQUENCIES_DIFFER = (
        "mess_frequencies_differ_from_log",
        "The frequencies in the MESS input differ from the log's: the counts differ, or the sorted values differ "
        "by more than 0.01 cm-1 and are not the log's values times one common factor. A path point whose log "
        "prints 3N-6 values where MESS has 3N-7, or whose frequency step has a route with no Freq=Projected, is a log "
        "that was not projected (`context.reason` is `log_not_projected`). A common factor needs three or more values "
        "and lies between 0.8 and 1.1 (`scale_factor_implausible`).",
    )
    IMAGINARY_FREQUENCY = (
        "mess_imaginary_frequency",
        "A species (a well or a fragment) has an imaginary frequency in its log: it is not a minimum. TCKDB's "
        "soft-mode tolerance is not copied here. A path point is not a minimum and its constrained optimisation log "
        "(whose own, unprojected frequency step has an imaginary mode along the frozen coordinate) is not read for "
        "this; only an imaginary value among the projected frequencies of a point's frequency log is refused "
        "(`context.reason` is `path_point_imaginary_frequency`), because that calculation is filed on the adduct, a "
        "minimum, and the reaction coordinate is projected out of it. Every such value is refused whatever its size: "
        "a TCKDB server below 0.231.0 refused one at or above its soft-mode tolerance (`n_imag_contradicts_minimum`) "
        "and accepted a smaller one with `minimum_imaginary_modes_below_tau`, and from 0.231.0 it judges none on a "
        "calculation of a constrained conformer; that tolerance is not copied here.",
    )
    MODEL_INCONSISTENT = (
        "mess_model_inconsistent",
        "The MESS input, the deposit map and the logs do not describe one model: the barrier is not named and the "
        "input has several, the barrier does not join one well and one bimolecular product, the map's `method` "
        "contradicts the barrier's core, the barrier's Stoichiometry, the fragments and the well disagree in "
        "composition, a PST exponent is not an integer, a fragment states neither ZeroEnergy nor ElectronicEnergy, a path "
        "point is of another composition than the well, or the path coordinate or a constrained optimisation log "
        "contradicts the other. `context.reason` says which. When the bundle is built, a bimolecular that does not "
        "have two fragments, a flux file the map names that is not the one the barrier's `Core Rotd` reads, or a "
        "payload TCKDB's request-level rules would refuse (a geometry and a conformer that disagree) is refused "
        "the same way; the detail says which.",
    )
    NO_USABLE_RATE = (
        "mess_no_usable_rate",
        "The MESS output holds no rate to deposit: it does not belong to the input (conditions mismatch), has no "
        "high-pressure table for the barrier's bimolecular product and well, prints `***` at every temperature, or "
        "states its bimolecular rate in a unit other than cm^3/sec. When the bundle is built and the deposit states "
        "no rate fit, the adapter's own modified Arrhenius fit of the k-infinity table is refused when it cannot be "
        "made (fewer than three temperatures, temperatures too close together) or deviates from the table by more "
        "than 10 percent at any temperature.",
    )
    METHOD_NOT_SUPPORTED = (
        "barrierless_method_not_supported",
        "The barrierless method is not one this version deposits: `capture` and `inverse_laplace_transform` (no "
        "MESS file states their fields), or a barrier whose core is none of Rotd, PhaseSpaceTheory and "
        "Variational.",
    )
    SYMMETRY_NO_BIMOLECULAR_SIDE = (
        "mess_symmetry_no_bimolecular_side",
        "The symmetry inputs were asked for a barrier that has no bimolecular partner (a well-to-well barrier), so "
        "there are no fragments to read.",
    )


class MessWarning(CodedEnum):
    """Findings a reader returns beside a successful read."""

    KEYWORD_NOT_READ = (
        "mess_keyword_not_read",
        "A keyword in a MESS input is not interpreted by this reader, whether MESS knows it or not. It is kept raw "
        "(`extra_keywords`) with its values and its line, and nothing is guessed from it. A global or Model-level "
        "keyword that MESS itself defines is kept raw without this finding.",
    )
    OUTPUT_TEXT_NOT_READ = (
        "mess_output_text_not_read",
        "A line of a MESS output file is not part of any table this reader reads (an unknown section or an "
        "unexpected line). It is skipped and nothing is taken from it.",
    )
    OUTPUT_CONDITIONS_PRINTED = (
        "mess_output_conditions_printed",
        "A MESS input was given, but its TemperatureList and PressureList do not line up with the output's tables "
        "(different counts or a different pressure unit), so the output's temperatures and pressures are the "
        "rounded numbers MESS printed (OutPrecision significant digits, 3 by default) and not the input's exact ones.",
    )
    TST_KEYWORD_NOT_READ_BY_MULTI = (
        "varecof_keyword_not_read_by_multi",
        "A tst.inp keyword is not one the `multi` program reads (src/multi.cc skips unknown keywords silently), so "
        "its presence is no evidence it took effect. The context names the other VaReCoF programs whose source "
        "reads it, if any. Examples: `is_smp_out`, `flux_out_mode`, `ds_out_file`, `pot_file`.",
    )
    TST_GRID_STYLE_NOT_READ = (
        "varecof_grid_style_not_read",
        "A tst.inp grid is written in the new style (`@` or `*` progressions) that this reader does not decode. "
        "The line is kept raw and the grid is left unset.",
    )
    TST_FACE_NOT_STATED = (
        "varecof_face_not_stated",
        "tst.inp has no `face` keyword, so multi samples every face (each in its own block of flux.dat) and no "
        "weights apply. `facets_sampled` is left unset; it is not guessed as the total.",
    )
    DIVSUR_FACETS_TOTAL_AMBIGUOUS = (
        "varecof_facets_total_ambiguous",
        "divsur.inp holds several surface groups whose fragments' pivot-point counts give different face totals, so "
        "one `facets_total` for the file is left unset. Each group states its own.",
    )
    FACETS_SAMPLED_FROM_TST_ONLY = (
        "varecof_facets_sampled_from_tst_only",
        "facets_sampled was computed from tst.inp alone (the sum of face_symm over its sampled faces) because no "
        "mc_flux.inp was given. mc_flux sums only the faces of its own Face keyword, so the flux file may cover fewer "
        "faces than tst.inp sampled; the value is the one tst.inp states, not a statement of what the file covers.",
    )
    SYMMETRY_FACTOR_NOT_STATED = (
        "mess_symmetry_factor_not_stated",
        "A block the symmetry inputs read states no SymmetryFactor (the barrier's core, or a fragment's core or "
        "RRHO). MESS then uses its default of 1, but the file states nothing, so the value is left unset.",
    )
    FREQUENCIES_SCALED_FROM_LOG = (
        "mess_frequencies_scaled_from_log",
        "The frequencies in the MESS input are the log's times one factor other than 1 (the sorted values agree "
        "within 0.01 cm-1 after scaling). The factor is in `context.factor`. It is stated here, not applied.",
    )
    ZERO_ENERGY_DIFFERS_FROM_LOGS = (
        "mess_zero_energy_differs_from_logs",
        "A MESS ZeroEnergy, less the bimolecular's GroundEnergy and its fragments' grounds (an RRHO's ZeroEnergy, an "
        "Atom's lowest ElectronicLevels energy; the energy MESS gives the separated fragments), differs from the logs' electronic energy plus zero-point energy, relative to the "
        "fragments, by more than 0.05 kcal/mol. A path point's zero-point energy is half the sum of its projected "
        "frequencies.",
    )
    ZERO_ENERGY_NOT_CHECKED = (
        "mess_zero_energy_not_checked",
        "A ZeroEnergy was not compared with the logs, because a log states no electronic energy (a correlated or "
        "ONIOM log), a polyatomic log prints no zero-point correction, an energy unit is unknown, an input "
        "states no ZeroEnergy, or a fragment states an ElectronicEnergy and no ZeroEnergy (its ground is not "
        "recomputed; reason `fragment_electronic_energy`). `context.reason` says which.",
    )
    SYMMETRY_NUMBER_DIFFERS_FROM_LOG = (
        "mess_symmetry_number_differs_from_log",
        "A well's or fragment's SymmetryFactor in the MESS input differs from the `Rotational symmetry number` of "
        "its log. The two can legitimately differ (MESS may fold in optical isomers or the log may sit at a lower "
        "symmetry); the finding states both numbers and decides nothing.",
    )
    ELECTRONIC_DEGENERACY_DIFFERS_FROM_LOG = (
        "mess_electronic_degeneracy_differs_from_log",
        "The degeneracy of the lowest ElectronicLevels entry of a well, fragment or path point differs from the "
        "multiplicity its log states.",
    )
    IDENTICAL_FRAGMENTS_DISAGREE = (
        "mess_identical_fragments_disagree",
        "The deposit map and the MESS input disagree on which fragments of the bimolecular are identical: the "
        "map points two fragments at one species and log (`same_as`) while their MESS blocks differ, or the MESS "
        "blocks are equal in content while the map gives them different species or logs.",
    )
    STRUCTURE_GEOMETRY_DIFFERS_FROM_LOG = (
        "varecof_structure_geometry_differs_from_log",
        "A fragment geometry of the VaReCoF structure.inp differs from the log of the fragment at the same "
        "position (element sequence, or a pairwise distance by more than 1e-3 Angstrom), or structure.inp does "
        "not hold one block per fragment, so the sampled fragments are not the ones the logs describe.",
    )
    BARRIERLESS_FIELD_NOT_STATED = (
        "barrierless_field_not_stated",
        "A field of the barrierless block, or the request's `analysis_software_release` (the map states no "
        "`mess_version`), that no file or map entry states, so it is left out and, for the barrierless block, TCKDB "
        "records an evidence gap. `context.field` names it and `context.method` the barrierless method.",
    )

    KINETICS_FIT_BY_ADAPTER = (
        "kinetics_fit_by_adapter",
        "The deposit states no rate fit, so the rate's Arrhenius parameters are the adapter's own fit and an "
        "interpretation, not a statement of the depositor or of MESS: a modified Arrhenius expression fitted by "
        "least squares on ln k to the high-pressure-limit rate coefficients MESS prints at the input's temperatures "
        "(a temperature MESS prints `***` for is left out), with t0 1 K and Ea in kJ/mol, accepted only when no "
        "point deviates by more than 10 percent. The kinetics `note` ends with a sentence that says so; `context` "
        "holds the temperatures used and left out and the largest relative deviation.",
    )
    RATE_FIT_DEVIATES = (
        "mess_rate_fit_deviates",
        "The rate fit the deposit states differs from MESS's own high-pressure-limit rate coefficients by more than "
        "10 percent at one of the temperatures in the fit's range. The stated fit is sent as stated (the depositor's "
        "statement wins); `context` holds the largest relative deviation and the temperature it is at.",
    )
    RATE_FIT_NOT_COMPARED = (
        "mess_rate_fit_not_compared",
        "The rate fit the deposit states covers none of the temperatures MESS printed a high-pressure-limit rate for, "
        "so it could not be compared with the MESS table. It is sent as stated (the depositor's statement wins); "
        "`context` holds the fit's range and the table's temperatures.",
    )
    ANALYSIS_RELEASE_NOT_STATED = (
        "mess_analysis_release_not_stated",
        "The deposit map gives no `mess_version` and MESS writes its version nowhere, so the payload carries no "
        "`analysis_software_release`; TCKDB records the gap.",
    )
    IDENTICAL_FRAGMENTS_UNDECIDED = (
        "mess_identical_fragments_undecided",
        "Whether the two fragments of the bimolecular are identical is not stated, so `identical_fragments` is left "
        "out of the barrierless block, and the master-equation symmetry factor with it (TCKDB reads the factor against "
        "it). The map and the MESS input disagree (one species and log in the map against unequal blocks, or the "
        "reverse), or the map gives the fragments one SMILES and different logs. `context` says which; nothing is "
        "refused.",
    )
    FILE_CONTAINS_ABSOLUTE_PATH = (
        "mess_file_contains_absolute_path",
        "A file attached to the barrierless block holds text that looks like an absolute file path (a Unix path of "
        "two or more directories, or a Windows drive or network path). The file is sent verbatim, unchanged; the "
        "finding lets the depositor look before uploading. `context` holds the file and the line numbers, not the "
        "text.",
    )
    SYMMETRY_FACTOR_MISMATCH = (
        "barrierless_symmetry_factor_mismatch",
        "TCKDB's own judgement (`tckdb_schemas.barrierless_symmetry`) of the barrier's master-equation symmetry "
        "factor against the parts it is made of (the fragments' symmetry numbers, whether they are identical and, for "
        "VRC-TST, the facets): the stated factor is not the product of the parts. It is a warning in TCKDB too, "
        "never a refusal; the factor is sent as the MESS input states it. `context` is TCKDB's (`stated`, "
        "`product`, `product_over_kappa`, `tolerance`) and `context.tckdb_code` is its code.",
    )
    FILE_NOT_ATTACHED = (
        "mess_file_not_attached",
        "A file the deposit names is not sent with the rate. Only a file this adapter parses with a reader is "
        "attached, and each attached file is sent verbatim: `context.reason` is `no_reader` (a raw VaReCoF flux "
        "file, a sampling template or a Gaussian input deck: no reader), `no_kind` (a file TCKDB has no kind for, "
        "such as the mc_flux.inp and the MESS log, which are read but not stored) or `not_on_disk` (the flux file "
        "the MESS input names is not beside it). `context.file` is the file's name.",
    )
    BARRIERLESS_FIELD_LEFT_OUT = (
        "barrierless_field_left_out",
        "A fact of the barrierless block was left out although a file or the map states it, so that the rest is "
        "accepted by TCKDB: it belongs to another method, or the symmetry parts do not make a group TCKDB takes "
        "(a factor without its parts, one facet count without the other, more facets sampled than exist, identical "
        "fragments with unequal symmetry numbers). Only the fields that would make the group invalid are left out. "
        "`context.kind` is `field_not_for_method`, `symmetry_incomplete`, `symmetry_contradiction` or "
        "`path_points_need_coordinate` (a `variational_tst_scan` deposit whose map and constrained optimisation logs "
        "state no single bond the points are along: the path points cannot be given their coordinate, so no point "
        "calculation or link is sent), `context.fields` names what was left out and `context.kept` the symmetry "
        "fields that stay.",
    )
    PATH_POINT_FREQ_NOT_LINKED = (
        "mess_path_point_freq_not_linked",
        "The freq calculation of a path point is sent without a `freq_on` edge from the point's optimisation. The edge "
        "is declared only where the projected frequency log states it: its first job step copies (`%oldchk=`) the "
        "checkpoint that the constrained optimisation log wrote (`%chk=`), the two compared by basename with a missing "
        "`.chk` extension normalised. Here the two names differ or one is missing, so the calculation stands on the "
        "point's geometry alone (the geometry match is the evidence that it ran on the optimisation's structure; the "
        "name only decides whether the edge is stated). `context.ordinal` is the point and `context.old_checkpoint` "
        "and `context.checkpoint` are the two basenames the logs print.",
    )
    ENERGY_LEVEL_NOT_DECLARED = (
        "kinetics_energy_level_not_declared",
        "No `energy_level_of_theory` is declared on the kinetics block: TCKDB's rule for it (mirrored in the core) "
        "declares none when the energy calculations it links are not one level (a typed qualifier or a refinement "
        "of the method on one of them only), when the open-shell participants were computed with different spin "
        "references, when the rule would rest on its one-electron Hartree-Fock exemption (not used here) or when "
        "the levels cannot be decided. `context.reason` says which and `context.calculation_keys` names the "
        "calculations concerned.",
    )

DOC_RELATIVE_PATH = "docs/contract/MESS_WARNING_CODES.md"


def render_markdown() -> str:
    """``docs/contract/MESS_WARNING_CODES.md``, generated from the MESS and core registries."""
    lines = [
        "# MESS warning codes",
        "",
        "<!-- generated by `python tools/gen_warning_codes.py`; do not edit by hand -->",
        "",
        "The MESS adapter (`tckdb_mess`) reports two kinds of code. A `MessReadError` carries a code from",
        "`MessReadErrorCode` and names the file and the line: a malformed file or deposit map is refused, never read in",
        "part. The deposit checks (`tckdb_mess.checks`) return their refusals with a code from the same registry. A",
        "successful read or check returns its findings in `warnings`, each in the sidecar's shape `{code, message, field,",
        "context}` with `context.source` set to `tckdb_mess_self_check`, with a code from `MessWarning`",
        "(`tckdb_mess/warning_codes.py`). The bundle builder (`tckdb_mess.bundle`) returns them in a `WarningSink`; the uploader (`tckdb_mess.uploader`) writes them to the `warnings` of the sidecar, and a refused deposit's refusal sidecar (`<label>.refused.meta.json`) lists its refusals with their codes.",
        "The codes the shared upload code emits (`CoreWarning`, source `tckdb_core_self_check`) are listed next because",
        "every adapter inherits them. The checks read Gaussian logs through the core's reader, and a refusal for an",
        "unusable log carries the reader's own code (`EssLogReadCode`) as `context.reader_code`; those codes are listed",
        "last.",
        "",
    ]
    for title, enum_cls in (("Read errors (`MessReadErrorCode`)", MessReadErrorCode),
                            ("Read findings (`MessWarning`)", MessWarning),
                            ("Shared upload code (`CoreWarning`)", CoreWarning),
                            ("ESS log read codes (`EssLogReadCode`)", EssLogReadCode)):
        lines += [f"## {title}", "", "| Code | Meaning |", "|------|---------|"]
        lines += [f"| `{code}` | {description} |" for code, description, _ in registry(enum_cls)]
        lines.append("")
    return "\n".join(lines)
