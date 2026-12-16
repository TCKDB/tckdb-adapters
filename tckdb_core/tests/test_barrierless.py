"""The producer-agnostic barrierless pieces, tested with plain values and files written here (no producer)."""

import base64
import copy
import hashlib
import itertools
import json
import math
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from tckdb_client.builders import artifact as client_artifact
from tckdb_schemas.enums import BARRIERLESS_RATE_TREATMENTS, KineticsArtifactKind, RateTreatment
from tckdb_schemas.fragments.artifact import KIND_ALLOWED_EXTENSIONS, decode_zstd_frame
from tckdb_schemas.fragments.kinetics_barrierless import MAX_FILES, BarrierlessTreatmentIn
from tckdb_schemas.workflows.computed_reaction_upload import BundleKineticsIn

from tckdb_core import artifact_wire, barrierless
from tckdb_core.barrierless import (
    BarrierlessError,
    BarrierlessErrorCode,
    BarrierlessFacts,
    BarrierlessFindingKind,
    barrierless_block,
    kinetics_artifact,
    symmetry_findings,
)
from tckdb_core.testing.contract import contract_validate

Code = BarrierlessErrorCode
Kind = BarrierlessFindingKind

SOURCE_KIND_PATH = {
    KineticsArtifactKind.mess_input: "rate.inp",
    KineticsArtifactKind.mess_output: "rate.out",
    KineticsArtifactKind.vrc_flux: "rate.flux",
    KineticsArtifactKind.vrc_sampling_template: "run.tml",
    KineticsArtifactKind.vrc_tst_input: "tst.inp",
    KineticsArtifactKind.vrc_dividing_surfaces: "divsur.inp",
    KineticsArtifactKind.vrc_structure_input: "structure.inp",
    KineticsArtifactKind.vrc_raw_flux: "raw.dat",
}


@pytest.fixture
def files(tmp_path):
    """One small text file per kind, named with an extension the kind takes; ``files[kind]`` is its path."""
    out = {}
    for kind, name in SOURCE_KIND_PATH.items():
        path = tmp_path / name
        path.write_text(f"! {kind.value}\n1 2 3\n")
        out[kind] = path
    return out


def _entry(files, kind, **kw):
    kind = KineticsArtifactKind(kind)
    label = "B1" if kind is KineticsArtifactKind.vrc_flux else None
    return kinetics_artifact(files[kind], kind, mess_barrier_label=label, **kw)


def _codes(error):
    """The codes of the coded refusals in a ``ValidationError`` (the first failing validator's comes first)."""
    return [e["ctx"]["error"].code for e in error.errors() if "ctx" in e and hasattr(e["ctx"]["error"], "code")]


def _refusal(block):
    with pytest.raises(ValidationError) as exc:
        BarrierlessTreatmentIn.model_validate(block)
    return _codes(exc.value)[0]


# --- the symmetry parts used below: the CH3 + H case of the contract's own notes ---------------------------------

VRC = dict(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1,
           facets_total=2, master_equation_symmetry_factor=3.0)
PST = dict(method="phase_space_theory", fragment_symmetry_numbers=[6, 1], identical_fragments=False,
           master_equation_symmetry_factor=6.0)

LEVEL = {"method": "casscf", "basis": "cc-pvdz"}


# --- the block ---------------------------------------------------------------------------------------------------

def test_a_fact_that_is_none_is_not_stated_and_is_left_out():
    result = barrierless_block(BarrierlessFacts(method=RateTreatment.vrc_tst))
    assert result.block == {"method": "vrc_tst"} and result.findings == ()
    assert BarrierlessFacts().method is None
    assert all(getattr(BarrierlessFacts(), f) is None for f in BarrierlessFacts.__dataclass_fields__)


def test_a_full_vrc_tst_block_is_in_the_contract_models_field_order(files):
    facts = BarrierlessFacts(
        method="vrc_tst", sampling_level_of_theory=LEVEL, correction_level="none", dynamical_correction_factor=0.85,
        sampling_relative_error=0.02, fragment_symmetry_numbers=(6, 1), identical_fragments=False, facets_sampled=1,
        facets_total=2, master_equation_symmetry_factor=3.0,
        files=[_entry(files, "mess_input"), _entry(files, "vrc_flux")])
    result = barrierless_block(facts)
    assert result.findings == ()
    assert list(result.block) == [
        "method", "sampling_level_of_theory", "correction_level", "dynamical_correction_factor",
        "sampling_relative_error", "fragment_symmetry_numbers", "identical_fragments", "facets_sampled",
        "facets_total", "master_equation_symmetry_factor", "files"]
    assert result.block["fragment_symmetry_numbers"] == [6, 1] and result.block["correction_level"] == "none"
    assert [f["kind"] for f in result.block["files"]] == ["mess_input", "vrc_flux"]
    assert result.block["files"][1]["mess_barrier_label"] == "B1"


def test_an_unstated_correction_is_never_defaulted():
    block = barrierless_block(BarrierlessFacts(method="vrc_tst", sampling_level_of_theory=LEVEL)).block
    assert "correction_level" not in block and "dynamical_correction_factor" not in block
    assert "sampling_relative_error" not in block


def test_the_enum_values_sent_are_the_contracts():
    assert barrierless_block(BarrierlessFacts(
        method=RateTreatment.phase_space_theory, tst_level="j0", prefactor_source="estimated",
        potential_prefactor_au=30.0, potential_exponent=6)).block == {
            "method": "phase_space_theory", "potential_prefactor_au": 30.0, "potential_exponent": 6,
            "tst_level": "j0", "prefactor_source": "estimated"}
    assert barrierless_block(BarrierlessFacts(
        method="capture", capture_model="su_chesnavich", polarizability_angstrom3=1.5, dipole_debye=0.0)).block[
            "capture_model"] == "su_chesnavich"
    assert barrierless_block(BarrierlessFacts(
        method="variational_tst_scan", path_coordinate_atom_indices=(1, 5))).block["path_coordinate"] == {
            "atom_indices": [1, 5]}
    assert barrierless_block(BarrierlessFacts(
        method="inverse_laplace_transform", high_pressure_kinetics_ref="kin_1")).block == {
            "method": "inverse_laplace_transform", "high_pressure_kinetics_ref": "kin_1"}


@pytest.mark.parametrize("method", [None, "rrkm", "variational_tst", "nonsense", RateTreatment.rrkm])
def test_no_method_or_a_method_that_is_not_barrierless_is_refused(method):
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method=method))
    assert exc.value.code in (Code.METHOD_NOT_STATED, Code.METHOD_NOT_BARRIERLESS)
    assert (exc.value.code is Code.METHOD_NOT_STATED) == (method is None)
    assert str(exc.value).startswith(f"[{exc.value.code.value}] ") and str(exc.value).isascii()


