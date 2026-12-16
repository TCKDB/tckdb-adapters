"""The producer-agnostic pieces of a barrierless rate: the ``barrierless`` block, its files, the symmetry check.

A rate with no saddle point states how it was obtained in ``kinetics[].barrierless`` of a computed-reaction
bundle (``tckdb_schemas.fragments.kinetics_barrierless.BarrierlessTreatmentIn``). A producer reads its own files,
decides each value, and hands plain values to these functions; nothing here reads a producer's input, names a
producer's keyword or uploads anything.

* :func:`barrierless_block` builds the ``barrierless`` dict from a :class:`BarrierlessFacts`. A fact that is
  ``None`` is not stated and is left out. It never builds a combination TCKDB refuses (a field of another
  method, a lone symmetry factor, one facet count without the other, more facets sampled than exist, identical
  fragments with unequal symmetry numbers): the fewest facts that make the rest acceptable are left out, each drop
  coming back as a :class:`BarrierlessFinding` for the producer to word and report. Each fact is first read into the
  type the contract states, so the block does not depend on a producer's Python types.
* :func:`kinetics_artifact` builds one ``KineticsArtifactIn`` entry from a file on disk.
* :func:`symmetry_findings` calls TCKDB's own judgement of the symmetry factor
  (``tckdb_schemas.barrierless_symmetry``) on the block that is sent, as the server judges what it stores, and
  returns what it finds as findings. It never refuses.

Enum values come from ``tckdb_schemas`` and never from literals here. A value or file the contract refuses for a
reason of its own (a correction factor outside (0, 1], a file extension no kind takes) is a coded
:class:`BarrierlessError`, never a rename or a silent change.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field as _dataclass_field
from enum import Enum
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
from pydantic import ValidationError
from tckdb_schemas.barrierless_symmetry import (
    BARRIERLESS_SYMMETRY_TOLERANCE,
    barrierless_symmetry_warnings,
)
from tckdb_schemas.enums import (
    BARRIERLESS_RATE_TREATMENTS,
    CaptureModel,
    KineticsArtifactKind,
    PstPrefactorSource,
    PstTstLevel,
    RateTreatment,
)
from tckdb_schemas.fragments.artifact import KIND_ALLOWED_EXTENSIONS, MAX_ARTIFACT_BYTES
from tckdb_schemas.fragments.kinetics_barrierless import MAX_FILES, BarrierlessTreatmentIn, KineticsArtifactIn

from tckdb_core import artifact_wire
from tckdb_core.warning_codes import CodedEnum

__all__ = [
    "MAX_FILES",
    "BarrierlessBlock",
    "BarrierlessError",
    "BarrierlessErrorCode",
    "BarrierlessFacts",
    "BarrierlessFinding",
    "BarrierlessFindingKind",
    "barrierless_block",
    "kinetics_artifact",
    "symmetry_findings",
]


class BarrierlessErrorCode(CodedEnum):
    """Why a builder refused. These are errors the producer's input caused, not warnings: nothing is built."""

    METHOD_NOT_STATED = (
        "barrierless_method_not_stated",
        "The facts state no method, so there is no barrierless block to build.",
    )
    METHOD_NOT_BARRIERLESS = (
        "barrierless_method_not_barrierless",
        "The method is not the treatment of a rate with no saddle point (vrc_tst, variational_tst_scan, "
        "phase_space_theory, capture or inverse_laplace_transform).",
    )
    ENUM_VALUE_UNKNOWN = (
        "barrierless_enum_value_unknown",
        "A value that must be one of TCKDB's enumerated names (a capture model, a TST level, a prefactor source, "
        "a file kind) is not one.",
    )
    TOO_MANY_FILES = (
        "barrierless_too_many_files",
        "More files are attached than one barrierless rate carries (the limit is TCKDB's MAX_FILES); the builder "
        "cannot choose which to leave out.",
    )
    MORE_THAN_ONE_BARRIER_LABEL = (
        "barrierless_more_than_one_barrier_label",
        "The attached flux files name more than one barrier. One rate is one barrierless channel.",
    )
    FILE_ENTRY_MALFORMED = (
        "barrierless_file_entry_malformed",
        "An attached file is not a mapping with a kind (use kinetics_artifact to build it).",
    )
    REFUSED_BY_CONTRACT = (
        "barrierless_refused_by_contract",
        "The block built from the facts fails TCKDB's own model (a value out of range, a malformed level of "
        "theory, a file that does not decode). Nothing is sent that TCKDB would refuse.",
    )
    VALUE_TYPE_INVALID = (
        "barrierless_value_type_invalid",
        "A fact is not of the type the contract states (an integer field holds a non-integral number or a string, "
        "identical_fragments is not a bool, a pair is not a sequence of two integers, a level is not a mapping). "
        "Integral floats and numpy numbers are converted; nothing is guessed from a string.",
    )
    ARTIFACT_ENCODING_UNKNOWN = (
        "kinetics_artifact_encoding_unknown",
        "The content encoding is neither zstd nor identity.",
    )
    ARTIFACT_KIND_UNKNOWN = (
        "kinetics_artifact_kind_unknown",
        "The file kind is not one TCKDB stores with a barrierless rate.",
    )
    ARTIFACT_EXTENSION_NOT_ALLOWED = (
        "kinetics_artifact_extension_not_allowed",
        "The file's extension is not one TCKDB allows for its kind. The file is never renamed.",
    )
    ARTIFACT_LABEL_INVALID = (
        "kinetics_artifact_label_invalid",
        "A flux file states the label of the barrier it belongs to (1 to 64 characters, no whitespace), and no "
        "other kind of file states one.",
    )
    ARTIFACT_FILE_UNREADABLE = (
        "kinetics_artifact_file_unreadable",
        "The file cannot be read: the path does not exist, is not a file, or cannot be opened.",
    )
    ARTIFACT_TOO_LARGE = (
        "kinetics_artifact_too_large",
        "The file is larger than TCKDB's limit for one artifact.",
    )
    ARTIFACT_NOT_UTF8 = (
        "kinetics_artifact_not_utf8",
        "The file is not UTF-8 text; TCKDB stores these files as text and refuses anything else.",
    )


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


