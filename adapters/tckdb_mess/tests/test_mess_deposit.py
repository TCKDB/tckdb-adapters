"""The deposit map: ``load_deposit`` reads the five runs' maps and refuses a map that is not valid."""

import dataclasses
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tckdb_mess import (
    Deposit,
    Level,
    MessReadError,
    MessReadErrorCode as E,
    RateFit,
    load_deposit,
    parse_deposit,
)

BASE = Path("/base")
MINIMAL = """
mess_input: a.inp
mess_output: a.out
species:
  W1: {smiles: "C", log: w.log}
"""


def _parse(extra: str = "", text: str = MINIMAL) -> Deposit:
    return parse_deposit(text + textwrap.dedent(extra), source="map.yml", base=BASE)


def _refused(code: E, extra: str = "", text: str = MINIMAL) -> MessReadError:
    with pytest.raises(MessReadError) as err:
        _parse(extra, text)
    assert err.value.code == code, err.value
    assert str(err.value).startswith(f"[{code}] map.yml")
    return err.value


# ------------------------------------------------------------------------------------------------ the runs


RUNS = ["vrctst_ch3_h", "vrctst_ch3_h/rerun_sigma", "vrctst_ch3_ch3", "vrctst_ch3_ch3/rerun_sigma", "pst_ch3_h",
        "pst_ch3_h/rerun_sigma", "variational_ch4"]


@pytest.mark.parametrize("run", RUNS)
def test_every_run_has_a_map_that_loads_with_files_that_exist(fx, run):
    deposit = load_deposit(fx / run / "deposit.yml")
    assert deposit.source == (fx / run / "deposit.yml")
    paths = [deposit.mess_input, deposit.mess_output, *(e.log for e in deposit.species)]
    if deposit.mess_log:
        paths.append(deposit.mess_log)
    for block in (deposit.vrc_tst,):
        if block:
            paths += [p for p in (block.flux_file, block.tst_input, block.mc_flux_input, block.dividing_surfaces,
                                  block.structure_input) if p]
    if deposit.variational_tst_scan:
        paths += [p.log for p in (*deposit.variational_tst_scan.points, *deposit.variational_tst_scan.constrained_opt_logs)]
    assert paths
    for path in paths:
        assert path.is_absolute() and ".." not in path.parts, path
        assert path.is_file(), path


def test_vrctst_ch3_h_map(fx):
    deposit = load_deposit(fx / "vrctst_ch3_h" / "deposit.yml")
    assert (deposit.barrier, deposit.method, deposit.method_block) == ("B1", "vrc_tst", "vrc_tst")
    assert [(e.name, e.smiles, e.log.name, e.same_as) for e in deposit.species] == [
        ("W1", "C", "ch4_opt_freq.log", None), ("CH3", "[CH3]", "ch3_opt_freq.log", None), ("H", "[H]", "h_atom.log", None)]
    assert deposit.species_named("H").log == fx / "g16_ch4" / "h_atom.log"
    assert deposit.species_named("nope") is None
    block = deposit.vrc_tst
    assert block.flux_file == fx / "vrctst_ch3_h" / "ch3_h_rotd.flux"
    assert block.structure_input == fx / "vrctst_ch3_h" / "structure.inp"
    assert block.sampling_level == Level("casscf", "cc-pvdz") and block.correction_level == "none"
    assert block.dynamical_correction_factor is None and block.raw_flux == ()
    assert deposit.phase_space_theory is None and deposit.variational_tst_scan is None and deposit.rate_fit is None


def test_a_rerun_map_reaches_the_parent_files_through_dotdot(fx):
    deposit = load_deposit(fx / "vrctst_ch3_h" / "rerun_sigma" / "deposit.yml")
    assert deposit.vrc_tst.tst_input == fx / "vrctst_ch3_h" / "tst.inp"
    assert deposit.species_named("W1").log == fx / "g16_ch4" / "ch4_opt_freq.log"