@pytest.mark.parametrize("fact,value", [
    ("tst_level", "ej2"), ("prefactor_source", "guessed"), ("capture_model", "langevin2")])
def test_an_enum_value_tckdb_does_not_know_is_refused(fact, value):
    method = {"tst_level": "phase_space_theory", "prefactor_source": "phase_space_theory", "capture_model": "capture"}[fact]
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method=method, **{fact: value}))
    assert exc.value.code is Code.ENUM_VALUE_UNKNOWN


@pytest.mark.parametrize("facts", [
    dict(method="vrc_tst", dynamical_correction_factor=1.5),
    dict(method="vrc_tst", dynamical_correction_factor=0.0),
    dict(method="vrc_tst", sampling_relative_error=-0.1),
    dict(method="phase_space_theory", potential_exponent=2),
    dict(method="phase_space_theory", potential_prefactor_au=-1.0),
    dict(method="variational_tst_scan", path_coordinate_atom_indices=(3, 3)),
    dict(method="variational_tst_scan", path_coordinate_atom_indices=(0, 2)),
    dict(method="capture", polarizability_angstrom3=0.0),
    dict(method="vrc_tst", fragment_symmetry_numbers=(0, 1)),
])
def test_a_value_the_contract_refuses_for_a_reason_of_its_own_is_refused_not_sent(facts):
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(**facts))
    assert exc.value.code is Code.REFUSED_BY_CONTRACT and str(exc.value).isascii()


# --- field_not_for_method ------------------------------------------------------------------------------------------

#: One valid value per fact, as the contract states it.
SAMPLES = {
    "sampling_level_of_theory": LEVEL, "correction_level": "none", "dynamical_correction_factor": 0.9,
    "sampling_relative_error": 0.05, "fragment_symmetry_numbers": [2, 1], "identical_fragments": False,
    "facets_sampled": 1, "facets_total": 2, "master_equation_symmetry_factor": 1.0,
    "potential_prefactor_au": 30.0, "potential_exponent": 6, "tst_level": "ej", "prefactor_source": "computed",
    "path_coordinate_atom_indices": (1, 5), "capture_model": "langevin", "polarizability_angstrom3": 1.0,
    "dipole_debye": 0.5, "high_pressure_kinetics_ref": "kin_1",
}
#: The contract model's name for each fact.
MODEL_NAME = {"path_coordinate_atom_indices": "path_coordinate"}


def _model_value(name, value):
    return {"atom_indices": list(value)} if name == "path_coordinate_atom_indices" else value


@pytest.mark.parametrize("method,fact", list(itertools.product(sorted(BARRIERLESS_RATE_TREATMENTS), SAMPLES)))
def test_a_fact_of_another_method_is_never_built_and_the_builder_agrees_with_tckdb_on_which(method, fact):
    """For every method and every fact: TCKDB refuses it as ``field_not_for_method`` exactly where the builder
    leaves it out, and what the builder builds is accepted."""
    raw = {"method": method.value, MODEL_NAME.get(fact, fact): _model_value(fact, SAMPLES[fact])}
    try:
        BarrierlessTreatmentIn.model_validate(raw)
        refused_as_foreign = False
    except ValidationError as exc:
        refused_as_foreign = _codes(exc)[0] == "kinetics_barrierless_field_not_for_method"
    result = barrierless_block(BarrierlessFacts(method=method, **{fact: SAMPLES[fact]}))
    assert BarrierlessTreatmentIn.model_validate(result.block)
    assert (Kind.FIELD_NOT_FOR_METHOD in [f.kind for f in result.findings]) == refused_as_foreign
    if refused_as_foreign:
        assert MODEL_NAME.get(fact, fact) not in result.block
        (finding,) = [f for f in result.findings if f.kind is Kind.FIELD_NOT_FOR_METHOD]
        assert finding.fields == (fact,) and finding.context == {"method": method.value}


@pytest.mark.parametrize("method", [m for m in sorted(BARRIERLESS_RATE_TREATMENTS) if m is not RateTreatment.vrc_tst])
def test_a_vrc_file_under_another_method_is_left_out_and_the_rest_is_kept(method, files):
    result = barrierless_block(BarrierlessFacts(method=method, files=[
        _entry(files, "mess_input"), _entry(files, "vrc_flux"), _entry(files, "vrc_raw_flux"),
        _entry(files, "mess_output")]))
    assert [f["kind"] for f in result.block["files"]] == ["mess_input", "mess_output"]
    (finding,) = result.findings
    assert finding.kind is Kind.FIELD_NOT_FOR_METHOD
    assert finding.fields == ("files (vrc_flux)", "files (vrc_raw_flux)")
    # the contract refuses what was left out
    raw = {"method": method.value, "files": [_entry(files, "vrc_flux")]}
    assert _refusal(raw) == "kinetics_barrierless_field_not_for_method"


def test_a_file_list_that_leaves_nothing_is_not_sent_as_an_empty_list(files):
    result = barrierless_block(BarrierlessFacts(method="capture", files=[_entry(files, "vrc_flux")]))
    assert "files" not in result.block


# --- the symmetry group: only what TCKDB refuses is left out -------------------------------------------------------

def _facts(base, **override):
    values = dict(base)
    values.update(override)
    return BarrierlessFacts(**values)


def _raw(facts):
    """What the facts would be as a block with no care taken (the contract model's input)."""
    block = {"method": facts.method}
    for name in ("fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
                 "master_equation_symmetry_factor"):
        if getattr(facts, name) is not None:
            block[name] = getattr(facts, name)
    return block


SYMMETRY_GROUP = {"fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
                  "master_equation_symmetry_factor"}
N, I, S, T, F = ("fragment_symmetry_numbers", "identical_fragments", "facets_sampled", "facets_total",
                 "master_equation_symmetry_factor")
INCOMPLETE = "kinetics_barrierless_symmetry_incomplete"
CONTRADICTION = "kinetics_barrierless_symmetry_contradiction"


