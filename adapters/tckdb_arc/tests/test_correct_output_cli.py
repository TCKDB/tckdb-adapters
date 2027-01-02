"""``tckdb-arc-correct-output``: the input geometries of a finished run, from the input files of its jobs."""

import datetime
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml

from tckdb_arc.correct_output_cli import (
    GeometryError,
    largest_move,
    main,
    read_first_log_geometry,
    read_input_geometry,
)

LOGS = Path(__file__).parent / "fixtures" / "input_geometries"
COMMIT = "a" * 40
COARSE, FINE = "calcs/Species/S/opt_a1/", "calcs/Species/S/opt_a2/"

GAUSSIAN = """C 1.29196 0.15815 0.32048
C -0.03888 -0.17543 0.89495
C -1.26223 0.4704 0.34837
H 1.40933 1.23955 0.20511
H 2.08594 -0.19904 0.98301
H 1.41699 -0.31973 -0.65526
H -0.13934 -1.0534 1.52399
H -1.51965 0.03926 -0.62319
H -2.10442 0.31322 1.02877
H -1.11812 1.54853 0.23272"""
ORCA = """C 0.000000 0.000000 0.000000
O 1.202900 0.000000 0.000000
H -0.587148 0.939049 0.000000
H -0.587148 -0.939049 -0.000000"""
QCHEM = """N 0.70463401 -0.08446824 -0.03650418
N -0.70463401 0.08446824 -0.03650418
H 1.13316987 0.79251582 -0.29922721
H 1.06859957 -0.36850038 0.86656756
H -1.06859957 0.36850038 0.86656756
H -1.13316987 -0.79251582 -0.29922721"""
JOBS = {
    "gaussian": ("input.gjf", "%mem=1gb\n\n#P opt hf/sto-3g\n\nS\n\n-1 2\n{}\n\n", "input.log", GAUSSIAN),
    "orca": ("input.in", "!hf sto-3g opt\n* xyz 0 1\n{}\n*\n", "input.log", ORCA),
    "qchem": ("input.in", "$molecule\n0 1\n{}\n$end\n$rem\n   JOBTYPE opt\n$end\n", "output.out", QCHEM),
}


def _coords(text):
    return np.array([[float(x) for x in line.split()[1:]] for line in text.splitlines()])


def _shifted(text, atom=-1, by=0.1):
    """The geometry with one atom moved along x."""
    lines = text.splitlines()
    symbol, x, *rest = lines[atom].split()
    lines[atom] = " ".join([symbol, f"{float(x) + by}", *rest])
    return "\n".join(lines)


def _run(tmp_path, ess="gaussian", start=None, **fields):
    """A labelled run whose species S has a coarse opt, whose log the program printed, and a fine opt without a log."""
    deck, template, log, geometry = JOBS[ess]
    run = tmp_path / "run"
    coarse_output = _shifted(geometry)
    for folder, text in ((COARSE, start or geometry), (FINE, coarse_output)):
        (run / folder).mkdir(parents=True)
        (run / folder / deck).write_text(template.format(text))
    shutil.copy(LOGS / f"{ess}_{log}", run / COARSE / log)
    record = {"label": "S", "xyz": coarse_output, "coarse_opt_log": f"{COARSE}{log}", "opt_log": f"{FINE}{log}",
              "coarse_opt_input_xyz": coarse_output, "coarse_opt_output_xyz": coarse_output,
              "opt_input_xyz": coarse_output, "coarse_opt_input_xyz_isotopes": None, **fields}
    (run / "output").mkdir()
    _write(run, {"schema_version": "1.4", "job_arc_releases": {record["opt_log"]: COMMIT}, "species": [record],
                 "transition_states": []})
    return run


def _write(run, document):
    (run / "output" / "output.yml").write_text(yaml.safe_dump(document, sort_keys=False))


def _document(run, name="output"):
    return yaml.safe_load((run / "output" / f"{name}.yml").read_text())


def _corrected(run, *args):
    main([str(run), "--write", *args])
    return _document(run, "output_corrected")["species"][0]


def _unchecked_folder(tmp_path, **files):
    for name, text in files.items():
        (tmp_path / name.replace("_", ".")).write_text(text)
    return tmp_path