def test_the_two_identical_fragments_are_one_species_and_one_log(fx):
    deposit = load_deposit(fx / "vrctst_ch3_ch3" / "deposit.yml")
    first, second = deposit.species_named("CH3_1"), deposit.species_named("CH3_2")
    assert (second.smiles, second.log, second.same_as) == (first.smiles, first.log, "CH3_1")
    assert first.same_as is None


def test_pst_and_variational_maps(fx):
    pst = load_deposit(fx / "pst_ch3_h" / "deposit.yml")
    assert pst.phase_space_theory is None and pst.method == "phase_space_theory"
    assert pst.mess_log == fx / "pst_ch3_h" / "mess_pst.log"
    assert load_deposit(fx / "pst_ch3_h" / "rerun_sigma" / "deposit.yml").method is None
    var = load_deposit(fx / "variational_ch4" / "deposit.yml").variational_tst_scan
    assert [p.ordinal for p in var.points] == list(range(1, 8))
    assert var.points[6].log.name == "ch4_proj_R400.log" and var.path_coordinate is None
    assert [(p.ordinal, p.log.name) for p in var.constrained_opt_logs] == [
        (k, f"ch4_path_R{r}.log") for k, r in enumerate((160, 200, 240, 280, 320, 360, 400), 1)]


def test_the_deposit_is_frozen_all_the_way_down(fx):
    deposit = load_deposit(fx / "variational_ch4" / "deposit.yml")
    for obj in (deposit, deposit.species[0], deposit.variational_tst_scan, deposit.variational_tst_scan.points[0]):
        assert dataclasses.is_dataclass(obj)
        with pytest.raises(dataclasses.FrozenInstanceError):
            obj.__setattr__(dataclasses.fields(obj)[0].name, None)


def test_loading_a_map_needs_no_rdkit_and_parses_no_smiles():
    code = ("import sys\nfrom tckdb_mess import parse_deposit\n"
            "d = parse_deposit('mess_input: a\\nmess_output: b\\nspecies: {X: {smiles: \"not(a-smiles\", log: l}}')\n"
            "assert d.species[0].smiles == 'not(a-smiles'\n"
            "assert 'rdkit' not in sys.modules, 'rdkit was imported'\n")
    import tckdb_core
    import tckdb_mess
    roots = [Path(tckdb_mess.__file__).resolve().parents[1], Path(tckdb_core.__path__[0]).resolve().parent]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([*map(str, roots), *sys.path])}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, env=env)
    assert done.returncode == 0, done.stderr


def test_a_file_that_cannot_be_read_is_refused(tmp_path):
    with pytest.raises(MessReadError) as err:
        load_deposit(tmp_path / "missing.yml")
    assert err.value.code == E.FILE_UNREADABLE


# ------------------------------------------------------------------------------------------------ the shape


def test_paths_resolve_against_the_base_and_an_absolute_path_stays():
    deposit = _parse(text=MINIMAL.replace("a.inp", "sub/../a.inp").replace("a.out", "/abs/a.out"))
    assert deposit.mess_input == BASE / "a.inp"
    assert deposit.mess_output == Path("/abs/a.out")


def test_the_minimal_map_loads():
    deposit = _parse()
    assert deposit.barrier is None and deposit.method is None and deposit.inputs == () and deposit.mess_version is None


def test_optional_top_level_keys_are_read():
    deposit = _parse("""
        barrier: B1
        mess_version: "2026.11.0"
        mess_log: a.log
        inputs: {W1: w.gjf}
        """)
    assert (deposit.barrier, deposit.mess_version, deposit.mess_log) == ("B1", "2026.11.0", BASE / "a.log")
    assert deposit.inputs == (("W1", BASE / "w.gjf"),)


@pytest.mark.parametrize("extra", ["flux: x\n", "vrc_tst: {flux: x}\n", "rate: {fits: 1}\n", "phase_space_theory: {x: 1}\n",
                                   "variational_tst_scan: {points: {1: a.log}, x: 1}\n"])
def test_an_unknown_key_is_refused(extra):
    error = _refused(E.DEPOSIT_KEY_UNKNOWN, extra)
    assert "unknown key" in error.detail


