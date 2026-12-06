"""The ``thermodynamic_target`` of a species' thermo record, decided by TCKDB's own rule.

TCKDB asks every thermo record what its values describe: the thermally equilibrated ensemble of the
species' conformers (``equilibrium_ensemble``), or one conformer (``single_conformer``, named by the
``conformer_key`` of a conformer of the same upload). It never decides which. The adapter does not
keep a rule of its own: it calls :func:`tckdb_schemas.chemistry.thermo_target_from_structure`, the
function TCKDB's server and its own ARC builder run, and gives it two things ARC states.

* The species' SMILES as ``output.yml`` records it. The structure decides every branch the run's facts
  do not (rotors counted over resonance forms, then a ring). A species whose ``smiles`` is absent, or
  that RDKit does not parse, cannot be asked: its thermo block is sent without a
  ``thermodynamic_target`` (TCKDB accepts that, records ``thermo_target_not_stated`` and holds the
  record back from approval), and ``thermo_target_not_decidable`` says so. No target is made up.
* :class:`tckdb_schemas.chemistry.RotorFacts`, when ``output.yml`` states what the run did with the
  species' rotors. The function's order is: a rotor the statistical mechanics used gives
  ``equilibrium_ensemble``; otherwise a rotor scan on a bond that is not delocalised gives
  ``single_conformer``; otherwise the structure decides.

What is passed, and from which keys (from output 1.3 on for the Arkane keys, 1.4 for the others):

``rotors_used``
    What the statistical mechanics used, the largest of: the ``statmech.torsions`` entries whose
    ``treatment`` is in ``tckdb_schemas.chemistry.ROTOR_TREATMENTS``; ``statmech.arkane_rotors_applied``;
    and 1 when ``statmech.arkane_treatment`` is ``rrho_1d``, ``rrho_nd`` or ``rrho_1d_nd``. A torsion's
    ``treatment`` is null when Arkane used a multi-dimensional rotor, kept a different number of rotors
    than ARC lists, or its output was not parsed, so the two Arkane keys state the use then. Use is
    stated as none by ``arkane_rotors_applied`` 0, ``arkane_treatment`` ``rrho`` or every listed torsion
    having a treatment outside ``ROTOR_TREATMENTS``; with no ``succeeded`` scan and no listed torsion it
    is 0 as well (``succeeded`` 0 with ``failed`` N counts as no rotor used because ARC hands Arkane no failed
    rotor, not because nothing was scanned; the failed scans are not counted as rotor scans either). When
    rotors were scanned and nothing states whether Arkane used them, 0 is not passed as a fact: no facts are
    passed and the structure decides. A rotor treatment beside ``arkane_rotors_applied`` 0 or
    ``arkane_treatment`` ``rrho``, or ``arkane_rotors_applied`` above 0 beside ``rrho``, is a contradiction
    and is refused. Before 1.3 the Arkane keys do not
    exist and a torsion's ``treatment`` is a label ARC puts on every rotor whose scan succeeded, not
    only those Arkane applied. It is read as use all the same (as TCKDB's own script reads it), which
    is an interpretation: the sidecar's ``rotor_facts_note`` and one sentence of the thermo ``note``
    say so. It is read only when a freq Hessian was found: without one the statmech block sends no
    treatment kind (Arkane ignores every rotor without a force-constant matrix), so the label is not
    read and the usual path decides.
``rotor_scans``
    The succeeded scans: ``internal_rotors.succeeded``. TCKDB counts only the scans a deposit carries as
    succeeded (tckdb-schemas 0.200, ``RotorFacts``): a ``failed`` scan is not one and a ``not_run`` rotor
    never was, so neither is counted, and the structure, not a failed scan, says whether a rotor exists.
    ``succeeded``, ``failed`` and ``not_run`` are null together when ARC ran no scans (the rotors counted
    were found on the 2D graph); then 0 is passed. Partly null counts are refused.
``delocalised_scans``
    Of the succeeded scans, those whose per-entry ``delocalised`` mark is true: the entries of
    ``statmech.torsions`` (the succeeded scans), whose marks say that the pivot bond is a multiple bond in
    at least one RMG resonance structure (the C-C bond of allyl). A ``statmech.rejected_torsions`` entry (a
    failed scan) is not read, nor is its mark. When a mark on a succeeded scan is missing or null (an ion,
    a document written before ARC stated it) or ``statmech.torsions`` does not hold ``succeeded`` entries,
    the count cannot be made and no scan count is passed (a used rotor still is, alone).

The facts are built only from a document of schema 1.4 or later whose ``internal_rotors.searched`` is
true. Otherwise (an older document, ``searched`` false, a count that cannot be made) no scan count is
passed. The one fact kept is a used rotor: ``RotorFacts(n, n, 0)`` with ``n`` the rotors stated used,
because the function decides on ``rotors_used`` alone and the structure cannot see a used rotor. With
nothing used and no scan counts, ``None`` is passed and the structure decides.

A document whose facts contradict each other is refused, and the species is not uploaded: an
``internal_rotors.delocalised`` that is negative, not an integer or above ``identified``,
``succeeded + failed + not_run`` that is not ``identified``, partly null scan counts, more rotors used
than succeeded scans, or a rotor treatment beside ``arkane_rotors_applied`` 0 or an ``rrho``
``arkane_treatment``. A contradiction is refused whether or not the SMILES is usable. The declaration reports the target, TCKDB's branch, the ``source``
(``producer_facts`` or ``structure``) and every fact passed, or why none was. When the source is
``structure`` the thermo ``note`` says so (:func:`attach_thermo_target`).

``tckdb_schemas.chemistry`` loads RDKit, so it is imported when a species is decided and not when this
module is (the package imports no RDKit). This is TCKDB's rule applied to ARC's stated SMILES and counts;
the SMILES decision is the structure fallback the function documents, not a convention ARC states.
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

    ``target`` is the ``thermodynamic_target`` block; it is ``None`` exactly when ``refusal`` or
    ``omission`` holds the reason. ``refusal`` is a contradiction in what ``output.yml`` states: the
    species is not uploaded. ``omission`` is a SMILES that is missing or that RDKit does not parse:
    the thermo block is sent without a target. ``branch`` and ``source`` are TCKDB's (``source`` is
    ``producer_facts`` or ``structure``). ``facts`` are what was read and passed, as the sidecar
    records them.
    """

    label: str
    facts: Mapping[str, Any] = field(default_factory=dict)
    target: dict[str, str] | None = None
    branch: str | None = None
    source: str | None = None
    reason: str | None = None
    refusal: str | None = None
    omission: str | None = None
    # the used rotors come from a pre-1.3 torsion label, an interpretation the payload says so
    pre_1_3_label_read: bool = False


