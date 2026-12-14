"""Import-report warnings for wrong ``DUPLICATE`` flags (spec §6).

CHEMKIN readers disagree about what to do with a model whose ``DUPLICATE``
markers are wrong. Cantera refuses to load it. This module only *reports*: it
never adds or removes a marker and never drops a reaction, so the deposit is
the file as written.

The rule follows Cantera 3.2's ``Kinetics::checkDuplicates``. Reactions are
grouped by their participant set, ignoring side and direction. Within a group:

* **Orphan marker.** A ``DUPLICATE``-marked reaction with no *other* marked
  reaction that is the same reaction as written (:func:`duplicate_groups`: the
  same species the same number of times on each side, sides swapped where one is
  reversible; a stoichiometric multiple is another reaction). Rate type does not
  matter for this match: an Arrhenius row marked beside a marked Chebyshev row of
  the same reaction is accepted, because both are marked; the same Arrhenius
  row marked beside an unmarked Chebyshev row is an orphan. Every orphan is sent
  (it is a whole rate), so the adapter's one orphan rule is this one.
* **Undeclared repeat.** Two reactions of the same rate type that are the same
  reaction (identical sides, or swapped sides where at least one is reversible)
  and are not both marked.

Every message names CHEMKIN line numbers: the line of each reaction and, for a
marker, the line of the ``DUPLICATE`` keyword.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from fractions import Fraction

from .ast import Reaction
from .warning_codes import ChemkinWarning, coded


def _rate_type(rxn: Reaction) -> tuple:
    """Cantera's notion of the rate *type*: modified and plain Arrhenius are one type."""
    if rxn.chebyshev is not None:
        return ("chebyshev",)
    if rxn.plog:
        return ("plog",)
    if rxn.is_falloff:
        kind = "troe" if rxn.troe is not None else "sri" if rxn.sri is not None else "lindemann"
        return (kind, rxn.falloff_collider)
    if rxn.is_third_body:
        return ("three_body",)
    return ("arrhenius",)


def _side(pairs: list[tuple[int, str]]) -> tuple:
    merged: dict[str, int] = defaultdict(int)
    for coeff, name in pairs:
        merged[name] += coeff
    return tuple(sorted(merged.items()))


def _participants(rxn: Reaction) -> frozenset:
    return frozenset(n for _, n in rxn.reactants) | frozenset(n for _, n in rxn.products)


def _proportional(x: tuple, y: tuple, scaled: bool = True) -> bool:
    """Whether two (reactants, products) coefficient maps agree up to a common positive factor.

    With ``scaled`` false the factor must be 1.
    """
    dx = dict(x[0]) | {("p", k): v for k, v in x[1]}
    dy = dict(y[0]) | {("p", k): v for k, v in y[1]}
    if set(dx) != set(dy):
        return False
    ratios = {Fraction(dx[k], dy[k]) for k in dx}
    return len(ratios) == 1 and (scaled or ratios == {Fraction(1)})


def _same_reaction(a: Reaction, b: Reaction, scaled: bool = True) -> bool:
    """Same reaction up to a common positive stoichiometric factor (2H+2O2=2HO2 is H+O2=HO2).

    Swapped sides count where at least one of the two is reversible. With ``scaled`` false the factor must be 1
    (:func:`_same_as_written`).
    """
    ar, ap, br, bp = _side(a.reactants), _side(a.products), _side(b.reactants), _side(b.products)
    if _proportional((ar, ap), (br, bp), scaled):
        return True
    return _proportional((ar, ap), (bp, br), scaled) and (a.reversible or b.reversible)


def _same_as_written(a: Reaction, b: Reaction) -> bool:
    """The same reaction as TCKDB files it: the same species the same number of times on each side, whatever the
    order of the terms (``2OH`` is ``OH+OH``), sides swapped where one is reversible. ``2A=>2B`` is not ``A=>B``:
    TCKDB files them as two reactions, each record the full mass-action rate of its own, so neither is part of the
    other's sum."""
    return _same_reaction(a, b, scaled=False)