class BarrierlessError(ValueError):
    """A builder refused. ``code`` is a :class:`BarrierlessErrorCode`; the text is ``[code] detail`` and ASCII."""

    def __init__(self, code: BarrierlessErrorCode, detail: str, **context: Any):
        detail = _ascii(detail)       # a path or a value in the text can carry any character; the text stays ASCII
        self.code = code
        self.detail = detail
        self.context = dict(context)
        super().__init__(f"[{code}] {detail}")


class BarrierlessFindingKind(str, Enum):
    """What a builder left out or noticed, and why. Not a warning code: the producer maps it."""

    #: A fact (or file) belongs to another method than the one stated; it is left out. ``fields`` names them
    #: (``files (<kind>)`` for a file); ``context["method"]`` is the stated method.
    FIELD_NOT_FOR_METHOD = "field_not_for_method"
    #: The symmetry parts are not stated together (a factor whose parts are missing, or one facet count without the
    #: other): the fewest fields that make the rest acceptable are left out. ``fields`` is exactly what was left out,
    #: ``context["kept"]`` the symmetry fields that stay, ``detail`` says why.
    SYMMETRY_INCOMPLETE = "symmetry_incomplete"
    #: The symmetry parts contradict each other (more facets sampled than exist, identical fragments with unequal
    #: numbers): the two parts that contradict, and the factor that rests on them, are left out. Same shape as above.
    SYMMETRY_CONTRADICTION = "symmetry_contradiction"
    #: TCKDB's judgement of the stated factor against its parts (:func:`symmetry_findings`): it is a warning of
    #: TCKDB's, never a refusal. ``context`` is TCKDB's (``method``, ``stated``, ``product``,
    #: ``product_over_kappa``, ``tolerance``) and ``detail`` TCKDB's code for it.
    SYMMETRY_FACTOR_MISMATCH = "symmetry_factor_mismatch"