@pytest.mark.parametrize("facts,code,kind,dropped", [
    # a factor whose parts are missing: only the factor goes, the stated parts stay
    (BarrierlessFacts(method="vrc_tst", master_equation_symmetry_factor=3.0), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {F}),
    (BarrierlessFacts(method="phase_space_theory", master_equation_symmetry_factor=6.0), INCOMPLETE,
     Kind.SYMMETRY_INCOMPLETE, {F}),
    (BarrierlessFacts(method="phase_space_theory", identical_fragments=False, master_equation_symmetry_factor=6.0),
     INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {F}),
    (BarrierlessFacts(method="phase_space_theory", fragment_symmetry_numbers=[6, 1],
                      master_equation_symmetry_factor=6.0), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {F}),
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False,
                      master_equation_symmetry_factor=3.0), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {F}),
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], master_equation_symmetry_factor=3.0,
                      facets_sampled=1, facets_total=2), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {F}),
    # one facet count: that count, and (vrc_tst) the factor that needs both; the numbers stay
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1,
                      master_equation_symmetry_factor=3.0), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {S, F}),
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_total=2,
                      master_equation_symmetry_factor=3.0), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {T, F}),
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], facets_total=2), INCOMPLETE,
     Kind.SYMMETRY_INCOMPLETE, {T}),
    (BarrierlessFacts(method="vrc_tst", facets_sampled=1), INCOMPLETE, Kind.SYMMETRY_INCOMPLETE, {S}),
    # more facets sampled than exist: both counts and the factor; the numbers stay
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=5,
                      facets_total=2, master_equation_symmetry_factor=3.0), CONTRADICTION,
     Kind.SYMMETRY_CONTRADICTION, {S, T, F}),
    (BarrierlessFacts(method="vrc_tst", facets_sampled=5, facets_total=2), CONTRADICTION,
     Kind.SYMMETRY_CONTRADICTION, {S, T}),
    # identical fragments with unequal numbers: the numbers, identical_fragments and the factor; the facets stay
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 3], identical_fragments=True, facets_sampled=1,
                      facets_total=2, master_equation_symmetry_factor=3.0), CONTRADICTION,
     Kind.SYMMETRY_CONTRADICTION, {N, I, F}),
    (BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 3], identical_fragments=True), CONTRADICTION,
     Kind.SYMMETRY_CONTRADICTION, {N, I}),
    (BarrierlessFacts(method="phase_space_theory", fragment_symmetry_numbers=[6, 1], identical_fragments=True,
                      master_equation_symmetry_factor=12.0), CONTRADICTION, Kind.SYMMETRY_CONTRADICTION, {N, I, F}),
])
def test_only_what_tckdb_refuses_is_left_out_of_the_symmetry_group_one_finding_per_drop(facts, code, kind, dropped):
    assert _refusal(_raw(facts)) == code                       # TCKDB refuses the facts as stated
    result = barrierless_block(facts)
    assert BarrierlessTreatmentIn.model_validate(result.block)  # and accepts what is sent
    stated = {n for n in SYMMETRY_GROUP if getattr(facts, n) is not None}
    assert stated - set(result.block) == dropped               # exactly the dropped fields are missing
    (finding,) = result.findings
    assert finding.kind is kind and set(finding.fields) == dropped
    assert set(finding.context["kept"]) == stated - dropped and finding.context["method"] == facts.method
    assert finding.detail.isascii() and "left out" in finding.detail
    for name in stated - dropped:                              # the parts that agree are sent as stated
        assert result.block[name] == (list(getattr(facts, name)) if name == N else getattr(facts, name))


def test_the_kept_parts_are_accepted_alone_by_tckdb_and_the_database_constraints_hold():
    """Every block the cases above send passes the model; the rows TCKDB stores also need the numbers together (a
    pair of two integers of at least 1), the facet counts together and at least 1, and a factor above 0."""
    for facts in (
        BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False,
                         facets_sampled=5, facets_total=2, master_equation_symmetry_factor=3.0),
        BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 3], identical_fragments=True,
                         facets_sampled=1, facets_total=2, master_equation_symmetry_factor=3.0),
    ):
        block = barrierless_block(facts).block
        assert (block.get(N) is None) or (len(block[N]) == 2 and min(block[N]) >= 1)
        assert (S in block) == (T in block) and all(block.get(k, 1) >= 1 for k in (S, T))
        assert block.get(F, 1.0) > 0


def test_a_part_left_out_does_not_take_the_agreeing_parts_with_it(files):
    facts = BarrierlessFacts(
        method="vrc_tst", sampling_level_of_theory=LEVEL, correction_level="none", dynamical_correction_factor=1.0,
        fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=3, facets_total=2,
        master_equation_symmetry_factor=3.0, files=[_entry(files, "mess_input")])
    result = barrierless_block(facts)
    assert set(result.block) == {
        "method", "sampling_level_of_theory", "correction_level", "dynamical_correction_factor",
        "fragment_symmetry_numbers", "identical_fragments", "files"}
    (finding,) = result.findings
    assert finding.kind is Kind.SYMMETRY_CONTRADICTION and set(finding.fields) == {S, T, F}


def test_two_drops_are_two_findings_and_a_part_is_named_once():
    """A lone count and unequal identical numbers: the count and the factor go first, then the numbers."""
    result = barrierless_block(BarrierlessFacts(
        method="vrc_tst", facets_sampled=1, fragment_symmetry_numbers=[2, 1], identical_fragments=True,
        master_equation_symmetry_factor=1.0))
    assert [(f.kind, set(f.fields)) for f in result.findings] == [
        (Kind.SYMMETRY_INCOMPLETE, {S, F}), (Kind.SYMMETRY_CONTRADICTION, {N, I})]
    assert not SYMMETRY_GROUP & set(result.block)


@pytest.mark.parametrize("facts", [
    BarrierlessFacts(method="vrc_tst", **{k: v for k, v in VRC.items() if k != "method"}),
    BarrierlessFacts(method="phase_space_theory", **{k: v for k, v in PST.items() if k != "method"}),
    BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 6], identical_fragments=True,
                     facets_sampled=1, facets_total=4, master_equation_symmetry_factor=18.0),
    BarrierlessFacts(method="vrc_tst", fragment_symmetry_numbers=[6, 1]),
    BarrierlessFacts(method="phase_space_theory", identical_fragments=False),
    BarrierlessFacts(method="vrc_tst", facets_sampled=2, facets_total=2),
])
def test_a_complete_symmetry_group_or_a_part_the_contract_takes_alone_is_sent(facts):
    result = barrierless_block(facts)
    assert result.findings == ()
    for name in SYMMETRY_GROUP:
        assert (name in result.block) == (getattr(facts, name) is not None)


def test_a_mismatching_factor_is_still_sent_the_judgement_is_tckdbs_warning():
    """6 against a product of 3: TCKDB warns and accepts; the builder neither refuses nor drops it."""
    result = barrierless_block(_facts(VRC, master_equation_symmetry_factor=6.0))
    assert result.block["master_equation_symmetry_factor"] == 6.0 and result.findings == ()


