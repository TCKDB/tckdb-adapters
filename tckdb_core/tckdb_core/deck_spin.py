"""The SCF reference a job's input deck states, as TCKDB's ``spin_treatment``, read in the program's own syntax.

TCKDB's level of theory carries ``spin_treatment`` (``restricted``, ``unrestricted``, ``restricted_open``) and
stores it as declared; a missing value is a different level row (``unknown``). This module reads what the input-deck
text a producer recorded for one job states about the reference, for Q-Chem, Gaussian, ORCA and Molpro. It reads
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
  ``unrestricted`` above it. Every ``$rem`` block of a multi-job deck (``@@@``) is read and they must agree.
* Gaussian 16: the prefix of the method in the route (``method/basis`` or a bare keyword): ``u`` -> ``unrestricted``;
  ``ro`` -> ``restricted_open`` above multiplicity 1; ``r`` and no prefix -> ``restricted`` for a singlet (the
  default for a closed-shell singlet is the restricted method). An ``r`` prefix on an open shell is a restricted
  reference of an open-shell molecule, which is not stated. No prefix on an open shell is not stated either (the
  program's default there is a method-dependent choice). The prefix is found by comparing the route's method with the
  level's ``method``; a route that does not hold that method states nothing.
* ORCA 5 and 6: the ``RHF`` / ``RKS``, ``UHF`` / ``UKS`` and ``ROHF`` / ``ROKS`` keywords of the ``!`` lines and
  ``HFTyp`` of the ``%scf`` block. The manual (Wavefunction Types: RHF/RKS, UHF/UKS, ROKS) says RKS, UKS and ROKS are
  synonyms of RHF, UHF and ROHF, and that with nothing given for ``HFTyp`` the program assumes RHF/RKS for
  multiplicity 1 and UHF/UKS above it, which is the default read when no keyword is present.
* Molpro 2024 and later: the SCF command of the deck. ``hf`` / ``rhf`` (the manual: "closed and open-shell spin
  restricted Hartree-Fock", the two directives being identical) and ``ks`` / ``rks`` -> ``restricted`` for a singlet
  and ``restricted_open`` above it; ``rohf`` the same; ``uhf`` / ``uks`` -> ``unrestricted``. A deck with no such
  command states nothing.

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

from tckdb_core.deck_qualifiers import (
    COMPOUND_DECK,
    DECK_SHAPE_MISMATCH,
    ROUTE_COMMENT,
    _LINK1,
    _NEW_JOB,
    _gaussian_method_part,
    _gaussian_tokens,
    _orca_blocks,
    _orca_drop_coordinates,
    _orca_pairs,
)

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
    :mod:`tckdb_core.deck_qualifiers`).
    """

    value: str | None = None
    conflicting: str | None = None
    restricted_on_open_shell: str | None = None
    not_read: str | None = None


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
    stated: list[tuple[str, str]] = []
    in_rem = False
    saw_rem = False
    unreadable = False
    for line in lines:
        text = line.split("!", 1)[0].strip()
        if _QCHEM_REM.match(text):
            in_rem = saw_rem = True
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
                    stated.append((_U, "UNRESTRICTED true"))
                else:
                    stated.append((_RO if isinstance(multiplicity, int) and multiplicity > 1 else _R,
                                   "UNRESTRICTED false"))
    if unreadable:
        return NOT_STATED
    if not saw_rem:
        return NOT_STATED
    # ``UNRESTRICTED false`` on an open shell was read above as a restricted-open reference.
    return _settle(stated, multiplicity, default=_default_for(multiplicity))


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

#: Method names that carry their own reference (the level's method itself reads as one).
_GAUSSIAN_NAMED_REFERENCES = {"hf": None, "rhf": _R, "uhf": _U, "rohf": _RO}


def _gaussian_candidates(route: str) -> list[str]:
    """The lower-case method of each ``method/basis`` token of the route and each bare keyword."""
    found: list[str] = []
    for token in _gaussian_tokens(route):
        method = _gaussian_method_part(token)
        found.append((method if method is not None else token).lower())
    return found


def _gaussian_reference(candidate: str, method: str) -> str | None:
    """``r``, ``ro``, ``u`` or ``""`` (no prefix) when ``candidate`` is ``<prefix><method>``; ``None`` if it is not."""
    base = method.split("(")[0]

    def named(prefix: str) -> bool:
        whole = prefix + method
        if candidate == whole:
            return True
        # Options on a method whose own name has parentheses: ``uccsd(t,full)`` for ``ccsd(t)``.
        return "(" in method and candidate.startswith(prefix + base + "(")

    own = _GAUSSIAN_NAMED_REFERENCES.get(method)
    if method in _GAUSSIAN_NAMED_REFERENCES and candidate == method:
        return own if own is not None else ""
    for prefix in (_RO, _U, _R):
        if named(prefix):
            return prefix
    if named(""):
        return ""
    return None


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
        if prefix is None:
            continue
        if prefix == "":
            # No prefix: the program's restricted method, stated for a singlet only.
            if isinstance(multiplicity, int) and not isinstance(multiplicity, bool) and multiplicity == 1:
                stated.append((_R, candidate))
            continue
        stated.append((prefix, candidate))
    return _settle(stated, multiplicity)


# ------------------------------------------------------------------------------------------------ Molpro

#: Molpro's ``hf``, ``rhf`` and ``ks`` are closed- and open-shell restricted programs, so they state the
#: restricted-open kind, which :func:`_settle` reads as restricted for a singlet.
_MOLPRO_COMMANDS = {
    "hf": _RO, "rhf": _RO, "hf-scf": _RO, "rhf-scf": _RO, "ks": _RO, "rks": _RO, "rohf": _RO,
    "uhf": _U, "uhf-scf": _U, "uks": _U,
}


def _read_molpro(lines: list[str], multiplicity: int | None) -> DeckSpin:
    stated: list[tuple[str, str]] = []
    for line in lines:
        for statement in re.split(r"[;{}]", line):
            command = statement.split(",", 1)[0].strip().lower()
            kind = _MOLPRO_COMMANDS.get(command)
            if kind is not None:
                stated.append((kind, command))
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
    name = str(program or "").strip().lower().replace("-", "")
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
    return NOT_STATED