def duplicate_groups(reactions: list[Reaction]) -> list[list[int]]:
    """The ``DUPLICATE``-marked reactions grouped by reaction identity, whatever their rate forms.

    Two marked reactions are in one group when they are :func:`_same_as_written` (a group is the union of such
    pairs). Reactions are bucketed by participant set first, since reactions of one identity share it, so the cost
    is quadratic only within a bucket. Groups are lists of indexes into ``reactions``, in order of their first
    member; a marked reaction with no partner is a group of one (an orphan marker, unless it is part of an
    undeclared repeat). This is the one definition of a group, used by the import report and by the normalizer.
    """
    buckets: dict[frozenset, list[int]] = defaultdict(list)
    for i, rxn in enumerate(reactions):
        if rxn.duplicate:
            buckets[_participants(rxn)].append(i)
    groups: list[list[int]] = []
    for idxs in buckets.values():
        parent = {i: i for i in idxs}

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for a, i in enumerate(idxs):
            for j in idxs[a + 1:]:
                if _same_as_written(reactions[i], reactions[j]):
                    parent[find(j)] = find(i)
        by_root: dict[int, list[int]] = defaultdict(list)
        for i in idxs:
            by_root[find(i)].append(i)
        groups.extend(by_root.values())
    return sorted(groups, key=lambda g: g[0])


def unmarked_by_participants(reactions: list[Reaction]) -> dict[frozenset, list[int]]:
    """The indexes of the reactions with no ``DUPLICATE`` marker, by participant set (for :func:`unmarked_repeats`)."""
    index: dict[frozenset, list[int]] = defaultdict(list)
    for j, rxn in enumerate(reactions):
        if not rxn.duplicate:
            index[_participants(rxn)].append(j)
    return index


def unmarked_repeats(
    reactions: list[Reaction], members: list[int], index: dict[frozenset, list[int]] | None = None
) -> list[int]:
    """The indexes of the reactions that carry no ``DUPLICATE`` marker and are the same reaction as written as a
    member of a group (``members``: indexes into ``reactions``) or as a line already found, in file order.

    The match is repeated over the lines found until no more is found: sides are swapped only where one line is
    reversible, so the relation is not transitive, and a line can repeat an earlier unmarked line without repeating
    any member (``OH+O<=>H+O2`` repeats ``H+O2=>OH+O``, and ``OH+O=>H+O2`` repeats ``OH+O<=>H+O2``).

    ``index`` is :func:`unmarked_by_participants` of ``reactions``, built once by a caller that asks for many groups.
    """
    if index is None:
        index = unmarked_by_participants(reactions)
    known = list(members)
    found: set[int] = set()
    candidates = [
        j for participants in {_participants(reactions[i]) for i in members} for j in index.get(participants, ())
    ]
    grew = True
    while grew:
        grew = False
        for j in candidates:
            if j not in found and any(_same_as_written(reactions[j], reactions[i]) for i in known):
                found.add(j)
                known.append(j)
                grew = True
    return sorted(found)


#: Why a line is not sent, as the tail of "line(s) N ...": it is left out with a skipped DUPLICATE group.
NOT_SENT_WITH_GROUP = (
    f"are left out with a DUPLICATE group that is not sent ({ChemkinWarning.DUPLICATE_GROUP_NOT_SENT.value})"
)


def _eq(rxn: Reaction, declared: frozenset[str] = frozenset()) -> str:
    """The equation as written, third body and falloff included.

    A coefficient is written with a space when the text without it would start with a
    digit or spell a declared species name, so that 2 x 1-C4H9 does not read as 21-C4H9
    and 2 x C2H4(9) does not read as the species 2C2H4(9).
    """

    def side(pairs: list[tuple[int, str]]) -> str:
        text = " + ".join(
            f"{c} {n}"
            if c != 1 and (n[:1].isdigit() or f"{c}{n}" in declared)
            else f"{c if c != 1 else ''}{n}"
            for c, n in pairs
        )
        if rxn.is_falloff:
            text += f" (+{rxn.falloff_collider or 'M'})"
        elif rxn.is_third_body:
            text += " + M"
        return text

    arrow = "<=>" if rxn.reversible else "=>"
    # Species names are the file's own text; a message stays ASCII, so a non-ASCII character is escaped.
    return f"{side(rxn.reactants)} {arrow} {side(rxn.products)}".encode("ascii", "backslashreplace").decode("ascii")


def _lines(rxns: list[Reaction]) -> str:
    return ", ".join(str(r.line_no) for r in rxns)