# --- coercion to the contract's types ------------------------------------------------------------------------------

def test_an_integral_float_is_sent_as_an_int_and_numpy_numbers_as_python_ones():
    result = barrierless_block(BarrierlessFacts(
        method="phase_space_theory", potential_prefactor_au=np.float32(30.0), potential_exponent=6.0,
        fragment_symmetry_numbers=(np.int64(6), 1.0), identical_fragments=np.False_,
        master_equation_symmetry_factor=np.float64(6.0)))
    block = result.block
    assert block["potential_exponent"] == 6 and type(block["potential_exponent"]) is int
    assert block["fragment_symmetry_numbers"] == [6, 1] and all(type(n) is int for n in block["fragment_symmetry_numbers"])
    assert block["identical_fragments"] is False
    assert type(block["potential_prefactor_au"]) is float and type(block["master_equation_symmetry_factor"]) is float
    assert json.loads(json.dumps(block)) == block and result.findings == ()
    scan = barrierless_block(BarrierlessFacts(method="variational_tst_scan", path_coordinate_atom_indices=(1.0, 5)))
    assert scan.block["path_coordinate"] == {"atom_indices": [1, 5]}
    assert [type(i) for i in scan.block["path_coordinate"]["atom_indices"]] == [int, int]
    vrc = barrierless_block(BarrierlessFacts(method="vrc_tst", facets_sampled=np.int32(1), facets_total=2.0))
    assert vrc.block["facets_total"] == 2 and type(vrc.block["facets_total"]) is int


def test_a_numpy_true_is_converted_and_the_block_serialises():
    block = barrierless_block(_facts(VRC, identical_fragments=np.True_, fragment_symmetry_numbers=[6, 6],
                                     master_equation_symmetry_factor=6.0, facets_total=2)).block
    assert block["identical_fragments"] is True
    json.dumps(block)


@pytest.mark.parametrize("facts", [
    dict(method="phase_space_theory", potential_exponent=6.5),
    dict(method="phase_space_theory", potential_exponent="6"),
    dict(method="phase_space_theory", potential_exponent=True),
    dict(method="phase_space_theory", potential_exponent=math.nan),
    dict(method="vrc_tst", facets_sampled="15", facets_total=20),
    dict(method="vrc_tst", facets_sampled=1.5, facets_total=2),
    dict(method="vrc_tst", identical_fragments="yes"),
    dict(method="vrc_tst", identical_fragments=1),
    dict(method="vrc_tst", identical_fragments=0),
    dict(method="vrc_tst", identical_fragments="true"),
    dict(method="vrc_tst", fragment_symmetry_numbers="61"),
    dict(method="vrc_tst", fragment_symmetry_numbers=(6, "1")),
    dict(method="vrc_tst", fragment_symmetry_numbers=(6, 1, 1)),
    dict(method="vrc_tst", fragment_symmetry_numbers=(6.5, 1)),
    dict(method="vrc_tst", dynamical_correction_factor="0.9"),
    dict(method="vrc_tst", dynamical_correction_factor=True),
    dict(method="vrc_tst", sampling_level_of_theory="casscf/cc-pvdz"),
    dict(method="vrc_tst", correction_level="b3lyp"),
    dict(method="variational_tst_scan", path_coordinate_atom_indices="15"),
    dict(method="variational_tst_scan", path_coordinate_atom_indices=(1, "5")),
    dict(method="variational_tst_scan", path_coordinate_atom_indices=(1,)),
    dict(method="variational_tst_scan", path_coordinate_atom_indices={1: 5}),
    dict(method="inverse_laplace_transform", high_pressure_kinetics_ref=5),
])
def test_a_fact_of_the_wrong_type_is_refused_not_guessed(facts):
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(**facts))
    assert exc.value.code is Code.VALUE_TYPE_INVALID and str(exc.value).isascii()


def test_the_symmetry_checks_run_on_the_coerced_values():
    """``6.0`` and ``np.int64(6)`` are the same number as ``6``: identical fragments of those are not a contradiction,
    and 5.0 facets sampled of 2 are."""
    ok = barrierless_block(BarrierlessFacts(
        method="vrc_tst", fragment_symmetry_numbers=(6.0, np.int64(6)), identical_fragments=np.True_))
    assert ok.findings == () and ok.block["fragment_symmetry_numbers"] == [6, 6]
    bad = barrierless_block(BarrierlessFacts(method="vrc_tst", facets_sampled=5.0, facets_total=np.int64(2)))
    assert [f.kind for f in bad.findings] == [Kind.SYMMETRY_CONTRADICTION] and not {S, T} & set(bad.block)


def test_a_foreign_fact_is_not_coerced_it_is_left_out_as_before():
    result = barrierless_block(BarrierlessFacts(method="capture", facets_sampled="not a number"))
    assert [f.kind for f in result.findings] == [Kind.FIELD_NOT_FOR_METHOD]


# --- text stays ASCII ----------------------------------------------------------------------------------------------

def test_an_error_text_is_ascii_whatever_the_name_or_value_it_quotes(tmp_path):
    odd = tmp_path / "fl\u00fcx.exe"
    odd.write_text("x\n")
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(odd, "vrc_flux", mess_barrier_label="B1")
    assert exc.value.code is Code.ARTIFACT_EXTENSION_NOT_ALLOWED
    assert str(exc.value).isascii() and exc.value.detail.isascii() and "fl?x.exe" in str(exc.value)
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="phase_space_theory", tst_level="\u00e9"))
    assert exc.value.code is Code.ENUM_VALUE_UNKNOWN and str(exc.value).isascii() and exc.value.detail.isascii()
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="\u00e9tat"))
    assert str(exc.value).isascii()
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="phase_space_theory", potential_exponent="\u00e9"))
    assert str(exc.value).isascii()
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(odd.with_name("n\u00e4me.inp"), "mess_input")      # a missing file
    assert str(exc.value).isascii()


# --- files ---------------------------------------------------------------------------------------------------------

def test_more_files_than_the_limit_is_refused_not_cut(files):
    entry = _entry(files, "mess_input")
    assert len(barrierless_block(BarrierlessFacts(method="vrc_tst", files=[entry] * MAX_FILES)).block["files"]) == MAX_FILES
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="vrc_tst", files=[entry] * (MAX_FILES + 1)))
    assert exc.value.code is Code.TOO_MANY_FILES
    assert barrierless.MAX_FILES == MAX_FILES == 16
    # TCKDB refuses the same list
    with pytest.raises(ValidationError):
        BarrierlessTreatmentIn.model_validate({"method": "vrc_tst", "files": [entry] * (MAX_FILES + 1)})