def test_an_unknown_key_in_a_species_or_level_is_refused():
    _refused(E.DEPOSIT_KEY_UNKNOWN, text=MINIMAL.replace('log: w.log}', 'log: w.log, inchi: x}'))
    _refused(E.DEPOSIT_KEY_UNKNOWN, "vrc_tst: {sampling_level: {method: m, basis: b, extra: 1}}\n")


@pytest.mark.parametrize("missing", ["mess_input", "mess_output", "species"])
def test_a_missing_required_key_is_refused(missing):
    text = "\n".join(line for line in MINIMAL.splitlines() if not line.startswith(missing)
                     and not (missing == "species" and line.startswith("  W1")))
    assert _refused(E.DEPOSIT_KEY_MISSING, text=text).detail.endswith(f"required key {missing!r} is missing")


def test_a_level_needs_a_method_and_a_basis():
    _refused(E.DEPOSIT_KEY_MISSING, "vrc_tst: {sampling_level: {method: casscf}}\n")


@pytest.mark.parametrize("entry", ["{}", "{smiles: C}", "{log: w.log}", "null"])
def test_a_species_without_smiles_and_log_or_same_as_is_refused(entry):
    _refused(E.DEPOSIT_SPECIES_INVALID, text=MINIMAL.replace('{smiles: "C", log: w.log}', entry))


@pytest.mark.parametrize("entry", ["{same_as: W1}", "{same_as: W9}", "{same_as: W3}", "{same_as: W1, smiles: C}",
                                   "{same_as: W1, log: x.log}", "{same_as: ''}"])
def test_a_bad_same_as_is_refused(entry):
    text = MINIMAL + f"  W2: {entry}\n  W3: {{same_as: W2}}\n"
    code = E.DEPOSIT_VALUE_INVALID if entry == "{same_as: ''}" else E.DEPOSIT_SPECIES_INVALID
    if entry == "{same_as: W1}":  # a valid alias of W1 is fine; the bad part is W3, an alias of an alias
        code = E.DEPOSIT_SPECIES_INVALID
    _refused(code, text=text)


def test_a_valid_same_as_resolves():
    deposit = _parse(text=MINIMAL + "  W2: {same_as: W1}\n")
    assert deposit.species_named("W2").log == BASE / "w.log" and deposit.species_named("W2").same_as == "W1"


def test_a_species_name_yaml_reads_as_a_boolean_is_refused():
    error = _refused(E.DEPOSIT_VALUE_INVALID, text=MINIMAL + '  NO: {smiles: "[N]=O", log: no.log}\n')
    assert "quote" in error.detail


