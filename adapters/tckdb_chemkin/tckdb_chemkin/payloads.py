"""Stage 4: build TCKDB upload payloads from the normalized AST + identities.

Emits plain JSON-serialisable dicts matching the backend upload schemas
(``KineticsUploadRequest``, ``ThermoUploadRequest``, ``TransportUploadRequest``)
so the generic ``tckdb-client`` can POST them directly. No backend imports —
the dict shapes are the contract, verified in tests.

NASA coefficient mapping (see module note): CHEMKIN coefficients 1-7 apply to
the *upper* temperature interval and 8-14 to the *lower* interval. Per the
importer task's field definition, TCKDB ``a1..a7`` carry the **high** range and
``b1..b7`` the **low** range. This single mapping lives here (``_nasa_payload``)
so it is a one-line flip if the backend semantics turn out to be the reverse
(the backend schema docstring currently labels ``a*`` low / ``b*`` high — see
the importer's final report note).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tckdb_schemas.thermo_declarations import thermo_declaration_error

from .ast import Mechanism, ThermoEntry, TransportEntry
from .duplicates import duplicate_flag_warnings
from .forms import MODEL_CHEBYSHEV
from .identity import IdentityResolver, ResolvedSpecies
from .identity_key import one_species_warnings
from .warning_codes import ChemkinWarning, coded
from .duplicates import NOT_SENT_WITH_GROUP
from .sum_check import KineticsVerdict, judge_kinetics_payload, stored_warning_message, withheld_message, withheld_reason
from .normalizer import (
    NormalizedMechanism,
    NormalizedReaction,
    SkippedDuplicateGroup,
    normalize_mechanism,
)


@dataclass
class ImportConfig:
    """Per-import provenance / origin knobs (spec §8)."""

    scientific_origin: str = "experimental"
    mechanism_name: str | None = None
    mechanism_version: str | None = None
    literature: dict | None = None  # a LiteratureUploadRequest-shaped dict

    def workflow_tool_release(self) -> dict | None:
        if not self.mechanism_name:
            return None
        ref: dict = {"name": self.mechanism_name}
        if self.mechanism_version:
            ref["version"] = self.mechanism_version
        return ref


# ---------------------------------------------------------------------------
# Thermo
# ---------------------------------------------------------------------------


def _nasa_payload(entry: ThermoEntry) -> dict:
    """NASA-7 block.

    TCKDB convention (verified against ``tckdb_schemas.thermo.ThermoNASABase``
    and the read serialization ``scientific_read/thermo.py``): ``a1..a7`` are
    the LOW-temperature coefficients, ``b1..b7`` are the HIGH-temperature
    coefficients. In the CHEMKIN NASA-7 layout the HIGH-temperature block is
    listed first (``coeffs_high``) and the LOW-temperature block second
    (``coeffs_low``). Hence: coeffs_low -> a*, coeffs_high -> b*.
    """
    payload = {
        "t_low": entry.t_low,
        "t_mid": entry.t_common,
        "t_high": entry.t_high,
    }
    for i in range(7):
        payload[f"a{i + 1}"] = entry.coeffs_low[i]
        payload[f"b{i + 1}"] = entry.coeffs_high[i]
    return payload


#: The phase letter of a card -> the phase the payload states; another letter states none. A blank phase
#: column is read as gas (the CHEMKIN default for a NASA-7 card in a gas-phase mechanism, which this package reads
#: only) and reported once per import (``thermo_blank_phase_read_as_gas``).
_PHASES = {"": "gas", "G": "gas", "L": "liquid", "S": "solid"}

#: The CHEMKIN format defines a NASA-7 polynomial as the standard ideal-gas ensemble.
_THERMO_TARGET = {"kind": "equilibrium_ensemble", "declared_by": "chemkin_format"}


def thermo_withheld_reason(entry: ThermoEntry) -> str | None:
    """Why a card's thermo is not sent, or ``None`` when it is.

    A card whose phase column is blank is read as gas phase and is sent. Every thermo block this adapter
    sends states ``thermodynamic_target``, and TCKDB accepts ``declared_by: chemkin_format`` only on a
    gas-phase NASA-7 record (``tckdb_schemas.thermo_declarations.thermo_declaration_error``, the rule TCKDB runs
    on the upload). The file states no target for any other card (liquid, solid or another letter), and none is
    made up here, so the block is not sent.
    """
    candidate = {"phase": _PHASES.get(entry.phase.strip().upper()), "nasa": True, "thermodynamic_target": _THERMO_TARGET}
    if thermo_declaration_error(candidate) is None:
        return None
    letter = entry.phase.strip().upper()
    if letter == "L":
        stated = "phase liquid"
    elif letter == "S":
        stated = "phase solid"
    else:
        stated = f"the phase letter {ascii(entry.phase)}, which is not G, L or S"
    return (
        "TCKDB takes the thermodynamic target of a CHEMKIN NASA-7 record only when the record is gas phase, "
        f"and this card states {stated}."
    )


def build_thermo_payload(
    entry: ThermoEntry,
    species: ResolvedSpecies,
    config: ImportConfig,
) -> dict:
    """Build a ``ThermoUploadRequest`` dict for one species.

    :raises ValueError: when the card is not gas phase (see :func:`thermo_withheld_reason`); the file states
        no thermodynamic target for it, and none is made up.
    """
    reason = thermo_withheld_reason(entry)
    if reason is not None:
        raise ValueError(f"Thermo of species {ascii(entry.name)} cannot be built: {reason}")
    payload: dict = {
        "species_entry": species.identity_payload(),
        "scientific_origin": config.scientific_origin,
        # The supported CHEMKIN NASA7 profile is referenced to 1 atm.
        "phase": "gas",
        "reference_pressure_bar": 1.01325,
        # CHEMKIN's NASA-7 thermodynamic format is formation-referenced by
        # definition (the polynomial's constant of integration IS the
        # standard enthalpy of formation at 298.15 K -- see the NASA-7
        # spec and every CHEMKIN/Cantera/Arkane consumer of it); asserting
        # the declaration here is not a guess the way it would be for a
        # source whose convention this adapter cannot actually know.
        "enthalpy_reference_kind": "formation_298k",
        "nasa": _nasa_payload(entry),
        "tmin_k": entry.t_low,
        "tmax_k": entry.t_high,
        "thermodynamic_target": dict(_THERMO_TARGET),
    }
    if config.literature:
        payload["literature"] = config.literature
    wtr = config.workflow_tool_release()
    if wtr:
        payload["workflow_tool_release"] = wtr
    return payload


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------


def build_transport_payload(
    entry: TransportEntry,
    species: ResolvedSpecies,
    config: ImportConfig,
) -> dict:
    """Build a ``TransportUploadRequest`` dict for one species."""
    payload: dict = {
        "species_entry": species.identity_payload(),
        "scientific_origin": config.scientific_origin,
        "sigma_angstrom": entry.sigma_angstrom,
        "epsilon_over_k_k": entry.eps_over_k,
        "dipole_debye": entry.dipole_debye,
        "polarizability_angstrom3": entry.polarizability_angstrom3,
        "rotational_relaxation": entry.rot_relaxation,
    }
    if config.literature:
        payload["literature"] = config.literature
    wtr = config.workflow_tool_release()
    if wtr:
        payload["workflow_tool_release"] = wtr
    return payload


# ---------------------------------------------------------------------------
# Kinetics
# ---------------------------------------------------------------------------


def _participants(
    names: list[str], resolved: dict[str, ResolvedSpecies]
) -> list[dict]:
    return [{"species_entry": resolved[name].identity_payload()} for name in names]


def _falloff_payload(rxn: NormalizedReaction) -> dict:
    fo = rxn.falloff
    assert fo is not None
    payload: dict = {
        "low_a": fo.low_a,
        "low_a_units": fo.low_a_units,
        "low_n": fo.low_n,
        "low_ea_kj_mol": fo.low_ea_kj_mol,
    }
    for name in ("troe_alpha", "troe_t3", "troe_t1", "troe_t2",
                 "sri_a", "sri_b", "sri_c", "sri_d", "sri_e"):
        val = getattr(fo, name)
        if val is not None:
            payload[name] = val
    return payload


def build_kinetics_payload(
    rxn: NormalizedReaction,
    resolved: dict[str, ResolvedSpecies],
    config: ImportConfig,
) -> dict:
    """Build a ``KineticsUploadRequest`` dict for one normalized reaction.

    Covers every §6 form: modified/plain Arrhenius, a ``multi_arrhenius`` sum
    or a ``multi_plog`` sum (a collapsed CHEMKIN ``DUPLICATE`` group), Lindemann/Troe/SRI falloff,
    third-body efficiencies, PLOG, and Chebyshev.

    ``direction`` is ``forward`` on every record and ``reversible`` repeats the arrow of its line. The reaction block
    carries no ``reversible``: TCKDB refuses it there (a reaction is one reaction whichever way it is written).
    Every A factor and the Chebyshev fit state their units (``a_units``, ``arrhenius_entries[].a_units``,
    ``plog_entries[].a_units``, ``plog_terms[][].a_units``, ``falloff.low_a_units``); a Chebyshev fit has no unit field of its own, so its
    units are the record's ``a_units``.

    A participant has no coefficient field, so a species that takes part n times is listed n
    times, in the order the equation writes it: ``2H2+O2=>2H2O`` sends ``H2, H2, O2`` and
    ``H2O, H2O``. The third body (``M``, ``(+M)`` or a ``(+X)`` collider) is never a participant.
    """
    reaction = {
        "reactants": _participants(rxn.reactant_occurrences, resolved),
        "products": _participants(rxn.product_occurrences, resolved),
    }
    payload: dict = {
        "reaction": reaction,
        "scientific_origin": config.scientific_origin,
        "model_kind": rxn.model_kind,
        # A CHEMKIN line gives the rate of the reaction as written, left to right.
        "direction": "forward",
    }
    # A line with its own ``REV/`` rate states no equilibrium reverse rate, so it states no ``reversible``.
    if not rxn.has_explicit_reverse:
        payload["reversible"] = rxn.reversible

    # A *simple* third-body reaction (bare ``+M`` collider, no falloff) has a
    # ``[M]`` term on the main line, so its main-line Arrhenius A-units are one
    # concentration order higher than the reactant molecularity. The backend
    # validator needs this flag to accept those units. Falloff reactions leave
    # it False: their main line is the high-pressure limit k∞ (marked by the
    # falloff block + model_kind), and the low-pressure k0 order is carried by
    # ``falloff.low_a_units``.
    if rxn.is_third_body and not rxn.is_falloff:
        payload["is_third_body"] = True

    # Top-level (high-pressure / plain) Arrhenius parameters.
    #
    # A Chebyshev reaction carries its full k(T,P) in the ``chebyshev`` block;
    # its CHEMKIN main line is a *required-but-ignored* placeholder that RMG
    # writes as a dummy ``1.0 0 0``. Persisting that placeholder as a real
    # Arrhenius rate would be a fabricated rate constant, so it is dropped
    # here (the exporter re-synthesises the placeholder main line on the way
    # out). Every other form keeps its main-line rate.
    if rxn.model_kind != MODEL_CHEBYSHEV:
        if rxn.a is not None:
            payload["a"] = rxn.a
            payload["a_units"] = rxn.a_units
        if rxn.n is not None:
            payload["n"] = rxn.n
        if rxn.reported_ea is not None:
            payload["reported_ea"] = rxn.reported_ea
            payload["reported_ea_units"] = rxn.reported_ea_units

    if rxn.falloff is not None:
        payload["falloff"] = _falloff_payload(rxn)

    if rxn.efficiencies:
        payload["third_body_efficiencies"] = [
            {
                "collider": resolved[name].identity_payload(),
                "efficiency": eff,
            }
            for name, eff in rxn.efficiencies.items()
        ]

    if rxn.plog:
        payload["plog_entries"] = [
            {
                "entry_index": p.entry_index,
                "pressure_bar": p.pressure_bar,
                "a": p.a,
                "a_units": p.a_units,
                "n": p.n,
                "ea_kj_mol": p.ea_kj_mol,
            }
            for p in rxn.plog
        ]

    # A collapsed CHEMKIN ``DUPLICATE`` group of PLOG rates -> one ``multi_plog`` rate: one term per member, each the
    # member's whole PLOG table in the shape of ``plog_entries`` (its own pressure grid; ``entry_index`` from 1 inside
    # the term). ``plog_entries``, a scalar ``a`` and ``is_third_body`` are not sent on it (TCKDB refuses them).
    if rxn.plog_terms:
        payload["plog_terms"] = [
            [
                {
                    "entry_index": p.entry_index,
                    "pressure_bar": p.pressure_bar,
                    "a": p.a,
                    "a_units": p.a_units,
                    "n": p.n,
                    "ea_kj_mol": p.ea_kj_mol,
                }
                for p in term
            ]
            for term in rxn.plog_terms
        ]

    # A collapsed CHEMKIN ``DUPLICATE`` group -> one ``multi_arrhenius`` rate
    # whose N summed modified-Arrhenius terms live here (scalar a/n/Ea stay
    # unset, per the backend upload contract). Each term's ``a_units`` shares
    # the reaction's main-line molecularity (validated backend-side).
    if rxn.arrhenius_entries:
        payload["arrhenius_entries"] = [
            {
                "entry_index": e.entry_index,
                "a": e.a,
                "a_units": e.a_units,
                "n": e.n,
                "reported_ea": e.reported_ea,
                "reported_ea_units": e.reported_ea_units,
            }
            for e in rxn.arrhenius_entries
        ]

    if rxn.chebyshev is not None:
        c = rxn.chebyshev
        # The fit has no unit field; its coefficients are read in the record's ``a_units``.
        payload["a_units"] = rxn.a_units
        payload["chebyshev"] = {
            "n_temperature": c.n_temperature,
            "n_pressure": c.n_pressure,
            "tmin_k": c.tmin_k,
            "tmax_k": c.tmax_k,
            "pmin_bar": c.pmin_bar,
            "pmax_bar": c.pmax_bar,
            "coefficients": c.coefficients,
        }

    if config.literature:
        payload["literature"] = config.literature
    wtr = config.workflow_tool_release()
    if wtr:
        payload["workflow_tool_release"] = wtr

    notes: list[str] = []
    if rxn.arrhenius_entries:
        notes.append(
            "CHEMKIN DUPLICATE group collapsed to a multi_arrhenius "
            f"sum of {len(rxn.arrhenius_entries)} modified-Arrhenius terms."
        )
    elif rxn.plog_terms:
        notes.append(
            "CHEMKIN DUPLICATE group collapsed to a multi_plog "
            f"sum of {len(rxn.plog_terms)} PLOG tables. The members' reaction-line Arrhenius expressions are not "
            "sent, because multi_plog has no field for them."
        )
    elif rxn.duplicate:
        notes.append("CHEMKIN DUPLICATE rate (append-only result row).")
    if rxn.is_third_body and not rxn.is_falloff:
        notes.append("Third-body (+M) reaction imported from CHEMKIN.")
    if rxn.falloff_collider and rxn.falloff_collider.upper() != "M":
        notes.append(
            f"Falloff third body is a specific collider: {rxn.falloff_collider}."
        )
    if notes:
        payload["note"] = " ".join(notes)

    return payload


# ---------------------------------------------------------------------------
# Whole-mechanism assembly
# ---------------------------------------------------------------------------


@dataclass
class BuiltPayloads:
    """All payloads produced from a mechanism, plus collected warnings."""

    thermo: list[dict]
    transport: list[dict]
    kinetics: list[dict]
    warnings: list[str]
    #: The cards whose thermo is not sent, as ``(CHEMKIN species name, phase letter as written)``, in file order.
    #: The CLI's run report lists them; each is also a ``thermo_not_sent_not_gas_phase`` warning.
    thermo_withheld: list[tuple[str, str]] = field(default_factory=list)
    #: The CHEMKIN species name of each ``thermo`` / ``transport`` payload, in the same order. The uploader ends the key of
    #: each of these records with a digest of this label.
    thermo_names: list[str] = field(default_factory=list)
    transport_names: list[str] = field(default_factory=list)
    #: Where each ``kinetics`` payload came from, in the same order, for an error message: the source line and the
    #: equation as CHEMKIN names the species (for example ``line 5: H + C3H4 <=> CH3 + C2H2``).
    kinetics_where: list[str] = field(default_factory=list)
    #: The kinetics records that are not sent because TCKDB would refuse them, as ``(where, the server's code)``, in
    #: file order. Each is also a coded warning (``kinetics_not_sent_*``).
    kinetics_withheld: list[tuple[str, str]] = field(default_factory=list)
    #: The DUPLICATE groups left out whole (no member is a ``kinetics`` payload), in file order. Each is also a
    #: ``duplicate_group_not_sent`` warning. Not in :meth:`counts`, which counts payloads.
    duplicate_groups_skipped: list[SkippedDuplicateGroup] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {
            "thermo": len(self.thermo),
            "transport": len(self.transport),
            "kinetics": len(self.kinetics),
        }


def build_all_payloads(
    mech: Mechanism,
    resolver: IdentityResolver,
    config: ImportConfig,
    normalized: NormalizedMechanism | None = None,
) -> BuiltPayloads:
    """Build thermo + transport + kinetics payloads for a whole mechanism.

    Identity is resolved up front (fail-loud, all-or-nothing). A CHEMKIN
    ``DUPLICATE`` group of summable Arrhenius rates is collapsed (in the
    normalizer) into a single ``multi_arrhenius`` kinetics payload carrying one
    term per line, and one of PLOG rates into a single ``multi_plog`` payload
    carrying one PLOG table per line; every other DUPLICATE group is skipped
    whole and reported (``duplicate_groups_skipped``), because TCKDB never sums
    separate records.
    """
    resolved = resolver.resolve_mechanism(mech)
    if normalized is None:
        normalized = normalize_mechanism(mech)

    # TCKDB's own rules on each kinetics payload, before anything is reported: a record it would refuse is not sent
    # (the rest of the mechanism is), and a warning it would store is reported. ``normalized.reactions`` has already
    # collapsed each CHEMKIN ``DUPLICATE`` group of summable (modified-)Arrhenius rates into one ``multi_arrhenius``
    # reaction and each of PLOG rates into one ``multi_plog`` reaction (spec section 6) and left out every other
    # DUPLICATE group, so this is one payload per logical reaction.
    judged: list[tuple[NormalizedReaction, str, dict, KineticsVerdict]] = []
    for rxn in normalized.reactions:
        arrow = "<=>" if rxn.reversible else "=>"
        equation = (
            f"{' + '.join(rxn.reactant_occurrences)} {arrow} {' + '.join(rxn.product_occurrences)}"
        ).encode("ascii", "backslashreplace").decode("ascii")
        where = f"line {rxn.line_no}: {equation}" if rxn.line_no is not None else equation
        payload = build_kinetics_payload(rxn, resolved, config)
        judged.append((rxn, where, payload, judge_kinetics_payload(payload)))

    # CHEMKIN names TCKDB stores as one species are reported, not merged: each is sent with its own drawing.
    warnings: list[str] = one_species_warnings(resolved)
    # The lines that are not sent, and why, so that a repeat or an orphan marker message does not say they are imported.
    not_sent: dict[int, str] = {}
    for g in normalized.skipped_duplicate_groups:
        for n in (*g.line_numbers, *g.unmarked_line_numbers):
            not_sent[n] = NOT_SENT_WITH_GROUP
    for rxn, _where, _payload, verdict in judged:
        if verdict.refusal is not None:
            # A merged record is made of several lines; every one of them is withheld with it.
            for n in rxn.member_line_numbers or ([rxn.line_no] if rxn.line_no is not None else []):
                not_sent[n] = withheld_reason(verdict.refusal[0])
    warnings.extend(duplicate_flag_warnings(mech.reactions, frozenset(mech.species_names), not_sent))
    warnings.extend(normalized.warnings)
    # What the parser read in a way the file does not state outright (see ``Mechanism.parse_warnings``).
    warnings.extend(mech.parse_warnings)

    thermo_payloads: list[dict] = []
    thermo_names: list[str] = []
    thermo_withheld: list[tuple[str, str]] = []
    blank_phase_names: list[str] = []
    for name, entry in mech.thermo.items():
        if name not in resolved:
            continue
        reason = thermo_withheld_reason(entry)
        if reason is not None:
            warnings.append(coded(
                ChemkinWarning.THERMO_NOT_SENT_NOT_GAS_PHASE, f"Thermo of species {ascii(name)} not sent: {reason}"))
            thermo_withheld.append((name, entry.phase))
            continue
        if not entry.phase.strip():
            blank_phase_names.append(name)
        thermo_names.append(name)
        thermo_payloads.append(
            build_thermo_payload(entry, resolved[name], config)
        )
    if blank_phase_names:
        # One warning for the import, not one per card.
        shown = ", ".join(ascii(n) for n in blank_phase_names[:5]) + (", ..." if len(blank_phase_names) > 5 else "")
        count = len(blank_phase_names)
        warnings.append(coded(
            ChemkinWarning.THERMO_BLANK_PHASE_READ_AS_GAS,
            f"{count} thermo card{'s' if count != 1 else ''} ({shown}) {'have' if count != 1 else 'has'} a blank "
            "phase column and "
            f"{'were' if count != 1 else 'was'} read as gas phase, sent with phase gas and the "
            "equilibrium_ensemble thermodynamic target declared by the CHEMKIN format."))

    transport_payloads: list[dict] = []
    transport_names: list[str] = []
    for name, entry in mech.transport.items():
        if name not in resolved:
            continue
        transport_names.append(name)
        transport_payloads.append(
            build_transport_payload(entry, resolved[name], config)
        )

    kinetics_payloads: list[dict] = []
    kinetics_where: list[str] = []
    kinetics_withheld: list[tuple[str, str]] = []
    for rxn, where, payload, verdict in judged:
        warnings.extend(rxn.warnings)
        if verdict.refusal is not None:
            code, context = verdict.refusal
            warnings.append(withheld_message(where, code, context, rxn.member_line_numbers))
            kinetics_withheld.append((where, code))
            continue
        group_fields = [*verdict.warning_fields, *[None] * (len(verdict.warnings) - len(verdict.warning_fields))]
        for (code, context), group_field in zip(verdict.warnings, group_fields):
            warnings.append(stored_warning_message(where, code, context, group_field, rxn.member_line_numbers))
        kinetics_where.append(where)
        kinetics_payloads.append(payload)

    return BuiltPayloads(
        thermo=thermo_payloads,
        transport=transport_payloads,
        kinetics=kinetics_payloads,
        warnings=warnings,
        thermo_withheld=thermo_withheld,
        thermo_names=thermo_names,
        transport_names=transport_names,
        kinetics_where=kinetics_where,
        kinetics_withheld=kinetics_withheld,
        duplicate_groups_skipped=list(normalized.skipped_duplicate_groups),
    )