def test_flux_files_that_name_two_barriers_are_refused(files):
    one = kinetics_artifact(files[KineticsArtifactKind.vrc_flux], "vrc_flux", mess_barrier_label="B1")
    two = kinetics_artifact(files[KineticsArtifactKind.vrc_flux], "vrc_flux", mess_barrier_label="B2")
    assert _refusal({"method": "vrc_tst", "files": [one, two]}) == "kinetics_barrierless_file_label_invalid"
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="vrc_tst", files=[one, two]))
    assert exc.value.code is Code.MORE_THAN_ONE_BARRIER_LABEL
    # the same label twice is one channel
    assert barrierless_block(BarrierlessFacts(method="vrc_tst", files=[one, one])).findings == ()


def test_a_flux_file_with_no_label_or_another_file_with_one_cannot_be_built(files):
    """``file_label_invalid``: TCKDB refuses both; the builder never produces either."""
    flux = files[KineticsArtifactKind.vrc_flux]
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(flux, "vrc_flux")
    assert exc.value.code is Code.ARTIFACT_LABEL_INVALID
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(files[KineticsArtifactKind.mess_input], "mess_input", mess_barrier_label="B1")
    assert exc.value.code is Code.ARTIFACT_LABEL_INVALID
    for bad in ("", "has space", "x" * 65):
        with pytest.raises(BarrierlessError) as exc:
            kinetics_artifact(flux, "vrc_flux", mess_barrier_label=bad)
        assert exc.value.code is Code.ARTIFACT_LABEL_INVALID
    # what TCKDB would refuse, built by hand, is stopped by the block builder too
    good = kinetics_artifact(flux, "vrc_flux", mess_barrier_label="B1")
    unlabelled = {k: v for k, v in good.items() if k != "mess_barrier_label"}
    mislabelled = {**kinetics_artifact(files[KineticsArtifactKind.mess_input], "mess_input"), "mess_barrier_label": "B1"}
    for hand_made in (unlabelled, mislabelled):
        assert _refusal({"method": "vrc_tst", "files": [hand_made]}) == "kinetics_barrierless_file_label_invalid"
        with pytest.raises(BarrierlessError) as exc:
            barrierless_block(BarrierlessFacts(method="vrc_tst", files=[hand_made]))
        assert exc.value.code is Code.REFUSED_BY_CONTRACT


def test_a_file_entry_that_is_not_a_mapping_with_a_known_kind_is_refused():
    for bad in ("rate.inp", {"filename": "x.inp"}):
        with pytest.raises(BarrierlessError) as exc:
            barrierless_block(BarrierlessFacts(method="vrc_tst", files=[bad]))
        assert exc.value.code is Code.FILE_ENTRY_MALFORMED
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="vrc_tst", files=[{"kind": "output_log"}]))
    assert exc.value.code is Code.ENUM_VALUE_UNKNOWN


# --- kinetics_artifact ---------------------------------------------------------------------------------------------

def test_an_entry_is_one_zstd_frame_of_the_file_with_the_raw_digest_and_size(files):
    path = files[KineticsArtifactKind.mess_input]
    entry = kinetics_artifact(path, KineticsArtifactKind.mess_input)
    raw = path.read_bytes()
    assert list(entry) == ["kind", "filename", "content_base64", "content_encoding", "sha256", "bytes"]
    assert entry["kind"] == "mess_input" and entry["filename"] == "rate.inp"
    assert entry["content_encoding"] == "zstd" and entry["bytes"] == len(raw)
    assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
    assert decode_zstd_frame(base64.b64decode(entry["content_base64"]), len(raw)) == raw
    # the very fields the client's own function writes, at the client's default level
    assert {k: entry[k] for k in ("content_base64", "content_encoding", "sha256", "bytes")} == \
        client_artifact.zstd_wire_fields(raw, client_artifact.DEFAULT_ZSTD_LEVEL)


def test_the_uploaders_inline_encoding_and_this_one_are_the_same_function(files):
    path = files[KineticsArtifactKind.mess_input]
    for encoding in (artifact_wire.ZSTD, artifact_wire.IDENTITY):
        entry = kinetics_artifact(path, "mess_input", content_encoding=encoding)
        shared = artifact_wire.file_entry(path, "mess_input", "rate.inp", content_encoding=encoding)
        assert entry == shared
    identity = kinetics_artifact(path, "mess_input", content_encoding=artifact_wire.IDENTITY)
    assert list(identity) == ["kind", "filename", "content_base64", "sha256", "bytes"]
    assert base64.b64decode(identity["content_base64"]) == path.read_bytes()
    assert BarrierlessTreatmentIn.model_validate({"method": "vrc_tst", "files": [identity]})


def test_the_filename_is_the_files_own_and_the_label_is_only_for_messages(files):
    path = files[KineticsArtifactKind.vrc_flux]
    entry = kinetics_artifact(path, "vrc_flux", label="the flux", mess_barrier_label="B1")
    assert entry["filename"] == "rate.flux" and "label" not in entry and entry["mess_barrier_label"] == "B1"
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(path.with_name("missing.flux"), "vrc_flux", label="the flux", mess_barrier_label="B1")
    assert "the flux" in str(exc.value)


@pytest.mark.parametrize("kind", list(KineticsArtifactKind))
def test_an_extension_is_taken_only_from_its_kinds_allowlist_and_a_file_is_never_renamed(kind, tmp_path):
    label = "B1" if kind is KineticsArtifactKind.vrc_flux else None
    allowed = KIND_ALLOWED_EXTENSIONS[kind]
    every = set().union(*(KIND_ALLOWED_EXTENSIONS[k] for k in KineticsArtifactKind)) | {".log", ".xyz", ""}
    for ext in sorted(every):
        path = tmp_path / f"deck{ext}"
        path.write_text("text\n")
        if ext in allowed:
            assert kinetics_artifact(path, kind, mess_barrier_label=label)["filename"] == path.name
        else:
            with pytest.raises(BarrierlessError) as exc:
                kinetics_artifact(path, kind, mess_barrier_label=label)
            assert exc.value.code is Code.ARTIFACT_EXTENSION_NOT_ALLOWED
            assert "not renamed" in str(exc.value)


def test_the_extension_comparison_is_case_insensitive_as_tckdbs_is(tmp_path):
    path = tmp_path / "RATE.INP"
    path.write_text("x\n")
    assert kinetics_artifact(path, "mess_input")["filename"] == "RATE.INP"
    assert BarrierlessTreatmentIn.model_validate({"method": "vrc_tst", "files": [kinetics_artifact(path, "mess_input")]})


