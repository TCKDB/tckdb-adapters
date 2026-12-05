"""The ``thermodynamic_target`` of a species' thermo record, decided by TCKDB's own rule.

TCKDB asks every thermo record what its values describe: the thermally equilibrated ensemble of the
species' conformers (``equilibrium_ensemble``), or one conformer (``single_conformer``, named by the
``conformer_key`` of a conformer of the same upload). It never decides which. The adapter does not
keep a rule of its own: it calls :func:`tckdb_schemas.chemistry.thermo_target_from_structure`, the
function TCKDB's server and its own ARC builder run, and gives it two things ARC states.

* The species' SMILES as ``output.yml`` records it. The structure decides every branch the run's facts
  do not (rotors counted over resonance forms, then a ring). A species whose ``smiles`` is absent, or
  that RDKit does not parse, is refused with ``thermo_target_not_decidable``.
* :class:`tckdb_schemas.chemistry.RotorFacts`, when ``output.yml`` states what the run did with the
  species' rotors. The function's order is: a rotor the statistical mechanics used gives
  ``equilibrium_ensemble``; otherwise a rotor scan on a bond that is not delocalised gives
  ``single_conformer``; otherwise the structure decides.

What is passed, and from which keys:

``rotors_used``
    The number of ``statmech.torsions`` entries whose ``treatment`` is in
    ``tckdb_schemas.chemistry.ROTOR_TREATMENTS``. ``treatment`` is read from documents of schema 1.3
    or later only: before 1.3 it is a label ARC puts on every rotor whose scan succeeded
    (``free_rotor`` or ``hindered_rotor`` from the rotor type), not the treatment Arkane applied.
``rotor_scans``
    ``internal_rotors.identified``, when ``succeeded``, ``failed`` and ``not_run`` are integers: the
    rotors ARC set a scan up for (``rotors_dict`` entries, the three counts sum to ``identified``).
    When they are null ARC ran no scans (the rotors it counted were found on the 2D graph only), so
    the run holds no scan and ``0`` is passed with ``delocalised_scans`` ``0``: the structure decides.
``delocalised_scans``
    ``internal_rotors.delocalised``, the number of those rotors whose pivot bond is a multiple bond in
    at least one resonance structure (the C-C bond of allyl).

The facts are built only from a document of schema 1.4 or later whose ``internal_rotors.searched`` is
true and whose ``delocalised`` is an integer. Otherwise (an older document, ``searched`` false, a null
``delocalised`` for an ion or a failed resonance search, a missing key) no scan count is passed. The one
fact kept is a used rotor: when ``statmech.torsions`` states a rotor treatment, ``RotorFacts(n, n, 0)``
is passed with ``n`` the number of such torsions (every one of them is a scanned rotor), because the
function decides on ``rotors_used`` alone and the structure cannot tell ethane's used rotor from none.
With nothing used and no scan counts, ``None`` is passed and the structure decides.

A document whose counts contradict each other is refused as contradictory facts: a ``delocalised`` that
is negative, not an integer or above the scans, ``succeeded + failed + not_run`` that is not
``identified``, or more used rotors than scans. The declaration reports the target, TCKDB's branch,
the ``source`` (``producer_facts`` or ``structure``) and every fact passed, or why none was.

``tckdb_schemas.chemistry`` loads RDKit, so it is imported when a species is decided and not when this
module is (the package imports no RDKit). This is TCKDB's rule applied to ARC's stated SMILES and counts; the SMILES decision is the structure
fallback the function documents, not a convention ARC states.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from tckdb_core.thermo_target import thermodynamic_target

from tckdb_arc._logging import get_logger
from tckdb_arc.self_check import _self_check
from tckdb_arc.warning_codes import ArcWarning

logger = get_logger()

_W_THERMO_TARGET_DECLARED = ArcWarning.THERMO_TARGET_DECLARED.value
_W_THERMO_TARGET_NOT_DECIDABLE = ArcWarning.THERMO_TARGET_NOT_DECIDABLE.value


@dataclass(frozen=True)
class ThermoTargetDecision:
    """What TCKDB's rule says a species' thermo record states, or why the adapter cannot ask it.

    ``target`` is the ``thermodynamic_target`` block; it is ``None`` exactly when ``refusal`` holds
    the reason. ``branch`` and ``source`` are TCKDB's (``source`` is ``producer_facts`` or
    ``structure``). ``facts`` are what was read and passed, as the sidecar records them.
    """

    label: str
    facts: Mapping[str, Any] = field(default_factory=dict)
    target: dict[str, str] | None = None
    branch: str | None = None
    source: str | None = None
    reason: str | None = None
    refusal: str | None = None


def _count(value: Any) -> int | None:
    """``value`` when it is a non-negative integer (a bool is not one), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def decide_thermo_target(
    species_record: Mapping[str, Any], *, conformer_key: str, schema_1_3: bool, schema_1_4: bool,
) -> ThermoTargetDecision:
    """The ``thermodynamic_target`` for ``species_record``'s thermo record, or the refusal.

    ``conformer_key`` is the key, in the same upload, of the conformer the species upload is built
    from (the one the thermo's source calculations belong to); a ``single_conformer`` names it.
    ``schema_1_3`` and ``schema_1_4`` say whether the document is of that version or later, which
    decides which keys are read.
    """
    # Imported here, not at the top: tckdb_schemas.chemistry loads RDKit, and importing this package
    # (the CLI's --help, a run that uploads no thermo) must not.
    from tckdb_schemas.chemistry import ROTOR_TREATMENTS, RotorFacts, thermo_target_from_structure

    label = str(species_record.get("label") or species_record.get("original_label") or "<unlabeled>")
    smiles = species_record.get("smiles")
    smiles = smiles if isinstance(smiles, str) and smiles.strip() else None
    rotors = species_record.get("internal_rotors") if schema_1_4 else None
    rotors = rotors if isinstance(rotors, Mapping) else {}
    statmech = species_record.get("statmech")
    statmech = statmech if isinstance(statmech, Mapping) else {}
    torsions = statmech.get("torsions") if schema_1_3 else None
    treatments = (
        [t.get("treatment") if isinstance(t, Mapping) else None for t in torsions]
        if isinstance(torsions, list) else None)
    used = None if treatments is None else sum(1 for t in treatments if t in ROTOR_TREATMENTS)
    raw = {key: rotors.get(key) for key in ("searched", "identified", "delocalised", "succeeded", "failed", "not_run")}
    facts: dict[str, Any] = {
        "smiles": smiles,
        **{f"internal_rotors.{key}": value for key, value in raw.items()},
        "statmech.torsions.treatment": (
            None if treatments is None else [t if isinstance(t, str) else None for t in treatments]),
        "rotors_used": used,
    }

    def refuse(why: str) -> ThermoTargetDecision:
        return ThermoTargetDecision(label=label, facts=facts, refusal=why)

    if smiles is None:
        return refuse(
            "output.yml states no smiles for the species, and TCKDB's rule decides from the structure "
            "whatever its rotor facts do not decide")

    # What is passed: the rotor facts when the run states them, else only a used rotor, else nothing.
    passed = None
    why_none: str | None = None
    delocalised = raw["delocalised"]
    if not schema_1_4:
        why_none = "output.yml is older than 1.4 and states no internal_rotors"
    elif raw["searched"] is not True:
        why_none = "internal_rotors.searched is not true"
    elif delocalised is None:
        why_none = (
            "internal_rotors.delocalised is null or not stated (an ion, resonance structures that could "
            "not be generated, or a document written before ARC stated it)")
    else:
        identified = _count(raw["identified"])
        scans = [_count(raw[key]) for key in ("succeeded", "failed", "not_run")]
        if _count(delocalised) is None:
            return refuse(
                f"output.yml states internal_rotors.delocalised as {delocalised!r}, which is not a "
                "non-negative integer")
        if identified is None:
            return refuse(
                f"output.yml states internal_rotors.identified as {raw['identified']!r} beside a "
                "delocalised count, and it is not a non-negative integer")
        if all(count is not None for count in scans):
            if sum(scans) != identified:
                return refuse(
                    f"output.yml states internal_rotors.succeeded + failed + not_run = {sum(scans)} but "
                    f"internal_rotors.identified = {identified}")
            rotor_scans, delocalised_scans = identified, delocalised
        else:
            rotor_scans, delocalised_scans = 0, 0
            why_none = (
                "ARC ran no rotor scans (internal_rotors.succeeded, failed and not_run are null), so 0 "
                "scans and 0 delocalised scans are passed and the structure decides")
        try:
            passed = RotorFacts(
                rotors_used=used or 0, rotor_scans=rotor_scans, delocalised_scans=delocalised_scans)
        except ValueError as error:
            return refuse(f"output.yml states rotor counts that contradict each other: {error}")
        if (used or 0) > rotor_scans:
            return refuse(
                f"output.yml states {used} rotor torsion(s) the statistical mechanics used but only "
                f"{rotor_scans} rotor scan(s) (internal_rotors)")
    if passed is None and used:
        passed = RotorFacts(rotors_used=used, rotor_scans=used, delocalised_scans=0)
        why_none = (why_none + "; " if why_none else "") + (
            "the used rotors the torsion treatments state are passed alone, as scans of their own")
    facts["rotor_facts"] = (
        None if passed is None else
        {"rotors_used": passed.rotors_used, "rotor_scans": passed.rotor_scans,
         "delocalised_scans": passed.delocalised_scans})
    facts["rotor_facts_note"] = why_none

    try:
        decided = thermo_target_from_structure(smiles, rotor_facts=passed)
    except ValueError as error:
        return refuse(f"TCKDB's rule could not read the species: {error}")
    ensemble = decided.kind == "equilibrium_ensemble"
    target = thermodynamic_target(decided.kind, conformer_key=None if ensemble else conformer_key)
    return ThermoTargetDecision(
        label=label, facts=facts, target=target, branch=decided.branch, source=decided.source,
        reason=(f"TCKDB's thermo_target_from_structure gave {decided.kind} ({decided.branch}), decided by "
                f"{decided.source}"))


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
            "kind": decision.target["kind"], "branch": decision.branch,
            "source": decision.source, **decision.facts}
        if "conformer_key" in decision.target:
            context["conformer_key"] = decision.target["conformer_key"]
        warnings.append(_self_check(
            _W_THERMO_TARGET_DECLARED,
            f"thermodynamic_target of species {decision.label!r} is {decision.target['kind']}: "
            f"{decision.reason}. The kind is TCKDB's own rule (tckdb_schemas.chemistry) applied "
            "to the species' SMILES and the rotor facts output.yml states, not a value ARC writes.",
            field_name, context))