@dataclass(frozen=True)
class BarrierlessFinding:
    """One thing a builder left out or noticed, in the producer-neutral terms of the contract."""

    kind: BarrierlessFindingKind
    fields: tuple[str, ...] = ()
    detail: str | None = None
    context: Mapping[str, Any] = _dataclass_field(default_factory=dict)


class BarrierlessBlock(NamedTuple):
    """The result of :func:`barrierless_block`: the ``barrierless`` dict and what was left out, in decision order."""

    block: dict[str, Any]
    findings: tuple[BarrierlessFinding, ...]


@dataclass(frozen=True)
class BarrierlessFacts:
    """What a producer states about a barrierless rate: one field per field of ``BarrierlessTreatmentIn``.

    Every field is ``None`` (not stated) until the producer sets it, and a ``None`` field is never sent: not
    stated is not zero, ``none`` or a default. ``method`` is a :class:`~tckdb_schemas.enums.RateTreatment` or its
    value; so are ``capture_model``, ``tst_level`` and ``prefactor_source`` an enum member or its value.
    ``sampling_level_of_theory`` and a ``correction_level`` that is a level are plain dicts in the shape of
    ``LevelOfTheoryRef``; ``correction_level`` is the string ``none`` when no correction was applied.
    ``path_coordinate_atom_indices`` is the two atoms of the bond (1-based), sent as ``path_coordinate``.
    ``files`` are the entries :func:`kinetics_artifact` builds.
    """

    method: RateTreatment | str | None = None
    sampling_level_of_theory: Mapping[str, Any] | None = None
    correction_level: Mapping[str, Any] | str | None = None
    dynamical_correction_factor: float | None = None
    sampling_relative_error: float | None = None
    fragment_symmetry_numbers: Sequence[int] | None = None
    identical_fragments: bool | None = None
    facets_sampled: int | None = None
    facets_total: int | None = None
    master_equation_symmetry_factor: float | None = None
    potential_prefactor_au: float | None = None
    potential_exponent: int | None = None
    tst_level: PstTstLevel | str | None = None
    prefactor_source: PstPrefactorSource | str | None = None
    path_coordinate_atom_indices: Sequence[int] | None = None
    capture_model: CaptureModel | str | None = None
    polarizability_angstrom3: float | None = None
    dipole_debye: float | None = None
    high_pressure_kinetics_ref: str | None = None
    files: Sequence[Mapping[str, Any]] | None = None


#: The facts a method states, by family (the contract refuses a family under another method). The symmetry group
#: is shared by two methods; the facet counts are the sampler's, so only ``vrc_tst`` has them.
_VRC_FACTS = (
    "sampling_level_of_theory", "correction_level", "dynamical_correction_factor", "sampling_relative_error",
    "facets_sampled", "facets_total",
)
_SYMMETRY_GROUP = (
    "fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
    "master_equation_symmetry_factor",
)
_SYMMETRY_FACTS = ("fragment_symmetry_numbers", "identical_fragments", "master_equation_symmetry_factor")
_PST_FACTS = ("potential_prefactor_au", "potential_exponent", "tst_level", "prefactor_source")
_SCAN_FACTS = ("path_coordinate_atom_indices",)
_CAPTURE_FACTS = ("capture_model", "polarizability_angstrom3", "dipole_debye")
_ILT_FACTS = ("high_pressure_kinetics_ref",)

_FACTS_OF_METHOD: dict[RateTreatment, frozenset[str]] = {
    RateTreatment.vrc_tst: frozenset(_VRC_FACTS + _SYMMETRY_FACTS),
    RateTreatment.phase_space_theory: frozenset(_PST_FACTS + _SYMMETRY_FACTS),
    RateTreatment.variational_tst_scan: frozenset(_SCAN_FACTS),
    RateTreatment.capture: frozenset(_CAPTURE_FACTS),
    RateTreatment.inverse_laplace_transform: frozenset(_ILT_FACTS),
}
assert set(_FACTS_OF_METHOD) == set(BARRIERLESS_RATE_TREATMENTS), "a new barrierless method needs its facts here"