def _orphan_message(rxn: Reaction, declared: frozenset[str] = frozenset(), not_sent: str | None = None) -> str:
    at = f", DUPLICATE on line {rxn.duplicate_line_no}" if rxn.duplicate_line_no is not None else ""
    ending = (
        "Imported as written, as a whole rate."
        if not_sent is None
        else f"Not imported: line(s) {rxn.line_no} {not_sent}."
    )
    return coded(
        ChemkinWarning.DUPLICATE_MARKER_WITHOUT_PARTNER,
        f"CHEMKIN DUPLICATE marker has no partner: reaction '{_eq(rxn, declared)}' "
        f"(line {rxn.line_no}{at}) has no other DUPLICATE reaction that is the same reaction as written "
        "(the same species the same number of times on each side; a stoichiometric multiple is another "
        f"reaction). {ending}",
    )


def _repeat_tail(rs: list[Reaction], not_sent: Mapping[int, str]) -> str:
    """What happens to the lines of an undeclared repeat: sent as written, except the lines that are not sent (left
    out with a skipped DUPLICATE group, or withheld because TCKDB would refuse the record), each with its reason."""
    left_out = [r for r in rs if r.line_no in not_sent]
    if not left_out:
        return "Imported as written."
    sent = [r for r in rs if r.line_no not in not_sent]
    reasons: dict[str, list[Reaction]] = {}
    for r in left_out:
        reasons.setdefault(not_sent[r.line_no], []).append(r)
    skipped_text = "; ".join(f"line(s) {_lines(group)} {reason}" for reason, group in reasons.items())
    if not sent:
        return f"None is sent: {skipped_text}."
    return f"Line(s) {_lines(sent)} imported as written; {skipped_text}."


def duplicate_flag_warnings(
    reactions: list[Reaction],
    declared: frozenset[str] = frozenset(),
    skipped_lines: Mapping[int, str] | frozenset[int] = frozenset(),
) -> list[str]:
    """Warnings for undeclared repeats and orphaned ``DUPLICATE`` markers.

    ``declared`` (the SPECIES names) only decides how an equation is written in a message. ``skipped_lines`` are
    the source lines of the reactions that are not sent, each with the phrase that says why ("are left out with a
    DUPLICATE group that is not sent (...)", "are withheld because TCKDB would refuse them (...)"), so that a message
    does not say a line is imported when it is not. A set of lines means the members and unmarked repeats of a
    skipped DUPLICATE group.
    """
    not_sent: Mapping[int, str] = (
        skipped_lines if isinstance(skipped_lines, Mapping) else {n: NOT_SENT_WITH_GROUP for n in skipped_lines}
    )
    group_size: dict[int, int] = {}
    for idxs in duplicate_groups(reactions):
        for i in idxs:
            group_size[i] = len(idxs)

    groups: dict[frozenset, list[int]] = defaultdict(list)
    for i, rxn in enumerate(reactions):
        groups[_participants(rxn)].append(i)

    warnings: list[str] = []
    for positions in groups.values():
        members = [reactions[i] for i in positions]
        # Undeclared repeats: connected clusters of offending pairs.
        parent = list(range(len(members)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        offending: set[int] = set()
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                if a.duplicate and b.duplicate:
                    continue
                if _rate_type(a) == _rate_type(b) and _same_reaction(a, b):
                    offending.update((i, j))
                    parent[find(i)] = find(j)
        # A marked reaction with no partner is a whole rate and is sent. One whose own row is part of an
        # undeclared repeat is one defect, not two: adding the missing marker to the repeat fixes both.
        for pos, (i, m) in enumerate(zip(positions, members)):
            if m.duplicate and group_size.get(i, 1) == 1 and pos not in offending:
                why = not_sent.get(m.line_no)
                warnings.append(_orphan_message(m, declared, why))
        clusters: dict[int, list[int]] = defaultdict(list)
        for i in sorted(offending):
            clusters[find(i)].append(i)
        for idxs in clusters.values():
            rs = [members[i] for i in idxs]
            unmarked = [r for r in rs if not r.duplicate]
            warnings.append(coded(
                ChemkinWarning.UNDECLARED_REPEAT,
                f"CHEMKIN reaction '{_eq(rs[0], declared)}' is written {len(rs)} times "
                f"(lines {_lines(rs)}) but line(s) {_lines(unmarked)} carry no "
                f"DUPLICATE; the repeats are undeclared (Cantera refuses such a model). "
                f"{_repeat_tail(rs, not_sent)}",
            ))
    return warnings
