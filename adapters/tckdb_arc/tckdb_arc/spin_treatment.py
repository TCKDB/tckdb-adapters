"""The ``spin_treatment`` of a calculation's level of theory.

TCKDB stores ``level_of_theory.spin_treatment`` as declared, and a missing value is a different level row
(``unknown``). So every calculation of one ARC job family has to state it the same way, or one job's opt lands on a
level row with no spin and its frequencies on one with ``unrestricted``. The adapter states it, in this order, for
every calculation it uploads (species and transition-state opt, coarse opt, freq, sp, rotor scans, IRC, screened
conformer opts and energies, path searches):

1. **The job's own deck**, where output.yml 1.3 or later records one (the same selection as the typed level
   qualifiers, :func:`tckdb_arc.level_qualifiers.job_decks`; one job's deck is never copied onto another job). The
   SCF reference the deck states is read by :func:`tckdb_core.deck_spin.spin_from_deck` as the program of the job
   (Q-Chem, Gaussian, ORCA, Molpro).
2. **ARC's stated ``scf_reference``** (``freq_reference`` / ``sp_reference``), for the record's own freq and sp
   calculations, except for Molpro (see below). Where a deck states a value too and the two differ, nothing is sent
   (``spin_treatment_conflicting``).
3. **ARC's rule** (the fifth documented exception to "Send only what the source states"), for the programs whose
   ARC writer composes its reference from ``is_restricted`` (``RULE_PROGRAMS``: Gaussian, Q-Chem, ORCA including its
   NEB writer, TeraChem) or from the multiplicity (PySCF, UKS above multiplicity 1). A calculation of such a program
   that ARC ran and that has no deck and no ``scf_reference`` statement, for a species or transition state of
   multiplicity above 1, declares ``unrestricted``, except at a force-field, composite or semi-empirical level, which
   has no reference to name. It is reported as ``spin_treatment_from_arc_rule``. A singlet with no deck states none
   (ARC may still have run it unrestricted, for a declared number of radicals or an adopted stability verdict), and so
   does a level whose method type is not known. No other program (CFOUR, which writes no reference keyword and
   defaults to RHF; Molpro; any unknown program) gets the rule: it states what its deck states, and where it states
   nothing for a species above multiplicity 1 that is reported as ``spin_treatment_not_stated``.
4. **Never ``restricted`` for an open shell.** A restricted reference stated by a deck or by ``scf_reference`` for a
   multiplicity above 1 is not sent (``spin_treatment_restricted_on_open_shell``); a deck that shows a restricted
   open-shell reference (Q-Chem ``UNRESTRICTED false``, ORCA ``ROHF`` / ``ROKS``, Gaussian ``RO``, Molpro ``hf`` /
   ``rhf``, CFOUR ``REF=ROHF``) states ``restricted_open``.

**Molpro** is decided by its deck alone: ARC's ``scf_reference`` for a Molpro job only says that ARC chose the
open-shell command (``u<method>`` on the ROHF reference of ``{hf; wf,spin=2S}``), which names no reference, and
ARC's multiplicity rule does not describe it. The deck is read as the SCF reference the method is built on
(:mod:`tckdb_core.deck_spin`, ``MOLPRO_SCF_COMMANDS``); a multireference deck (CASSCF reference) and a pre-1.3 record
with no deck state nothing.

The placeholder opt of a job ARC did not run states none from the rule: no job ran.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tckdb_arc.level_qualifiers import AUTO_JOB_OPTIONS, QualifierNote, job_decks
from tckdb_arc.warning_codes import ArcWarning
from tckdb_core.deck_spin import SPIN_TREATMENTS, DeckSpin, spin_from_deck
from tckdb_core.method_families import MethodFamily, classify_method

_CODE_FROM_RULE = ArcWarning.SPIN_TREATMENT_FROM_ARC_RULE.value
_CODE_CONFLICTING = ArcWarning.SPIN_TREATMENT_CONFLICTING.value
_CODE_RESTRICTED_OPEN_SHELL = ArcWarning.SPIN_TREATMENT_RESTRICTED_ON_OPEN_SHELL.value
_CODE_NOT_STATED = ArcWarning.SPIN_TREATMENT_NOT_STATED.value

#: ARC's ``REFERENCE_AGNOSTIC_METHOD_TYPES`` (``arc/job/adapters/common.py``): a level of one of these has no SCF
#: prefix to choose, so ARC's rule composes none.
REFERENCE_AGNOSTIC_METHOD_TYPES = frozenset({"force_field", "composite", "semiempirical"})

#: The programs whose ARC writer composes the SCF reference of a job above multiplicity 1 as an unrestricted one
#: (``arc/job/adapters/{gaussian,qchem,orca,terachem}.py`` and ``ts/orca_neb.py`` through ``is_restricted``;
#: ``pyscf_adapter.py`` runs UKS above multiplicity 1): the only programs ARC's multiplicity rule is applied to.
#: CFOUR writes no reference keyword, Molpro writes ``{hf}`` (ROHF) and then a ``u``/``r`` method, and any other
#: program is unknown to the rule.
RULE_PROGRAMS = frozenset({"gaussian", "qchem", "orca", "terachem", "pyscf"})

#: Programs for which ``scf_reference`` is not a statement of the reference (see the module docstring).
SCF_REFERENCE_NOT_READ_PROGRAMS = frozenset({"molpro"})

#: ``scf_reference`` keys by calculation type: the record's own freq and sp jobs.
_SCF_REFERENCE_KEYS = {"freq": "freq_reference", "sp": "sp_reference"}


@dataclass(frozen=True)
class SpinTreatment:
    """The value to send (or ``None``), where it came from (``deck``, ``scf_reference`` or ``arc_rule``) and the findings."""

    value: str | None
    source: str | None = None
    notes: tuple[QualifierNote, ...] = ()


NOT_STATED = SpinTreatment(None)

_METHOD_TYPE_OF_FAMILY = {
    MethodFamily.dft: "dft",
    MethodFamily.wavefunction: "wavefunction",
    MethodFamily.multireference: "wavefunction",
    MethodFamily.composite: "composite",
    MethodFamily.semiempirical: "semiempirical",
    MethodFamily.force_field: "force_field",
}


def program_key(program: Any) -> str:
    """The program name as the gates compare it: lower case, without ``-``, ``_`` and spaces (``Q-Chem`` is ``qchem``)."""
    return "".join(ch for ch in str(program or "").lower() if ch not in "-_ ")


#: The header level (``output.yml``'s ``<job>_level``) that names the program of each ARC job key.
_HEADER_LEVEL_KEYS = {
    "opt": "opt_level", "freq": "freq_level", "sp": "sp_level", "irc": "irc_level", "scan": "scan_level",
    "conf_opt": "conformer_opt_level", "conf_sp": "conformer_sp_level", "neb": "neb_level", "gsm": "gsm_level",
}


def header_software(output_doc: Mapping[str, Any] | None, ess_job_key: str) -> str | None:
    """The ``software`` of the header level of the job (a null ``freq_level`` / ``sp_level`` is the ``opt_level``)."""
    if not isinstance(output_doc, Mapping):
        return None
    keys = [_HEADER_LEVEL_KEYS.get(ess_job_key)]
    if ess_job_key in ("freq", "sp"):
        keys.append("opt_level")
    for key in keys:
        level = output_doc.get(key) if key else None
        if isinstance(level, Mapping) and level.get("software"):
            return str(level["software"])
    return None


def spin_program(program: Any, level: Mapping[str, Any] | None, level_software: str | None = None) -> str:
    """The program the spin decision is about. ARC records ``yaml`` as the program of a PySCF job (its output file is an
    ``output.yml``), so ``yaml`` with a level whose own ``software`` (``level_software``: the header level's, since a
    1.3 record's level names none) is ``pyscf`` is PySCF."""
    name = program_key(program)
    if name == "yaml":
        named = (level.get("software") if isinstance(level, Mapping) else None) or level_software
        if program_key(named) == "pyscf":
            return "pyscf"
    return name


def method_type_of(level: Mapping[str, Any] | None, method: str | None) -> str | None:
    """The method type ARC states for the level (``method_type``), else the one TCKDB's method table gives, else ``None``."""
    stated = level.get("method_type") if isinstance(level, Mapping) else None
    if isinstance(stated, str) and stated.strip():
        return stated.strip().lower()
    return _METHOD_TYPE_OF_FAMILY.get(classify_method(method).family) if method else None


def multiplicity_of(record: Mapping[str, Any], stated: Any = None) -> int | None:
    """The species' (or transition state's) multiplicity: ``stated`` where a caller knows it, else the record's."""
    for value in (stated, record.get("multiplicity")):
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            return value
    return None


def _read_decks(
    record: Mapping[str, Any], *, program: str, calc_type: str, ess_job_key: str, job_input_options: Any,
    method: str | None, multiplicity: int | None,
) -> DeckSpin:
    """What the deck(s) of the calculation's job state: every deck of an IRC pair must state the same."""
    selected = job_decks(record, calc_type=calc_type, ess_job_key=ess_job_key, job_input_options=job_input_options)
    if selected is None or not selected.decks:
        return DeckSpin()
    if any(not isinstance(deck, str) or not deck.strip() for deck in selected.decks):
        return DeckSpin()    # a job with no deck states nothing, and the decks of the others are not borrowed
    reads = [spin_from_deck(program, deck, multiplicity=multiplicity, method=method) for deck in selected.decks]
    for read in reads:
        if read.not_read is not None:
            return DeckSpin(not_read=read.not_read)
    for read in reads:
        if read.not_stated is not None:
            return DeckSpin(not_stated=read.not_stated)
    for read in reads:
        if read.conflicting is not None:
            return DeckSpin(conflicting=read.conflicting)
    for read in reads:
        if read.restricted_on_open_shell is not None:
            return DeckSpin(restricted_on_open_shell=read.restricted_on_open_shell)
    values = {read.value for read in reads}
    if len(values) > 1:
        stated = ", ".join(sorted(str(v) for v in values))
        return DeckSpin(conflicting=f"the decks of the job's logs state different references ({stated})")
    return DeckSpin(value=reads[0].value)


def _scf_reference(record: Mapping[str, Any], calc_type: str, ess_job_key: str) -> str | None:
    """The reference ARC states for the record's own freq or sp job (``scf_reference``), else ``None``."""
    key = _SCF_REFERENCE_KEYS.get(calc_type)
    block = record.get("scf_reference")
    if key is None or calc_type != ess_job_key or not isinstance(block, Mapping):
        return None
    stated = block.get(key)
    return stated if stated in SPIN_TREATMENTS else None


def decide_spin_treatment(
    record: Mapping[str, Any],
    *,
    program: str | None,
    calc_type: str,
    ess_job_key: str,
    level: Mapping[str, Any] | None,
    method: str | None,
    multiplicity: int | None,
    job_input_options: Any = AUTO_JOB_OPTIONS,
    job_was_run: bool = True,
    level_software: str | None = None,
) -> SpinTreatment:
    """The ``spin_treatment`` of the calculation ``calc_type`` and what could not be stated (see the module docstring).

    ``level`` is the ARC level the calculation was built from (its ``method_type`` decides ARC's rule),
    ``method`` the method of the level sent, ``multiplicity`` the species' or the transition state's, and
    ``job_was_run`` is ``False`` for a calculation that stands in for a job ARC did not run (no deck, no rule).
    ``level_software`` is the header level's ``software`` (:func:`header_software`), which names PySCF where the
    recorded program is ``yaml``.
    """
    method_type = method_type_of(level, method)
    agnostic = method_type in REFERENCE_AGNOSTIC_METHOD_TYPES
    program_name = spin_program(program, level, level_software)
    scf_reference = (None if program_name in SCF_REFERENCE_NOT_READ_PROGRAMS
                     else _scf_reference(record, calc_type, ess_job_key))
    deck = DeckSpin()
    if job_was_run and not agnostic and program:
        deck = _read_decks(
            record, program=program_name, calc_type=calc_type, ess_job_key=ess_job_key,
            job_input_options=job_input_options, method=method, multiplicity=multiplicity)
    if deck.conflicting is not None:
        return SpinTreatment(None, notes=(QualifierNote(_CODE_CONFLICTING, deck.conflicting),))
    if deck.restricted_on_open_shell is not None:
        return SpinTreatment(None, notes=(QualifierNote(_CODE_RESTRICTED_OPEN_SHELL, deck.restricted_on_open_shell),))
    if deck.not_stated is not None:
        return SpinTreatment(None, notes=(QualifierNote(_CODE_NOT_STATED, deck.not_stated),))
    if deck.value is not None:
        if scf_reference is not None and scf_reference != deck.value:
            return SpinTreatment(None, notes=(QualifierNote(
                _CODE_CONFLICTING,
                f"the deck states {deck.value} and scf_reference states {scf_reference}"),))
        return SpinTreatment(deck.value, "deck")
    if scf_reference is not None:
        if scf_reference == "restricted" and (multiplicity or 1) > 1:
            return SpinTreatment(None, notes=(QualifierNote(
                _CODE_RESTRICTED_OPEN_SHELL,
                f"scf_reference states restricted for multiplicity {multiplicity}"),))
        return SpinTreatment(scf_reference, "scf_reference")
    open_shell = multiplicity is not None and multiplicity > 1
    if job_was_run and not agnostic and method_type is not None and open_shell:
        if program_name in RULE_PROGRAMS:
            return SpinTreatment("unrestricted", "arc_rule", (QualifierNote(
                _CODE_FROM_RULE,
                f"unrestricted for multiplicity {multiplicity}: ARC runs every {program_name} job of a species "
                "above multiplicity 1 unrestricted; the job's deck and scf_reference state none"),))
        return SpinTreatment(None, notes=(QualifierNote(
            _CODE_NOT_STATED,
            f"the job's deck states no SCF reference and ARC's multiplicity rule does not describe "
            f"its {program_name or 'unknown'} writer"),))
    return NOT_STATED


__all__ = [
    "REFERENCE_AGNOSTIC_METHOD_TYPES", "RULE_PROGRAMS", "SCF_REFERENCE_NOT_READ_PROGRAMS", "SpinTreatment",
    "decide_spin_treatment", "header_software", "method_type_of", "multiplicity_of", "program_key", "spin_program",
]