def test_an_unknown_kind_a_missing_file_a_directory_and_a_binary_file_are_refused(tmp_path):
    text = tmp_path / "a.inp"
    text.write_text("x\n")
    binary = tmp_path / "b.inp"
    binary.write_bytes(b"\xff\xfe\x00")
    folder = tmp_path / "d.inp"
    folder.mkdir()
    cases = [
        ((text, "output_log"), Code.ENUM_VALUE_UNKNOWN),
        ((tmp_path / "none.inp", "mess_input"), Code.ARTIFACT_FILE_UNREADABLE),
        ((folder, "mess_input"), Code.ARTIFACT_FILE_UNREADABLE),
        ((binary, "mess_input"), Code.ARTIFACT_NOT_UTF8),
    ]
    for args, code in cases:
        with pytest.raises(BarrierlessError) as exc:
            kinetics_artifact(*args)
        assert exc.value.code is code and str(exc.value).isascii()


def test_a_file_over_tckdbs_limit_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "big.inp"
    path.write_text("x" * 20)
    monkeypatch.setattr(barrierless, "MAX_ARTIFACT_BYTES", 10)
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(path, "mess_input")
    assert exc.value.code is Code.ARTIFACT_TOO_LARGE


# --- the five methods inside a computed-reaction kinetics entry -----------------------------------------------------

def _kinetics_entry(block):
    return {"reactant_keys": ["frag_a", "frag_b"], "product_keys": ["adduct"], "model_kind": "modified_arrhenius",
            "a": 1.0e-10, "a_units": "cm3_molecule_s", "n": 0.0, "reported_ea": 0.0, "reported_ea_units": "kj_mol",
            "tmin_k": 300.0, "tmax_k": 2000.0, "pressure_context": "high_p_limit", "barrierless": block}


def _full_facts(files):
    inp, out = _entry(files, "mess_input"), _entry(files, "mess_output")
    return {
        "vrc_tst": BarrierlessFacts(
            method="vrc_tst", sampling_level_of_theory=LEVEL, correction_level={"method": "b3lyp", "basis": "6-31g"},
            dynamical_correction_factor=0.85, sampling_relative_error=0.01, fragment_symmetry_numbers=[6, 1],
            identical_fragments=False, facets_sampled=1, facets_total=2, master_equation_symmetry_factor=3.0,
            files=[inp, out] + [_entry(files, k) for k in (
                "vrc_flux", "vrc_raw_flux", "vrc_tst_input", "vrc_dividing_surfaces", "vrc_structure_input",
                "vrc_sampling_template")]),
        "phase_space_theory": BarrierlessFacts(
            method="phase_space_theory", potential_prefactor_au=30.0, potential_exponent=6, tst_level="ej",
            prefactor_source="literature", fragment_symmetry_numbers=[6, 1], identical_fragments=False,
            master_equation_symmetry_factor=6.0, files=[inp, out]),
        "variational_tst_scan": BarrierlessFacts(
            method="variational_tst_scan", path_coordinate_atom_indices=[1, 5], files=[inp, out]),
        "capture": BarrierlessFacts(
            method="capture", capture_model="su_chesnavich", polarizability_angstrom3=1.6, dipole_debye=1.9,
            files=[inp]),
        "inverse_laplace_transform": BarrierlessFacts(
            method="inverse_laplace_transform", high_pressure_kinetics_ref="kin_abc", files=[out]),
    }


@pytest.mark.parametrize("method", sorted(m.value for m in BARRIERLESS_RATE_TREATMENTS))
def test_a_full_block_of_each_method_passes_the_contract_in_a_kinetics_entry(method, files):
    result = barrierless_block(_full_facts(files)[method])
    assert result.findings == ()
    assert result.block["method"] == method
    contract_validate(BundleKineticsIn, _kinetics_entry(result.block))
    assert BundleKineticsIn.model_validate(_kinetics_entry(result.block)).barrierless.method.value == method


def test_the_five_full_blocks_cover_every_barrierless_method(files):
    assert set(_full_facts(files)) == {m.value for m in BARRIERLESS_RATE_TREATMENTS}


def test_what_the_builder_leaves_out_would_have_been_refused_in_the_kinetics_entry(files):
    """The same facts, sent raw into the entry, fail the contract; through the builder they pass."""
    facts = BarrierlessFacts(
        method="phase_space_theory", potential_prefactor_au=30.0, potential_exponent=6, facets_sampled=1,
        master_equation_symmetry_factor=6.0, sampling_level_of_theory=LEVEL, files=[_entry(files, "vrc_flux")])
    raw = {"method": "phase_space_theory", "potential_prefactor_au": 30.0, "potential_exponent": 6,
           "facets_sampled": 1, "master_equation_symmetry_factor": 6.0, "sampling_level_of_theory": LEVEL,
           "files": [_entry(files, "vrc_flux")]}
    with pytest.raises(ValidationError):
        BundleKineticsIn.model_validate(_kinetics_entry(raw))
    result = barrierless_block(facts)
    contract_validate(BundleKineticsIn, _kinetics_entry(result.block))
    assert [f.kind for f in result.findings] == [Kind.FIELD_NOT_FOR_METHOD, Kind.SYMMETRY_INCOMPLETE]
    assert result.block == {"method": "phase_space_theory", "potential_prefactor_au": 30.0, "potential_exponent": 6}


def test_the_builder_does_not_change_the_files_it_is_given(files):
    entries = [_entry(files, "mess_input")]
    before = copy.deepcopy(entries)
    barrierless_block(BarrierlessFacts(method="vrc_tst", files=entries))
    assert entries == before


# --- symmetry_findings ---------------------------------------------------------------------------------------------

def _block(**kw):
    """A ``barrierless`` dict as it is sent (``None`` leaves the part out)."""
    parts = dict(method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1,
                 facets_total=2, master_equation_symmetry_factor=3.0)
    parts.update(kw)
    return {k: v for k, v in parts.items() if v is not None}


def _symmetry(tolerance=None, **kw):
    return symmetry_findings(_block(**kw)) if tolerance is None else symmetry_findings(_block(**kw), tolerance=tolerance)


def _pst(**kw):
    return dict(method="phase_space_theory", facets_sampled=None, facets_total=None, **kw)


