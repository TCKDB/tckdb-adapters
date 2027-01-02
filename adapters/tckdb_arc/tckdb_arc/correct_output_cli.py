"""Command line that corrects the output document of a finished ARC run from the files in its folder.

Usage::

    tckdb-arc-correct-output /path/to/run [--source /path/to/earlier/run ...] [--document PATH] [--write]

It makes two corrections and can write both into one new document:

* the ARC commit of each job, as ``tckdb-arc-label-commits`` finds it;
* ``coarse_opt_input_xyz`` and ``opt_input_xyz``. ARC used to state the *output* of the coarse optimization as its
  input. Here each is the geometry in the input file of that job, found by the folder of ``coarse_opt_log``, and of
  ``opt_log`` (``composite_log`` when there is none). A geometry that cannot be read, or fails a check, is set to null:
  it is never taken from another job.

A geometry is accepted when its elements are those of the record in order, and when it agrees with the first geometry
the job's log prints (Gaussian, ORCA and Q-Chem). Input files of Gaussian, ORCA, Q-Chem, Molpro and TeraChem and the
YAML inputs of ASE, PySCF, TorchANI, Open Babel and Mockter are read. CFOUR, xTB and Psi4 jobs are left out.

Nothing is written, unless ``--write`` is given: then ``<name>_corrected.yml`` is written beside the document. No
existing file is replaced.
"""

import argparse
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from tckdb_arc._vendor import read_yaml_file
from tckdb_arc.label_commits_cli import (
    LabelError,
    _records,
    _run_relative,
    label_document,
    print_labels,
    read_document,
    write_document,
)
from tckdb_core.xyz import SYMBOL_BY_NUMBER, xyz_to_str

#: The input files ARC writes (``input_filenames`` of its settings).
DECKS = ("input.gjf", "input.in", "input.yml", "input.sh", "ZMAT")
#: How far an atom of an input file may be from the log's first geometry. Programs print it rounded, in another frame,
#: and some move the atoms slightly to make the geometry symmetric.
LOG_TOLERANCE = 1e-3
#: How far two geometries may differ as written and still be the same one, rounded.
SAME = 1e-6

_ATOM = re.compile(r"^\s*([A-Za-z]{1,2})(?:\(iso=\d+\))?((?:\s+[-+]?\d+(?:\.\d*)?(?:[eEdD][-+]?\d+)?){3})\s*$", re.IGNORECASE)
_TWO_INTEGERS = re.compile(r"^\s*-?\d+\s+\d+\s*$")
_OTHER_UNIT = re.compile(r"\bbohrs?\b|units\s*=?\s*\(?\s*au\b")
#: The header of the first geometry a log prints, the lines from it to the first atom, and the columns of the element
#: and of x.
_LOG_TABLES = (
    (re.compile(r"^\s*(?:Input|Standard) orientation:\s*$"), 5, 1, 3),
    (re.compile(r"^\s*CARTESIAN COORDINATES \(ANGSTROEM\)\s*$"), 2, 0, 1),
    (re.compile(r"^\s*Standard Nuclear Orientation \(Angstroms\)\s*$"), 3, 1, 2),
)

Geometry = tuple[tuple[str, ...], np.ndarray]


class GeometryError(Exception):
    """The input geometry of a job cannot be read or fails a check."""


@dataclass(frozen=True)
class Correction:
    """What was done with one field of one record: ``keep``, ``replace``, ``add`` or ``leave out``."""

    label: str
    field: str
    action: str
    moved: float | None
    detail: str


def _atoms(lines: list[str], where: str) -> Geometry:
    """The geometry of atom lines, every one of which must be one."""
    found = [_ATOM.match(line) for line in lines]
    if not found or None in found:
        raise GeometryError(f"{where} holds no plain list of atoms")
    return (tuple(match.group(1).capitalize() for match in found),
            np.array([[float(x.lower().replace("d", "e")) for x in match.group(2).split()] for match in found]))


def _between(lines: list[str], first: int, is_end: Any, where: str) -> list[str]:
    """The lines from ``first`` to the one that ends the geometry."""
    for i in range(first, len(lines)):
        if is_end(lines[i]):
            return lines[first:i]
    raise GeometryError(f"{where} has no end of its geometry")


