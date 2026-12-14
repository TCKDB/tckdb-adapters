"""Judge a built kinetics record the way TCKDB will, before it is sent.

TCKDB (0.210 to 0.212) refuses a lone Arrhenius expression whose A is not a finite number above zero
(422 ``kinetics_arrhenius_a_not_positive``) and judges every sum of Arrhenius terms (a ``multi_arrhenius`` set,
and the entries of one PLOG pressure) over the record's stated temperature range, or over 300 to 3000 K when it
states none: a sum that is not finite and above zero is refused (``kinetics_arrhenius_sum_not_positive``), terms of
one sum in different units are refused (``kinetics_arrhenius_sum_units_differ``), and a sum that is not above zero
over part of the window, or that nearly cancels, is stored with a warning. The rule is
``tckdb_schemas.fragments.kinetics_arrhenius``, which this module calls with the groups TCKDB builds from the same
record (``backend/app/schemas/workflows/kinetics_upload.py``, ``KineticsUploadRequest._arrhenius_sum_groups``), so
the adapter holds no copy of the arithmetic.

The groups are made from the payload this adapter built, which is what TCKDB receives:

* a term states its own ``a_units`` or takes the record's, and ``a`` is taken to one unit;
* ``n`` and the activation energy default to zero, and the energy is taken to kJ/mol (``reported_ea_units`` for a
  term of a ``multi_arrhenius`` set, ``ea_kj_mol`` for a PLOG entry);
* a ``multi_plog`` record's tables are ``plog_terms``: the entries at one pressure are a sum inside their own term
  (field ``plog_terms[t]``, never across terms: two terms at one pressure are two tables, not one sum), and every
  entry of every term is in one unit of A (``kinetics_arrhenius_sum_units_differ``, field ``plog_terms``);
* the range is the record's own ``tmin_k`` and ``tmax_k``, or none: a CHEMKIN rate states no temperature range, so
  none is sent and none is invented here.

TCKDB's ``validate_multi_plog_total`` (the total of a ``multi_plog`` record is finite at each pressure, read with the
backend-only ``evaluate_multi_plog``) is not replicated: a record whose total overflows passes this pre-check and is
sent, and the server's 422 reaches the upload as a failed record (``uploader.RecordResult`` with ``ok=False`` and the
error text, counted in ``errored_total``). It is not a withheld record: ``withheld_message`` and the coded
``kinetics_not_sent_*`` warnings report only what this module judged before the request.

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
    A_UNIT_FACTORS,
    W_KINETICS_ARRHENIUS_A_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_NEAR_CANCELLATION,
    W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE,
    W_KINETICS_ARRHENIUS_SUM_NOT_POSITIVE_IN_WINDOW,
    W_KINETICS_ARRHENIUS_SUM_UNITS_DIFFER,
    ArrheniusSumGroup,
    ArrheniusTerm,
    arrhenius_a_refusal,
    effective_units_refusal,
    judge_arrhenius_sums,
    summed_arrhenius_a_refusal,
)

from .forms import EA_TOKEN_TO_KJ_MOL, EA_TOKEN_TO_TCKDB_UNIT, MODEL_CHEBYSHEV, MODEL_MULTI_ARRHENIUS, MODEL_MULTI_PLOG, MODEL_PLOG
from .warning_codes import ChemkinWarning, coded

#: kJ/mol per unit of each TCKDB ``ActivationEnergyUnits`` value this adapter sends, from the table that converts a
#: CHEMKIN energy token (the thermochemical calorie, 4.184 J, as TCKDB's own conversion).
_EA_UNIT_TO_KJ_MOL: dict[str, float] = {
    unit: EA_TOKEN_TO_KJ_MOL[token] for token, unit in EA_TOKEN_TO_TCKDB_UNIT.items()
}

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


def _term(a: float, units: str | None, n: float | None, ea_kj_mol: float | None) -> ArrheniusTerm:
    factor = 1.0 if units is None else A_UNIT_FACTORS[units][1]
    return ArrheniusTerm(a * factor, n or 0.0, ea_kj_mol or 0.0)


def sum_groups(payload: dict) -> list[ArrheniusSumGroup]:
    """The sums of the record: the terms of a ``multi_arrhenius`` set, the entries of each PLOG pressure, and for a
    ``multi_plog`` record the entries of each pressure of each term."""
    record_units = payload.get("a_units")
    groups: list[ArrheniusSumGroup] = []
    entries = payload.get("arrhenius_entries") or []
    if payload.get("model_kind") == MODEL_MULTI_ARRHENIUS and entries:
        units = [e.get("a_units") or record_units for e in entries]
        terms = []
        for e, u in zip(entries, units):
            ea = e.get("reported_ea")
            ea_units = e.get("reported_ea_units")
            ea_kj = None if ea is None or ea_units is None else ea * _EA_UNIT_TO_KJ_MOL[ea_units]
            terms.append(_term(e["a"], u, e.get("n"), ea_kj))
        groups.append(ArrheniusSumGroup("arrhenius_entries", tuple(terms), tuple(units)))
    by_pressure: dict[float, list[dict]] = {}
    for e in payload.get("plog_entries") or []:
        by_pressure.setdefault(e["pressure_bar"], []).append(e)
    for pressure, plog in by_pressure.items():
        units = [e.get("a_units") or record_units for e in plog]
        terms = [_term(e["a"], u, e.get("n"), e.get("ea_kj_mol")) for e, u in zip(plog, units)]
        groups.append(ArrheniusSumGroup("plog_entries", tuple(terms), tuple(units), pressure))
    # The pressure groups of a multi_plog record are per term: each term is its own table.
    for t, table in enumerate(payload.get("plog_terms") or []):
        by_term_pressure: dict[float, list[dict]] = {}
        for e in table:
            by_term_pressure.setdefault(e["pressure_bar"], []).append(e)
        for pressure, plog in by_term_pressure.items():
            units = [e.get("a_units") or record_units for e in plog]
            terms = [_term(e["a"], u, e.get("n"), e.get("ea_kj_mol")) for e, u in zip(plog, units)]
            groups.append(ArrheniusSumGroup(f"plog_terms[{t}]", tuple(terms), tuple(units), pressure))
    return groups


def _a_refusal(payload: dict):
    """The lone-expression rule, as TCKDB applies it: a scalar ``a`` and a fall-off ``low_a`` need a finite A above
    zero; the terms of a sum, and each PLOG pressure, are judged as a sum (one entry at a pressure is alone)."""
    scalar = payload.get("model_kind") not in {MODEL_PLOG, MODEL_MULTI_PLOG, MODEL_CHEBYSHEV}
    refusal = arrhenius_a_refusal(payload.get("a"), field="a", alone=scalar)
    falloff = payload.get("falloff")
    if refusal is None and falloff is not None:
        refusal = arrhenius_a_refusal(falloff.get("low_a"), field="falloff.low_a", alone=True)
    if refusal is None:
        refusal = summed_arrhenius_a_refusal(
            ("sum", f"arrhenius_entries[{i}].a", e.get("a")) for i, e in enumerate(payload.get("arrhenius_entries") or [])
        )
    if refusal is None:
        refusal = summed_arrhenius_a_refusal(
            (e.get("pressure_bar"), f"plog_entries[{i}].a", e.get("a"))
            for i, e in enumerate(payload.get("plog_entries") or [])
        )
    if refusal is None:
        # Entries of two terms at one pressure are not a sum: each term is its own table.
        refusal = summed_arrhenius_a_refusal(
            ((t, e.get("pressure_bar")), f"plog_terms[{t}][{i}].a", e.get("a"))
            for t, term in enumerate(payload.get("plog_terms") or [])
            for i, e in enumerate(term)
        )
    return refusal


def judge_kinetics_payload(payload: dict) -> KineticsVerdict:
    """Judge ``payload`` as TCKDB does, in its order: the A rule first, then the sums.

    The range is the record's ``tmin_k`` and ``tmax_k`` (a CHEMKIN rate states none, so TCKDB judges a sum on 300 to
    3000 K and the adapter passes ``None``, never a range of its own).
    """
    refusal = _a_refusal(payload)
    if refusal is not None:
        return KineticsVerdict(refusal=(refusal.code, dict(refusal.context)))
    groups = sum_groups(payload)
    judged = judge_arrhenius_sums(groups, tmin_k=payload.get("tmin_k"), tmax_k=payload.get("tmax_k"))
    if judged.refusal is not None:
        return KineticsVerdict(refusal=(judged.refusal.code, dict(judged.refusal.context)))
    record_units = payload.get("a_units")
    units = effective_units_refusal(
        [e.get("a_units") or record_units for table in payload.get("plog_terms") or [] for e in table],
        field="plog_terms",
    )
    if units is not None:
        # The terms of a multi_plog record are summed, so every entry of every term is in one unit of A.
        return KineticsVerdict(refusal=(units.code, dict(units.context)))
    # The warnings are read group by group, as TCKDB's ``arrhenius_sum_warnings`` does, so each is known by its group's
    # field (the term of a multi_plog record). The joint judgement above has already found no refusal.
    stored: list[tuple[str, dict]] = []
    fields: list[str] = []
    for group in groups:
        judged_group = judge_arrhenius_sums([group], tmin_k=payload.get("tmin_k"), tmax_k=payload.get("tmax_k"))
        for code, context in judged_group.warnings:
            stored.append((code, dict(context)))
            fields.append(group.field)
    return KineticsVerdict(warnings=stored, warning_fields=fields)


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