@pytest.mark.parametrize("extra, code", [
    ("method: phase_space_theory\nvrc_tst: {}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("method: vrc_tst\nphase_space_theory: {prefactor_source: estimated}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("method: variational_tst_scan\nvrc_tst: {tst_input: t.inp}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("method: capture\nvrc_tst: {}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("method: inverse_laplace_transform\nphase_space_theory: {}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("vrc_tst: {}\nphase_space_theory: {}\n", E.DEPOSIT_METHOD_CONTRADICTS),
    ("method: rrkm\n", E.DEPOSIT_VALUE_INVALID),
    ("method: 7\n", E.DEPOSIT_VALUE_INVALID),
])
def test_a_method_block_that_contradicts_the_method_is_refused(extra, code):
    _refused(code, extra)


@pytest.mark.parametrize("extra", ["method: vrc_tst\nvrc_tst: {}\n", "method: vrc_tst\nvrc_tst: null\n",
                                   "method: capture\n", "vrc_tst: {tst_input: t.inp}\n"])
def test_a_method_that_agrees_with_its_block_loads(extra):
    assert _parse(extra)


def test_a_method_block_set_to_null_is_absent():
    deposit = _parse("method: phase_space_theory\nvrc_tst: null\n")
    assert deposit.method_block is None


def test_the_vrc_tst_block():
    deposit = _parse("""
        vrc_tst:
          flux_file: f.flux
          tst_input: tst.inp
          mc_flux_input: mc.inp
          dividing_surfaces: d.inp
          structure_input: s.inp
          sampling_template: run.tml
          raw_flux: [mc_flux.out, flux.dat]
          sampling_level: {method: casscf, basis: cc-pvdz}
          correction_level: {method: caspt2, basis: cc-pvdz}
          dynamical_correction_factor: 1
        """)
    block = deposit.vrc_tst
    assert block.sampling_template == BASE / "run.tml" and block.raw_flux == (BASE / "mc_flux.out", BASE / "flux.dat")
    assert block.correction_level == Level("caspt2", "cc-pvdz") and block.dynamical_correction_factor == 1.0
    assert isinstance(block.dynamical_correction_factor, float)
    assert _parse("vrc_tst: {dynamical_correction_factor: 0.25}\n").vrc_tst.dynamical_correction_factor == 0.25


@pytest.mark.parametrize("extra", ["vrc_tst: {correction_level: sometimes}\n", "vrc_tst: {dynamical_correction_factor: 0}\n",
                                   "vrc_tst: {dynamical_correction_factor: -1}\n", "vrc_tst: {dynamical_correction_factor: 1.5}\n", "vrc_tst: {dynamical_correction_factor: .nan}\n",
                                   "vrc_tst: {dynamical_correction_factor: yes}\n", "vrc_tst: {tst_input: 5}\n",
                                   "vrc_tst: {sampling_level: {method: 1, basis: b}}\n"])
def test_a_bad_vrc_tst_value_is_refused(extra):
    _refused(E.DEPOSIT_VALUE_INVALID, extra)


def test_raw_flux_must_be_a_list():
    _refused(E.DEPOSIT_SYNTAX, "vrc_tst: {raw_flux: a.out}\n")


def test_the_prefactor_source_is_one_of_tckdbs():
    for source in ("computed", "literature", "estimated"):
        assert _parse(f"phase_space_theory: {{prefactor_source: {source}}}\n").phase_space_theory.prefactor_source == source
    _refused(E.DEPOSIT_VALUE_INVALID, "phase_space_theory: {prefactor_source: guessed}\n")


def test_the_variational_block():
    deposit = _parse("""
        variational_tst_scan:
          points: {2: p2.log, 1: p1.log}
          constrained_opt_logs: {1: c1.log}
          path_coordinate: [1, 5]
        """)
    block = deposit.variational_tst_scan
    assert [(p.ordinal, p.log) for p in block.points] == [(1, BASE / "p1.log"), (2, BASE / "p2.log")]
    assert block.path_coordinate == (1, 5) and block.constrained_opt_logs[0].ordinal == 1


@pytest.mark.parametrize("extra, code", [
    ("variational_tst_scan: {path_coordinate: [1, 5]}\n", E.DEPOSIT_KEY_MISSING),
    ("variational_tst_scan: {points: {}}\n", E.DEPOSIT_KEY_MISSING),
    ("variational_tst_scan: {points: {0: p.log}}\n", E.DEPOSIT_VALUE_INVALID),
    ("variational_tst_scan: {points: {x: p.log}}\n", E.DEPOSIT_VALUE_INVALID),
    ("variational_tst_scan: {points: {1: p.log}, path_coordinate: [1, 1]}\n", E.DEPOSIT_VALUE_INVALID),
    ("variational_tst_scan: {points: {1: p.log}, path_coordinate: [1]}\n", E.DEPOSIT_VALUE_INVALID),
    ("variational_tst_scan: {points: {1: p.log}, path_coordinate: [1, 0]}\n", E.DEPOSIT_VALUE_INVALID),
    ("variational_tst_scan: {points: [p.log]}\n", E.DEPOSIT_SYNTAX),
    ('variational_tst_scan: {points: {1: p.log, "1": q.log}}\n', E.DEPOSIT_SYNTAX),
    ('variational_tst_scan: {points: {"\u0661": p.log}}\n', E.DEPOSIT_VALUE_INVALID),  # an Arabic-Indic digit one
    ('variational_tst_scan: {points: {"\u00b2": p.log}}\n', E.DEPOSIT_VALUE_INVALID),  # a superscript two
])
def test_a_bad_variational_block_is_refused(extra, code):
    _refused(code, extra)


FIT = "rate:\n  fit: {a: 1.0e-10, a_units: cm3_molecule_s, n: 0.1, ea: 0.0, ea_units: kj_mol, t0_k: 1, tmin_k: 300, tmax_k: 2000}\n"


def test_the_rate_fit_is_read_and_kept():
    fit = _parse(FIT).rate_fit
    assert fit == RateFit(a=1e-10, a_units="cm3_molecule_s", n=0.1, ea=0.0, ea_units="kj_mol", t0_k=1.0, tmin_k=300.0,
                          tmax_k=2000.0)
    assert _parse("rate: {fit: null}\n").rate_fit is None and _parse("rate: {}\n").rate_fit is None


@pytest.mark.parametrize("edit, code", [
    ("n: 0.1, ", E.DEPOSIT_KEY_MISSING),
    ("ea_units: kj_mol, ", E.DEPOSIT_KEY_MISSING),
    ("tmin_k: 300", E.DEPOSIT_VALUE_INVALID),
])
def test_a_rate_fit_missing_a_key_or_with_a_bad_value_is_refused(edit, code):
    text = FIT.replace(edit, "tmin_k: 3000" if edit.startswith("tmin") else "")
    _refused(code, text)


def test_a_rate_fit_with_a_non_positive_temperature_or_a_text_number_is_refused():
    _refused(E.DEPOSIT_VALUE_INVALID, FIT.replace("t0_k: 1,", "t0_k: 0,"))
    _refused(E.DEPOSIT_VALUE_INVALID, FIT.replace("a: 1.0e-10", 'a: "1.0e-10"'))
    _refused(E.DEPOSIT_VALUE_INVALID, FIT.replace("n: 0.1", "n: true"))
    _refused(E.DEPOSIT_KEY_UNKNOWN, FIT.replace("tmax_k", "tmax"))


def test_inputs_must_name_mapped_species():
    _refused(E.DEPOSIT_VALUE_INVALID, "inputs: {X: x.gjf}\n")


@pytest.mark.parametrize("text, code", [
    ("mess_input: [a\n", E.DEPOSIT_SYNTAX),
    ("- a\n- b\n", E.DEPOSIT_SYNTAX),
    ("just text\n", E.DEPOSIT_SYNTAX),
    ("", E.DEPOSIT_SYNTAX),
    (MINIMAL + "mess_input: b.inp\n", E.DEPOSIT_SYNTAX),
    (MINIMAL + "species: {}\n", E.DEPOSIT_SYNTAX),
    (MINIMAL.replace("W1: {", "W1: {smiles: X, "), E.DEPOSIT_SYNTAX),
    (MINIMAL.replace("a.inp", "5"), E.DEPOSIT_VALUE_INVALID),
    (MINIMAL.replace("a.inp", "''"), E.DEPOSIT_VALUE_INVALID),
    (MINIMAL.replace('"C"', '"C H"'), E.DEPOSIT_VALUE_INVALID),
    (MINIMAL.replace('"C"', "5"), E.DEPOSIT_VALUE_INVALID),
])
def test_a_map_that_is_not_the_shape_is_refused(text, code):
    _refused(code, text=text)


def test_a_duplicate_key_names_the_line():
    error = _refused(E.DEPOSIT_SYNTAX, text=MINIMAL + "mess_output: b.out\n")
    assert error.line == 6 and "twice" in error.detail


def test_a_yaml_error_names_the_line():
    error = _refused(E.DEPOSIT_SYNTAX, text="a: 1\nb: [\n")
    assert error.line is not None


def test_a_yaml_tag_is_not_executed():
    error = _refused(E.DEPOSIT_SYNTAX, text="mess_input: !!python/object/apply:os.system [echo hi]\n")
    assert "YAML" in error.detail or "tag" in error.detail
