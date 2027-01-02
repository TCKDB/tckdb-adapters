"""Kinetics payload builders of the ARC adapter.

The kinetics block of a reaction and the energy level its source calculations ran at.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from tckdb_schemas.utils import normalize_tunneling_model
from tckdb_arc.warning_codes import ArcWarning
from tckdb_core.level_rules import HF_OMISSIBLE_FIELDS, hf_omitted_fields as _hf_omitted_fields, method_identity_key
from tckdb_core import rules as _rules
from tckdb_core.kinetics_block import (
    MAX_ARRHENIUS_T0_K, T0_NOT_STATED, ArrheniusFinding, ArrheniusFindingKind, arrhenius_fields)
from tckdb_arc.self_check import _self_check
from tckdb_arc.levels import _thermo_energy_level
from tckdb_arc.kinetics import (
    _build_kinetics_source_calculations,
    _participant_electron_count,
    _stringify_tunneling_model,
)
from tckdb_arc._logging import get_logger

from tckdb_arc.core_aliases import arc_to_tckdb_a_units, arc_to_tckdb_ea_units
from tckdb_arc.level_payloads import _arc_level_to_tckdb_lot, _one_electron_hf_energy_note

logger = get_logger()


# ``BundleKineticsIn.t0_k``: 0 < t0_k <= 10000 K (tckdb-schemas 0.63); the bound is the core's.
_MAX_ARRHENIUS_T0_K = MAX_ARRHENIUS_T0_K

#: A kinetics record with none of these states no rate.
_KINETICS_SUBSTANTIVE_KEYS = ("A", "n", "Ea", "Tmin_k", "Tmax_k")

#: The key ARC's kinetics record uses for each quantity ``arrhenius_fields`` names in the contract's terms.
_ARC_KEY_BY_QUANTITY = {
    "a": "A", "n": "n", "t0_k": "T0_k", "ea": "Ea", "tmin_k": "Tmin_k", "tmax_k": "Tmax_k",
    "n_uncertainty": "dn", "d_ea": "dEa", "a_uncertainty": "dA"}


def _log_arrhenius_finding(finding: ArrheniusFinding, kinetics_record: Mapping[str, Any]) -> None:
    """Log what ``arrhenius_fields`` left out, in ARC's own terms (its keys, its unit strings)."""
    kind = finding.kind
    key = _ARC_KEY_BY_QUANTITY[finding.quantity]
    if kind is ArrheniusFindingKind.MALFORMED:
        logger.warning("TCKDB kinetics: malformed %s=%r (%s)", key, finding.value, finding.detail)
    elif kind is ArrheniusFindingKind.UNIT_NOT_RECOGNIZED and finding.quantity == "a":
        logger.warning(
            "TCKDB kinetics: A=%r has no recognized TCKDB unit "
            "(A_units=%r); omitting a/a_units rather than "
            "depositing a pre-exponential factor with no unit. "
            "Add the ARC string to _ARC_TO_TCKDB_A_UNITS if it is "
            "a legitimate unit, or fix the producer. The rest of "
            "the kinetics block is still built.",
            finding.value, kinetics_record.get("A_units"),
        )
    elif kind is ArrheniusFindingKind.UNIT_NOT_RECOGNIZED:
        logger.warning(
            "TCKDB kinetics: Ea=%r has no recognized TCKDB unit "
            "(Ea_units=%r); omitting reported_ea/reported_ea_units "
            "rather than depositing an activation energy with no "
            "unit. The rest of the kinetics block is still built.",
            finding.value, kinetics_record.get("Ea_units"),
        )
    elif kind is ArrheniusFindingKind.T0_UNUSABLE:
        logger.warning(
            "TCKDB kinetics: cannot state T0_k=%r (%s); omitting a/a_units.",
            finding.value, finding.detail,
        )
    elif kind is ArrheniusFindingKind.NON_POSITIVE:
        logger.warning(
            "TCKDB kinetics: %s=%r is non-positive; field will be omitted "
            "(server requires gt 0).", key, finding.value,
        )
    elif kind is ArrheniusFindingKind.D_EA_UNIT_AMBIGUOUS:
        logger.warning(
            "TCKDB kinetics: dEa=%r has no unambiguous unit to ship "
            "with (dEa_units=%r, Ea_units=%r, reported_ea_units on "
            "wire=%s); omitting d_reported_ea rather than depositing "
            "an uncertainty with no unit or a mismatched one.",
            finding.value, kinetics_record.get("dEa_units"), kinetics_record.get("Ea_units"),
            finding.context["reported_ea_units_sent"],
        )
    elif kind is ArrheniusFindingKind.A_UNCERTAINTY_BELOW_ONE:
        logger.debug(
            "TCKDB kinetics: dA=%r is below 1.0; multiplicative factors "
            "must be >= 1, so a_uncertainty will be omitted.",
            finding.value,
        )


