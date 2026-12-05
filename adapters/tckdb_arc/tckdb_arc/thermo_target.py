"""The ``thermodynamic_target`` of a species' thermo record, decided from facts ``output.yml`` states.

TCKDB asks every thermo record what its values describe: the thermally equilibrated ensemble of the
species' conformers (``equilibrium_ensemble``), or one conformer (``single_conformer``, named by the
``conformer_key`` of a conformer of the same upload). It never decides which. The adapter does, from
what ARC states about the species' rotors and graph and never from the species' SMILES or geometry,
and only from the facts of output 1.3 and 1.4:

* ``statmech`` used a rotor (a ``statmech.torsions`` entry whose ``treatment`` is ``hindered_rotor`` or
  ``free_rotor``, ``statmech.arkane_rotors_applied`` above zero, or an ``arkane_treatment`` that names a rotor
  treatment): ``equilibrium_ensemble``. A used rotor counts whether or not it is delocalised.
* otherwise ARC identified rotors that are not delocalised (``internal_rotors.identified`` minus
  ``internal_rotors.delocalised`` above zero) and ``statmech`` used none (``arkane_rotors_applied`` is 0 or
  ``arkane_treatment`` is ``rrho``): ``single_conformer`` naming the conformer the species upload is built from.
* otherwise ARC searched (``internal_rotors.searched``) and no rotor is left that is not delocalised: a ring
  (``is_cyclic`` true) is ``single_conformer`` naming that conformer, and no ring (``is_cyclic`` false) is
  ``equilibrium_ensemble``.

This is the order of TCKDB's own rule (``RotorFacts``, ``thermo_target_from_structure``: rotors used, then
non-delocalised scans, then the ring), applied to the facts ARC states. A single bond from a radical centre to
a pi system (the C-CH2 bond of the allyl radical) is not a rotor of the species' thermodynamics, and ARC counts
such bonds in ``internal_rotors.delocalised``: the identified rotors whose pivot bond is a multiple bond in some
resonance structure. Delocalised rotors only leave the second branch; they never turn a used rotor into a
non-rotor. A document whose ``internal_rotors`` has no ``delocalised`` key (output 1.4 from before ARC wrote it)
is read with no rotor excluded, and the declaration says so. A ``delocalised`` that is null beside identified
rotors (an ion, or resonance structures that could not be generated) does not say how many rotors are not
delocalised, so a species whose statistical mechanics used no rotor is refused; one that used a rotor does not
need the count. A ``delocalised`` above ``identified``, negative, or not an integer is a contradiction and is
refused.

``is_cyclic`` and ``internal_rotors`` (``delocalised`` included) are read from documents of schema 1.4 or later
only, and
``statmech.arkane_rotors_applied``, ``statmech.arkane_treatment`` and a torsion's ``treatment`` from
1.3 or later. Before 1.3 a torsion's ``treatment`` is a label ARC puts on every rotor whose scan succeeded
(``free_rotor`` or ``hindered_rotor`` from the rotor type), not the treatment Arkane applied; only from 1.3 does
the schema define it as the latter, so an older document states no treatment.

Anything else is a species the output does not let the adapter decide, and its record is refused: a
missing ``internal_rotors`` or ``searched: false`` (an output older than schema 1.4 states no rotor
count; it is decided only when a 1.3 document's ``arkane_rotors_applied``, ``arkane_treatment`` or torsion
treatment says a rotor was used), a null
``is_cyclic`` where the answer needs it, listed rotors whose treatment no field states, or facts that
contradict each other. A listed torsion is never read as a used one: only a stated ``treatment`` (or
``arkane_rotors_applied``) says the statistical mechanics used it. An empty
``statmech.torsions`` list is no statement either: ARC lists a rotor there only once its scan succeeded,
so it says nothing about the rotors ARC identified, and a species whose rotors are all unlisted is refused
unless ``arkane_rotors_applied`` or ``arkane_treatment`` says Arkane used none.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from tckdb_core.thermo_target import EQUILIBRIUM_ENSEMBLE, SINGLE_CONFORMER, thermodynamic_target

from tckdb_arc._logging import get_logger
from tckdb_arc.self_check import _self_check
from tckdb_arc.warning_codes import ArcWarning

logger = get_logger()

_W_THERMO_TARGET_DECLARED = ArcWarning.THERMO_TARGET_DECLARED.value
_W_THERMO_TARGET_NOT_DECIDABLE = ArcWarning.THERMO_TARGET_NOT_DECIDABLE.value

#: ``statmech.torsions[].treatment`` values that say Arkane treated the rotor as a mode.
_ROTOR_TREATMENTS = frozenset({"hindered_rotor", "free_rotor"})
#: ``statmech.arkane_treatment`` values that name at least one rotor mode.
_ROTOR_ARKANE_TREATMENTS = frozenset({"rrho_1d", "rrho_nd", "rrho_1d_nd"})

BRANCH_ROTOR_USED = "rotor_used"
BRANCH_ROTORS_NOT_USED = "rotors_identified_none_used"
BRANCH_NO_ROTOR_NO_RING = "no_rotor_no_ring"
BRANCH_RING_NO_ROTOR = "ring_no_rotor"


def _stated_count(value: Any) -> int | None:
    """``value`` when it is a non-negative integer (a bool is not one), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


