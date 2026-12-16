"""The deposit map: the depositor's statement of what a MESS run is, read into frozen dataclasses.

A MESS input and output state a rate and the model behind it, but not what the species are (a SMILES), which
ESS calculations back them, how the rate was fitted, or what level a sampling used. A deposit map is a YAML file
in which the depositor says so. ``load_deposit(path)`` reads it and checks its shape strictly; it reads no file
the map names and parses no SMILES (this package needs no RDKit). :mod:`tckdb_mess.checks` compares the map, the
MESS files and the ESS logs.

The shape (every path is relative to the map's directory unless it is absolute)::

    mess_input: mess_rotd.inp            # required
    mess_output: mess_rotd.out           # required: the rate
    mess_log: mess_rotd.log              # optional: the MESS log (a PST run's TST level)
    barrier: B1                          # optional; the checks need it when the input has several barriers
    method: vrc_tst                      # optional; must match the barrier's core
    mess_version: "2026.11.0"            # optional
    species:                             # required: every MESS name on the barrier's two sides
      W1:  {smiles: "C",     log: ../g16_ch4/ch4_opt_freq.log}
      CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}
      H:   {smiles: "[H]",   log: ../g16_ch4/h_atom.log}
      CH3_2: {same_as: CH3_1}            # a second fragment that is the same species and log
    inputs: {CH3: ../g16_ch4/ch3_opt_freq.gjf}   # optional: a species' Gaussian input deck
    vrc_tst: {...}                       # at most one method block, and only the one `method` names; the others:
    #   phase_space_theory: {prefactor_source: estimated}
    #   variational_tst_scan: {points: {1: ..., 7: ...}, constrained_opt_logs: {1: ...}, path_coordinate: [1, 5]}
    rate: {fit: {a: ..., a_units: ..., n: ..., ea: ..., ea_units: ..., t0_k: ..., tmin_k: ..., tmax_k: ...}}

An unknown key, a missing required key, a species entry that gives neither ``smiles`` with ``log`` nor
``same_as``, and a method block that contradicts ``method`` are each refused with a coded
:class:`~tckdb_mess.errors.MessReadError`.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from tckdb_schemas.enums import PstPrefactorSource

from ._text import read_text
from .errors import MessReadError
from .warning_codes import MessReadErrorCode as E

__all__ = [
    "Deposit", "Level", "METHODS", "PathPoint", "PhaseSpaceBlock", "RateFit", "SUPPORTED_METHODS", "SpeciesEntry",
    "VariationalBlock", "VrcTstBlock", "load_deposit", "parse_deposit",
]

#: The method names a map may state. ``capture`` and ``inverse_laplace_transform`` are accepted here and refused by
#: the checks (``barrierless_method_not_supported``): no MESS file states their fields.
METHODS = ("vrc_tst", "phase_space_theory", "variational_tst_scan", "capture", "inverse_laplace_transform")
#: The methods that have a block in the map.
SUPPORTED_METHODS = ("vrc_tst", "phase_space_theory", "variational_tst_scan")

_TOP_KEYS = ("mess_input", "mess_output", "mess_log", "barrier", "method", "mess_version", "species", "inputs",
             "vrc_tst", "phase_space_theory", "variational_tst_scan", "rate")
_TOP_REQUIRED = ("mess_input", "mess_output", "species")
_VRC_KEYS = ("flux_file", "tst_input", "mc_flux_input", "dividing_surfaces", "structure_input", "sampling_template",
             "raw_flux", "sampling_level", "correction_level", "dynamical_correction_factor")
_PST_KEYS = ("prefactor_source",)
_VAR_KEYS = ("points", "constrained_opt_logs", "path_coordinate")
_FIT_KEYS = ("a", "a_units", "n", "ea", "ea_units", "t0_k", "tmin_k", "tmax_k")
_FIT_NUMBERS = ("a", "n", "ea", "t0_k", "tmin_k", "tmax_k")
_FIT_TEXT = ("a_units", "ea_units")


@dataclass(frozen=True)
class Level:
    """A level of theory as the map states it: a method and a basis, both as written."""

    method: str
    basis: str


@dataclass(frozen=True)
class SpeciesEntry:
    """One MESS species name and what the map says it is.

    ``smiles`` and ``log`` are the entry's own, or those of the entry ``same_as`` names (then ``same_as`` is that
    name). The SMILES is a string: nothing here parses it.
    """

    name: str
    smiles: str
    log: Path
    same_as: str | None = None


@dataclass(frozen=True)
class VrcTstBlock:
    """The ``vrc_tst`` block: optional VaReCoF files and the depositor's statements about the sampling."""

    flux_file: Path | None = None
    tst_input: Path | None = None
    mc_flux_input: Path | None = None
    dividing_surfaces: Path | None = None
    structure_input: Path | None = None
    sampling_template: Path | None = None
    raw_flux: tuple[Path, ...] = ()
    sampling_level: Level | None = None
    #: A level, the word ``none`` (no correction applied, stated by the depositor), or ``None`` (not stated).
    correction_level: Level | Literal["none"] | None = None
    dynamical_correction_factor: float | None = None


