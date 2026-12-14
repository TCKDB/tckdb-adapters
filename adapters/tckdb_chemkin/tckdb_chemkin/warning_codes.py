"""The registry of warning codes the CHEMKIN adapter emits.

Each member is the code string plus a one-line description. A warning in
:attr:`tckdb_chemkin.payloads.BuiltPayloads.warnings` (and so in the CLI summary and the upload
report) is the text ``"[<code>] <message>"``, built by :func:`coded`, so a reader can tell the
condition from the prose and a test can fail on a code nothing emits.

This package does not depend on ``tckdb-adapters-core`` (it imports ``tckdb-client`` and
``tckdb-schemas`` only), so the small :class:`CodedEnum` base is written out here, the same pattern
as ``tckdb_core.warning_codes.CodedEnum``, rather than imported. It has no sidecar and no shared
upload code, so there is no core registry to list beside it.

``docs/contract/CHEMKIN_WARNING_CODES.md`` is generated from this registry:
``python tools/gen_warning_codes.py`` regenerates it, and a test fails when it is stale.
"""

from __future__ import annotations

import enum
from collections.abc import Iterator


class CodedEnum(str, enum.Enum):
    """An enum whose members are warning-code strings with a one-line ``description``."""

    description: str

    def __new__(cls, code: str, description: str):
        member = str.__new__(cls, code)
        member._value_ = code
        member.description = description
        return member

    # ``str`` formatting, not ``Enum``'s: ``f"{member}"`` and ``str(member)`` are the code.
    __str__ = str.__str__
    __format__ = str.__format__


class ChemkinWarning(CodedEnum):
    """Codes emitted by the CHEMKIN adapter, grouped by where they arise."""

    # --- THERMO cards ---------------------------------------------------------------------
    THERMO_NOT_SENT_NOT_GAS_PHASE = (
        "thermo_not_sent_not_gas_phase",
        "A thermo card whose phase column is liquid, solid or another letter is not sent: TCKDB takes the "
        "thermodynamic target of a CHEMKIN NASA-7 record only when it is gas phase. The species keeps its "
        "kinetics, and the run report lists the card.",
    )
    THERMO_BLANK_PHASE_READ_AS_GAS = (
        "thermo_blank_phase_read_as_gas",
        "Thermo cards whose phase column is blank were read as gas phase and sent with the CHEMKIN-format "
        "equilibrium-ensemble target. One warning per import, naming how many cards.",
    )
    THERMO_COMMENT_CONTINUATION_SKIPPED = (
        "thermo_comment_continuation_skipped",
        "Lines of a THERMO section after a '!' comment, with no '!' of their own and not the shape of a card "
        "line, were read as continuations of the comment and skipped.",
    )
    THERMO_RULE_LINES_SKIPPED = (
        "thermo_rule_lines_skipped",
        "Lines of a THERMO section made only of the characters # - = * ~ _ were skipped where a card's first "
        "line belongs.",
    )

    # --- reactions ------------------------------------------------------------------------
    EXPLICIT_REVERSE_RATE_DROPPED = (
        "explicit_reverse_rate_dropped",
        "A reaction's explicit REV/ reverse-rate parameters are dropped, because TCKDB has no reverse-linkage "
        "field; the kinetics record states no reversible flag for that rate.",
    )
    UNSUPPORTED_AUX_SKIPPED = (
        "unsupported_aux_skipped",
        "An auxiliary line of a reaction that the adapter does not support is skipped.",
    )
    DUPLICATE_GROUP_NOT_SENT = (
        "duplicate_group_not_sent",
        "A DUPLICATE group that does not fit into one kinetics record is not sent, and none of its members is: "
        "fall-off and Chebyshev duplicates, groups of mixed rate forms (a PLOG member beside an Arrhenius one), and "
        "Arrhenius or PLOG members that disagree on the third-body context or on how the reaction is written or one of "
        "which carries an auxiliary line the record cannot hold (REV/, FORD/, RORD/), and any group whose reaction is "
        "also written without DUPLICATE. A group of Arrhenius members is one multi_arrhenius record and a group of "
        "PLOG members one multi_plog record, so neither is skipped for its rate form. "
        "The unmarked repeats of the reaction are left out with the group. TCKDB never sums separate kinetics "
        "records, so a member sent alone would read as the whole rate. "
        "The rest of the mechanism is sent.",
    )
    DUPLICATE_MARKER_WITHOUT_PARTNER = (
        "duplicate_marker_without_partner",
        "A DUPLICATE-marked reaction has no other DUPLICATE-marked reaction that is the same reaction as written "
        "(a stoichiometric multiple is another reaction); it is imported as written, as a whole rate.",
    )
    UNDECLARED_REPEAT = (
        "undeclared_repeat",
        "A reaction is written more than once and not every repeat carries DUPLICATE (Cantera refuses such a "
        "model); its lines are imported as written, except lines left out with a skipped DUPLICATE group "
        "(duplicate_group_not_sent), which the message names.",
    )

    KINETICS_NOT_SENT_A_NOT_POSITIVE = (
        "kinetics_not_sent_a_not_positive",
        "A kinetics record is not sent because TCKDB would refuse it: a lone Arrhenius expression (a plain, third-body "
        "or modified rate, a fall-off limit, a PLOG pressure with one entry, in a multi_plog record the one entry of a "
        "term at a pressure) needs a finite A above zero (422 "
        "kinetics_arrhenius_a_not_positive, judged here through tckdb-schemas' kinetics_sum_refusal, which calls its "
        "arrhenius_a_refusal). A zero or "
        "negative A is a failed fit or a unit or sign slip, never a rate constant. The rest of the mechanism is sent. "
        "The message carries the server's code and context.",
    )
    KINETICS_NOT_SENT_SUM_NOT_POSITIVE = (
        "kinetics_not_sent_sum_not_positive",
        "A kinetics record is not sent because TCKDB would refuse its sum of Arrhenius terms (a multi-Arrhenius set, the "
        "entries of one PLOG pressure, or those of one pressure of one term of a multi_plog record), or the total of the "
        "terms of a multi_plog record: the sum is not finite and above zero at a temperature it is judged at, or the "
        "total is not finite at a fitted pressure (422 "
        "kinetics_arrhenius_sum_not_positive, judged here with tckdb-schemas' kinetics_sum_refusal). A CHEMKIN rate "
        "states no temperature range, so the sum is judged on 300 to 3000 K; a sum that is not above zero anywhere in "
        "that window is refused, and one that fails only part of it is sent with a warning. The rest of the mechanism is "
        "sent. The message carries the server's code and context.",
    )
    KINETICS_NOT_SENT_SUM_UNITS_DIFFER = (
        "kinetics_not_sent_sum_units_differ",
        "A kinetics record is not sent because the terms of one sum state different units of A, or, in a multi_plog "
        "record, the entries of its terms do (422 kinetics_arrhenius_sum_units_differ, judged here with tckdb-schemas' "
        "kinetics_sum_refusal); a term with no "
        "unit takes the record's, and a number of a known unit cannot be summed with one of an unknown unit. The rest of "
        "the mechanism is sent. The message carries the server's code and context.",
    )
    KINETICS_SUM_NOT_POSITIVE_IN_WINDOW = (
        "kinetics_sum_not_positive_in_window",
        "A kinetics record is sent, and TCKDB will store it with the warning kinetics_arrhenius_sum_not_positive_in_window: "
        "its sum of Arrhenius terms, judged on 300 to 3000 K because a CHEMKIN rate states no temperature range, is not "
        "above zero over part of that window. The message carries the window and the temperature intervals.",
    )
    KINETICS_SUM_NEAR_CANCELLATION = (
        "kinetics_sum_near_cancellation",
        "A kinetics record is sent, and TCKDB will store it with the warning kinetics_arrhenius_sum_near_cancellation: "
        "its sum of Arrhenius terms falls below a thousandth of its positive terms at a temperature it is judged at, so "
        "the rate is a small difference of large terms. The message carries the temperature and the ratio.",
    )

    KINETICS_NOT_SENT_SERVER_RULE = (
        "kinetics_not_sent_server_rule",
        "A kinetics record is not sent because tckdb-schemas' Arrhenius rules refuse it with a code this adapter has no "
        "code of its own for (a later tckdb-schemas release may add one). The message carries the server's code and "
        "context. The rest of the mechanism is sent.",
    )
    KINETICS_SERVER_WARNING = (
        "kinetics_server_warning",
        "A kinetics record is sent, and tckdb-schemas' Arrhenius rules say TCKDB will store it with a warning whose code "
        "this adapter has no code of its own for (a later tckdb-schemas release may add one). The message carries the "
        "server's code and context.",
    )

    # --- species --------------------------------------------------------------------------
    SPECIES_STORED_AS_ONE = (
        "species_stored_as_one",
        "Two or more CHEMKIN names resolve to one TCKDB species (same identity key, charge and multiplicity); "
        "each is sent with its own drawing.",
    )