@dataclass(frozen=True)
class ThermoTargetDecision:
    """What the facts say a species' thermo record states, or why they say nothing.

    ``target`` is the ``thermodynamic_target`` block; it is ``None`` exactly when ``refusal`` holds
    the reason. ``facts`` are the output.yml values the decision read, as the sidecar records them.
    """

    label: str
    facts: Mapping[str, Any] = field(default_factory=dict)
    target: dict[str, str] | None = None
    branch: str | None = None
    reason: str | None = None
    refusal: str | None = None


def _stated_facts(
    species_record: Mapping[str, Any], *, schema_1_3: bool, schema_1_4: bool,
) -> dict[str, Any]:
    """The output.yml values the rule reads, each ``None`` when the output does not state it.

    A key is read only from a document of the schema version that states it.
    """
    rotors = species_record.get("internal_rotors") if schema_1_4 else None
    rotors = rotors if isinstance(rotors, Mapping) else {}
    statmech = species_record.get("statmech")
    statmech = statmech if isinstance(statmech, Mapping) else {}
    torsions = statmech.get("torsions")
    listed = [t for t in torsions if isinstance(t, Mapping)] if isinstance(torsions, list) else None
    # A torsion's ``treatment`` is the one Arkane applied only from schema 1.3; before that it is ARC's own label.
    treatments = None if listed is None or not schema_1_3 else [t.get("treatment") for t in listed]
    is_cyclic = species_record.get("is_cyclic") if schema_1_4 else None
    searched = rotors.get("searched")
    stated = "delocalised" in rotors
    raw_delocalised = rotors.get("delocalised")
    identified = _stated_count(rotors.get("identified"))
    delocalised = _stated_count(raw_delocalised)
    if identified is None:
        effective = None
    elif not stated:
        effective = identified
    elif delocalised is not None and delocalised <= identified:
        effective = identified - delocalised
    elif delocalised is None and identified == 0:
        effective = 0
    else:
        effective = None
    return {
        "is_cyclic": is_cyclic if isinstance(is_cyclic, bool) else None,
        "internal_rotors.searched": searched if isinstance(searched, bool) else None,
        "internal_rotors.identified": identified,
        "internal_rotors.succeeded": _stated_count(rotors.get("succeeded")),
        "internal_rotors.delocalised_stated": stated,
        "internal_rotors.delocalised": delocalised,
        "internal_rotors.not_delocalised": effective,
        "statmech.torsions": None if listed is None else len(listed),
        "statmech.torsions.treatment": (
            None if treatments is None else
            [t if isinstance(t, str) else None for t in treatments]),
        "statmech.arkane_rotors_applied": (
            _stated_count(statmech.get("arkane_rotors_applied")) if schema_1_3 else None),
        "statmech.arkane_treatment": (
            statmech.get("arkane_treatment")
            if schema_1_3 and isinstance(statmech.get("arkane_treatment"), str) else None),
    }