@pytest.mark.parametrize("ess", JOBS)
def test_the_coarse_input_is_the_one_in_the_input_file_and_agrees_with_the_log(tmp_path, capsys, ess):
    run = _run(tmp_path, ess)
    geometry = JOBS[ess][3]
    before = _document(run)["species"][0]
    after = _corrected(run)
    np.testing.assert_allclose(_coords(after["coarse_opt_input_xyz"]), _coords(geometry), atol=1e-8)
    assert [line.split()[0] for line in after["coarse_opt_input_xyz"].splitlines()] \
        == [line.split()[0] for line in geometry.splitlines()]
    assert {k: v for k, v in after.items() if k != "coarse_opt_input_xyz"} \
        == {k: v for k, v in before.items() if k != "coarse_opt_input_xyz"}
    out = capsys.readouterr().out
    moved = f"{largest_move(_coords(_shifted(geometry)), _coords(geometry)):.4f}"
    assert f"replace  {moved}" in " ".join(out.split(" ")) and "agrees with the log" in out
    assert "no log to compare with" in out and "1 replace, 0 add, 1 keep, 0 leave out" in out


def test_nothing_is_written_without_write_and_an_existing_file_is_kept(tmp_path, capsys):
    run = _run(tmp_path)
    original = (run / "output" / "output.yml").read_bytes()
    main([str(run)])
    assert "Nothing written" in capsys.readouterr().out
    assert [path.name for path in (run / "output").iterdir()] == ["output.yml"]
    target = run / "output" / "output_corrected.yml"
    target.write_text("mine\n")
    with pytest.raises(SystemExit, match="Not corrected"):
        main([str(run), "--write"])
    assert target.read_text() == "mine\n"
    assert (run / "output" / "output.yml").read_bytes() == original


def test_one_file_holds_the_commits_and_the_geometries(tmp_path):
    run = _run(tmp_path)
    document = _document(run)
    del document["job_arc_releases"]
    _write(run, document)
    start = datetime.datetime(2026, 12, 1, 8)
    log = run / "arc.log"
    log.write_text(f"ARC execution initiated on {start.ctime()}\n\n#   Version: 1.1.0   #\n"
                   f"The current git HEAD for ARC is:\n    {COMMIT}\n    Tue Dec 1 06:35:54 2026 +0200\n\n"
                   "Running local queue job opt_a1 using gaussian for S\n"
                   "Running local queue job opt_a2 using gaussian for S (fine opt)\n"
                   f"ARC execution terminated on {(start + datetime.timedelta(hours=9)).ctime()}\n")
    for path, hours in ((run / COARSE / "submit.sh", 1), (run / FINE / "submit.sh", 2), (log, 9)):
        path.touch()
        stamp = (start + datetime.timedelta(hours=hours)).timestamp()
        os.utime(path, (stamp, stamp))
    record = _corrected(run)
    np.testing.assert_allclose(_coords(record["coarse_opt_input_xyz"]), _coords(GAUSSIAN), atol=1e-8)
    releases = _document(run, "output_corrected")["job_arc_releases"]
    assert set(releases) == {f"{COARSE}input.log", f"{FINE}input.log"}
    assert all(COMMIT in str(release) for release in releases.values())


def test_a_labelled_document_keeps_its_commits_and_an_unlabelled_one_needs_arc_logs(tmp_path, capsys):
    run = _run(tmp_path)
    labelled = run / "output" / "output_arc_commits.yml"
    (run / "output" / "output.yml").rename(labelled)
    main([str(run), "--document", str(labelled), "--write"])
    assert "kept as they are" in capsys.readouterr().out
    written = _document(run, "output_arc_commits_corrected")
    assert written["job_arc_releases"] == {f"{FINE}input.log": COMMIT}
    assert written["species"][0]["coarse_opt_input_xyz"] != written["species"][0]["coarse_opt_output_xyz"]
    document = _document(run, "output_arc_commits")
    document["job_arc_releases"] = None
    _write(run, document)
    with pytest.raises(SystemExit, match="Not corrected: no ARC log"):
        main([str(run), "--write"])


@pytest.mark.parametrize("prefix", ["/home/other/calcs/earlier_run/", "../earlier_run/"])
def test_a_path_of_another_folder_is_resolved_inside_the_run(tmp_path, prefix):
    run = _run(tmp_path, coarse_opt_log=f"{prefix}{COARSE}input.log", opt_log=f"{prefix}{FINE}input.log")
    record = _corrected(run)
    np.testing.assert_allclose(_coords(record["coarse_opt_input_xyz"]), _coords(GAUSSIAN), atol=1e-8)
    assert record["coarse_opt_log"] == f"{prefix}{COARSE}input.log"


