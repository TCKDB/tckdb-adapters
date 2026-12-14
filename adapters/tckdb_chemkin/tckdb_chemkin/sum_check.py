"""Judge a built kinetics record the way TCKDB will, before it is sent.

TCKDB (0.210 to 0.214) refuses a lone Arrhenius expression whose A is not a finite number above zero
(422 ``kinetics_arrhenius_a_not_positive``) and judges every sum of Arrhenius terms (a ``multi_arrhenius`` set,
and the entries of one PLOG pressure) over the record's stated temperature range, or over 300 to 3000 K when it
states none: a sum that is not finite and above zero is refused (``kinetics_arrhenius_sum_not_positive``), terms of
one sum in different units are refused (``kinetics_arrhenius_sum_units_differ``), and a sum that is not above zero
over part of the window, or that nearly cancels, is stored with a warning. A ``multi_plog`` record adds one unit of A
across its terms and a finite total at each fitted pressure (``kinetics_arrhenius_sum_not_positive``, reason
``not_finite``, field ``plog_terms``).

This module holds no rule of its own. tckdb-schemas ships them (0.213 the refusal and the groups, 0.214 the warnings).
The server calls ``kinetics_sum_groups``, ``judge_arrhenius_sums``, ``multi_plog_total_refusal`` and, since 0.214,
``kinetics_sum_warnings`` from its own validators, and inlines the rest of its validator chain (``validate_arrhenius_a``,
``validate_multi_plog_units``); ``kinetics_sum_refusal`` is tckdb-schemas' copy of that chain, which the server does not
call:

* the refusal is ``tckdb_schemas.fragments.kinetics_plog.kinetics_sum_refusal`` on the payload this adapter built,
  which is what TCKDB receives: the first refusal in the server's order (the A of a lone expression, the A of the
  terms of a sum, the units of each sum and each sum over its range, the unit shared by the terms of a ``multi_plog``
  record, then its total);
* the stored warnings are ``tckdb_schemas.fragments.kinetics_plog.kinetics_sum_warnings`` on the same payload, called
  only after the refusal check found nothing (the server stores nothing for a refused record). Each is a
  ``KineticsSumWarning(field, code, context)`` in the server's order, so each warning is known by the field of its sum
  (``plog_terms[1]``);
* the range is the record's own ``tmin_k`` and ``tmax_k``, or none: a CHEMKIN rate states no temperature range, so
  none is sent and none is invented here.

TCKDB's own parity tests check both shipped functions against the server. This adapter's tests check what is its own: the
payloads it builds from CHEMKIN text, and that ``KineticsVerdict`` carries the shipped refusal, warnings, their order and
their fields unchanged (``tests/test_sum_check_generated_set.py``, and the literal verdicts of ``tests/test_sum_check.py``).

A refusal of the total of a ``multi_plog`` record is judged here like every other, so the record is withheld before
the request with the coded warning of its code (``kinetics_not_sent_sum_not_positive`` for
``kinetics_arrhenius_sum_not_positive``) and is not an errored upload.

A refusal or a stored warning whose field is ``plog_terms[t]...`` (or, on a merged multi-Arrhenius record,
``arrhenius_entries[i]``) also names the source line of that member (``member_line_for_field``), so the message points
at the line that holds the term, not only at the first line of the group.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from tckdb_schemas.fragments.kinetics_arrhenius import (
    W_KINETICS_ARRHENIUS_A_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_NEAR_CANCELLATION,
    W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE_IN_WINDOW,
    W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER,
)
from tckdb_schemas.fragments.kinetics_plog import kinetics_sum_refusal, kinetics_sum_warnings

from .warning_codes import ChemkinWarning, coded


@dataclass
class KineticsVerdict:
    """What TCKDB's own rules say about one kinetics payload."""

    #: ``(server code, context)`` of the refusal, or ``None`` when the record is accepted.
    refusal: tuple[str, dict] | None = None
    #: ``(server code, context)`` of each warning TCKDB stores with the accepted record.
    warnings: list[tuple[str, dict]] = field(default_factory=list)
    #: The ``field`` of the sum group each entry of ``warnings`` came from, in the same order (a warning's own context
    #: names no term; the group does: ``plog_terms[1]``).
    warning_fields: list[str] = field(default_factory=list)