def _unexplained_missing_kinetics(
    payload: Mapping[str, Any],
    stated_record: Mapping[str, Any],
    warnings: Sequence[Mapping[str, Any]],
    *,
    withheld: bool,
) -> str | None:
    """``'absent'``, ``'empty'`` or ``'unreadable'`` when the payload has no rate and nothing explains it.

    ``stated_record`` is the reaction record as the caller gave it, before any withholding;
    ``warnings`` is the current submit's sink. It may hold another reaction's G4 ``kinetics``
    warning (``_withhold_unreliable_energies_in_doc`` runs over every reaction of the document),
    so that withholding is passed as ``withheld``. ``None`` when the payload has a rate, or the
    adapter withheld it and said so (``withheld``, or ``kinetics_not_sent_a_not_positive``).
    """
    if payload.get("kinetics") or withheld:
        return None
    if any(w.get("code") == ArcWarning.KINETICS_NOT_SENT_A_NOT_POSITIVE.value for w in warnings):
        return None
    record = stated_record.get("kinetics")
    if record is None:
        return "absent"
    if not isinstance(record, Mapping):
        return "unreadable"
    if all(record.get(k) is None for k in _KINETICS_SUBSTANTIVE_KEYS):
        return "empty"
    return None


def _warn_kinetics_not_stated(
    warnings: list[dict[str, Any]], stated_record: Mapping[str, Any], *, state: str,
) -> None:
    """``kinetics_not_stated``: the reaction is sent without a rate that output.yml does not state."""
    label = stated_record.get("label") or "<unlabeled>"
    phrase = {
        "absent": "output.yml states no kinetics for it (kinetics is null or missing)",
        "empty": "its kinetics record in output.yml holds no A, n, Ea or temperature range",
        "unreadable": "its kinetics entry in output.yml is not a record",
    }[state]
    message = (
        f"Reaction {label!r} is sent without a rate coefficient: {phrase}. ARC writes no rate when a species or "
        "the transition state did not converge, when its rate step failed or when it discarded the rate it "
        "computed; arc.log says which. The rest of the reaction is sent as it is.")
    logger.warning("TCKDB %s: %s", ArcWarning.KINETICS_NOT_STATED.value, message)
    warnings.append(_self_check(
        ArcWarning.KINETICS_NOT_STATED.value, message, "kinetics",
        {"action": "reaction_sent_without_kinetics", "reaction": stated_record.get("label"),
         "ts_label": stated_record.get("ts_label"), "kinetics_record": state}))