#: Files that go with any method; every other kind belongs to a VRC-TST rate.
_ANY_METHOD_FILE_KINDS = frozenset({KineticsArtifactKind.mess_input, KineticsArtifactKind.mess_output})

#: The order a block is written in: the contract model's field order.
_BLOCK_ORDER = (
    "sampling_level_of_theory", "correction_level", "dynamical_correction_factor", "sampling_relative_error",
    "fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
    "master_equation_symmetry_factor", "potential_prefactor_au", "potential_exponent", "tst_level",
    "prefactor_source", "path_coordinate_atom_indices", "capture_model", "polarizability_angstrom3",
    "dipole_debye", "high_pressure_kinetics_ref",
)


def _enum(enum_cls: type[Enum], value: Any, field: str) -> Enum:
    try:
        return enum_cls(value)
    except ValueError:
        names = ", ".join(m.value for m in enum_cls)
        raise BarrierlessError(
            BarrierlessErrorCode.ENUM_VALUE_UNKNOWN,
            f"{field} {value!r} is not one of {names}.", field=field) from None


def _method(value: Any) -> RateTreatment:
    if value is None:
        raise BarrierlessError(BarrierlessErrorCode.METHOD_NOT_STATED, "No method is stated.")
    try:
        method = RateTreatment(value)
    except ValueError:
        method = None
    if method not in BARRIERLESS_RATE_TREATMENTS:
        raise BarrierlessError(
            BarrierlessErrorCode.METHOD_NOT_BARRIERLESS,
            f"{getattr(value, 'value', value)!r} is not the treatment of a rate with no saddle point.",
            method=str(getattr(value, "value", value)))
    return method


def _file_kind(entry: Mapping[str, Any]) -> KineticsArtifactKind:
    if not isinstance(entry, Mapping) or "kind" not in entry:
        raise BarrierlessError(
            BarrierlessErrorCode.FILE_ENTRY_MALFORMED, "An attached file is not a mapping with a kind.")
    for key, value in entry.items():
        # Exact types, not isinstance: a numpy integer or float, a bytes object or a Path is not JSON.
        if type(key) is not str or type(value) not in (str, int, float, bool, type(None)):
            raise BarrierlessError(
                BarrierlessErrorCode.FILE_ENTRY_MALFORMED,
                f"files[].{key} is a {type(value).__name__}; an attached file holds only plain strings, numbers and "
                "bools (use kinetics_artifact to build it).", field=str(key))
    return _enum(KineticsArtifactKind, entry["kind"], "files[].kind")  # type: ignore[return-value]


# --- coercion to the types the contract states: the payload does not depend on a producer's Python types ---------

def _wrong_type(field: str, expected: str, value: Any) -> BarrierlessError:
    return BarrierlessError(
        BarrierlessErrorCode.VALUE_TYPE_INVALID, f"{field} must be {expected}; got {value!r}.", field=field)


def _as_int(value: Any, field: str) -> int:
    """An integer, or a number that is exactly one (``6.0``); not a bool, a string or a fraction."""
    if isinstance(value, (bool, np.bool_)):
        raise _wrong_type(field, "an integer", value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)) and math.isfinite(float(value)) and float(value).is_integer():
        return int(value)
    raise _wrong_type(field, "an integer", value)


def _as_float(value: Any, field: str) -> float:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise _wrong_type(field, "a number", value)
    return float(value)


def _as_bool(value: Any, field: str) -> bool:
    """A real bool; a numpy bool is converted. A string, an integer or anything else is not a statement."""
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    raise _wrong_type(field, "a bool", value)


def _as_int_pair(value: Any, field: str) -> list[int]:
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, (Sequence, np.ndarray)) or len(value) != 2:
        raise _wrong_type(field, "a sequence of two integers", value)
    return [_as_int(v, field) for v in value]