def judge_kinetics_payload(payload: dict) -> KineticsVerdict:
    """Judge ``payload`` as TCKDB does, in its order: ``kinetics_sum_refusal`` first, then the stored warnings.

    The range is the record's ``tmin_k`` and ``tmax_k`` (a CHEMKIN rate states none, so TCKDB judges a sum on 300 to
    3000 K and the adapter passes ``None``, never a range of its own).
    """
    refusal = kinetics_sum_refusal(payload)
    if refusal is not None:
        return KineticsVerdict(refusal=(refusal.code, dict(refusal.context)))
    # The refusal check has found nothing, so the stored warnings are listed; each names the field of its sum (the term
    # of a multi_plog record), in the server's order.
    warnings = kinetics_sum_warnings(payload)
    return KineticsVerdict(
        warnings=[(w.code, dict(w.context)) for w in warnings],
        warning_fields=[w.field for w in warnings],
    )


def _context_text(context: dict) -> str:
    return json.dumps(context, sort_keys=True, separators=(", ", ": "))


def withheld_reason(code: str) -> str:
    """The tail of "line(s) N ..." for a record that is withheld because TCKDB would refuse it."""
    return f"are withheld because TCKDB would refuse them ({code})"


_MEMBER_FIELD = re.compile(r"^(?:plog_terms|arrhenius_entries)\[(\d+)\]")


def member_line_for_field(field_path: str | None, member_lines: Sequence[int]) -> int | None:
    """The source line of the member of a merged record that a payload path points into, or ``None``.

    ``plog_terms[t]...`` (a ``multi_plog`` record) and ``arrhenius_entries[i]...`` (a merged ``multi_arrhenius`` one)
    index the terms in file order, one per member line, which is the order of ``member_lines``. A path that names no
    one term (``plog_terms``, ``arrhenius_entries``, ``plog_entries[...]``) has no one line.
    """
    match = _MEMBER_FIELD.match(field_path or "")
    if match is None:
        return None
    index = int(match.group(1))
    return member_lines[index] if index < len(member_lines) else None


def _member_sentence(field_path: str | None, member_lines: Sequence[int]) -> str:
    line = member_line_for_field(field_path, member_lines)
    if line is None:
        return ""
    return f" The term in {_MEMBER_FIELD.match(field_path).group(0)} is written on line {line}."


def withheld_message(where: str, code: str, context: dict, member_lines: Sequence[int] = ()) -> str:
    """The coded warning of a record that is not sent because TCKDB would refuse it (ASCII: JSON escapes the rest).

    ``member_lines`` are the source lines of the members of a merged record, in file order; a refusal whose field
    points into one term (``plog_terms[1][0].a``) names that member's line.

    A code this adapter does not know (a later tckdb-schemas 0.211.x may add one) is reported under the generic
    ``kinetics_not_sent_server_rule``, with the server's code and context in the message: the record is withheld
    as the judgement says.
    """
    text = (
        f"Kinetics record {where} not sent: TCKDB would refuse it (422 {code}, judged here with tckdb-schemas' own "
        f"rule on the payload this adapter built). Context: {_context_text(context)}."
        f"{_member_sentence(context.get('field'), member_lines)} The rest of the mechanism is sent."
    )
    if code == W_KINETICS_ARRHENIUS_A_NOT_POSITIVE:
        return coded(ChemkinWarning.KINETICS_NOT_SENT_A_NOT_POSITIVE, text)
    if code == W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE:
        return coded(ChemkinWarning.KINETICS_NOT_SENT_SUM_NOT_POSITIVE, text)
    if code == W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER:
        return coded(ChemkinWarning.KINETICS_NOT_SENT_SUM_UNITS_DIFFER, text)
    return coded(ChemkinWarning.KINETICS_NOT_SENT_SERVER_RULE, text)


def stored_warning_message(
    where: str, code: str, context: dict, field_path: str | None = None, member_lines: Sequence[int] = ()
) -> str:
    """The coded warning of a record that is sent and that TCKDB will store with a warning of its own.

    ``field_path`` is the field of the sum the warning came from (``KineticsVerdict.warning_fields``): a warning's
    own context names the pressure but no term, so a ``multi_plog`` record's message names the term and the line of
    its member from the path and ``member_lines``.

    A code this adapter does not know is reported under the generic ``kinetics_server_warning``.
    """
    text = (
        f"Kinetics record {where} is sent, and TCKDB will store it with the warning {code}. "
        f"Context: {_context_text(context)}.{_member_sentence(field_path, member_lines)}"
    )
    if code == W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE_IN_WINDOW:
        return coded(ChemkinWarning.KINETICS_SUM_NOT_POSITIVE_IN_WINDOW, text)
    if code == W_KINETICS_ARRHENIUS_SUM_NEAR_CANCELLATION:
        return coded(ChemkinWarning.KINETICS_SUM_NEAR_CANCELLATION, text)
    return coded(ChemkinWarning.KINETICS_SERVER_WARNING, text)