def _build_kinetics_block(
    *,
    kinetics_record: Mapping[str, Any],
    reactant_keys: list[str],
    product_keys: list[str],
    actor_calc_keys: Mapping[str, Mapping[str, str]],
    ts_calc_keys: Mapping[str, str],
    long_kinetic_description: str | None = None,
    schema_1_3: bool = False,
    warnings: list[dict[str, Any]] | None = None,
    field: str = "kinetics[0]",
) -> dict[str, Any] | None:
    """Build a ``BundleKineticsIn``-shaped dict from ARC kinetics.

    ``schema_1_3`` (an output.yml 1.3 document) also reads the kinetics run's
    ``comment`` (Arkane's comment on the fitted expression, verbatim),
    ``ts_validation`` (ARC's summary for a rate computed from a TS that failed
    its IRC check) and ``atom_corrections_applied`` (the atom-energy switch of
    the Arkane kinetics run) into the kinetics ``note``: ``BundleKineticsIn`` has
    a free-text ``note`` and no structured field for any of the three.

    Mapping (ARC → TCKDB):
        A, T0_k, n  → a = A (unnormalised), t0_k = T0_k when it is not 1 K, n
                      (RMG uses (T/T0)**n; TCKDB's ``t0_k``, 0.63, carries the T0)
        A_units     → a_units (via :func:`arc_to_tckdb_a_units`)
        n           → n
        Ea          → reported_ea
        Ea_units    → reported_ea_units (via :func:`arc_to_tckdb_ea_units`)
        Tmin_k      → tmin_k
        Tmax_k      → tmax_k
        dn          → n_uncertainty
        dEa         → d_reported_ea (only when dEa_units == Ea_units;
                      the live schema has no d_reported_ea_units field,
                      so dEa is only safe to emit when its units agree
                      with Ea's)
        dA          → a_uncertainty (+ a_uncertainty_kind="multiplicative")
                      Arkane/ARC dA is a multiplicative factor f, with
                      the true value bracketed by [A/f, A*f]. TCKDB's
                      ``KineticsUncertaintyKind`` exposes that semantic
                      explicitly, so the producer preserves dA verbatim
                      rather than dropping or re-encoding it. dA < 1.0
                      is omitted (server rejects multiplicative factors
                      below 1).

    ``source_calculations`` is populated from each actor's emitted
    sp/ts_sp/ts_freq/ts_irc keys. Reactant/product freq calcs are
    deliberately *not* linked as ``role=freq`` — in v0 kinetics that
    role is reserved for the TS frequency.

    Returns ``None`` when neither A nor Ea is populated — TCKDB's
    ``BundleKineticsIn`` allows empty kinetics, but a totally empty
    record is just noise and easier to omit than to send.

    Also returns ``None`` when the A ARC states is zero, negative or not finite, whether or not
    ``a`` would be sent (a missing unit or an unusable T0 drops it): a lone Arrhenius expression
    needs a finite A above zero (TCKDB 0.210, 422 ``kinetics_arrhenius_a_not_positive``), and the
    adapter asks tckdb-schemas' own ``arrhenius_a_refusal`` rather than a rule of its own. The whole
    record is withheld (``kinetics_not_sent_a_not_positive`` is appended to ``warnings``,
    carrying the server's code and context); the reaction's other records are unaffected.

    When ``A`` (or ``Ea``) is present but its unit string doesn't map to
    a TCKDB enum (missing or unrecognized), the magnitude is *never*
    deposited without its unit — but the failure is scoped to that one
    field, not to the whole bundle. ``a``/``a_units`` (or
    ``reported_ea``/``reported_ea_units``) are both omitted and a
    WARNING is logged; ``n``, the other of A/Ea, ``Tmin_k``/``Tmax_k``
    and the rest of the kinetics block are still built and returned.
    Raising here would abort ``_build_computed_reaction_payload``
    entirely (the call site is unguarded) and discard the reaction's
    species blocks, TS block, geometries, IRC and path-search data for
    the sake of one optional rate-coefficient field — a
    disproportionate response to an unresolvable unit string.
    """
    has_substantive_field = any(
        kinetics_record.get(k) is not None
        for k in _KINETICS_SUBSTANTIVE_KEYS
    )
    if not has_substantive_field:
        return None

    block: dict[str, Any] = {
        "reactant_keys": list(reactant_keys),
        "product_keys": list(product_keys),
        "model_kind": "modified_arrhenius",
    }

    # The rate's numbers and units become the Arrhenius fields in ``tckdb_core.kinetics_block``; this
    # function resolves ARC's unit strings to TCKDB's enums (a unit ARC states that the map does not
    # recognise leaves the magnitude out, never sent without its unit), hands over ARC's values, and words
    # what the core reports it left out. ``A_units`` is null in a routine, valid ARC document (ARC's own
    # schema allows it), so a missing unit omits ``a``/``a_units`` and logs a WARNING rather than raising: a
    # single unresolvable unit on an optional field must not abort the whole reaction bundle.
    ea_units = arc_to_tckdb_ea_units(kinetics_record.get("Ea_units"))
    dea = kinetics_record.get("dEa")
    dea_units_raw = kinetics_record.get("dEa_units")
    result = arrhenius_fields(
        a=kinetics_record.get("A"),
        a_units=arc_to_tckdb_a_units(kinetics_record.get("A_units")),
        n=kinetics_record.get("n"),
        t0_k=kinetics_record["T0_k"] if "T0_k" in kinetics_record else T0_NOT_STATED,
        ea=kinetics_record.get("Ea"),
        ea_units=ea_units,
        tmin_k=kinetics_record.get("Tmin_k"),
        tmax_k=kinetics_record.get("Tmax_k"),
        n_uncertainty=kinetics_record.get("dn"),
        d_ea=dea,
        # TCKDB has one Ea unit per kinetics row: ARC's dEa_units, when it states one, must be that unit.
        d_ea_units=arc_to_tckdb_ea_units(dea_units_raw) if dea is not None and dea_units_raw else ea_units,
        a_uncertainty=kinetics_record.get("dA"),
        field=field,
    )
    for finding in result.findings:
        _log_arrhenius_finding(finding, kinetics_record)
        if finding.kind is ArrheniusFindingKind.A_NOT_POSITIVE:
            message = (
                f"The kinetics record is not sent: its pre-exponential factor A is {finding.value!r}, "
                "and TCKDB refuses a lone Arrhenius expression whose A is not a finite number above "
                f"zero ({finding.detail}). The reaction's other records are sent.")
            logger.warning("TCKDB kinetics: %s", message)
            if warnings is not None:
                warnings.append(_self_check(
                    ArcWarning.KINETICS_NOT_SENT_A_NOT_POSITIVE.value, message, f"{field}.a",
                    {"action": "kinetics_not_sent", "server_code": finding.detail, **finding.context}))
    if result.fields is None:
        return None
    block.update(result.fields)

    # Tunneling method ARC applied to the fit (currently always Eckart;
    # surfaced through output.yml so the adapter doesn't have to hardcode
    # the constant alongside the producer template). Absent → omit the
    # field for backward compat with older output.yml versions. The
    # contract's ``TunnelingModel`` enum holds lowercase tokens; send the
    # token the server's own ``normalize_tunneling_model`` would store
    # (ARC's "Eckart" is ``eckart``, an unknown label ``other``), so the
    # payload matches the shipped JSON Schema, not just the lenient model.
    tunneling_label = normalize_tunneling_model(
        _stringify_tunneling_model(kinetics_record.get("tunneling"))
    )
    if tunneling_label:
        block["tunneling_model"] = tunneling_label

    # ``degeneracy`` is not sent: ARC's kinetics record has no degeneracy key
    # (arc/output.py::_rxn_to_dict), TCKDB reads a missing value as NULL, and
    # the producer must not default it to 1 or infer it from stoichiometry.
    #
    # Free-form note: the reaction-level ``long_kinetic_description`` is what
    # ARC writes (there is no ``kinetics.note``); it feeds TCKDB's
    # ``KineticsCreate.note`` slot.
    note_parts: list[str] = []
    if isinstance(long_kinetic_description, str) and long_kinetic_description.strip():
        note_parts.append(long_kinetic_description.strip())
    if schema_1_3:
        # The comment is Arkane's, verbatim, and for a rate whose TS failed the
        # IRC check it already ends in the ``ts_validation`` marker; the marker
        # is added only when the comment does not carry it. The switch states
        # what the run's E0s are (an absolute energy plus ZPE when off); a
        # barrier fitted within one run is unaffected either way.
        comment = kinetics_record.get("comment")
        comment = comment.strip() if isinstance(comment, str) else ""
        if comment:
            note_parts.append(comment)
        ts_validation = kinetics_record.get("ts_validation")
        ts_validation = ts_validation.strip() if isinstance(ts_validation, str) else ""
        if ts_validation and ts_validation not in comment:
            note_parts.append(ts_validation)
        switch = kinetics_record.get("atom_corrections_applied")
        if isinstance(switch, bool):
            note_parts.append(
                "Arkane kinetics run atom energy corrections: "
                + ("applied." if switch else "not applied (E0 values are absolute "
                   "electronic energy plus ZPE)."))
    if note_parts:
        block["note"] = "\n".join(note_parts)

    sources = _build_kinetics_source_calculations(
        reactant_keys=reactant_keys,
        product_keys=product_keys,
        actor_calc_keys=actor_calc_keys,
        ts_calc_keys=ts_calc_keys,
    )
    if sources:
        block["source_calculations"] = sources

    return block


