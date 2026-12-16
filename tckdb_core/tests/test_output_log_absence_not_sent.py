"""Guard: no package of this repository states ``output_log_absence``.

TCKDB 0.220 adds the optional calculation field ``output_log_absence`` (``not_produced``: the program wrote no native
output log) and refuses it beside an ``output_log`` artifact (422 ``calculation_output_log_contradiction``). Whether an
adapter should state it, for the jobs of a program that writes no log, is the repository owner's decision and has not been
made. Until it is, no source of a package names the field, so no payload carries it and nothing built here can raise that
refusal. A package that starts to state it removes its path from this check in the same change, with the decision.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: A package directory is one with an ``__init__.py``: the glob also matches the ``*.egg-info`` directories of an
#: editable install, which are not source and are absent from a clean checkout.
PACKAGE_DIRS = [ROOT / "tckdb_core" / "tckdb_core",
                *(path for path in sorted((ROOT / "adapters").glob("tckdb_*/tckdb_*")) if (path / "__init__.py").is_file())]
EXPECTED = ["tckdb_core", "tckdb_arc", "tckdb_chemkin", "tckdb_mess", "tckdb_qcschema"]


def test_the_package_directories_are_found():
    """Exactly the five source packages, on a clean checkout as well as after an editable install. A new package
    is added to ``EXPECTED`` (and so to the check below) in the change that adds it."""
    assert sorted(path.name for path in PACKAGE_DIRS) == sorted(EXPECTED), PACKAGE_DIRS


def test_no_package_source_names_output_log_absence():
    named = [str(path.relative_to(ROOT)) for directory in PACKAGE_DIRS for path in sorted(directory.rglob("*.py"))
             if "output_log_absence" in path.read_text(encoding="utf-8")]
    assert named == []
