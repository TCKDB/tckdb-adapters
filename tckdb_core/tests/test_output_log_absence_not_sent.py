"""Guard: no package of this repository states ``output_log_absence``.

TCKDB 0.220 adds the optional calculation field ``output_log_absence`` (``not_produced``: the program wrote no native
output log) and refuses it beside an ``output_log`` artifact (422 ``calculation_output_log_contradiction``). Whether an
adapter should state it, for the jobs of a program that writes no log, is the repository owner's decision and has not been
made. Until it is, no source of a package names the field, so no payload carries it and nothing built here can raise that
refusal. A package that starts to state it removes its path from this check in the same change, with the decision.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIRS = [ROOT / "tckdb_core" / "tckdb_core", *sorted((ROOT / "adapters").glob("tckdb_*/tckdb_*"))]


def test_the_package_directories_are_found():
    assert len(PACKAGE_DIRS) >= 6 and all(path.is_dir() for path in PACKAGE_DIRS), PACKAGE_DIRS


def test_no_package_source_names_output_log_absence():
    named = [str(path.relative_to(ROOT)) for directory in PACKAGE_DIRS for path in sorted(directory.rglob("*.py"))
             if "output_log_absence" in path.read_text(encoding="utf-8")]
    assert named == []
