"""The registry of codes the MESS adapter's readers emit.

Two registries, both :class:`tckdb_core.warning_codes.CodedEnum`:

* :class:`MessReadErrorCode`: the code of a :class:`~tckdb_mess.errors.MessReadError`. A reader
  raises one when a file is malformed, naming the file and the line; it never returns a partial
  read of such a file.
* :class:`MessWarning`: a finding a reader returns beside a successful read, in the sidecar
  shape (:class:`tckdb_core.adapter_warnings.AdapterWarning`). An unknown or unread keyword is
  kept raw and reported here.

``docs/contract/MESS_WARNING_CODES.md`` is generated from these registries and the core's:
``python tools/gen_warning_codes.py`` regenerates it, and a test fails when it is stale.
"""

from __future__ import annotations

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


DOC_RELATIVE_PATH = "docs/contract/MESS_WARNING_CODES.md"


def render_markdown() -> str:
    """``docs/contract/MESS_WARNING_CODES.md``, generated from the MESS and core registries."""
    lines = [
        "# MESS warning codes",
        "",
        "<!-- generated by `python tools/gen_warning_codes.py`; do not edit by hand -->",
        "",
        "The MESS adapter's readers (`tckdb_mess`) report two kinds of code. A `MessReadError` carries a code from",
        "`MessReadErrorCode` and names the file and the line: a malformed file is refused, never read in part. A",
        "successful read returns its findings in `warnings`, each in the sidecar's shape `{code, message, field,",
        "context}` with `context.source` set to `tckdb_mess_self_check`, with a code from `MessWarning`",
        "(`tckdb_mess/warning_codes.py`). The upload step is not built yet, so no sidecar is written by this version;",
        "the codes the shared upload code emits (`CoreWarning`, source `tckdb_core_self_check`) are listed last because",
        "every adapter inherits them.",
        "",
    ]
    for title, enum_cls in (("Read errors (`MessReadErrorCode`)", MessReadErrorCode),
                            ("Read findings (`MessWarning`)", MessWarning),
                            ("Shared upload code (`CoreWarning`)", CoreWarning)):
        lines += [f"## {title}", "", "| Code | Meaning |", "|------|---------|"]
        lines += [f"| `{code}` | {description} |" for code, description, _ in registry(enum_cls)]
        lines.append("")
    return "\n".join(lines)