@dataclass(frozen=True)
class PhaseSpaceBlock:
    """The ``phase_space_theory`` block. ``prefactor_source`` is one of TCKDB's ``PstPrefactorSource`` values."""

    prefactor_source: str | None = None


@dataclass(frozen=True)
class PathPoint:
    """A 1-based ordinal (the order of the ``RRHO`` blocks of a ``Variational`` barrier) and a log."""

    ordinal: int
    log: Path


@dataclass(frozen=True)
class VariationalBlock:
    """The ``variational_tst_scan`` block. ``points`` are the projected-frequency logs of the barrier's points;
    ``constrained_opt_logs`` the constrained optimisations that state the frozen bond; ``path_coordinate`` the
    two atoms (1-based) whose distance is the coordinate, when the logs state none."""

    points: tuple[PathPoint, ...] = ()
    constrained_opt_logs: tuple[PathPoint, ...] = ()
    path_coordinate: tuple[int, int] | None = None


@dataclass(frozen=True)
class RateFit:
    """The depositor's fit of the rate: ``k = a * (T / t0_k) ** n * exp(-ea / (R T))``, over ``tmin_k``..``tmax_k``.
    Units are strings as written; nothing here interprets them."""

    a: float
    a_units: str
    n: float
    ea: float
    ea_units: str
    t0_k: float
    tmin_k: float
    tmax_k: float


@dataclass(frozen=True)
class Deposit:
    """A deposit map as read. Paths are absolute or resolved against the map's directory."""

    source: Path
    mess_input: Path
    mess_output: Path
    species: tuple[SpeciesEntry, ...]
    mess_log: Path | None = None
    barrier: str | None = None
    method: str | None = None
    mess_version: str | None = None
    inputs: tuple[tuple[str, Path], ...] = ()
    vrc_tst: VrcTstBlock | None = None
    phase_space_theory: PhaseSpaceBlock | None = None
    variational_tst_scan: VariationalBlock | None = None
    rate_fit: RateFit | None = None

    def species_named(self, name: str) -> SpeciesEntry | None:
        for entry in self.species:
            if entry.name == name:
                return entry
        return None

    @property
    def method_block(self) -> str | None:
        """The name of the method block the map gives, or ``None`` when it gives none."""
        for name in SUPPORTED_METHODS:
            if getattr(self, name) is not None:
                return name
        return None


# ------------------------------------------------------------------------------------------------ YAML


class _Loader(yaml.SafeLoader):
    """``SafeLoader`` that refuses a key given twice in one mapping (PyYAML keeps the last silently)."""


def _construct_mapping(loader: _Loader, node: yaml.MappingNode, deep: bool = False):
    loader.flatten_mapping(node)
    seen: set = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        try:
            duplicate = key in seen
            seen.add(key)
        except TypeError:
            raise yaml.constructor.ConstructorError(
                None, None, "a mapping key is not a plain value", key_node.start_mark) from None
        if duplicate:
            raise yaml.constructor.ConstructorError(
                None, None, f"the key {key!r} is given twice in one mapping", key_node.start_mark)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)

# PyYAML follows YAML 1.1, which reads ``1e-10`` (no dot) and ``9.69e13`` (an exponent without a sign) as text. A
# rate fit is written that way as often as the long form, so every number with an exponent is a float here.
_Loader.add_implicit_resolver("tag:yaml.org,2002:float",
                              re.compile(r"^[-+]?(?:[0-9][0-9_]*)(?:\.[0-9_]*)?[eE][-+]?[0-9]+$"), list("-+0123456789"))


# ------------------------------------------------------------------------------------------------ entry points