def read_input_geometry(folder: Path) -> tuple[Geometry, str]:
    """The geometry in the input file of a job folder, in Angstrom, and the name of the file.

    Raises ``GeometryError`` with the reason when there is none, or when it is not certain.
    """
    if not folder.is_dir():
        raise GeometryError("no folder of this job in the run")
    decks = [name for name in DECKS if (folder / name).is_file()]
    if len(decks) != 1:
        raise GeometryError(f"several input files in the job folder: {', '.join(decks)}" if decks
                            else "no input file in the job folder")
    name = decks[0]
    path = folder / name
    if name.endswith(".yml"):
        return _yaml_geometry(path), name
    text = path.read_text(errors="replace")
    lines, lower = text.splitlines(), text.lower()
    if "--link1--" in lower or "$new_job" in lower or lower.count("$molecule") > 1:
        raise GeometryError(f"{name} holds several jobs")
    if _OTHER_UNIT.search(lower):
        raise GeometryError(f"{name} may state its geometry in Bohr")
    if name.endswith(".gjf"):
        start = next((i for i, line in enumerate(lines) if _TWO_INTEGERS.match(line)), None)
        if start is not None:
            return _atoms(_between(lines, start + 1, lambda line: not line.strip(), name), name), name
    for i, line in enumerate(lines if name == "input.in" else []):
        squeezed = line.lower().replace(" ", "")
        if squeezed.startswith("*xyz"):
            return _atoms(_between(lines, i + 1, lambda end: end.strip() == "*", name), name), name
        if squeezed.startswith("$molecule"):
            return _atoms(_between(lines, i + 2, lambda end: end.strip().lower() == "$end", name), name), name
        if squeezed.startswith("geometry={angstrom"):
            block = "\n".join(lines[i + 1:]).partition("}")
            if not block[1]:
                raise GeometryError(f"{name} has no end of its geometry")
            return _atoms([atom for atom in block[0].splitlines() if atom.strip()], name), name
        if squeezed.startswith("coordinatescoords.xyz"):
            return _coords_file(folder / "coords.xyz"), "coords.xyz"
    raise GeometryError(f"{name} holds no Cartesian geometry this command reads")


def _coords_file(path: Path) -> Geometry:
    """The geometry of an XYZ file of one structure."""
    if not path.is_file():
        raise GeometryError(f"no {path.name} in the job folder")
    lines = path.read_text(errors="replace").rstrip().splitlines()
    if not lines or not lines[0].strip().isdigit() or len(lines) != int(lines[0]) + 2:
        raise GeometryError(f"{path.name} is not an XYZ file of one structure")
    return _atoms(lines[2:], path.name)


def _yaml_geometry(path: Path) -> Geometry:
    """The geometry under ``xyz`` of a YAML input: an ARC xyz dictionary or text."""
    try:
        content = read_yaml_file(str(path))
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise GeometryError(f"cannot read {path.name}: {type(e).__name__}") from e
    xyz = content.get("xyz") if isinstance(content, Mapping) else None
    if isinstance(xyz, Mapping) and xyz.get("symbols") and xyz.get("coords"):
        coords = np.array(xyz["coords"], dtype=float)
        if coords.shape == (len(xyz["symbols"]), 3):
            return tuple(xyz["symbols"]), coords
    if isinstance(xyz, str):
        return _text_geometry(xyz, path.name)
    raise GeometryError(f"{path.name} holds no Cartesian geometry this command reads")


def _text_geometry(text: str, where: str) -> Geometry:
    """The geometry of atom lines, with or without the two header lines of an XYZ file."""
    lines = text.strip().splitlines()
    return _atoms(lines[2:] if lines and lines[0].strip().isdigit() else lines, where)


def read_first_log_geometry(log: Path) -> Geometry | None:
    """The first geometry a Gaussian, ORCA or Q-Chem log prints, or ``None``."""
    with open(log, errors="replace") as f:
        for line in f:
            table = next((table for table in _LOG_TABLES if table[0].match(line)), None)
            if table is None:
                continue
            _, skip, element, x = table
            symbols, coords = [], []
            for i, row in enumerate(f, start=1):
                if i < skip:
                    continue
                cells = row.split()
                try:
                    coords.append([float(cell) for cell in cells[x:x + 3]])
                    symbol = cells[element]
                    symbols.append(SYMBOL_BY_NUMBER[int(symbol)] if symbol.isdigit() else symbol)
                except (ValueError, IndexError, KeyError):
                    break
                if len(coords[-1]) != 3:
                    return None
            coords = coords[:len(symbols)]
            return (tuple(symbols), np.array(coords)) if symbols else None
    return None


def largest_move(first: np.ndarray, second: np.ndarray) -> float:
    """The largest distance between an atom of two geometries, in Angstrom, after the best rotation and translation.

    A mirror image is not turned into its original.
    """
    a, b = first - first.mean(axis=0), second - second.mean(axis=0)
    u, _, vt = np.linalg.svd(a.T @ b)
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
    return float(np.linalg.norm(a @ u @ vt - b, axis=1).max())