def _count(value: Any) -> int | None:
    """``value`` when it is a non-negative integer (a bool is not one), else ``None``."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


_ROTOR_ARKANE_TREATMENTS = frozenset({"rrho_1d", "rrho_nd", "rrho_1d_nd"})

PRE_1_3_NOTE = (
    "the pre-1.3 torsion treatment label was read as Arkane having used the rotor: ARC wrote that label on "
    "every successful rotor, not only those Arkane applied")
PRE_1_3_NOT_READ_NOTE = (
    "the pre-1.3 torsion treatment label was not read: no freq Hessian was found, so the statmech block sends "
    "no treatment kind (Arkane ignores every rotor without a force-constant matrix)")
PRE_1_3_SENTENCE = (
    "thermodynamic_target read the pre-1.3 torsion treatment label as Arkane having used the rotor, which ARC "
    "wrote on every successful rotor, not only those Arkane applied.")

STRUCTURE_NOTE = (
    "thermodynamic_target was decided by TCKDB's thermo_target_from_structure from the species' SMILES, "
    "because the rotor facts output.yml states, if any, do not decide it.")


def decide_thermo_target(
    species_record: Mapping[str, Any], *, conformer_key: str, schema_1_3: bool, schema_1_4: bool,
    freq_hessian_available: bool,
) -> ThermoTargetDecision:
    """The ``thermodynamic_target`` for ``species_record``'s thermo record, or why there is none.

    A decision with no target holds either a ``refusal`` (the facts contradict each other) or an
    ``omission`` (no usable SMILES to ask TCKDB's rule about). A contradiction is checked before the
    SMILES, so a species whose facts contradict each other is refused whatever its SMILES.

    ``conformer_key`` is the key, in the same upload, of the conformer the species upload is built
    from (the one the thermo's source calculations belong to); a ``single_conformer`` names it.
    ``schema_1_3`` and ``schema_1_4`` say whether the document is of that version or later, which
    decides which keys are read. ``freq_hessian_available`` matters only before 1.3: a torsion's
    ``treatment`` label is read as use only when the statmech block keeps the treatment kinds, which it
    does only when a freq Hessian was found (Arkane ignores every rotor without one).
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
    torsions = statmech.get("torsions")
    labels_dropped = not schema_1_3 and not freq_hessian_available
    if labels_dropped:
        # the statmech block sends no treatment kind without a Hessian, so the label states nothing
        dropped_label = any(isinstance(t, Mapping) and isinstance(t.get("treatment"), str)
                            and t["treatment"] in ROTOR_TREATMENTS
                            for t in (torsions if isinstance(torsions, list) else []))
        torsions = None
    listed = [t if isinstance(t, Mapping) else {} for t in torsions] if isinstance(torsions, list) else None
    treatments = None if listed is None else [t.get("treatment") for t in listed]
    applied = _count(statmech.get("arkane_rotors_applied")) if schema_1_3 else None
    arkane = statmech.get("arkane_treatment") if schema_1_3 else None
    arkane = arkane if isinstance(arkane, str) else None
    raw = {key: rotors.get(key) for key in ("searched", "identified", "delocalised", "succeeded", "failed", "not_run")}

    treated = sum(1 for t in treatments or [] if isinstance(t, str) and t in ROTOR_TREATMENTS)
    says_used = [
        text for present, text in (
            (treated > 0, "a statmech.torsions entry has a hindered_rotor or free_rotor treatment"),
            (applied is not None and applied > 0, f"statmech.arkane_rotors_applied is {applied}"),
            (arkane in _ROTOR_ARKANE_TREATMENTS, f"statmech.arkane_treatment is {arkane}"),
        ) if present]
    says_none = [
        text for present, text in (
            (applied == 0, "statmech.arkane_rotors_applied is 0"),
            (arkane == "rrho", "statmech.arkane_treatment is rrho"),
        ) if present]
    used = max(treated, applied or 0, 1 if arkane in _ROTOR_ARKANE_TREATMENTS else 0)
    succeeded_n = _count(raw["succeeded"])
    scanned = bool(listed) or bool(succeeded_n)
    stated_none = bool(says_none) or (bool(listed) and all(isinstance(t, str) for t in treatments))
    # What the statistical mechanics used: a number when output.yml says so, else None (not stated).
    if used > 0:
        rotors_used: int | None = used
    elif stated_none or not scanned:
        rotors_used = 0
    else:
        rotors_used = None

    facts: dict[str, Any] = {
        "smiles": smiles,
        **{f"internal_rotors.{key}": value for key, value in raw.items()},
        "statmech.torsions.treatment": (
            None if treatments is None else [t if isinstance(t, str) else None for t in treatments]),
        "statmech.arkane_rotors_applied": applied,
        "statmech.arkane_treatment": arkane,
        "rotors_used": rotors_used,
    }

    def refuse(why: str) -> ThermoTargetDecision:
        return ThermoTargetDecision(label=label, facts=facts, refusal=why)

    def omit(why: str) -> ThermoTargetDecision:
        return ThermoTargetDecision(label=label, facts=facts, omission=why)

    if says_used and says_none:
        return refuse(
            "output.yml contradicts itself about whether the statistical mechanics used a rotor ("
            + "; ".join(says_used) + ", but " + "; ".join(says_none) + ")")

    # What is passed: the rotor facts when the run states them, else only a used rotor, else nothing.
    passed = None
    why_none: str | None = None
    delocalised = raw["delocalised"]
    if not schema_1_4:
        why_none = "output.yml is older than 1.4 and states no internal_rotors"
    elif raw["searched"] is not True:
        why_none = "internal_rotors.searched is not true"
    else:
        identified = _count(raw["identified"])
        if delocalised is not None:
            if _count(delocalised) is None:
                return refuse(
                    f"output.yml states internal_rotors.delocalised as {delocalised!r}, which is not a "
                    "non-negative integer")
            if identified is not None and delocalised > identified:
                return refuse(
                    "output.yml states an internal_rotors.delocalised that contradicts the rotor count "
                    f"(internal_rotors.delocalised is {delocalised}, internal_rotors.identified is "
                    f"{identified}): it must not exceed the identified count")
        counts = [_count(raw[key]) for key in ("succeeded", "failed", "not_run")]
        stated = [raw[key] is not None for key in ("succeeded", "failed", "not_run")]
        if any(stated) and not all(count is not None for count in counts):
            return refuse(
                "output.yml states internal_rotors.succeeded, failed and not_run as "
                f"{raw['succeeded']!r}, {raw['failed']!r} and {raw['not_run']!r}: ARC states them all or "
                "none (null when no scan was run), so these contradict each other")
        succeeded_scans: int | None
        if all(count is not None for count in counts):
            if identified is None:
                return refuse(
                    f"output.yml states internal_rotors.identified as {raw['identified']!r} beside scan "
                    "counts, and it is not a non-negative integer")
            if sum(counts) != identified:
                return refuse(
                    f"output.yml states internal_rotors.succeeded + failed + not_run = {sum(counts)} but "
                    f"internal_rotors.identified = {identified}")
            # TCKDB counts only the scans the deposit carries as succeeded (tckdb-schemas 0.200): a failed or
            # not-run scan is not a rotor scan, and its delocalised mark (a rejected torsion's) is not read.
            succeeded_scans = counts[0]
            entries = [] if listed is None and succeeded_scans == 0 else listed
            if entries is None or len(entries) != succeeded_scans:
                flags = None
            else:
                flags = [e.get("delocalised") if isinstance(e, Mapping) else None for e in entries]
            if flags is None or any(not isinstance(flag, bool) for flag in flags):
                delocalised_scans = None
                why_none = (
                    "the delocalised scans cannot be counted: statmech.torsions does not hold a boolean "
                    "delocalised mark for each succeeded scan (an ion, or a document written before ARC "
                    "stated the marks)")
            else:
                delocalised_scans = sum(flags)
        else:
            succeeded_scans, delocalised_scans = 0, 0
            why_none = (
                "ARC ran no rotor scans (internal_rotors.succeeded, failed and not_run are null), so 0 "
                "scans and 0 delocalised scans are passed and the structure decides")
        if rotors_used is not None and rotors_used > succeeded_scans:
            return refuse(
                f"output.yml states {rotors_used} rotor(s) the statistical mechanics used but only "
                f"{succeeded_scans} succeeded rotor scan(s) (internal_rotors.succeeded)")
        if delocalised_scans is not None:
            if rotors_used is None:
                why_none = (why_none + "; " if why_none else "") + (
                    "rotors were scanned and output.yml does not state whether Arkane used any "
                    "(no torsion treatment, arkane_rotors_applied or arkane_treatment), so no rotor "
                    "facts are passed")
            else:
                passed = RotorFacts(
                    rotors_used=rotors_used, rotor_scans=succeeded_scans, delocalised_scans=delocalised_scans)
    pre_1_3 = not schema_1_3 and used > 0
    if pre_1_3:
        why_none = (why_none + "; " if why_none else "") + PRE_1_3_NOTE
    if labels_dropped and dropped_label:
        why_none = (why_none + "; " if why_none else "") + PRE_1_3_NOT_READ_NOTE
    if passed is None and used > 0:
        passed = RotorFacts(rotors_used=used, rotor_scans=used, delocalised_scans=0)
        why_none = (why_none + "; " if why_none else "") + (
            "those rotors are passed alone, as scans of their own" if pre_1_3 else
            "the used rotors output.yml states are passed alone, as scans of their own")
    facts["rotor_facts"] = (
        None if passed is None else
        {"rotors_used": passed.rotors_used, "rotor_scans": passed.rotor_scans,
         "delocalised_scans": passed.delocalised_scans})
    facts["rotor_facts_note"] = why_none

    if smiles is None:
        return omit(
            "output.yml states no smiles for the species, and TCKDB's rule decides from the structure "
            "whatever its rotor facts do not decide")
    try:
        decided = thermo_target_from_structure(smiles, rotor_facts=passed)
    except ValueError as error:
        return omit(f"TCKDB's rule could not read the species: {error}")
    ensemble = decided.kind == "equilibrium_ensemble"
    target = thermodynamic_target(decided.kind, conformer_key=None if ensemble else conformer_key)
    return ThermoTargetDecision(
        label=label, facts=facts, target=target, branch=decided.branch, source=decided.source,
        pre_1_3_label_read=pre_1_3,
        reason=(f"TCKDB's thermo_target_from_structure gave {decided.kind} ({decided.branch}), decided by "
                f"{decided.source}"))


def attach_thermo_target(
    thermo_block: dict[str, Any],
    decision: ThermoTargetDecision,
    *,
    warnings: list[dict[str, Any]] | None,
    warning_field: str,
) -> None:
    """Put ``decision``'s target on ``thermo_block`` and report it, leave it out, or refuse the species.

    A decision with an ``omission`` adds no key and no note to the block and reports
    ``thermo_target_not_decidable`` as a warning that says the target is left out; the block is sent.

    :raises ValueError: the decision is a refusal. The refusal is appended to ``warnings`` first,
        and the message starts with its registered code so a sweep that reports only the exception
        text names it.
    """
    field_name = f"{warning_field}.thermodynamic_target"
    if decision.omission is not None:
        message = (
            f"[{_W_THERMO_TARGET_NOT_DECIDABLE}] species {decision.label!r}: its "
            f"thermodynamic_target cannot be decided: {decision.omission}; the thermo block is sent "
            "without thermodynamic_target, so TCKDB records thermo_target_not_stated and holds the "
            "record back from approval.")
        logger.warning("TCKDB %s: %s", _W_THERMO_TARGET_NOT_DECIDABLE, message)
        if warnings is not None:
            warnings.append(_self_check(
                _W_THERMO_TARGET_NOT_DECIDABLE, message, field_name,
                {"action": "thermodynamic_target_omitted", "label": decision.label, **decision.facts}))
        return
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
    for closing in ((STRUCTURE_NOTE,) if decision.source == "structure" else ()) + (
            (PRE_1_3_SENTENCE,) if decision.pre_1_3_label_read else ()):
        existing = thermo_block.get("note")
        thermo_block["note"] = f"{existing}; {closing}" if existing else closing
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