def _stated_text(value: Any) -> str:
    return "not stated" if value is None else str(value)


def decide_thermo_target(
    species_record: Mapping[str, Any], *, conformer_key: str, schema_1_3: bool, schema_1_4: bool,
) -> ThermoTargetDecision:
    """The ``thermodynamic_target`` for ``species_record``'s thermo record, or the refusal.

    ``conformer_key`` is the key, in the same upload, of the conformer the species upload is built
    from (the one the thermo's source calculations belong to); a ``single_conformer`` names it.
    ``schema_1_3`` and ``schema_1_4`` say whether the document is of that version or later, which
    decides which keys are read.
    """
    label = str(species_record.get("label") or species_record.get("original_label") or "<unlabeled>")
    facts = _stated_facts(species_record, schema_1_3=schema_1_3, schema_1_4=schema_1_4)
    applied = facts["statmech.arkane_rotors_applied"]
    arkane_treatment = facts["statmech.arkane_treatment"]
    treatments = facts["statmech.torsions.treatment"]
    identified = facts["internal_rotors.identified"]
    searched = facts["internal_rotors.searched"]
    delocalised_stated = facts["internal_rotors.delocalised_stated"]
    delocalised = facts["internal_rotors.delocalised"]
    not_delocalised = facts["internal_rotors.not_delocalised"]

    used = [
        text for present, text in (
            (applied is not None and applied > 0,
             f"statmech.arkane_rotors_applied is {applied}"),
            (arkane_treatment in _ROTOR_ARKANE_TREATMENTS,
             f"statmech.arkane_treatment is {arkane_treatment}"),
            (treatments is not None and any(t in _ROTOR_TREATMENTS for t in treatments),
             "a statmech.torsions entry has a hindered_rotor or free_rotor treatment"),
        ) if present]
    none_used = [
        text for present, text in (
            (applied == 0, "statmech.arkane_rotors_applied is 0"),
            (arkane_treatment == "rrho", "statmech.arkane_treatment is rrho"),
        ) if present]

    def refuse(why: str) -> ThermoTargetDecision:
        return ThermoTargetDecision(label=label, facts=facts, refusal=why)

    if used and none_used:
        return refuse(
            "output.yml contradicts itself about whether the statistical mechanics used a rotor ("
            + "; ".join(used) + ", but " + "; ".join(none_used) + ")")
    stated_rotors = species_record.get("internal_rotors") if schema_1_4 else None
    raw = stated_rotors.get("delocalised") if isinstance(stated_rotors, Mapping) else None
    if raw is not None and (delocalised is None or (identified is not None and delocalised > identified)):
        return refuse(
            "output.yml states an internal_rotors.delocalised that contradicts the rotor count "
            f"(internal_rotors.delocalised is {raw!r}, "
            f"internal_rotors.identified is {_stated_text(identified)}): it must be a non-negative "
            "integer not above the identified count")
    if used and identified == 0:
        return refuse(
            "output.yml states that ARC identified no rotor (internal_rotors.identified is 0) and "
            "that the statistical mechanics used one (" + "; ".join(used) + ")")

    def declare(kind: str, branch: str, reason: str, *, conformer: bool) -> ThermoTargetDecision:
        target = thermodynamic_target(kind, conformer_key=conformer_key if conformer else None)
        return ThermoTargetDecision(
            label=label, facts=facts, target=target, branch=branch, reason=reason)

    if used:
        return declare(EQUILIBRIUM_ENSEMBLE, BRANCH_ROTOR_USED, "; ".join(used), conformer=False)

    if searched is not True:
        if facts["internal_rotors.searched"] is False:
            return refuse(
                "output.yml states internal_rotors.searched is false, so ARC records no rotor "
                "search for this species and the rule has no rotor count to read")
        return refuse(
            "output.yml states no internal_rotors (a species record of schema 1.4 or later has "
            "it), and no statmech.torsions treatment or statmech.arkane_rotors_applied (schema 1.3 "
            "or later) says a rotor was used")
    if identified is None:
        return refuse(
            "output.yml states internal_rotors.searched is true but no internal_rotors.identified "
            "count")

    if identified > 0:
        if not none_used:
            return refuse(
                f"ARC identified {identified} rotor(s) but output.yml does not state whether the "
                "statistical mechanics used any: statmech.arkane_rotors_applied is "
                f"{_stated_text(applied)}, statmech.arkane_treatment is {_stated_text(arkane_treatment)} and "
                "no statmech.torsions treatment is stated as hindered_rotor or free_rotor")
        if not_delocalised is None:
            return refuse(
                f"ARC identified {identified} rotor(s) and output.yml states internal_rotors.delocalised "
                "as null (an ion, or resonance structures that could not be generated), so it does not "
                "say how many of them are not delocalised rotors")
        if not delocalised_stated:
            counted = (f"ARC identified {identified} rotor(s), output.yml states no "
                       "internal_rotors.delocalised so no rotor is excluded, and ")
        elif delocalised:
            counted = (f"ARC identified {identified} rotor(s), {delocalised} of them delocalised "
                       f"(internal_rotors.delocalised), leaving {not_delocalised}, and ")
        else:
            counted = f"ARC identified {identified} rotor(s), none delocalised, and "
        if not_delocalised > 0:
            return declare(
                SINGLE_CONFORMER, BRANCH_ROTORS_NOT_USED, counted + "; ".join(none_used), conformer=True)
        lead = counted + "; ".join(none_used) + ", so no rotor that is not delocalised is left, and "
    else:
        lead = "ARC searched, identified no rotor, and "

    is_cyclic = facts["is_cyclic"]
    if is_cyclic is True:
        return declare(
            SINGLE_CONFORMER, BRANCH_RING_NO_ROTOR, lead + "is_cyclic is true", conformer=True)
    if is_cyclic is False:
        return declare(
            EQUILIBRIUM_ENSEMBLE, BRANCH_NO_ROTOR_NO_RING, lead + "is_cyclic is false", conformer=False)
    return refuse(
        ("ARC identified no rotor" if identified == 0 else "no rotor that is not delocalised is left")
        + " but output.yml states no is_cyclic (null or absent), so it does not say whether the "
        "species has a ring")