#: The runs of the contract's own decision record (sigma_A, sigma_B, identical, facets sampled/total, stated).
@pytest.mark.parametrize("name,kwargs,product,warns", [
    ("CH3+H VRC, stated 6", dict(master_equation_symmetry_factor=6.0), 3.0, True),
    ("CH3+H VRC, stated 3", dict(master_equation_symmetry_factor=3.0), 3.0, False),
    ("CH3+H PST, stated 3", _pst(master_equation_symmetry_factor=3.0), 6.0, True),
    ("CH3+H PST, stated 6", _pst(master_equation_symmetry_factor=6.0), 6.0, False),
    ("CH3+CH3 VRC, stated 18", dict(fragment_symmetry_numbers=[6, 6], identical_fragments=True, facets_total=4,
                                    master_equation_symmetry_factor=18.0), 18.0, False),
    ("CH3+CH3 VRC, stated 72", dict(fragment_symmetry_numbers=[6, 6], identical_fragments=True, facets_total=4,
                                    master_equation_symmetry_factor=72.0), 18.0, True),
    ("CH3+CH3 VRC, 21.18 with kappa 0.85", dict(fragment_symmetry_numbers=[6, 6], identical_fragments=True,
                                                facets_total=4, master_equation_symmetry_factor=21.18,
                                                dynamical_correction_factor=0.85), 18.0, False),
    ("CH3+CH3 VRC, 21.18 without kappa", dict(fragment_symmetry_numbers=[6, 6], identical_fragments=True,
                                              facets_total=4, master_equation_symmetry_factor=21.18), 18.0, True),
])
def test_the_symmetry_cases_of_the_contracts_decision_record(name, kwargs, product, warns):
    findings = _symmetry(**kwargs)
    assert bool(findings) is warns, name
    if warns:
        (finding,) = findings
        assert finding.kind is Kind.SYMMETRY_FACTOR_MISMATCH
        assert finding.fields == ("master_equation_symmetry_factor",)
        assert finding.detail == "kinetics_barrierless_symmetry_factor_mismatch"
        assert finding.context["product"] == product
        assert finding.context["stated"] == kwargs["master_equation_symmetry_factor"]
        assert finding.context["method"] == kwargs.get("method", "vrc_tst")
        assert set(finding.context) == {"method", "stated", "product", "product_over_kappa", "tolerance"}
        assert finding.context["tolerance"] == 1e-3


def test_the_five_runs_of_the_design_table_give_the_expected_results_through_the_builder():
    """vrctst_ch3_h 6 warns (product 3), its rerun 3 clean; mess_pst_ch3_h 3 warns (product 6), its rerun 6 clean;
    vrctst_ch3_ch3 18 clean. The numbers are the fixtures' (sigma 6 and 1; one face of 2 or of 4)."""
    h = dict(fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1, facets_total=2)
    pst = dict(fragment_symmetry_numbers=[6, 1], identical_fragments=False)
    cc = dict(fragment_symmetry_numbers=[6, 6], identical_fragments=True, facets_sampled=1, facets_total=4)

    def judged(method, factor, **parts):
        built = barrierless_block(BarrierlessFacts(method=method, master_equation_symmetry_factor=factor, **parts))
        assert built.findings == ()                     # the group is complete, so all of it is sent
        return symmetry_findings(built)

    (warned,) = judged("vrc_tst", 6.0, **h)
    assert warned.context["product"] == 3.0
    assert judged("vrc_tst", 3.0, **h) == ()
    (warned,) = judged("phase_space_theory", 3.0, **pst)
    assert warned.context["product"] == 6.0
    assert judged("phase_space_theory", 6.0, **pst) == ()
    assert judged("vrc_tst", 18.0, **cc) == ()


def test_a_factor_the_builder_left_out_cannot_produce_a_mismatch():
    """More facets sampled than exist: the contradiction is reported, the factor is not sent, and nothing is judged."""
    built = barrierless_block(BarrierlessFacts(
        method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=5,
        facets_total=2, master_equation_symmetry_factor=6.0))
    assert [f.kind for f in built.findings] == [Kind.SYMMETRY_CONTRADICTION]
    assert F not in built.block
    assert symmetry_findings(built) == () and symmetry_findings(built.block) == ()
    # the same facts with the counts the right way round are judged, as the factor is sent
    sent = barrierless_block(BarrierlessFacts(
        method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1,
        facets_total=2, master_equation_symmetry_factor=6.0))
    assert symmetry_findings(sent) == symmetry_findings(sent.block) and len(symmetry_findings(sent)) == 1


def test_the_wrapper_is_tckdbs_function_with_nothing_of_its_own():
    from tckdb_schemas.barrierless_symmetry import barrierless_symmetry_warnings

    for factor in (1.0, 3.0, 3.002, 3.01, 6.0, 12.0):
        theirs = barrierless_symmetry_warnings(
            method="vrc_tst", fragment_symmetry_numbers=[6, 1], identical_fragments=False, facets_sampled=1,
            facets_total=2, master_equation_symmetry_factor=factor)
        ours = _symmetry(master_equation_symmetry_factor=factor)
        assert [(f.detail, f.context) for f in ours] == [(w.code, w.context) for w in theirs]
    assert _symmetry(master_equation_symmetry_factor=3.002) == () and _symmetry(master_equation_symmetry_factor=3.01)
    assert _symmetry(tolerance=0.2, master_equation_symmetry_factor=3.4) == ()


@pytest.mark.parametrize("kwargs", [
    dict(fragment_symmetry_numbers=None),
    dict(fragment_symmetry_numbers=[6]),
    dict(fragment_symmetry_numbers=[6, None]),
    dict(identical_fragments=None),
    dict(master_equation_symmetry_factor=None),
    dict(facets_sampled=None),
    dict(facets_total=None),
    dict(method="variational_tst_scan"),
    dict(method="capture"),
    dict(method="rrkm"),
    dict(method="nonsense"),
    dict(master_equation_symmetry_factor="3"),
    dict(master_equation_symmetry_factor=float("nan")),
    dict(master_equation_symmetry_factor=-1.0),
    dict(master_equation_symmetry_factor=True),
    dict(identical_fragments="no"),
    dict(dynamical_correction_factor="0.9"),
])
def test_a_part_that_is_missing_or_unusable_is_not_judged_and_nothing_is_refused(kwargs):
    assert _symmetry(**kwargs) == ()


def test_a_pst_rate_needs_no_facets_and_does_not_read_them():
    assert symmetry_findings(_block(**{**_pst(master_equation_symmetry_factor=3.0), "facets_sampled": 1,
                                       "facets_total": 2}))[0].context["product"] == 6.0


def test_a_block_with_no_method_is_not_judged():
    assert symmetry_findings({}) == ()


# --- the idempotency key -------------------------------------------------------------------------------------------