def test_no_file_outside_the_run_is_read(tmp_path, capsys):
    run = _run(tmp_path, coarse_opt_log="../outside/input.log")
    shutil.copytree(run / COARSE, tmp_path / "outside")
    assert _corrected(run)["coarse_opt_input_xyz"] is None
    assert "not in the run's calcs folder" in capsys.readouterr().out


@pytest.mark.parametrize("start, reason", [
    (_shifted(GAUSSIAN, by=0.01), "A from the first geometry in the log"),
    ("\n".join(GAUSSIAN.splitlines()[::-1]), "the elements in input.gjf are not those of the record, in order"),
    ("C\nH 1 1.1", "holds no plain list of atoms"),
])
def test_a_geometry_that_fails_a_check_is_left_out(tmp_path, capsys, start, reason):
    record = _corrected(_run(tmp_path, start=start, coarse_opt_input_xyz_isotopes=[12] * 10))
    assert record["coarse_opt_input_xyz"] is None
    assert record["coarse_opt_input_xyz_isotopes"] is None
    assert record["opt_input_xyz"] is not None
    assert reason in capsys.readouterr().out


def test_a_missing_input_file_or_log_leaves_the_geometry_out(tmp_path, capsys):
    run = _run(tmp_path, opt_log=None)
    (run / COARSE / "input.gjf").unlink()
    record = _corrected(run)
    assert record["coarse_opt_input_xyz"] is None and record["opt_input_xyz"] is None
    out = capsys.readouterr().out
    assert "no input file in the job folder" in out and "names no log of this job" in out


def test_a_mirror_image_is_not_the_same_geometry():
    coords = _coords(GAUSSIAN)
    turned = coords @ np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]) + 3.0
    assert largest_move(coords, turned) < 1e-10
    assert largest_move(coords, coords * [1, 1, -1]) > 0.1


@pytest.mark.parametrize("files", [
    {"input_in": f"memory,1,g;\n\ngeometry={{angstrom;\n{ORCA}}}\n\nbasis=cc-pvtz\n"},
    {"input_in": "coordinates coords.xyz\nrun minimize\n", "coords_xyz": f"4\nS\n{ORCA}\n"},
    {"input_yml": yaml.safe_dump({"xyz": ORCA})},
    {"input_yml": yaml.safe_dump({"xyz": {"symbols": ["C", "O", "H", "H"], "coords": _coords(ORCA).tolist()}})},
])
def test_the_other_input_files_are_read(tmp_path, files):
    (symbols, coords), _ = read_input_geometry(_unchecked_folder(tmp_path, **files))
    assert symbols == ("C", "O", "H", "H")
    np.testing.assert_allclose(coords, _coords(ORCA))


@pytest.mark.parametrize("files, reason", [
    ({}, "no input file"),
    ({"input_gjf": "x", "input_in": "x"}, "several input files"),
    ({"input_gjf": f"#P opt\n\nS\n\n0 1\n{ORCA}\n\n--Link1--\n"}, "several jobs"),
    ({"input_gjf": f"#P opt units=au\n\nS\n\n0 1\n{ORCA}\n\n"}, "Bohr"),
    ({"input_in": f"! opt bohrs\n* xyz 0 1\n{ORCA}\n*\n"}, "Bohr"),
    ({"input_in": f"* xyz 0 1\n{ORCA}\n"}, "no end of its geometry"),
    ({"input_in": "molecule {\n0 1\nH 0 0 0\n}\n"}, "no Cartesian geometry"),
    ({"input_sh": "xtb coords.xyz --opt\n"}, "no Cartesian geometry"),
    ({"input_in": "coordinates coords.xyz\n"}, "no coords.xyz"),
    ({"input_yml": "xyz: null\n"}, "no Cartesian geometry"),
    ({"input_yml": "xyz: [\n"}, "cannot read input.yml"),
    ({"ZMAT": "S\nC\nO 1 R1\n"}, "no Cartesian geometry"),
])
def test_an_input_file_that_is_not_certain_is_refused(tmp_path, files, reason):
    with pytest.raises(GeometryError, match=reason):
        read_input_geometry(_unchecked_folder(tmp_path, **files))


def test_the_first_geometry_of_a_log_is_read_and_a_log_without_one_gives_none(tmp_path):
    symbols, coords = read_first_log_geometry(LOGS / "orca_input.log")
    assert symbols == ("C", "O", "H", "H")
    assert coords[1, 0] == 1.2029
    empty = tmp_path / "input.log"
    empty.write_text("no geometry\n")
    assert read_first_log_geometry(empty) is None