def load_deposit(path: str | os.PathLike[str]) -> Deposit:
    """Read a deposit map. Paths in it resolve against the map's directory. Raises
    :class:`~tckdb_mess.errors.MessReadError` for a map that is not valid (see :mod:`tckdb_mess.deposit`)."""
    text, name = read_text(path)
    return parse_deposit(text, source=name, base=Path(os.path.abspath(path)).parent)


def parse_deposit(text: str, *, source: str = "<string>", base: str | os.PathLike[str] | None = None) -> Deposit:
    """Read deposit-map text. ``base`` is the directory relative paths resolve against (the current directory
    when ``None``); ``source`` names the map in errors."""
    try:
        data = yaml.load(text, Loader=_Loader)  # noqa: S506 - the loader is a SafeLoader subclass
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        reason = getattr(exc, "problem", None) or "the text is not YAML"
        raise MessReadError(E.DEPOSIT_SYNTAX, f"not valid YAML: {reason}", path=source,
                            line=mark.line + 1 if mark is not None else None) from None
    return _Reader(source, Path(base) if base is not None else Path.cwd()).deposit(data)


# ------------------------------------------------------------------------------------------------ reading


class _Reader:
    def __init__(self, source: str, base: Path):
        self.source = source
        self.base = base

    def fail(self, code: E, detail: str) -> MessReadError:
        return MessReadError(code, detail, path=self.source)

    # -- primitives

    def mapping(self, value: Any, where: str, allowed: tuple[str, ...], required: tuple[str, ...] = ()) -> dict:
        if not isinstance(value, dict):
            raise self.fail(E.DEPOSIT_SYNTAX, f"{where}: expected a mapping, found {_kind(value)}")
        for key in value:
            if not isinstance(key, str):
                raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: the key {key!r} is not text (quote a name YAML reads "
                                "as a boolean or a number)")
            if key not in allowed:
                raise self.fail(E.DEPOSIT_KEY_UNKNOWN, f"{where}: unknown key {key!r}; known: {', '.join(allowed)}")
        for key in required:
            if key not in value or value[key] is None:
                raise self.fail(E.DEPOSIT_KEY_MISSING, f"{where}: required key {key!r} is missing")
        return value

    def text(self, value: Any, where: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: expected non-empty text, found {_kind(value)} "
                            "(quote a value YAML would read as a number or a boolean)")
        return value.strip()

    def path(self, value: Any, where: str) -> Path:
        return Path(os.path.normpath(self.base / self.text(value, where)))

    def number(self, value: Any, where: str, *, positive: bool = False) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: expected a finite number, found {_kind(value)}")
        if positive and not value > 0:
            raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: expected a positive number, found {value!r}")
        return float(value)

    def factor(self, value: Any, where: str) -> float:
        """A number above 0 and at most 1 (the contract's bound for a dynamical correction factor)."""
        number = self.number(value, where, positive=True)
        if number > 1:
            raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: expected a number above 0 and at most 1, found {value!r}")
        return number

    def ordinal(self, key: Any, where: str) -> int:
        if isinstance(key, bool) or not (isinstance(key, int) or (isinstance(key, str) and key.isascii() and key.isdigit())) or int(key) < 1:
            raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}: expected a path point ordinal of 1 or more, found {key!r}")
        return int(key)

    # -- the document

    def deposit(self, data: Any) -> Deposit:
        top = self.mapping(data, "the map", _TOP_KEYS, _TOP_REQUIRED)
        method = None
        if top.get("method") is not None:
            method = self.text(top["method"], "method")
            if method not in METHODS:
                raise self.fail(E.DEPOSIT_VALUE_INVALID, f"method: {method!r} is not one of {', '.join(METHODS)}")
        blocks = {
            "vrc_tst": self.vrc_tst(top["vrc_tst"]) if top.get("vrc_tst") is not None else None,
            "phase_space_theory": (self.phase_space(top["phase_space_theory"])
                                   if top.get("phase_space_theory") is not None else None),
            "variational_tst_scan": (self.variational(top["variational_tst_scan"])
                                     if top.get("variational_tst_scan") is not None else None),
        }
        given = [name for name, block in blocks.items() if block is not None]
        if method is not None and any(name != method for name in given):
            raise self.fail(E.DEPOSIT_METHOD_CONTRADICTS,
                            f"method {method!r} but the map gives the block {[n for n in given if n != method][0]!r}")
        if len(given) > 1:
            raise self.fail(E.DEPOSIT_METHOD_CONTRADICTS, f"the map gives {len(given)} method blocks "
                            f"({', '.join(given)}); a deposit is one barrier and one method")
        species = self.species(top["species"])
        inputs = self.inputs(top.get("inputs"), species)
        return Deposit(
            source=Path(os.path.abspath(self.source)) if self.source != "<string>" else Path(self.source),
            mess_input=self.path(top["mess_input"], "mess_input"),
            mess_output=self.path(top["mess_output"], "mess_output"),
            species=species,
            mess_log=self.path(top["mess_log"], "mess_log") if top.get("mess_log") is not None else None,
            barrier=self.text(top["barrier"], "barrier") if top.get("barrier") is not None else None,
            method=method,
            mess_version=self.text(top["mess_version"], "mess_version") if top.get("mess_version") is not None else None,
            inputs=inputs,
            vrc_tst=blocks["vrc_tst"],
            phase_space_theory=blocks["phase_space_theory"],
            variational_tst_scan=blocks["variational_tst_scan"],
            rate_fit=self.rate(top.get("rate")),
        )

    def species(self, value: Any) -> tuple[SpeciesEntry, ...]:
        raw = self.mapping(value, "species", tuple(value) if isinstance(value, dict) else ())
        if not raw:
            raise self.fail(E.DEPOSIT_KEY_MISSING, "species: the map names no species")
        own: dict[str, tuple[str, Path]] = {}
        aliases: dict[str, str] = {}
        for name, entry in raw.items():
            where = f"species.{name}"
            body = self.mapping({} if entry is None else entry, where, ("smiles", "log", "same_as"))
            if "same_as" in body and body["same_as"] is not None:
                if body.get("smiles") is not None or body.get("log") is not None:
                    raise self.fail(E.DEPOSIT_SPECIES_INVALID, f"{where}: gives same_as together with smiles or log")
                aliases[name] = self.text(body["same_as"], f"{where}.same_as")
            else:
                if body.get("smiles") is None or body.get("log") is None:
                    raise self.fail(E.DEPOSIT_SPECIES_INVALID,
                                    f"{where}: states neither smiles and log nor same_as")
                smiles = self.text(body["smiles"], f"{where}.smiles")
                if any(ch.isspace() for ch in smiles):
                    raise self.fail(E.DEPOSIT_VALUE_INVALID, f"{where}.smiles: a SMILES holds no whitespace")
                own[name] = (smiles, self.path(body["log"], f"{where}.log"))
        for name, target in aliases.items():
            if target == name or target in aliases or target not in own:
                raise self.fail(E.DEPOSIT_SPECIES_INVALID, f"species.{name}.same_as: {target!r} must name another entry "
                                "that states its own smiles and log")
        entries = []
        for name in raw:
            if name in aliases:
                smiles, log = own[aliases[name]]
                entries.append(SpeciesEntry(name, smiles, log, same_as=aliases[name]))
            else:
                entries.append(SpeciesEntry(name, *own[name]))
        return tuple(entries)

    def inputs(self, value: Any, species: tuple[SpeciesEntry, ...]) -> tuple[tuple[str, Path], ...]:
        if value is None:
            return ()
        raw = self.mapping(value, "inputs", tuple(value) if isinstance(value, dict) else ())
        names = {entry.name for entry in species}
        for name in raw:
            if name not in names:
                raise self.fail(E.DEPOSIT_VALUE_INVALID, f"inputs.{name}: no such species in the map")
        return tuple((name, self.path(deck, f"inputs.{name}")) for name, deck in raw.items())

    def level(self, value: Any, where: str) -> Level:
        body = self.mapping(value, where, ("method", "basis"), ("method", "basis"))
        return Level(self.text(body["method"], f"{where}.method"), self.text(body["basis"], f"{where}.basis"))

    def vrc_tst(self, value: Any) -> VrcTstBlock:
        body = self.mapping(value, "vrc_tst", _VRC_KEYS)
        paths = {key: self.path(body[key], f"vrc_tst.{key}") for key in _VRC_KEYS[:6] if body.get(key) is not None}
        raw_flux: tuple[Path, ...] = ()
        if body.get("raw_flux") is not None:
            if not isinstance(body["raw_flux"], list):
                raise self.fail(E.DEPOSIT_SYNTAX, f"vrc_tst.raw_flux: expected a list of paths, found {_kind(body['raw_flux'])}")
            raw_flux = tuple(self.path(item, f"vrc_tst.raw_flux[{n}]") for n, item in enumerate(body["raw_flux"]))
        correction: Level | str | None = None
        if body.get("correction_level") is not None:
            if body["correction_level"] == "none":
                correction = "none"
            elif isinstance(body["correction_level"], str):
                raise self.fail(E.DEPOSIT_VALUE_INVALID, "vrc_tst.correction_level: a string must be the word 'none'; "
                                "a level is a mapping with method and basis")
            else:
                correction = self.level(body["correction_level"], "vrc_tst.correction_level")
        return VrcTstBlock(
            raw_flux=raw_flux,
            sampling_level=self.level(body["sampling_level"], "vrc_tst.sampling_level") if body.get("sampling_level") is not None else None,
            correction_level=correction,
            dynamical_correction_factor=(self.factor(body["dynamical_correction_factor"],
                                                     "vrc_tst.dynamical_correction_factor")
                                         if body.get("dynamical_correction_factor") is not None else None),
            **paths,
        )

    def phase_space(self, value: Any) -> PhaseSpaceBlock:
        body = self.mapping(value, "phase_space_theory", _PST_KEYS)
        source = None
        if body.get("prefactor_source") is not None:
            source = self.text(body["prefactor_source"], "phase_space_theory.prefactor_source")
            allowed = [member.value for member in PstPrefactorSource]
            if source not in allowed:
                raise self.fail(E.DEPOSIT_VALUE_INVALID, f"phase_space_theory.prefactor_source: {source!r} is not one of "
                                f"{', '.join(allowed)} (TCKDB's PstPrefactorSource)")
        return PhaseSpaceBlock(prefactor_source=source)

    def points(self, value: Any, where: str) -> tuple[PathPoint, ...]:
        raw = value
        if not isinstance(raw, dict):
            raise self.fail(E.DEPOSIT_SYNTAX, f"{where}: expected a mapping of ordinal to log, found {_kind(raw)}")
        found = {}
        for key, log in raw.items():
            ordinal = self.ordinal(key, f"{where}.{key}")
            if ordinal in found:
                raise self.fail(E.DEPOSIT_SYNTAX, f"{where}: ordinal {ordinal} is given twice")
            found[ordinal] = PathPoint(ordinal, self.path(log, f"{where}.{key}"))
        return tuple(found[n] for n in sorted(found))

    def variational(self, value: Any) -> VariationalBlock:
        body = self.mapping(value, "variational_tst_scan", _VAR_KEYS, ("points",))
        points = self.points(body["points"], "variational_tst_scan.points")
        if not points:
            raise self.fail(E.DEPOSIT_KEY_MISSING, "variational_tst_scan.points: no path point is given")
        constrained = (self.points(body["constrained_opt_logs"], "variational_tst_scan.constrained_opt_logs")
                       if body.get("constrained_opt_logs") is not None else ())
        coordinate = None
        if body.get("path_coordinate") is not None:
            pair = body["path_coordinate"]
            ok = (isinstance(pair, list) and len(pair) == 2
                  and all(isinstance(i, int) and not isinstance(i, bool) and i >= 1 for i in pair) and pair[0] != pair[1])
            if not ok:
                raise self.fail(E.DEPOSIT_VALUE_INVALID, "variational_tst_scan.path_coordinate: expected two different "
                                "atom numbers of 1 or more, for example [1, 5]")
            coordinate = (pair[0], pair[1])
        return VariationalBlock(points=points, constrained_opt_logs=constrained, path_coordinate=coordinate)

    def rate(self, value: Any) -> RateFit | None:
        if value is None:
            return None
        body = self.mapping(value, "rate", ("fit",))
        if body.get("fit") is None:
            return None
        fit = self.mapping(body["fit"], "rate.fit", _FIT_KEYS, _FIT_KEYS)
        numbers = {key: self.number(fit[key], f"rate.fit.{key}") for key in _FIT_NUMBERS}
        texts = {key: self.text(fit[key], f"rate.fit.{key}") for key in _FIT_TEXT}
        if not (numbers["t0_k"] > 0 and numbers["tmin_k"] > 0 and numbers["tmax_k"] > 0):
            raise self.fail(E.DEPOSIT_VALUE_INVALID, "rate.fit: t0_k, tmin_k and tmax_k must be positive temperatures")
        if numbers["tmin_k"] > numbers["tmax_k"]:
            raise self.fail(E.DEPOSIT_VALUE_INVALID, "rate.fit: tmin_k is above tmax_k")
        return RateFit(**numbers, **texts)


def _kind(value: Any) -> str:
    return "nothing" if value is None else type(value).__name__