def _key(payload):
    from tckdb_core.idempotency import IdempotencyInputs, build_idempotency_key

    inputs = IdempotencyInputs.from_payload(
        project_label="p", species_label="s", conformer_label="c", payload_kind="computed_reaction", payload=payload)
    return build_idempotency_key(inputs, namespace="n")


def _bundle(block):
    return {"reaction": {"label": "r"}, "kinetics": [{"reactant_keys": ["a"], "product_keys": ["b"], "barrierless": block}]}


def test_the_barrier_label_is_part_of_what_identifies_a_file_in_a_key(files):
    from tckdb_core.idempotency import raw_content_view

    flux = _entry(files, "vrc_flux")
    other = {**flux, "mess_barrier_label": "B2"}
    assert raw_content_view(flux) == {
        "kind": "vrc_flux", "filename": "rate.flux", "sha256": flux["sha256"], "bytes": flux["bytes"],
        "mess_barrier_label": "B1"}
    keys = {_key(_bundle({"method": "vrc_tst", "files": [f]})) for f in (flux, flux, other)}
    assert len(keys) == 2     # the same file under another barrier is another deposit; a replay is the same key


def test_the_encoding_of_a_labelled_file_is_still_not_part_of_the_key(files):
    zstd = kinetics_artifact(files[KineticsArtifactKind.vrc_flux], "vrc_flux", mess_barrier_label="B1")
    identity = kinetics_artifact(files[KineticsArtifactKind.vrc_flux], "vrc_flux", mess_barrier_label="B1",
                                 content_encoding=artifact_wire.IDENTITY)
    assert zstd["content_base64"] != identity["content_base64"]
    assert _key(_bundle({"method": "vrc_tst", "files": [zstd]})) == _key(_bundle({"method": "vrc_tst", "files": [identity]}))


def test_no_file_without_the_field_changes_its_identity_so_no_existing_key_moves():
    """An attached file with no ``mess_barrier_label`` reduces to the four fields it always has, exactly."""
    from tckdb_core.idempotency import _ARTIFACT_IDENTITY_FIELDS, raw_content_view

    assert _ARTIFACT_IDENTITY_FIELDS[:4] == ("kind", "filename", "sha256", "bytes")
    assert _ARTIFACT_IDENTITY_FIELDS[4:] == ("mess_barrier_label",)
    raw = b"x = 1\n"
    digest = hashlib.sha256(raw).hexdigest()
    entries = [
        {"kind": "input", "filename": "a.gjf", "content_base64": base64.b64encode(raw).decode(), "sha256": digest,
         "bytes": len(raw)},
        {"kind": "output_log", "filename": "a.log", "content_base64": "eA==", "content_encoding": "zstd",
         "sha256": digest, "bytes": len(raw)},
        {"kind": "ancillary", "filename": "a.txt", "content_base64": base64.b64encode(raw).decode()},
        {"kind": "mess_input", "filename": "a.inp", "content_base64": base64.b64encode(raw).decode(),
         "sha256": digest, "bytes": len(raw)},
    ]

    def before(entry):
        """The reduction as it was before the field was added."""
        reduced = {n: entry[n] for n in ("kind", "filename", "sha256", "bytes") if n in entry}
        if ("sha256" not in reduced or "bytes" not in reduced) and entry.get("content_encoding", "identity") == "identity":
            raw_bytes = base64.b64decode(entry["content_base64"], validate=True)
            reduced.setdefault("sha256", hashlib.sha256(raw_bytes).hexdigest())
            reduced.setdefault("bytes", len(raw_bytes))
        return reduced

    for entry in entries:
        assert raw_content_view(entry) == before(entry)
        assert list(raw_content_view(entry)) == list(before(entry))      # the order that is hashed too
    payload = {"species": [{"calculations": [{"artifacts": entries}]}], "kinetics": [{"a": 1.0}]}
    old = {"species": [{"calculations": [{"artifacts": [before(e) for e in entries]}]}], "kinetics": [{"a": 1.0}]}
    assert raw_content_view(payload) == old


# --- the content encoding ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("encoding", ["gzip", "ZSTD", "", None, "base64", 1])
def test_an_encoding_that_is_neither_zstd_nor_identity_is_refused_before_a_file_is_read(encoding, tmp_path):
    missing = tmp_path / "never_read.inp"
    with pytest.raises(BarrierlessError) as exc:
        kinetics_artifact(missing, "mess_input", content_encoding=encoding)
    assert exc.value.code is Code.ARTIFACT_ENCODING_UNKNOWN and str(exc.value).isascii()
    with pytest.raises(artifact_wire.ArtifactEncodingError) as wire:
        artifact_wire.file_entry(missing, "mess_input", "never_read.inp", content_encoding=encoding)
    assert wire.value.code == "artifact_content_encoding_unknown" and str(wire.value).isascii()


def test_the_two_encodings_the_configuration_allows_are_the_two_the_wire_takes(tmp_path):
    """The uploader passes ``config.artifacts.content_encoding``, which the configuration limits to these two, so
    refusing any other value changes no payload."""
    from tckdb_client.builders import artifact as client_artifact

    assert set(client_artifact.CONTENT_ENCODINGS) == {artifact_wire.ZSTD, artifact_wire.IDENTITY}
    path = tmp_path / "a.inp"
    path.write_text("x\n")
    for encoding in client_artifact.CONTENT_ENCODINGS:
        assert artifact_wire.file_entry(path, "mess_input", "a.inp", content_encoding=encoding)["kind"] == "mess_input"


# --- a hand-built file entry holds plain values only -----------------------------------------------------------------

@pytest.mark.parametrize("field,value", [
    ("bytes", np.int64(8)),
    ("sha256", b"abc"),
    ("bytes", np.float64(8.0)),
    ("filename", Path("rate.inp")),
    ("mess_barrier_label", np.str_("B1")),
    ("content_base64", ["a"]),
])
def test_a_hand_built_file_entry_with_a_value_json_cannot_hold_is_a_coded_error(files, field, value):
    entry = {**_entry(files, "vrc_flux"), field: value}
    with pytest.raises(BarrierlessError) as exc:
        barrierless_block(BarrierlessFacts(method="vrc_tst", files=[entry]))
    assert exc.value.code is Code.FILE_ENTRY_MALFORMED and str(exc.value).isascii()
    assert field in str(exc.value)


def test_an_entry_kinetics_artifact_built_is_plain_and_serialisable(files):
    for kind in KineticsArtifactKind:
        entry = _entry(files, kind)
        assert all(type(v) in (str, int, float, bool, type(None)) for v in entry.values())
        json.dumps(barrierless_block(BarrierlessFacts(method="vrc_tst", files=[entry])).block)
