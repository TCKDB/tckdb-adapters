"""The producer-agnostic pieces of a barrierless rate: the ``barrierless`` block, its files, the symmetry check.

A rate with no saddle point states how it was obtained in ``kinetics[].barrierless`` of a computed-reaction
bundle (``tckdb_schemas.fragments.kinetics_barrierless.BarrierlessTreatmentIn``). A producer reads its own files,
decides each value, and hands plain values to these functions; nothing here reads a producer's input, names a
producer's keyword or uploads anything.

* :func:`barrierless_block` builds the ``barrierless`` dict from a :class:`BarrierlessFacts`. A fact that is
  ``None`` is not stated and is left out. It never builds a combination TCKDB refuses (a field of another
  method, a lone symmetry factor, one facet count without the other, more facets sampled than exist, identical
  fragments with unequal symmetry numbers): what the source leaves incomplete or contradictory is left out and
  comes back as a :class:`BarrierlessFinding` for the producer to word and report.
* :func:`kinetics_artifact` builds one ``KineticsArtifactIn`` entry from a file on disk.
* :func:`symmetry_findings` calls TCKDB's own judgement of the symmetry factor
  (``tckdb_schemas.barrierless_symmetry``) and returns what it finds as findings. It never refuses.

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


class BarrierlessError(ValueError):
    """A builder refused. ``code`` is a :class:`BarrierlessErrorCode`; the text is ``[code] detail`` and ASCII."""

    def __init__(self, code: BarrierlessErrorCode, detail: str, **context: Any):
        self.code = code
        self.detail = detail
        self.context = dict(context)
        super().__init__(f"[{code}] {detail}")


class BarrierlessFindingKind(str, Enum):
    """What a builder left out or noticed, and why. Not a warning code: the producer maps it."""

    #: A fact (or file) belongs to another method than the one stated; it is left out. ``fields`` names them
    #: (``files (<kind>)`` for a file); ``context["method"]`` is the stated method.
    FIELD_NOT_FOR_METHOD = "field_not_for_method"
    #: The symmetry parts are not stated together (a lone factor, or one facet count without the other); the whole
    #: symmetry group is left out. ``detail`` says what is missing, ``fields`` is the group left out.
    SYMMETRY_INCOMPLETE = "symmetry_incomplete"
    #: The symmetry parts contradict each other; the whole symmetry group is left out. Same shape as above.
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


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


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
    return _enum(KineticsArtifactKind, entry["kind"], "files[].kind")  # type: ignore[return-value]


def _symmetry_problems(stated: Mapping[str, Any], *, has_facets: bool) -> tuple[list[str], list[str]]:
    """The incomplete and the contradictory statements among the symmetry facts, as the contract judges them."""
    incomplete: list[str] = []
    contradiction: list[str] = []
    sampled, total = stated.get("facets_sampled"), stated.get("facets_total")
    if (sampled is None) != (total is None):
        incomplete.append("facets_sampled and facets_total are stated together")
    if stated.get("master_equation_symmetry_factor") is not None:
        needed = ["fragment_symmetry_numbers", "identical_fragments"]
        if has_facets:
            needed += ["facets_sampled", "facets_total"]
        absent = [name for name in needed if stated.get(name) is None]
        if absent:
            incomplete.append("master_equation_symmetry_factor needs " + ", ".join(absent))
    if sampled is not None and total is not None and sampled > total:
        contradiction.append("facets_sampled is greater than facets_total")
    numbers = stated.get("fragment_symmetry_numbers")
    if stated.get("identical_fragments") is True and numbers is not None and len(numbers) == 2 \
            and numbers[0] != numbers[1]:
        contradiction.append("identical_fragments is true and fragment_symmetry_numbers differ")
    return incomplete, contradiction


def barrierless_block(facts: BarrierlessFacts) -> BarrierlessBlock:
    """The ``barrierless`` dict of a kinetics fit from a producer's facts, and what was left out.

    * A ``None`` fact is not stated and is left out. Nothing is defaulted.
    * A fact (or file) that belongs to another method is left out and reported
      (``FIELD_NOT_FOR_METHOD``); TCKDB refuses it.
    * The symmetry group (``fragment_symmetry_numbers``, ``identical_fragments``, ``facets_sampled``,
      ``facets_total``, ``master_equation_symmetry_factor``) is sent whole or not at all. A factor with no parts, one
      facet count without the other (``SYMMETRY_INCOMPLETE``), or parts that contradict each other
      (``SYMMETRY_CONTRADICTION``: more facets sampled than exist, identical fragments with unequal numbers) leave
      the whole group out, because TCKDB refuses each of those.
    * The result is checked against TCKDB's own ``BarrierlessTreatmentIn``; a value that model refuses (a correction
      factor outside (0, 1], an exponent of 2) is a :class:`BarrierlessError`, never sent.

    :raises BarrierlessError: no method, or one that is not barrierless; an enum value TCKDB does not know; more
        files than TCKDB takes; flux files naming more than one barrier; a block TCKDB's model refuses.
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

    incomplete, contradiction = _symmetry_problems(stated, has_facets=method is RateTreatment.vrc_tst)
    for kind, sentences in ((BarrierlessFindingKind.SYMMETRY_INCOMPLETE, incomplete),
                            (BarrierlessFindingKind.SYMMETRY_CONTRADICTION, contradiction)):
        if sentences:
            left_out = tuple(name for name in _SYMMETRY_GROUP if name in stated)
            findings.append(BarrierlessFinding(
                kind, left_out, "; ".join(sentences) + ". The whole symmetry group is left out.",
                {"method": method.value}))
    if incomplete or contradiction:
        stated = {name: value for name, value in stated.items() if name not in _SYMMETRY_GROUP}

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
        value = stated[name]
        if name == "path_coordinate_atom_indices":
            block["path_coordinate"] = {"atom_indices": list(value)}
        elif name == "tst_level":
            block[name] = _enum(PstTstLevel, value, name).value
        elif name == "prefactor_source":
            block[name] = _enum(PstPrefactorSource, value, name).value
        elif name == "capture_model":
            block[name] = _enum(CaptureModel, value, name).value
        elif name in ("fragment_symmetry_numbers",):
            block[name] = list(value)
        elif name in ("sampling_level_of_theory", "correction_level") and isinstance(value, Mapping):
            block[name] = dict(value)
        else:
            block[name] = value
    if entries:
        block["files"] = [dict(entry) for entry in entries]

    try:
        BarrierlessTreatmentIn.model_validate(block)
    except ValidationError as exc:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'block'}: {err['msg']}" for err in exc.errors())
        raise BarrierlessError(
            BarrierlessErrorCode.REFUSED_BY_CONTRACT, _ascii(detail), method=method.value) from None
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

    :raises BarrierlessError: an unknown kind, an extension the kind does not take, a missing or misplaced barrier
        label, an unreadable, oversized or non-UTF-8 file, an entry TCKDB's model refuses.
    """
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
    *,
    method: RateTreatment | str,
    fragment_symmetry_numbers: Sequence[int] | None,
    identical_fragments: bool | None,
    master_equation_symmetry_factor: float | None,
    facets_sampled: int | None = None,
    facets_total: int | None = None,
    dynamical_correction_factor: float | None = None,
    tolerance: float = BARRIERLESS_SYMMETRY_TOLERANCE,
) -> tuple[BarrierlessFinding, ...]:
    """TCKDB's judgement of a stated symmetry factor against its parts, as findings. It never refuses.

    The shipped function (``tckdb_schemas.barrierless_symmetry.barrierless_symmetry_warnings``) is called only when
    every part the method needs is present: the two fragment symmetry numbers, ``identical_fragments`` and the
    factor, and for ``vrc_tst`` both facet counts. With a part missing, or for a method that states no symmetry
    group, the result is empty: a factor that cannot be judged earns no finding. A mismatch is a warning of TCKDB's,
    never a reason to leave the value out, so :func:`barrierless_block` does not call this.

    Each finding is ``SYMMETRY_FACTOR_MISMATCH`` with TCKDB's code as ``detail`` and TCKDB's context
    (``method``, ``stated``, ``product``, ``product_over_kappa``, ``tolerance``) as ``context``.
    """
    try:
        name = RateTreatment(method)
    except ValueError:
        return ()
    if name not in (RateTreatment.vrc_tst, RateTreatment.phase_space_theory):
        return ()
    if fragment_symmetry_numbers is None or len(fragment_symmetry_numbers) != 2 \
            or not all(_is_number(n) for n in fragment_symmetry_numbers):
        return ()
    if identical_fragments is None or not _is_number(master_equation_symmetry_factor):
        return ()
    if name is RateTreatment.vrc_tst and not (_is_number(facets_sampled) and _is_number(facets_total)):
        return ()
    kappa = dynamical_correction_factor if _is_number(dynamical_correction_factor) else None
    warnings = barrierless_symmetry_warnings(
        method=name, fragment_symmetry_numbers=list(fragment_symmetry_numbers),
        identical_fragments=bool(identical_fragments),
        master_equation_symmetry_factor=master_equation_symmetry_factor,
        facets_sampled=facets_sampled if name is RateTreatment.vrc_tst else None,
        facets_total=facets_total if name is RateTreatment.vrc_tst else None,
        dynamical_correction_factor=kappa, tolerance=tolerance)
    return tuple(
        BarrierlessFinding(
            BarrierlessFindingKind.SYMMETRY_FACTOR_MISMATCH, ("master_equation_symmetry_factor",), w.code,
            dict(w.context))
        for w in warnings)