def coded(code: ChemkinWarning, message: str) -> str:
    """The text of a warning: ``"[<code>] <message>"``.

    :raises TypeError: ``code`` is not a :class:`ChemkinWarning` member (a bare string would escape the registry).
    """
    if not isinstance(code, ChemkinWarning):
        raise TypeError(f"a warning code must be a ChemkinWarning member, not {code!r}")
    return f"[{code.value}] {message}"


def registry(*enums: type[CodedEnum]) -> Iterator[tuple[str, str, str]]:
    """``(code, description, member name)`` for every member of ``enums``, in definition order."""
    for enum_cls in enums:
        for member in enum_cls:
            yield member.value, member.description, member.name


# ---------------------------------------------------------------------------
# The generated document
# ---------------------------------------------------------------------------

DOC_RELATIVE_PATH = "docs/contract/CHEMKIN_WARNING_CODES.md"


def render_markdown() -> str:
    """``docs/contract/CHEMKIN_WARNING_CODES.md``, generated from the registry."""
    lines = [
        "# CHEMKIN warning codes",
        "",
        "<!-- generated by `python tools/gen_warning_codes.py`; do not edit by hand -->",
        "",
        "Every warning the CHEMKIN adapter reports is the text `[<code>] <message>`, in",
        "`BuiltPayloads.warnings`, in the `warnings` list of the CLI's JSON summary and (`WARN:`) in its text",
        "output, and in the upload report. The `code` is registered below",
        "(`tckdb_chemkin/warning_codes.py`, `ChemkinWarning`). The adapter writes no sidecar and does not use",
        "`tckdb-adapters-core`, so no core codes are listed here; the server's own warnings and refusals are",
        "reported by the upload, not by this registry.",
        "",
        "| Code | Meaning |",
        "|------|---------|",
    ]
    lines += [f"| `{code}` | {description} |" for code, description, _ in registry(ChemkinWarning)]
    lines.append("")
    return "\n".join(lines)