def _checked_input(run: Path, log: str, expected: tuple[str, ...] | None) -> tuple[Geometry, str]:
    """The input geometry of the job behind ``log`` once it passed the checks, and what was compared."""
    path = run / _run_relative(log, run)
    if not path.resolve().is_relative_to((run / "calcs").resolve()):
        raise GeometryError("the log is not in the run's calcs folder")
    geometry, name = read_input_geometry(path.parent)
    if expected is not None and geometry[0] != expected:
        raise GeometryError(f"the elements in {name} are not those of the record, in order")
    if not path.is_file():
        return geometry, f"{name}; no log to compare with"
    printed = read_first_log_geometry(path)
    if printed is None:
        return geometry, f"{name}; the log prints no geometry this command reads"
    if printed[0] != geometry[0]:
        raise GeometryError(f"the elements in {name} are not those of the first geometry in the log")
    off = largest_move(geometry[1], printed[1])
    if off > LOG_TOLERANCE:
        raise GeometryError(f"{name} is {off:.4f} A from the first geometry in the log")
    return geometry, f"{name}; agrees with the log"


def _stated(text: Any) -> Geometry | None:
    try:
        return _text_geometry(text, "the document") if isinstance(text, str) and text.strip() else None
    except GeometryError:
        return None


def correct_geometries(document: dict[str, Any], run: Path) -> list[Correction]:
    """Set the input geometries of the optimizations in ``document`` to those of the jobs' input files."""
    corrections = []
    for record in _records(document):
        reference = _stated(record.get("xyz")) or _stated(record.get("coarse_opt_output_xyz"))
        expected = reference[0] if reference else None
        jobs = [("opt_input_xyz", record.get("opt_log") or record.get("composite_log"))]
        if record.get("coarse_opt_log") and record.get("coarse_opt_output_xyz"):
            jobs.insert(0, ("coarse_opt_input_xyz", record["coarse_opt_log"]))
        for field, log in jobs:
            old, label = record.get(field), str(record.get("label"))
            before = _stated(old)
            try:
                if not log:
                    raise GeometryError("the document names no log of this job")
                geometry, detail = _checked_input(run, str(log), expected)
            except (GeometryError, OSError) as e:
                if old is not None or log:
                    corrections.append(Correction(label, field, "leave out", None, str(e)))
                record[field] = None
                if f"{field}_isotopes" in record:
                    record[f"{field}_isotopes"] = None
                continue
            symbols, coords = geometry
            comparable = before is not None and before[0] == symbols
            moved = largest_move(before[1], coords) if comparable else None
            if comparable and np.abs(before[1] - coords).max() <= SAME:
                corrections.append(Correction(label, field, "keep", moved, detail))
                continue
            record[field] = xyz_to_str({"symbols": symbols, "coords": tuple(map(tuple, coords.tolist()))})
            corrections.append(Correction(label, field, "add" if old is None else "replace", moved, detail))
    return corrections


def _table(corrections: list[Correction]) -> str:
    rows = [("label", "field", "action", "moved (A)", "read from / why left out")]
    rows += [(c.label, c.field, c.action, "-" if c.moved is None else f"{c.moved:.4f}", c.detail) for c in corrections]
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    return "\n".join("  ".join([*(cell.ljust(width) for cell, width in zip(row, widths)), row[4]]) for row in rows)


def main(argv: list[str] | None = None) -> None:
    """Parse the command line, print both tables and, with ``--write``, write the corrected copy."""
    parser = argparse.ArgumentParser(
        prog="tckdb-arc-correct-output",
        description="Correct the output document of a finished ARC run from the files in its folder: the ARC commit of "
                    "each job, and the input geometries of the optimizations. Prints what changes; --write also writes "
                    "a corrected copy of the document. Set TZ when ARC ran in another time zone.")
    parser.add_argument("run_folder", type=Path, help="The run folder, holding output/output.yml, arc.log and calcs/.")
    parser.add_argument("--source", type=Path, action="append", default=[], metavar="DIR",
                        help="An earlier run folder this one was copied from, whose logs are used too (repeatable).")
    parser.add_argument("--document", type=Path, default=None, metavar="PATH",
                        help="The document to correct instead of <run_folder>/output/output.yml, for example "
                             "output_arc_commits.yml. Releases it states are kept.")
    parser.add_argument("--write", action="store_true",
                        help="Write <name>_corrected.yml beside the document. An existing file is not replaced.")
    args = parser.parse_args(argv)
    try:
        path, document = read_document(args.run_folder, args.source, args.document)
        try:
            print_labels(label_document(document, args.run_folder, args.source))
        except LabelError as e:
            if not document.get("job_arc_releases"):
                raise
            print(f"The ARC commits in the document are kept as they are: {e}")
        corrections = correct_geometries(document, args.run_folder)
        print(f"\n{_table(corrections)}\n")
        counts = {action: sum(c.action == action for c in corrections)
                  for action in ("replace", "add", "keep", "leave out")}
        print("Input geometries: " + ", ".join(f"{count} {action}" for action, count in counts.items()) + ".")
        if args.write:
            target = path.with_name(f"{path.stem}_corrected.yml")
            write_document(document, target)
            print(f"Wrote {target}")
        else:
            print("Nothing written (use --write).")
    except (LabelError, OSError, yaml.YAMLError) as e:
        sys.exit(f"Not corrected: {e}")


if __name__ == "__main__":
    main()