def attach_thermo_target(
    thermo_block: dict[str, Any],
    decision: ThermoTargetDecision,
    *,
    warnings: list[dict[str, Any]] | None,
    warning_field: str,
) -> None:
    """Put ``decision``'s target on ``thermo_block`` and report it, or refuse the species.

    :raises ValueError: the decision is a refusal. The refusal is appended to ``warnings`` first,
        and the message starts with its registered code so a sweep that reports only the exception
        text names it.
    """
    field_name = f"{warning_field}.thermodynamic_target"
    if decision.target is None:
        message = (
            f"[{_W_THERMO_TARGET_NOT_DECIDABLE}] species {decision.label!r}: its "
            f"thermodynamic_target cannot be decided: {decision.refusal}; the species is not "
            "uploaded.")
        logger.warning("TCKDB %s: %s", _W_THERMO_TARGET_NOT_DECIDABLE, message)
        if warnings is not None:
            warnings.append(_self_check(
                _W_THERMO_TARGET_NOT_DECIDABLE, message, field_name,
                {"action": "species_not_uploaded", "label": decision.label, **decision.facts}))
        raise ValueError(message)
    thermo_block["thermodynamic_target"] = dict(decision.target)
    if warnings is not None:
        context: dict[str, Any] = {
            "action": "thermo_target_declared", "label": decision.label,
            "kind": decision.target["kind"], "branch": decision.branch, **decision.facts}
        if "conformer_key" in decision.target:
            context["conformer_key"] = decision.target["conformer_key"]
        warnings.append(_self_check(
            _W_THERMO_TARGET_DECLARED,
            f"thermodynamic_target of species {decision.label!r} is {decision.target['kind']}: "
            f"{decision.reason}. The kind is the depositor's declaration from the facts output.yml "
            "states, not a value ARC writes.",
            field_name, context))