def _as_str(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise _wrong_type(field, "a string", value)
    return value


def _as_level(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise _wrong_type(field, "a mapping", value)
    return dict(value)


def _as_level_or_none(value: Any, field: str) -> dict[str, Any] | str:
    if isinstance(value, str):
        if value != "none":
            raise _wrong_type(field, "a level of theory or the string 'none'", value)
        return value
    return _as_level(value, field)


#: How each fact is read into the type the contract states.
_COERCE = {
    "sampling_level_of_theory": _as_level,
    "correction_level": _as_level_or_none,
    "dynamical_correction_factor": _as_float,
    "sampling_relative_error": _as_float,
    "fragment_symmetry_numbers": _as_int_pair,
    "identical_fragments": _as_bool,
    "facets_sampled": _as_int,
    "facets_total": _as_int,
    "master_equation_symmetry_factor": _as_float,
    "potential_prefactor_au": _as_float,
    "potential_exponent": _as_int,
    "tst_level": lambda v, f: _enum(PstTstLevel, v, f).value,
    "prefactor_source": lambda v, f: _enum(PstPrefactorSource, v, f).value,
    "path_coordinate_atom_indices": _as_int_pair,
    "capture_model": lambda v, f: _enum(CaptureModel, v, f).value,
    "polarizability_angstrom3": _as_float,
    "dipole_debye": _as_float,
    "high_pressure_kinetics_ref": _as_str,
}
assert set(_COERCE) == set(_BLOCK_ORDER)

_FACTOR = "master_equation_symmetry_factor"


def _drop(stated: dict[str, Any], names: Sequence[str]) -> tuple[str, ...]:
    """Remove the named facts that are stated; return those that were."""
    gone = tuple(name for name in names if name in stated)
    for name in gone:
        del stated[name]
    return gone


def _symmetry_findings_dropping(stated: dict[str, Any], method: RateTreatment) -> list[BarrierlessFinding]:
    """Leave out the fewest symmetry facts that TCKDB would refuse, one finding per drop; ``stated`` is changed.

    The contract accepts each symmetry part alone, so a part is left out only where it is the one that is wrong or
    the factor rests on it:

    * one facet count without the other (``vrc_tst``): that count, and the factor (it needs both);
    * more facets sampled than exist: both counts, and the factor;
    * identical fragments with unequal numbers: the numbers, ``identical_fragments`` and the factor;
    * a factor still missing a part it needs (the numbers, ``identical_fragments`` and, for ``vrc_tst``, both
      counts): the factor.
    """
    findings: list[BarrierlessFinding] = []

    def report(kind: BarrierlessFindingKind, gone: tuple[str, ...], why: str) -> None:
        kept = tuple(name for name in _SYMMETRY_GROUP if name in stated)
        left = ", ".join(gone)
        findings.append(BarrierlessFinding(
            kind, gone, f"{why}; {left} left out" + (f" ({', '.join(kept)} kept)." if kept else "."),
            {"method": method.value, "kept": kept}))

    has_facets = method is RateTreatment.vrc_tst
    sampled, total = stated.get("facets_sampled"), stated.get("facets_total")
    if has_facets and (sampled is None) != (total is None):
        lone = "facets_sampled" if sampled is not None else "facets_total"
        report(BarrierlessFindingKind.SYMMETRY_INCOMPLETE, _drop(stated, [lone, _FACTOR]),
               "facets_sampled and facets_total are stated together, and only " + lone + " is")
    sampled, total = stated.get("facets_sampled"), stated.get("facets_total")
    if sampled is not None and total is not None and sampled > total:
        report(BarrierlessFindingKind.SYMMETRY_CONTRADICTION,
               _drop(stated, ["facets_sampled", "facets_total", _FACTOR]), "facets_sampled is greater than facets_total")
    numbers = stated.get("fragment_symmetry_numbers")
    if stated.get("identical_fragments") is True and numbers is not None and numbers[0] != numbers[1]:
        report(BarrierlessFindingKind.SYMMETRY_CONTRADICTION,
               _drop(stated, ["fragment_symmetry_numbers", "identical_fragments", _FACTOR]),
               "identical_fragments is true and fragment_symmetry_numbers differ")
    if _FACTOR in stated:
        needed = ["fragment_symmetry_numbers", "identical_fragments"] + (
            ["facets_sampled", "facets_total"] if has_facets else [])
        absent = [name for name in needed if name not in stated]
        if absent:
            report(BarrierlessFindingKind.SYMMETRY_INCOMPLETE, _drop(stated, [_FACTOR]),
                   "master_equation_symmetry_factor needs " + ", ".join(absent) + ", which are not stated")
    return findings


def barrierless_block(facts: BarrierlessFacts) -> BarrierlessBlock:
    """The ``barrierless`` dict of a kinetics fit from a producer's facts, and what was left out.

    * A ``None`` fact is not stated and is left out. Nothing is defaulted.
    * A fact (or file) that belongs to another method is left out and reported
      (``FIELD_NOT_FOR_METHOD``); TCKDB refuses it.
    * Each stated fact is read into the type the contract states, so the block does not depend on a producer's
      Python types: an integral float is an ``int`` (``6.0`` is sent as ``6``), a numpy number is a Python one,
      ``identical_fragments`` is a real ``bool`` (a numpy bool is converted), a pair is a sequence of two
      integers. A string where a number or bool belongs, or a non-integral number where an integer does, is a
      :class:`BarrierlessError` with code ``VALUE_TYPE_INVALID``.
    * The symmetry parts TCKDB refuses are left out, and only those: one facet count without the other (that count
      and the factor), more facets sampled than exist (both counts and the factor), identical fragments with unequal
      numbers (the numbers, ``identical_fragments`` and the factor), and a factor whose parts are not all stated (the
      factor). The parts that agree stay: the contract takes each alone. Each drop is one finding
      (``SYMMETRY_INCOMPLETE`` or ``SYMMETRY_CONTRADICTION``) naming exactly the fields left out and, in
      ``context["kept"]``, those that stay. The checks run on the coerced values.
    * The result is checked against TCKDB's own ``BarrierlessTreatmentIn``; a value that model refuses (a correction
      factor outside (0, 1], an exponent of 2) is a :class:`BarrierlessError`, never sent.

    :raises BarrierlessError: no method, or one that is not barrierless; an enum value TCKDB does not know; a fact of
        the wrong type; more files than TCKDB takes; flux files naming more than one barrier; a block TCKDB's model
        refuses.
    """
    method = _method(facts.method)
    findings: list[BarrierlessFinding] = []
    own = _FACTS_OF_METHOD[method]

    stated = {name: getattr(facts, name) for name in _BLOCK_ORDER if getattr(facts, name) is not None}
    foreign = [name for name in _BLOCK_ORDER if name in stated and name not in own]
    entries = list(facts.files or ())
    kinds = [_file_kind(entry) for entry in entries]
    if method is not RateTreatment.vrc_tst:
        foreign_kinds = sorted({k.value for k in kinds if k not in _ANY_METHOD_FILE_KINDS})
        foreign += [f"files ({kind})" for kind in foreign_kinds]
        entries = [e for e, k in zip(entries, kinds) if k in _ANY_METHOD_FILE_KINDS]
    if foreign:
        findings.append(BarrierlessFinding(
            BarrierlessFindingKind.FIELD_NOT_FOR_METHOD, tuple(foreign),
            f"{', '.join(foreign)} does not belong to a rate of method {method.value}; left out.",
            {"method": method.value}))
        stated = {name: value for name, value in stated.items() if name in own}

    stated = {name: _COERCE[name](value, name) for name, value in stated.items()}
    findings += _symmetry_findings_dropping(stated, method)

    if len(entries) > MAX_FILES:
        raise BarrierlessError(
            BarrierlessErrorCode.TOO_MANY_FILES,
            f"{len(entries)} files are attached; one barrierless rate carries at most {MAX_FILES}.",
            files=len(entries), limit=MAX_FILES)
    labels = sorted({e["mess_barrier_label"] for e in entries if e.get("mess_barrier_label") is not None})
    if len(labels) > 1:
        raise BarrierlessError(
            BarrierlessErrorCode.MORE_THAN_ONE_BARRIER_LABEL,
            f"The flux files name more than one barrier ({', '.join(labels)}); deposit each channel as its own "
            "rate.", labels=labels)

    block: dict[str, Any] = {"method": method.value}
    for name in _BLOCK_ORDER:
        if name not in stated:
            continue
        if name == "path_coordinate_atom_indices":
            block["path_coordinate"] = {"atom_indices": stated[name]}
        else:
            block[name] = stated[name]
    if entries:
        block["files"] = [dict(entry) for entry in entries]

    try:
        BarrierlessTreatmentIn.model_validate(block)
    except ValidationError as exc:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'block'}: {err['msg']}" for err in exc.errors())
        raise BarrierlessError(
            BarrierlessErrorCode.REFUSED_BY_CONTRACT, detail, method=method.value) from None
    return BarrierlessBlock(block, tuple(findings))


def kinetics_artifact(
    path: str | Path,
    kind: KineticsArtifactKind | str,
    *,
    label: str | None = None,
    mess_barrier_label: str | None = None,
    content_encoding: str = artifact_wire.ZSTD,
) -> dict[str, Any]:
    """One ``KineticsArtifactIn`` entry for the file at ``path``.

    The file is sent as it is named: its extension must be one TCKDB allows for ``kind``
    (``tckdb_schemas.fragments.artifact.KIND_ALLOWED_EXTENSIONS``) or it is refused, never renamed. It is encoded
    like every inline artifact (:func:`tckdb_core.artifact_wire.file_entry`): as one zstd frame of the file at the
    client's default level, or, with ``content_encoding="identity"``, base64; ``sha256`` and ``bytes`` are the raw
    file's either way.

    ``mess_barrier_label`` is the label of the barrier a ``vrc_flux`` file belongs to, and is required for that kind
    and for no other. ``label`` names the file in a refusal's text (a producer's own name for it); it is not sent.

    :raises BarrierlessError: an unknown kind or content encoding, an extension the kind does not take, a missing or misplaced barrier
        label, an unreadable, oversized or non-UTF-8 file, an entry TCKDB's model refuses.
    """
    if content_encoding not in (artifact_wire.ZSTD, artifact_wire.IDENTITY):
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_ENCODING_UNKNOWN,
            f"content_encoding {content_encoding!r} is neither {artifact_wire.ZSTD} nor {artifact_wire.IDENTITY}.",
            content_encoding=str(content_encoding))
    kind_member: KineticsArtifactKind = _enum(KineticsArtifactKind, kind, "kind")  # type: ignore[assignment]
    resolved = Path(path)
    name = label or resolved.name
    extension = os.path.splitext(resolved.name)[1].lower()
    allowed = KIND_ALLOWED_EXTENSIONS[kind_member]
    if extension not in allowed:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_EXTENSION_NOT_ALLOWED,
            f"{name}: extension {extension!r} is not allowed for kind {kind_member.value}; permitted: "
            f"{', '.join(sorted(allowed))}. The file is not renamed.",
            kind=kind_member.value, extension=extension)
    is_flux = kind_member is KineticsArtifactKind.vrc_flux
    if is_flux and mess_barrier_label is None:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_LABEL_INVALID,
            f"{name}: a vrc_flux file states the barrier it belongs to (mess_barrier_label).",
            kind=kind_member.value)
    if not is_flux and mess_barrier_label is not None:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_LABEL_INVALID,
            f"{name}: mess_barrier_label belongs to a vrc_flux file; a {kind_member.value} file states none.",
            kind=kind_member.value)
    if mess_barrier_label is not None and not (
            isinstance(mess_barrier_label, str) and 0 < len(mess_barrier_label) <= 64
            and not any(c.isspace() for c in mess_barrier_label)):
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_LABEL_INVALID,
            f"{name}: the barrier label must be 1 to 64 characters with no whitespace.", kind=kind_member.value)
    try:
        size = resolved.stat().st_size
        if not resolved.is_file():
            raise OSError("not a file")
    except OSError as exc:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_FILE_UNREADABLE, _ascii(f"{name}: cannot read {resolved}: {exc}"),
            path=str(resolved)) from None
    if size > MAX_ARTIFACT_BYTES:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_TOO_LARGE,
            f"{name}: {size:,} bytes exceeds TCKDB's limit of {MAX_ARTIFACT_BYTES:,} bytes for one artifact.",
            bytes=size, limit=MAX_ARTIFACT_BYTES)
    try:
        resolved.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_NOT_UTF8, f"{name}: the file is not UTF-8 text.") from None
    except OSError as exc:
        raise BarrierlessError(
            BarrierlessErrorCode.ARTIFACT_FILE_UNREADABLE, _ascii(f"{name}: cannot read {resolved}: {exc}"),
            path=str(resolved)) from None
    entry = artifact_wire.file_entry(resolved, kind_member.value, resolved.name, content_encoding=content_encoding)
    if mess_barrier_label is not None:
        entry["mess_barrier_label"] = mess_barrier_label
    try:
        KineticsArtifactIn.model_validate(entry)
    except ValidationError as exc:
        detail = "; ".join(f"{'.'.join(str(p) for p in err['loc']) or 'file'}: {err['msg']}" for err in exc.errors())
        raise BarrierlessError(
            BarrierlessErrorCode.REFUSED_BY_CONTRACT, _ascii(f"{name}: {detail}"), kind=kind_member.value) from None
    return entry


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def symmetry_findings(
    block: BarrierlessBlock | Mapping[str, Any], *, tolerance: float = BARRIERLESS_SYMMETRY_TOLERANCE,
) -> tuple[BarrierlessFinding, ...]:
    """TCKDB's judgement of the symmetry factor a ``barrierless`` block states, as findings. It never refuses.

    ``block`` is what is sent: the ``barrierless`` dict, or the :class:`BarrierlessBlock` :func:`barrierless_block`
    returned. TCKDB judges the values it stores, so this reads them from the block, never from the facts they came
    from: a factor :func:`barrierless_block` left out cannot be judged, and cannot produce a mismatch.

    The shipped function (``tckdb_schemas.barrierless_symmetry.barrierless_symmetry_warnings``) is called only when
    every part the method needs is in the block: the two fragment symmetry numbers, ``identical_fragments`` and the
    factor, and for ``vrc_tst`` both facet counts. With a part missing, or for a method that states no symmetry
    group, the result is empty. A mismatch is a warning of TCKDB's, never a reason to leave the value out, so
    :func:`barrierless_block` does not call this.

    Each finding is ``SYMMETRY_FACTOR_MISMATCH`` with TCKDB's code as ``detail`` and TCKDB's context
    (``method``, ``stated``, ``product``, ``product_over_kappa``, ``tolerance``) as ``context``.
    """
    values = block.block if isinstance(block, BarrierlessBlock) else block
    try:
        name = RateTreatment(values.get("method"))
    except ValueError:
        return ()
    if name not in (RateTreatment.vrc_tst, RateTreatment.phase_space_theory):
        return ()
    numbers = values.get("fragment_symmetry_numbers")
    factor = values.get("master_equation_symmetry_factor")
    identical = values.get("identical_fragments")
    if numbers is None or len(numbers) != 2 or not all(_is_number(n) for n in numbers):
        return ()
    if not isinstance(identical, bool) or not _is_number(factor):
        return ()
    sampled, total = values.get("facets_sampled"), values.get("facets_total")
    if name is RateTreatment.vrc_tst and not (_is_number(sampled) and _is_number(total)):
        return ()
    kappa = values.get("dynamical_correction_factor")
    kappa = kappa if _is_number(kappa) else None
    warnings = barrierless_symmetry_warnings(
        method=name, fragment_symmetry_numbers=list(numbers), identical_fragments=identical,
        master_equation_symmetry_factor=factor,
        facets_sampled=sampled if name is RateTreatment.vrc_tst else None,
        facets_total=total if name is RateTreatment.vrc_tst else None,
        dynamical_correction_factor=kappa, tolerance=tolerance)
    return tuple(
        BarrierlessFinding(
            BarrierlessFindingKind.SYMMETRY_FACTOR_MISMATCH, ("master_equation_symmetry_factor",), w.code,
            dict(w.context))
        for w in warnings)
