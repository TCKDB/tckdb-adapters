"""Stage 2: normalize native CHEMKIN values into TCKDB-ready form.

Resolves the REACTIONS-header units, converts activation energies and
pressures, selects molecularity-aware Arrhenius A-units, and tags every
reaction with its TCKDB ``KineticsModelKind``. The output
(:class:`NormalizedReaction`) is *payload-ready*: the builder in
``payloads.py`` assembles dicts from it without any further unit math.

Dependency-light: no RDKit, no TCKDB imports (uses the string constants in
``forms.py``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .ast import ChebyshevBlock, Mechanism, Reaction
from .duplicates import _eq, duplicate_groups, unmarked_by_participants, unmarked_repeats
from .warning_codes import ChemkinWarning, coded
from .forms import (
    EA_TOKEN_TO_KJ_MOL,
    EA_TOKEN_TO_TCKDB_UNIT,
    MODEL_ARRHENIUS,
    MODEL_CHEBYSHEV,
    MODEL_LINDEMANN,
    MODEL_MODIFIED_ARRHENIUS,
    MODEL_MULTI_ARRHENIUS,
    MODEL_MULTI_PLOG,
    MODEL_PLOG,
    MODEL_SRI,
    MODEL_TROE,
    a_units_for,
    atm_to_bar,
)


class NormalizationError(ValueError):
    """Raised when a reaction cannot be normalized (unknown units, etc.)."""


@dataclass
class NormalizedFalloff:
    low_a: float
    low_a_units: str
    low_n: float
    low_ea_kj_mol: float
    troe_alpha: float | None = None
    troe_t3: float | None = None
    troe_t1: float | None = None
    troe_t2: float | None = None
    sri_a: float | None = None
    sri_b: float | None = None
    sri_c: float | None = None
    sri_d: float | None = None
    sri_e: float | None = None


@dataclass
class NormalizedPlogEntry:
    entry_index: int
    pressure_bar: float
    a: float
    a_units: str
    n: float
    ea_kj_mol: float


@dataclass
class NormalizedMultiArrheniusEntry:
    """One modified-Arrhenius term of a Chemkin ``DUPLICATE`` (multi_arrhenius)
    channel. The channel rate is the *sum* of these terms; there is no pressure
    (unlike a PLOG entry). ``a_units`` shares the reaction's main-line
    molecularity, and ``reported_ea``/``reported_ea_units`` carry the native
    (lossless) Ea unit exactly like the top-level Arrhenius fields."""

    entry_index: int
    a: float
    a_units: str
    n: float
    reported_ea: float
    reported_ea_units: str


@dataclass
class NormalizedChebyshev:
    n_temperature: int
    n_pressure: int
    tmin_k: float
    tmax_k: float
    pmin_bar: float
    pmax_bar: float
    coefficients: list[list[float]]


@dataclass
class NormalizedReaction:
    """A reaction with units resolved and its TCKDB model_kind tagged."""

    #: One name per occurrence, in the order written: ``2H2+O2`` is ``["H2", "H2", "O2"]``. TCKDB's
    #: participant has no coefficient field, so a species that takes part n times is listed n times.
    reactant_occurrences: list[str]
    product_occurrences: list[str]
    reversible: bool
    model_kind: str

    a: float | None = None
    a_units: str | None = None
    n: float | None = None
    # Ea reported in its native (lossless) TCKDB unit when one exists, else
    # pre-converted to kJ/mol (KELVIN/EVOLTS have no ActivationEnergyUnits home).
    reported_ea: float | None = None
    reported_ea_units: str | None = None

    is_third_body: bool = False
    is_falloff: bool = False
    falloff_collider: str | None = None

    falloff: NormalizedFalloff | None = None
    efficiencies: dict[str, float] = field(default_factory=dict)
    plog: list[NormalizedPlogEntry] = field(default_factory=list)
    arrhenius_entries: list[NormalizedMultiArrheniusEntry] = field(
        default_factory=list
    )
    #: The terms of a ``multi_plog`` record: one complete PLOG table per member of a merged DUPLICATE group, in file
    #: order, each in the shape of ``plog`` (its own pressure grid, ``entry_index`` from 1 inside the term).
    plog_terms: list[list[NormalizedPlogEntry]] = field(default_factory=list)
    chebyshev: NormalizedChebyshev | None = None

    duplicate: bool = False
    has_explicit_reverse: bool = False
    unsupported_aux: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    line_no: int | None = None
    #: The source line of every reaction this record is made of: the members of a merged DUPLICATE group, in file
    #: order. Empty for a record that is one reaction (its ``line_no`` is its line).
    member_line_numbers: list[int] = field(default_factory=list)


@dataclass
class SkippedDuplicateGroup:
    """A DUPLICATE group that is not sent: none of its members is a kinetics record."""

    #: The first member's equation as written.
    equation: str
    #: The source line of each member, in file order.
    line_numbers: list[int]
    #: ``plog`` (members that no single ``multi_plog`` record can hold exactly), ``falloff``, ``chebyshev``,
    #: ``mixed`` or ``arrhenius`` (a group of plain or modified Arrhenius members that no single multi-Arrhenius
    #: record can hold exactly).
    kind: str
    reason: str
    #: The coded warning text for the import report.
    message: str
    #: The source lines of the unmarked repeats of the reaction that are left out with the group (a line sent alone
    #: would read as the whole rate).
    unmarked_line_numbers: list[int] = field(default_factory=list)


@dataclass
class NormalizedMechanism:
    reactions: list[NormalizedReaction]
    mechanism: Mechanism  # keep the raw AST for thermo/transport/identity
    #: Every DUPLICATE group left out of ``reactions``, in file order.
    skipped_duplicate_groups: list[SkippedDuplicateGroup] = field(default_factory=list)

    @property
    def warnings(self) -> list[str]:
        """The coded warning of each skipped DUPLICATE group, in file order."""
        return [g.message for g in self.skipped_duplicate_groups]


def _ea_to_kj(value: float, ea_token: str) -> float:
    token = ea_token.upper()
    if token not in EA_TOKEN_TO_KJ_MOL:
        raise NormalizationError(f"Unknown Ea units token: {ea_token!r}")
    return value * EA_TOKEN_TO_KJ_MOL[token]


def _reported_ea(value: float, ea_token: str) -> tuple[float, str]:
    """Return ``(reported_ea, reported_ea_units)``.

    Passes the native magnitude/units through when the CHEMKIN token has a
    TCKDB ActivationEnergyUnits home; otherwise converts to kJ/mol.
    """
    token = ea_token.upper()
    if token in EA_TOKEN_TO_TCKDB_UNIT:
        return value, EA_TOKEN_TO_TCKDB_UNIT[token]
    return _ea_to_kj(value, token), "kj_mol"


def _tag_model_kind(rxn: Reaction) -> str:
    if rxn.chebyshev is not None:
        return MODEL_CHEBYSHEV
    if rxn.plog:
        return MODEL_PLOG
    if rxn.is_falloff:
        if rxn.troe is not None:
            return MODEL_TROE
        if rxn.sri is not None:
            return MODEL_SRI
        return MODEL_LINDEMANN
    # Plain or simple third-body: arrhenius vs modified by the n exponent.
    return MODEL_ARRHENIUS if rxn.n == 0.0 else MODEL_MODIFIED_ARRHENIUS


def _normalize_falloff(rxn: Reaction, a_basis: str, ea_token: str) -> NormalizedFalloff:
    if rxn.low is None:
        raise NormalizationError(
            f"Falloff reaction (line {rxn.line_no}) has no LOW/ block."
        )
    low_a, low_n, low_ea = rxn.low
    # k0 is one concentration order higher than the high-pressure limit.
    low_order = rxn.molecularity + 1
    low_units = a_units_for(a_basis, low_order)
    fo = NormalizedFalloff(
        low_a=low_a,
        low_a_units=low_units,
        low_n=low_n,
        low_ea_kj_mol=_ea_to_kj(low_ea, ea_token),
    )
    if rxn.troe is not None:
        t = rxn.troe
        fo.troe_alpha = t[0]
        fo.troe_t3 = t[1] if len(t) > 1 else None
        fo.troe_t1 = t[2] if len(t) > 2 else None
        fo.troe_t2 = t[3] if len(t) > 3 else None
    if rxn.sri is not None:
        s = rxn.sri
        fo.sri_a = s[0] if len(s) > 0 else None
        fo.sri_b = s[1] if len(s) > 1 else None
        fo.sri_c = s[2] if len(s) > 2 else None
        fo.sri_d = s[3] if len(s) > 3 else None
        fo.sri_e = s[4] if len(s) > 4 else None
    return fo


def _normalize_chebyshev(cheb: ChebyshevBlock) -> NormalizedChebyshev:
    return NormalizedChebyshev(
        n_temperature=cheb.n_temperature,
        n_pressure=cheb.n_pressure,
        tmin_k=cheb.tmin,
        tmax_k=cheb.tmax,
        pmin_bar=atm_to_bar(cheb.pmin_atm),
        pmax_bar=atm_to_bar(cheb.pmax_atm),
        coefficients=cheb.coefficients,
    )


def normalize_reaction(
    rxn: Reaction, a_basis: str, ea_token: str
) -> NormalizedReaction:
    """Normalize a single reaction against the header units."""
    model_kind = _tag_model_kind(rxn)
    # A-unit order = concentration order of the rate constant (spec §7).
    #   * plain reaction: reactant molecularity
    #   * simple third body (bare +M): molecularity + 1 (the [M] term adds an
    #     order, so O+O+M is cm6_mol2_s, not cm3_mol_s)
    #   * falloff k-inf: molecularity (M excluded); k0 handled separately (+1)
    order = rxn.molecularity
    if rxn.is_third_body and not rxn.is_falloff:
        order += 1
    # Checked before the participants are expanded: a coefficient too large for any A-unit is
    # refused here and its name is never repeated that many times.
    a_units = a_units_for(a_basis, order)

    out = NormalizedReaction(
        reactant_occurrences=rxn.reactant_occurrences,
        product_occurrences=rxn.product_occurrences,
        reversible=rxn.reversible,
        model_kind=model_kind,
        is_third_body=rxn.is_third_body,
        is_falloff=rxn.is_falloff,
        falloff_collider=rxn.falloff_collider,
        efficiencies=dict(rxn.efficiencies),
        duplicate=rxn.duplicate,
        unsupported_aux=list(rxn.unsupported_aux),
        line_no=rxn.line_no,
    )

    # High-pressure / plain Arrhenius on the main line.
    out.a = rxn.a
    out.a_units = a_units
    out.n = rxn.n
    out.reported_ea, out.reported_ea_units = _reported_ea(rxn.ea, ea_token)

    # A ``(+M)`` reaction that carries a Chebyshev block is a Chebyshev
    # pressure-dependent reaction, not a Lindemann/Troe falloff: RMG writes
    # ``R(+M)<=>P(+M)`` with a dummy ``1.0 0 0`` main line followed by
    # TCHEB/PCHEB/CHEB and no LOW/ block. Only treat ``(+M)`` as falloff when
    # there is no Chebyshev block.
    if rxn.is_falloff and rxn.chebyshev is None:
        out.falloff = _normalize_falloff(rxn, a_basis, ea_token)

    if rxn.plog:
        for i, p in enumerate(rxn.plog, start=1):
            out.plog.append(
                NormalizedPlogEntry(
                    entry_index=i,
                    pressure_bar=atm_to_bar(p.pressure_atm),
                    a=p.a,
                    a_units=a_units,
                    n=p.n,
                    ea_kj_mol=_ea_to_kj(p.ea, ea_token),
                )
            )

    if rxn.chebyshev is not None:
        out.chebyshev = _normalize_chebyshev(rxn.chebyshev)

    if rxn.rev is not None:
        out.has_explicit_reverse = True
        out.warnings.append(coded(
            ChemkinWarning.EXPLICIT_REVERSE_RATE_DROPPED,
            f"Explicit REV/ reverse-rate on reaction (line {rxn.line_no}) "
            "dropped; TCKDB has no reverse-linkage field yet "
            "(spec section 6.7).",
        ))

    for aux in rxn.unsupported_aux:
        out.warnings.append(coded(
            ChemkinWarning.UNSUPPORTED_AUX_SKIPPED,
            f"Unsupported aux construct on reaction (line {rxn.line_no}): "
            f"{aux!r} -- skipped (spec section 2 out-of-scope).",
        ))

    return out


def _side_key(names: list[str]) -> tuple:
    """A side of a reaction as how many times each name occurs, whatever the order."""
    return tuple(sorted(Counter(names).items()))


def _duplicate_key(rxn: NormalizedReaction) -> tuple:
    """Identity of a DUPLICATE group at the CHEMKIN-name level.

    This is TCKDB's identity of a reaction: the reversibility and, for each side, how many
    times each species occurs. The order the terms are written in does not matter
    (``A+B<=>C`` and ``B+A<=>C`` are one group), a coefficient and a repeated name are the
    same (``2OH`` and ``OH+OH``), the two sides are not swapped, and multiples are not merged
    (``2A=>2B`` and ``A=>B`` are two groups, with different A-units). Repeated DUPLICATE
    lines carry the same equation, so names are enough and no resolved structure is needed.
    """
    return (
        _side_key(rxn.reactant_occurrences),
        _side_key(rxn.product_occurrences),
        rxn.reversible,
    )


def _members_agree_third_body(members: list[NormalizedReaction]) -> bool:
    """Whether every member of a DUPLICATE group shares the SAME third-body
    context — i.e. the same ``is_third_body`` flag, the same ``falloff_collider``
    label, and an *identical* collider-efficiency mapping.

    Summing the members into one ``multi_arrhenius`` rate is only correct when
    they describe the same reaction under the same bath-gas conditions. CHEMKIN
    permits duplicate ``+M`` lines to carry *different* per-line efficiency
    lists (a genuinely different effective [M]); those must NOT be fused, or the
    non-first lines' efficiencies would be silently discarded and the stored
    rate would be scientifically wrong.
    """
    first = members[0]
    for m in members[1:]:
        if m.is_third_body != first.is_third_body:
            return False
        if m.falloff_collider != first.falloff_collider:
            return False
        if m.efficiencies != first.efficiencies:
            return False
    return True


def _merge_multi_arrhenius(
    members: list[NormalizedReaction],
) -> NormalizedReaction:
    """Collapse a DUPLICATE group of (modified-)Arrhenius rates into a single
    ``multi_arrhenius`` reaction carrying one term per member.

    The scalar main-line ``a``/``n``/``reported_ea`` are left unset — the
    coefficients live in ``arrhenius_entries`` — matching the backend
    ``multi_arrhenius`` upload contract.
    """
    first = members[0]
    entries = [
        NormalizedMultiArrheniusEntry(
            entry_index=i,
            a=m.a,
            a_units=m.a_units,
            n=m.n,
            reported_ea=m.reported_ea,
            reported_ea_units=m.reported_ea_units,
        )
        for i, m in enumerate(members, start=1)
    ]
    merged = NormalizedReaction(
        reactant_occurrences=list(first.reactant_occurrences),
        product_occurrences=list(first.product_occurrences),
        reversible=first.reversible,
        model_kind=MODEL_MULTI_ARRHENIUS,
        # Scalar main-line rate intentionally unset for multi_arrhenius.
        a=None,
        a_units=None,
        n=None,
        reported_ea=None,
        reported_ea_units=None,
        is_third_body=first.is_third_body,
        is_falloff=False,
        falloff_collider=first.falloff_collider,
        efficiencies=dict(first.efficiencies),
        arrhenius_entries=entries,
        duplicate=True,
        has_explicit_reverse=any(m.has_explicit_reverse for m in members),
        line_no=first.line_no,
        member_line_numbers=[m.line_no for m in members if m.line_no is not None],
    )
    for m in members:
        merged.warnings.extend(m.warnings)
    return merged


def _merge_multi_plog(
    members: list[NormalizedReaction],
) -> NormalizedReaction:
    """Collapse a DUPLICATE group of PLOG rates into a single ``multi_plog`` reaction carrying one term per member.

    Each term is the member's whole PLOG table, as the single-PLOG builder makes it: its own pressure grid, its
    entries in the order written (several at one pressure stay together in their term) and ``entry_index`` from 1
    inside the term. Entries are never merged across terms: the rate is the sum of the terms' PLOG values, not a
    PLOG table of summed entries. The members' main-line Arrhenius expressions are not sent: TCKDB refuses a scalar
    ``a`` on a ``multi_plog`` record (the terms live in ``plog_terms``), and a main-line ``n`` or energy with no ``a``
    would state nothing. The scalar fields (``a``, ``a_units``, ``n``, ``reported_ea``) and the third-body flag are
    therefore left unset, as for a merged ``multi_arrhenius`` record; the payload's ``note`` says the main lines are
    not sent. ``falloff_collider`` and ``efficiencies`` are taken from the first member, as the merge of
    ``multi_arrhenius`` does (``_members_agree_third_body`` has already required every member to state the same).
    """
    first = members[0]
    merged = NormalizedReaction(
        reactant_occurrences=list(first.reactant_occurrences),
        product_occurrences=list(first.product_occurrences),
        reversible=first.reversible,
        model_kind=MODEL_MULTI_PLOG,
        a=None,
        a_units=None,
        n=None,
        reported_ea=None,
        reported_ea_units=None,
        is_third_body=False,
        is_falloff=False,
        falloff_collider=first.falloff_collider,
        efficiencies=dict(first.efficiencies),
        plog_terms=[list(m.plog) for m in members],
        duplicate=True,
        has_explicit_reverse=any(m.has_explicit_reverse for m in members),
        line_no=first.line_no,
        member_line_numbers=[m.line_no for m in members if m.line_no is not None],
    )
    for m in members:
        merged.warnings.extend(m.warnings)
    return merged


#: The rate form of a DUPLICATE member, from its model kind.
_RATE_FORM = {
    MODEL_ARRHENIUS: "arrhenius",
    MODEL_MODIFIED_ARRHENIUS: "arrhenius",
    MODEL_PLOG: "plog",
    MODEL_CHEBYSHEV: "chebyshev",
    MODEL_LINDEMANN: "falloff",
    MODEL_TROE: "falloff",
    MODEL_SRI: "falloff",
}

_FORM_NAME = {"arrhenius": "Arrhenius", "plog": "PLOG", "chebyshev": "Chebyshev", "falloff": "fall-off"}


#: The group kinds that fit exactly into one record, each with the function that builds that record: a group of
#: (modified-)Arrhenius rates is one ``multi_arrhenius`` record, and a group of PLOG rates is one ``multi_plog``
#: record. Every other kind is skipped whole (no member is sent: TCKDB never sums separate kinetics records, so a
#: member sent alone would read as the whole rate). This is the one place to switch a kind on or back off. A merged
#: kind is still skipped when its members are not one reaction as written, disagree on the third body, or carry an
#: auxiliary line the record cannot hold.
_GROUP_MERGERS = {"arrhenius": _merge_multi_arrhenius, "plog": _merge_multi_plog}

#: The record form a mergeable kind becomes, for the messages.
_RECORD_FORM = {"arrhenius": "multi-Arrhenius", "plog": "multi-PLOG"}

_KIND_REASONS = {
    "falloff": "the members are fall-off rates and TCKDB has no single record form that sums them yet",
    "chebyshev": "the members are Chebyshev rates and TCKDB has no single record form that sums them yet",
}


def _group_kind(members: list[NormalizedReaction]) -> str:
    forms = {_RATE_FORM[m.model_kind] for m in members}
    return forms.pop() if len(forms) == 1 else "mixed"


def _dropped_aux_keywords(rxn: NormalizedReaction) -> list[str]:
    """The auxiliary keywords of a reaction that no payload states (``REV/``, ``FORD/``, ``RORD/``, ``LT/``, ...)."""
    keywords = ["REV"] if rxn.has_explicit_reverse else []
    for text in rxn.unsupported_aux:
        word = text.split("/", 1)[0].split(None, 1)[0].upper() if text.strip() else "?"
        keywords.append(word.encode("ascii", "backslashreplace").decode("ascii"))
    return keywords


def _group_skip_reason(kind: str, members: list[NormalizedReaction]) -> str | None:
    """Why a DUPLICATE group is not sent, or ``None`` when it fits into one record."""
    if kind not in _GROUP_MERGERS:
        if kind == "mixed":
            forms = ", ".join(
                f"{_FORM_NAME[_RATE_FORM[m.model_kind]]} (line {m.line_no})" for m in members
            )
            return f"the members have different rate forms ({forms}) and no single record form holds them"
        return _KIND_REASONS.get(kind, f"the members are {_FORM_NAME.get(kind, kind)} rates that no record form holds")
    if len({_duplicate_key(m) for m in members}) > 1:
        return (
            "the members write the reaction differently (reversibility or swapped sides), so they are not the "
            "same reaction in TCKDB and cannot be one record"
        )
    if not _members_agree_third_body(members):
        return (
            "the members disagree on the third-body context (is_third_body, collider or efficiencies differ "
            f"across the duplicate lines), which one {_RECORD_FORM[kind]} record cannot state per term"
        )
    lossy = [
        f"{kw} (reaction on line {m.line_no})" for m in members for kw in _dropped_aux_keywords(m)
    ]
    if lossy:
        return (
            f"a member carries an auxiliary line the record cannot hold, so the merge would not be exact: "
            f"{', '.join(lossy)}"
        )
    return None


def _skipped_group(
    kind: str,
    reason: str,
    members: list[NormalizedReaction],
    first_ast: Reaction,
    declared: frozenset[str],
    unmarked: list[NormalizedReaction],
) -> SkippedDuplicateGroup:
    lines = [m.line_no for m in members if m.line_no is not None]
    unmarked_lines = [m.line_no for m in unmarked if m.line_no is not None]
    equation = _eq(first_ast, declared)
    also = (
        f"; the same reaction without DUPLICATE on line{'s' if len(unmarked_lines) != 1 else ''} "
        f"{', '.join(map(str, unmarked_lines))} is left out with it"
        if unmarked_lines
        else ""
    )
    message = coded(
        ChemkinWarning.DUPLICATE_GROUP_NOT_SENT,
        f"CHEMKIN DUPLICATE group '{equation}' ({len(members)} reactions"
        + (f", lines {', '.join(map(str, lines))}" if lines else "")
        + f"{also}) not sent: {reason}. No member is sent as the reaction's rate, because TCKDB never sums "
        "separate kinetics records and a lone member would read as the whole rate; the rest of the mechanism "
        "is sent.",
    )
    return SkippedDuplicateGroup(equation, lines, kind, reason, message, unmarked_lines)


def _collapse_duplicates(
    reactions: list[NormalizedReaction],
    asts: list[Reaction],
    declared: frozenset[str] = frozenset(),
) -> tuple[list[NormalizedReaction], list[SkippedDuplicateGroup]]:
    """Resolve each DUPLICATE group, preserving first-occurrence order.

    A group (``duplicates.duplicate_groups``: two or more marked reactions that are the same reaction as written,
    whatever their rate forms) that fits exactly into one record (``_GROUP_MERGERS``) becomes that record. Every
    other group is skipped whole and reported, together with the unmarked repeats of its reaction (sent alone, one
    of them would read as the whole rate). A group that has an unmarked repeat is not exact as one record either, and
    is skipped with it. A reaction that is not marked, and a marked one with no partner, passes
    through unchanged. ``asts`` are the parsed reactions ``reactions`` was normalized from, in the same order.
    """
    first_of: dict[int, list[int]] = {}
    in_group: set[int] = set()
    for idxs in duplicate_groups(asts):
        if len(idxs) >= 2:
            first_of[idxs[0]] = idxs
            in_group.update(idxs)

    out: list[NormalizedReaction] = []
    skipped: list[SkippedDuplicateGroup] = []
    left_out: set[int] = set()
    plan: dict[int, tuple[str, str, list[int]]] = {}
    unmarked = unmarked_by_participants(asts)
    for first, idxs in first_of.items():
        members = [reactions[j] for j in idxs]
        kind = _group_kind(members)
        reason = _group_skip_reason(kind, members)
        # Whether a group is skipped must not depend on file order, so the decision uses every unmarked repeat; a
        # line is named in (and left out with) the first group that finds it.
        every_repeat = unmarked_repeats(asts, idxs, unmarked)
        repeats = [j for j in every_repeat if j not in left_out]
        if reason is None and every_repeat:
            # One record beside a separate record of the same reaction is a partial rate, not the group's sum.
            where = ", ".join(str(reactions[j].line_no) for j in every_repeat)
            reason = (
                f"the same reaction is also written without DUPLICATE (line(s) {where}), so one record of the "
                "group would sit beside a separate record of that reaction as a partial rate"
            )
        if reason is not None:
            left_out.update(repeats)
            plan[first] = (kind, reason, repeats)
    for i, rxn in enumerate(reactions):
        if i in left_out:
            continue
        if i not in in_group:
            out.append(rxn)
            continue
        if i not in first_of:
            continue  # a later member: handled with its group's first
        members = [reactions[j] for j in first_of[i]]
        if i in plan:
            kind, reason, repeats = plan[i]
            skipped.append(
                _skipped_group(kind, reason, members, asts[i], declared, [reactions[j] for j in repeats])
            )
            continue
        out.append(_GROUP_MERGERS[_group_kind(members)](members))
    return out, skipped


def normalize_mechanism(mech: Mechanism) -> NormalizedMechanism:
    """Normalize every reaction in the mechanism against its header units.

    A Chemkin ``DUPLICATE`` group of summable (modified-)Arrhenius rates is collapsed into a single
    ``multi_arrhenius`` reaction, and one of PLOG rates into a single ``multi_plog`` reaction. Every other DUPLICATE
    group is left out whole and listed in ``skipped_duplicate_groups``; every other reaction passes through
    one-to-one.
    """
    normalized = [
        normalize_reaction(rxn, mech.a_conc_basis, mech.ea_units)
        for rxn in mech.reactions
    ]
    reactions, skipped = _collapse_duplicates(normalized, mech.reactions, frozenset(mech.species_names))
    return NormalizedMechanism(reactions=reactions, mechanism=mech, skipped_duplicate_groups=skipped)