def _kinetics_energy_level(
    *,
    output_doc: Mapping[str, Any],
    kinetics_block: Mapping[str, Any],
    reactant_keys: Sequence[str],
    product_keys: Sequence[str],
    key_by_label: Mapping[str, str],
    species_index: Mapping[str, Mapping[str, Any]],
    ts_record: Mapping[str, Any] | None,
    calculations: Mapping[str, Mapping[str, Any]],
    multiplicities: Mapping[str, int],
    electron_counts: Mapping[str, int | None] | None = None,
    warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """The ``energy_level_of_theory`` to declare on a kinetics block, or ``None``.

    The rule is TCKDB's (``kinetics_energy_level_violation``, tckdb-schemas 0.161) and lives in
    :func:`tckdb_core.rules.kinetics_energy_level_assessment`: spin treatment is judged per
    participant (closed-shell links never constrain it, the open-shell links must share one
    reference, which the declaration names). The ARC part is stating the level each linked energy
    came from: for the reactants and products the level their record states
    (``_thermo_energy_level``: the sp level, or the composite method), and for the transition
    state its own. One participant ARC cannot attribute a level to (adaptive runs) means nothing
    is declared. ``multiplicities`` (calculation key to the owning participant's multiplicity)
    and each sp calculation's own ``spin_diagnostic.s_squared`` are the facts the spin judgement
    needs; an unrestricted singlet for which ARC states no ``<S**2>`` counts as open-shell, as it
    does in TCKDB. Open-shell links computed with different references declare nothing and say so
    (``kinetics_energy_level_spin_mixed``).

    A one-electron participant computed at Hartree-Fock in the same basis (ORCA cannot run a
    correlated method on one electron; every correlation term vanishes, so HF with exact integrals equals
    the correlated energy in the same orbital basis, less the CABS singles correction of an F12 level)
    may differ from the
    declared correlated level in ``method``, the correlation-only qualifiers ``pno_truncation`` and
    ``core_treatment``, and the ``ri_approximation``, ``aux_basis`` and ``cabs_basis`` it leaves unstated where
    the declared level states them (an exact-integral energy; a value it states must equal the declared one);
    ``electron_counts`` (calculation key to the
    owner's electrons) and the stated levels' own counts gate it, and using it is reported
    (``one_electron_hf_substitution``).
    """
    links = kinetics_block.get("source_calculations") or ()
    roles = {link.get("role") for link in links}
    stated: list[Mapping[str, Any] | None] = []
    stated_counts: list[int | None] = []
    labels_by_key = {key: label for label, key in key_by_label.items()}
    for key in {*reactant_keys, *product_keys}:
        if not any(r in roles for r in ("reactant_energy", "product_energy")):
            break
        record = species_index.get(labels_by_key.get(key))
        level = _thermo_energy_level(output_doc, record) if record is not None else None
        stated.append(_arc_level_to_tckdb_lot(level) if isinstance(level, Mapping) else None)
        stated_counts.append(_participant_electron_count(record))
    if "ts_energy" in roles:
        level = _thermo_energy_level(output_doc, ts_record) if ts_record is not None else None
        stated.append(_arc_level_to_tckdb_lot(level) if isinstance(level, Mapping) else None)
        stated_counts.append(_participant_electron_count(ts_record))
    assessment = _rules.kinetics_energy_level_assessment(
        links, calculations=calculations, stated_levels=stated, multiplicities=multiplicities,
        electron_counts=electron_counts, stated_electron_counts=stated_counts)
    if assessment.one_electron_hf_calculations and assessment.level is not None and warnings is not None:
        context: dict[str, Any] = {
            "action": "one_electron_hf_energy_accepted",
            "calculation_keys": list(assessment.one_electron_hf_calculations)}
        f12_level = "f12" in method_identity_key(str(assessment.level.get("method") or ""))
        # The ri_approximation the substituted calculations' own levels state (from their decks); text only.
        ri_approximations = tuple(dict.fromkeys(
            str(level["ri_approximation"])
            for key in assessment.one_electron_hf_calculations
            for level in [(calculations.get(key) or {}).get("level_of_theory")]
            if isinstance(level, Mapping) and level.get("ri_approximation")))
        # What those levels leave out of the declared level (an exact-integral energy), by field, in the rule's order.
        left_out = {
            field for key in assessment.one_electron_hf_calculations
            for level in [(calculations.get(key) or {}).get("level_of_theory")]
            if isinstance(level, Mapping)
            for field in _hf_omitted_fields(level, assessment.level)}
        omitted = tuple(field for field in HF_OMISSIBLE_FIELDS if field in left_out)
        message = (
            "The kinetics energy level is declared as the correlated level the other participants "
            "share; the energies of the one-electron participants (calculations "
            f"{', '.join(assessment.one_electron_hf_calculations)}) were computed at Hartree-Fock in "
            f"the same basis. {_one_electron_hf_energy_note(f12_level, ri_approximations, omitted)}")
        if f12_level:
            context["cabs_singles_correction"] = "absent"
        warnings.append(_self_check(
            ArcWarning.ONE_ELECTRON_HF_SUBSTITUTION.value, message,
            "kinetics[0].energy_level_of_theory", context))
    if assessment.qualifier_differing_calculations and warnings is not None:
        warnings.append(_self_check(
            ArcWarning.KINETICS_ENERGY_LEVEL_QUALIFIERS_DIFFER.value,
            "No energy level of theory was declared on the kinetics block: the energy levels of "
            f"its links (calculations {', '.join(assessment.qualifier_differing_calculations)}) "
            "differ from the others' only in a typed level qualifier (pno_truncation, "
            "ri_approximation, relativistic_hamiltonian or core_treatment) that the deck of one "
            "job states and the other's does not. TCKDB resolves them as different levels and "
            "refuses a declared kinetics level that is not every link's "
            "(kinetics_energy_level_contradiction).",
            "kinetics[0].energy_level_of_theory",
            {"action": "energy_level_not_declared",
             "calculation_keys": list(assessment.qualifier_differing_calculations)}))
    if assessment.refinement_differing_calculations and warnings is not None:
        warnings.append(_self_check(
            ArcWarning.KINETICS_ENERGY_LEVEL_REFINEMENT_DIFFERS.value,
            "No energy level of theory was declared on the kinetics block: the energy levels of "
            f"its links (calculations {', '.join(assessment.refinement_differing_calculations)}) "
            "differ from the others' only in the refinement of the method (for example mrci+q beside "
            "mrci). TCKDB resolves them as different levels and refuses a declared kinetics level "
            "that is not every link's (kinetics_energy_level_contradiction).",
            "kinetics[0].energy_level_of_theory",
            {"action": "energy_level_not_declared",
             "calculation_keys": list(assessment.refinement_differing_calculations)}))
    if assessment.mixed_spin_calculations and warnings is not None:
        warnings.append(_self_check(
            ArcWarning.KINETICS_ENERGY_LEVEL_SPIN_MIXED.value,
            "No energy level of theory was declared on the kinetics block: its open-shell "
            "participants' energies were computed with different spin treatments "
            f"(calculations {', '.join(assessment.mixed_spin_calculations)}), and unrestricted and "
            "restricted-open references are different levels for an open-shell species, which TCKDB "
            "refuses (kinetics_energy_level_contradiction, open_shell_reference_mixed).",
            "kinetics[0].energy_level_of_theory",
            {"action": "energy_level_not_declared",
             "calculation_keys": list(assessment.mixed_spin_calculations)}))
    return assessment.level
