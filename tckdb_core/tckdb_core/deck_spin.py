"""The SCF reference a job's input deck states, as TCKDB's ``spin_treatment``, read in the program's own syntax.

TCKDB's level of theory carries ``spin_treatment`` (``restricted``, ``unrestricted``, ``restricted_open``) and
stores it as declared; a missing value is a different level row (``unknown``). This module reads what the input-deck
text a producer recorded for one job states about the reference, for Q-Chem, Gaussian, ORCA, Molpro and CFOUR. It reads
program syntax and no producer's key, so a producer passes the deck text, the program name, the species'
multiplicity and the method of the level. Anything the deck does not settle is returned as no value, and the caller
decides what else it may state.

The program semantics read (``multiplicity`` is the species', never the deck's own charge/multiplicity line):

* Q-Chem 6.1: ``$rem`` ``UNRESTRICTED``. The manual (Basic SCF Job Control, ``UNRESTRICTED``) defines the keyword as
  "TRUE: do not constrain the spatial part of the alpha and beta orbitals", "FALSE: constrain the spatial part of
  the alpha and beta orbitals to be the same", and gives the default as FALSE for closed-shell and TRUE for
  open-shell systems. ``TRUE`` -> ``unrestricted``. ``FALSE`` on a singlet -> ``restricted``; on a multiplicity above 1
  the orbitals are constrained to be spatially the same, which is restricted open-shell (ROHF / ROKS) ->
  ``restricted_open``. No keyword in any ``$rem`` block states the manual's default: ``restricted`` for a singlet,
  ``unrestricted`` above it. Every ``$rem`` block of a multi-job deck (``@@@``) is read; a block with no keyword takes
  that default, and the blocks must agree.
* Gaussian 16: the prefix of the method in the route (``method/basis`` or a bare keyword): ``u`` -> ``unrestricted``;
  ``ro`` -> ``restricted_open`` above multiplicity 1; ``r`` and no prefix -> ``restricted`` for a singlet (the
  default for a closed-shell singlet is the restricted method). An ``r`` prefix on an open shell is a restricted
  reference of an open-shell molecule, which is not stated. No prefix on an open shell is not stated either (the
  program's default there is a method-dependent choice). The prefix is TCKDB's reading of the name
  (:func:`tckdb_core.method_families.spin_prefix_read`): the route's method is compared with the level's ``method``
  whether the level writes it with the prefix (``ub3lyp``) or without (``b3lyp``), and a name TCKDB lists as not prefixed
  (``rpbe``, ``r2scan``, ``rocbs-qb3``) carries none. Where TCKDB's table does not know the name, the level anchors the
  reading (``upw6b95d3`` for the level method ``pw6b95d3`` is ``u`` and that method); a level method that itself starts
  like a prefix TCKDB does not read states nothing. A route that does not hold the level's method states nothing.
  ``Stable=Opt`` (or ``RepOpt``, without ``NoOpt``) states no restricted reference: the manual lets the wavefunction
  become unrestricted there. A bare ``Stable`` only tests, and ``Stable=(RExt,NoOpt)`` (what ARC writes) changes nothing. The
  route's ``#`` head is read by :func:`tckdb_core.route_level.route_head`: ``#PBE1PBE/...`` is read both ways (the manual
  does not say whether a ``#P`` needs a blank) and the reading that holds the level's method is used.
* ORCA 5 and 6: the ``RHF`` / ``RKS``, ``UHF`` / ``UKS`` and ``ROHF`` / ``ROKS`` keywords of the ``!`` lines and
  ``HFTyp`` of the ``%scf`` block. The manual (Wavefunction Types: RHF/RKS, UHF/UKS, ROKS) says RKS, UKS and ROKS are
  synonyms of RHF, UHF and ROHF, and that with nothing given for ``HFTyp`` the program assumes RHF/RKS for
  multiplicity 1 and UHF/UKS above it, which is the default read when no keyword is present.
* Molpro 2024 and later: the reference the correlated method is built on, which for the decks a producer writes (an
  ``{hf; wf,spin=2S}`` card, then the method) is the SCF command. A leading ``df-`` or ``ldf-`` is dropped from every
  command before it is matched (``df-hf`` reads as ``hf``, ``df-casscf`` as ``casscf``). ``hf`` / ``rhf`` (the manual:
  "closed and open-shell spin restricted Hartree-Fock", the two directives being identical), ``ks`` / ``rks`` and
  ``rohf`` -> ``restricted`` for a singlet and ``restricted_open`` above it, whatever correlated command follows
  (``uccsd(t)``, ``rccsd(t)``, ``rmp2``, ``ump3``, ``ump4``, ``ucisd``: the manual runs the restricted open-shell
  variant after an RHF SCF; the amplitude variant belongs to the method name, not to the reference); ``uhf`` / ``uks``
  -> ``unrestricted``, and a ``uhf`` / ``uks`` card after an ``hf`` / ``ks`` card decides over it (``{hf}`` then
  ``uhf;`` is what a producer writes for an open-shell Hartree-Fock level). ``ump2`` after a restricted SCF card on an
  open shell is not stated: the manual does not say whether it then runs on UHF or on restricted open-shell orbitals.
  A deck with a multireference command (``casscf``, ``mcscf``, ``multi``, ``mrci``, ``mrci-f12``, ``rs2``, ``rs2c``,
  ``rs3``, ``caspt2``, ``nevpt2``) is built on a CASSCF reference, which is none of the three, and states nothing.
  The whole mapping is ``MOLPRO_SCF_COMMANDS``, ``MOLPRO_UNRESTRICTED_SCF_COMMANDS``, ``MOLPRO_MP2_COMMANDS`` and
  ``MOLPRO_MULTIREFERENCE_COMMANDS``.
* CFOUR 2.1: the ``REF`` / ``REFERENCE`` keyword of the ``*CFOUR(...)`` line: ``RHF`` (0) -> ``restricted``, ``ROHF`` (2) ->
  ``restricted_open``, ``UHF`` (1) -> ``unrestricted``; the manual's default is RHF, but a deck that does not state
  the keyword states nothing here (an open shell has to state it explicitly in CFOUR). ``TCSCF`` and ``CASSCF`` state nothing.

``restricted`` for a multiplicity above 1 is never returned as a value: it is reported in
``restricted_on_open_shell`` and the caller sends nothing. Two different statements in one deck (two ``$rem`` blocks, two
route keywords, a keyword and ``HFTyp``) are reported in ``conflicting`` and no value is returned. A deck whose shape
is not the program's, that holds several jobs (ORCA ``$new_job``, Gaussian ``--Link1--``), or whose Gaussian route
holds a ``!`` comment is not read (``not_read``), as for the typed level qualifiers.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from tckdb_schemas.hessian_method_detection import orca_keyword_lines
from tckdb_schemas.method_families import SPIN_PREFIXES
from tckdb_schemas.method_keys import strip_core_option

from tckdb_core.deck_qualifiers import (
    COMPOUND_DECK,
    DECK_SHAPE_MISMATCH,
    ROUTE_COMMENT,
    _LINK1,
    _NEW_JOB,
    _gaussian_method_part,
    _gaussian_options,
    _gaussian_split,
    _gaussian_tokens,
    _orca_blocks,
    _orca_drop_coordinates,
    _orca_pairs,
)
from tckdb_core.method_families import spin_prefix_in_doubt, spin_prefix_read
from tckdb_core.route_level import route_head, share_method_key

#: The values of TCKDB's ``spin_treatment`` this module returns.
RESTRICTED = "restricted"
UNRESTRICTED = "unrestricted"
RESTRICTED_OPEN = "restricted_open"
SPIN_TREATMENTS = (RESTRICTED, UNRESTRICTED, RESTRICTED_OPEN)

#: What a deck states before the multiplicity is applied: a restricted, restricted-open or unrestricted method.
_R, _RO, _U = "r", "ro", "u"


@dataclass(frozen=True)
class DeckSpin:
    """What a deck states about the SCF reference.

    ``value`` is the ``spin_treatment`` to send, or ``None``. ``conflicting`` is the detail (one ASCII line) of
    a deck that states two references. ``restricted_on_open_shell`` is the detail of a deck that states a
    restricted reference for a multiplicity above 1 (nothing is sent for it). ``not_read`` is why a deck was not
    read (the ``DECK_SHAPE_MISMATCH`` / ``COMPOUND_DECK`` / ``ROUTE_COMMENT`` values of
    :mod:`tckdb_core.deck_qualifiers`). ``not_stated`` is the reason (one ASCII sentence) a deck that is read states
    nothing although it holds the commands of its program: a multireference (CASSCF) reference, which is neither
    restricted, restricted-open nor unrestricted, or a command the manual leaves ambiguous.
    """

    value: str | None = None
    conflicting: str | None = None
    restricted_on_open_shell: str | None = None
    not_read: str | None = None
    not_stated: str | None = None


NOT_STATED = DeckSpin()


def _settle(
    stated: Iterable[tuple[str, str]], multiplicity: int | None, *, default: str | None = None,
) -> DeckSpin:
    """Apply the multiplicity to what a deck states: ``stated`` is ``(kind, how it was written)`` pairs.

    ``kind`` is ``r``, ``ro`` or ``u``. Two different kinds conflict. ``default`` is the program's default
    reference, used only when the deck states none and the manual gives one.
    """
    pairs = list(stated)
    kinds = list(dict.fromkeys(kind for kind, _ in pairs))
    if len(kinds) > 1:
        written = ", ".join(dict.fromkeys(text for _, text in pairs))
        return DeckSpin(conflicting=f"the deck states more than one SCF reference ({written})")
    if not kinds:
        return DeckSpin(value=default)
    kind, text = kinds[0], next(text for k, text in pairs if k == kinds[0])
    if kind == _U:
        return DeckSpin(value=UNRESTRICTED)
    if not isinstance(multiplicity, int) or isinstance(multiplicity, bool):
        return NOT_STATED
    if multiplicity == 1:
        return DeckSpin(value=RESTRICTED)
    if kind == _RO:
        return DeckSpin(value=RESTRICTED_OPEN)
    return DeckSpin(restricted_on_open_shell=f"the deck states a restricted reference ({text}) for multiplicity {multiplicity}")


def _default_for(multiplicity: int | None) -> str | None:
    """The default reference of a program whose manual gives it by multiplicity: restricted for 1, unrestricted above."""
    if not isinstance(multiplicity, int) or isinstance(multiplicity, bool) or multiplicity < 1:
        return None
    return RESTRICTED if multiplicity == 1 else UNRESTRICTED


# ------------------------------------------------------------------------------------------------ Q-Chem

_QCHEM_REM = re.compile(r"^\$rem\s*$", re.IGNORECASE)
_QCHEM_END = re.compile(r"^\$end\s*$", re.IGNORECASE)
_QCHEM_BOOLEANS = {"true": True, "1": True, "false": False, "0": False}


def _read_qchem(lines: list[str], multiplicity: int | None) -> DeckSpin:
    if not lines[0].startswith("$"):
        return DeckSpin(not_read=DECK_SHAPE_MISMATCH)
    open_shell = isinstance(multiplicity, int) and not isinstance(multiplicity, bool) and multiplicity > 1
    default = _default_for(multiplicity)
    blocks: list[list[tuple[str, str]]] = []      # what each $rem block states (empty: nothing)
    in_rem = False
    unreadable = False
    for line in lines:
        text = line.split("!", 1)[0].strip()
        if _QCHEM_REM.match(text):
            in_rem = True
            blocks.append([])
        elif _QCHEM_END.match(text):
            in_rem = False
        elif in_rem and text:
            tokens = re.split(r"[\s=]+", text, maxsplit=1)
            if tokens[0].lower() == "unrestricted":
                value = tokens[1].strip().lower() if len(tokens) > 1 else ""
                if value not in _QCHEM_BOOLEANS:
                    unreadable = True
                    continue
                if _QCHEM_BOOLEANS[value]:
                    blocks[-1].append((_U, "UNRESTRICTED true"))
                else:
                    # ``UNRESTRICTED false`` on an open shell is a restricted-open reference.
                    blocks[-1].append((_RO if open_shell else _R, "UNRESTRICTED false"))
    if unreadable or not blocks:
        return NOT_STATED
    stated: list[tuple[str, str]] = []
    for block in blocks:
        if block:
            stated.extend(block)
        elif default is not None:
            # A block with no keyword takes the manual's default for the multiplicity, so it must agree with the others.
            stated.append((_U if default == UNRESTRICTED else _R, f"no UNRESTRICTED (the default, {default})"))
        elif any(blocks):
            return NOT_STATED           # another block states one and this block's default is not known
    return _settle(stated, multiplicity)


# ------------------------------------------------------------------------------------------------ ORCA

_ORCA_REFERENCES = {
    "rhf": _R, "rks": _R, "uhf": _U, "uks": _U, "rohf": _RO, "roks": _RO,
}


def _read_orca(lines: list[str], multiplicity: int | None) -> DeckSpin:
    if not lines[0].startswith(("!", "%", "$")):
        return DeckSpin(not_read=DECK_SHAPE_MISMATCH)
    if any(_NEW_JOB.match(line) for line in lines):
        return DeckSpin(not_read=COMPOUND_DECK)
    lines = _orca_drop_coordinates(lines)
    stated: list[tuple[str, str]] = []
    for keyword_line in orca_keyword_lines(lines):
        for token in keyword_line.split():
            kind = _ORCA_REFERENCES.get(token.lower())
            if kind is not None:
                stated.append((kind, token))
    for name, content, single_line in _orca_blocks(lines):
        if name != "scf":
            continue
        for key, value in _orca_pairs(content, single_line):
            if key == "hftyp" and value in _ORCA_REFERENCES:
                stated.append((_ORCA_REFERENCES[value], f"HFTyp {value}"))
    return _settle(stated, multiplicity, default=_default_for(multiplicity))


# ------------------------------------------------------------------------------------------------ Gaussian

def _gaussian_candidates(route: str) -> list[str]:
    """The lower-case method of each ``method/basis`` token of the route and each bare keyword.

    A head that is ambiguous (``#PBE1PBE``, see :class:`tckdb_core.route_level.RouteHead`) contributes the tokens of
    each reading; the caller keeps the one whose method is the level's.
    """
    found: list[str] = []
    for reading in range(len(route_head(route).readings)):
        for token in _gaussian_tokens(route, reading=reading):
            method = _gaussian_method_part(token)
            found.append((method if method is not None else token).lower())
    return list(dict.fromkeys(found))


#: What :func:`_gaussian_reference` returns for a route method whose prefix is in doubt: nothing is stated.
_IN_DOUBT = "in doubt"


def _gaussian_reference(candidate: str, method: str) -> str | None:
    """``r``, ``ro``, ``u`` or ``""`` (no prefix) when ``candidate`` is the level's ``method``, with a reference prefix or
    without one; ``None`` if it is another method; :data:`_IN_DOUBT` if it is the method but whether its first letters are
    a reference is not known.

    A core option on either name (``uccsd(t,full)``, ``ump2(full)``) is dropped first
    (:func:`tckdb_schemas.method_keys.strip_core_option`). The prefix is TCKDB's reading of the name
    (:func:`tckdb_core.method_families.spin_prefix_read`), never a table of this module: a ``u``, ``r`` or ``ro`` in front
    of a method TCKDB lists states a reference (``ub3lyp`` is ``b3lyp`` with ``u``, whether the level's method is written
    ``b3lyp`` or ``ub3lyp``); a name TCKDB lists as not prefixed (``rpbe``, ``r2scan``, ``rscan``, ``rocbs-qb3``) is a
    method of its own and states none. The two stems are one method when they share a key, as the route comparison
    asks (:func:`tckdb_core.route_level.share_method_key`: ``camb3lyp`` and ``ucam-b3lyp``, ``pbe0`` and ``upbe1pbe``).
    Where the level's method is the one without the letters and the route's has them (``upw6b95d3`` for ``pw6b95d3``)
    the level anchors the reading, as :func:`tckdb_core.route_level._same_method` treats a prefix in doubt: the letters
    are the prefix. Where the level's own name is the one that starts like a prefix TCKDB does not read (``upw6b95d3``
    for ``upw6b95d3``) nothing anchors it and nothing is stated.
    """
    candidate, method = strip_core_option(candidate), strip_core_option(method)
    own_prefix, _ = spin_prefix_read(candidate)
    own_stem = candidate[len(own_prefix):] if own_prefix and candidate.startswith(own_prefix) else candidate
    method_prefix = spin_prefix_read(method)[0]
    method_stem = method[len(method_prefix):] if method_prefix and method.startswith(method_prefix) else method
    if share_method_key(own_stem, method_stem):
        if not own_prefix and spin_prefix_in_doubt(candidate):
            return _IN_DOUBT
        return own_prefix
    for prefix in SPIN_PREFIXES:
        # The route is the level's method with the letters in front of it. TCKDB reads them as a prefix, or it does
        # not know the name and the level shows what they are in front of; a name it lists as not prefixed is another
        # method (``rpbe`` is not ``pbe``).
        if candidate.startswith(prefix) and share_method_key(candidate[len(prefix):], method):
            if spin_prefix_read(candidate)[0] == prefix or spin_prefix_in_doubt(candidate):
                return prefix
    return None


#: ``Stable`` options that ask for the wavefunction to be re-optimized when an instability is found (``RepOpt`` is a
#: synonym of ``Opt``); ``NoOpt`` prevents it and is the default of the keyword.
_STABLE_REOPTIMIZES = frozenset({"opt", "repopt"})


def _gaussian_stable_reoptimizes(route: str) -> bool:
    """Whether the route asks ``Stable=Opt``: the G16 manual (Stable) says the wavefunction is then allowed to become
    unrestricted when an instability is found, so a restricted method named in the route is not the reference the job
    ends on. A bare ``Stable`` only tests (the manual: the default is not to re-optimize), ``Stable=(RExt,NoOpt)`` is the
    form ARC writes, and an explicit ``NoOpt`` wins over ``Opt``."""
    for reading in range(len(route_head(route).readings)):
        for token in _gaussian_tokens(route, reading=reading):
            split = _gaussian_split(token)
            if split is None or split[0] != "stable":
                continue
            options = {option.lower().split("=")[0] for option in _gaussian_options(split[1])}
            if options & _STABLE_REOPTIMIZES and "noopt" not in options:
                return True
    return False


def _read_gaussian(lines: list[str], multiplicity: int | None, method: str | None) -> DeckSpin:
    if not lines[0].startswith("#"):
        return DeckSpin(not_read=DECK_SHAPE_MISMATCH)
    if any(_LINK1.match(line) for line in lines):
        return DeckSpin(not_read=COMPOUND_DECK)
    route = lines[0]
    if "!" in route:
        return DeckSpin(not_read=ROUTE_COMMENT)
    name = str(method or "").strip().lower()
    if not name:
        return NOT_STATED
    stated: list[tuple[str, str]] = []
    for candidate in _gaussian_candidates(route):
        prefix = _gaussian_reference(candidate, name)
        if prefix is None or prefix == _IN_DOUBT:
            continue
        if prefix == "":
            # No prefix: the program's restricted method, stated for a singlet only.
            if isinstance(multiplicity, int) and not isinstance(multiplicity, bool) and multiplicity == 1:
                stated.append((_R, candidate))
            continue
        stated.append((prefix, candidate))
    if stated and _gaussian_stable_reoptimizes(route):
        # Stable=Opt lets a restricted wavefunction become unrestricted: only an unrestricted method stays stated.
        stated = [(kind, text) for kind, text in stated if kind == _U]
    return _settle(stated, multiplicity)


# ------------------------------------------------------------------------------------------------ Molpro

#: The Molpro mapping, in one place. Every command is matched without a leading ``df-`` or ``ldf-``.
#: The SCF commands a deck states, as the kind of reference: ``hf``, ``rhf``, ``ks``, ``rks`` and ``rohf`` are the
#: closed- and open-shell restricted programs (``_RO``: restricted for a singlet, restricted open-shell above it);
#: ``uhf`` and ``uks`` are unrestricted. The correlated command that follows (``uccsd(t)``, ``rccsd(t)``, ``rmp2``,
#: ``ump3``, ``ucisd``) names a variant on the same reference and is not read.
MOLPRO_SCF_COMMANDS = {
    "hf": _RO, "rhf": _RO, "hf-scf": _RO, "rhf-scf": _RO, "ks": _RO, "rks": _RO, "rohf": _RO,
    "uhf": _U, "uhf-scf": _U, "uks": _U,
}
#: The unrestricted SCF commands: one after a restricted SCF card decides over it.
MOLPRO_UNRESTRICTED_SCF_COMMANDS = frozenset(c for c, kind in MOLPRO_SCF_COMMANDS.items() if kind == _U)
#: ``ump2`` after a restricted SCF card on an open shell: the manual says both that it is UHF-based and that the
#: ``u`` codes run the restricted open-shell variant after an RHF SCF, so nothing is stated for it.
MOLPRO_MP2_COMMANDS = frozenset({"ump2"})
#: Commands built on a CASSCF (multireference) reference: it is neither restricted, restricted open-shell nor
#: unrestricted, so a deck holding one states nothing. (``ci`` is single-reference CISD and follows the SCF card.)
MOLPRO_MULTIREFERENCE_COMMANDS = frozenset({
    "casscf", "mcscf", "multi", "mrci", "mrci-f12", "rs2", "rs2c", "rs3", "caspt2", "nevpt2",
})
_MOLPRO_DENSITY_FITTED = re.compile(r"^(?:ldf|df)-")


def _molpro_commands(lines: list[str]) -> list[str]:
    """The command of each statement of the deck (the text before its first comma), in order, lower case, without a
    ``df-`` or ``ldf-`` prefix."""
    commands: list[str] = []
    for line in lines:
        for statement in re.split(r"[;{}]", line):
            command = statement.split(",", 1)[0].strip().lower()
            if command:
                commands.append(_MOLPRO_DENSITY_FITTED.sub("", command))
    return commands


def _read_molpro(lines: list[str], multiplicity: int | None) -> DeckSpin:
    # Another program's deck is not read as Molpro's: Q-Chem ``$``, ORCA ``!`` / ``%``, Gaussian ``#`` and the CFOUR
    # keyword line start differently from every line a Molpro card sequence has.
    if lines[0].startswith(("$", "!", "#", "%", "@", "*CFOUR", "*ACES2", "*CRAPS")):
        return DeckSpin(not_read=DECK_SHAPE_MISMATCH)
    commands = _molpro_commands(lines)
    multireference = sorted({c for c in commands if c in MOLPRO_MULTIREFERENCE_COMMANDS})
    if multireference:
        return DeckSpin(not_stated=(
            f"the deck holds {', '.join(multireference)}, and a multireference method is built on a CASSCF reference, "
            "which is not a restricted, restricted open-shell or unrestricted one"))
    stated: list[tuple[str, str]] = []
    for command in commands:
        kind = MOLPRO_SCF_COMMANDS.get(command)
        if kind is None:
            continue
        if kind == _U:
            stated = [(k, c) for k, c in stated if k == _U]       # a later uhf / uks card decides over an hf / ks one
        stated.append((kind, command))
    has_ump2 = any(c in MOLPRO_MP2_COMMANDS for c in commands)
    if has_ump2 and not any(k == _U for k, _ in stated) and multiplicity != 1:
        return DeckSpin(not_stated=(
            "the deck holds ump2 after a restricted SCF card, and the Molpro manual does not say whether it then runs "
            "on UHF or on restricted open-shell orbitals"))
    return _settle(stated, multiplicity)


# ------------------------------------------------------------------------------------------------ CFOUR

_CFOUR_REFERENCE = re.compile(r"(?<![A-Za-z0-9_])REF(?:ERENCE)?\s*=\s*([A-Za-z0-9]+)", re.IGNORECASE)
_CFOUR_REFERENCES = {"rhf": _R, "0": _R, "uhf": _U, "1": _U, "rohf": _RO, "2": _RO}


def _read_cfour(lines: list[str], multiplicity: int | None) -> DeckSpin:
    if not lines[0].upper().startswith(("*CFOUR", "*ACES2", "*CRAPS")):
        return DeckSpin(not_read=DECK_SHAPE_MISMATCH)
    stated: list[tuple[str, str]] = []
    for value in _CFOUR_REFERENCE.findall("\n".join(lines)):
        kind = _CFOUR_REFERENCES.get(value.lower())
        if kind is None:
            return NOT_STATED        # TCSCF, CASSCF or a value this module does not know
        stated.append((kind, f"REF={value.upper()}"))
    return _settle(stated, multiplicity)


# ------------------------------------------------------------------------------------------------ entry point


def spin_from_deck(
    program: str | None, text: str | None, *, multiplicity: int | None, method: str | None = None,
) -> DeckSpin:
    """The ``spin_treatment`` the deck ``text`` states for ``program`` (see the module docstring).

    ``multiplicity`` is the species' (``None`` when not known: only an unrestricted reference is then
    stated). ``method`` is the level's method, needed to find a Gaussian route's method prefix. A program with
    no reader here, and an empty text, state nothing and are not reported.
    """
    name = "".join(ch for ch in str(program or "").lower() if ch not in "-_ ")
    if not isinstance(text, str) or not text.strip():
        return NOT_STATED
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    if name == "qchem":
        return _read_qchem(lines, multiplicity)
    if name == "orca":
        return _read_orca(lines, multiplicity)
    if name == "gaussian":
        return _read_gaussian(lines, multiplicity, method)
    if name == "molpro":
        return _read_molpro(lines, multiplicity)
    if name == "cfour":
        return _read_cfour(lines, multiplicity)
    return NOT_STATED
