"""The package version, the version in ``pyproject.toml`` and the changelog agree."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import tckdb_mess

ROOT = Path(__file__).resolve().parents[1]


def test_version_matches_pyproject_and_changelog():
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert tckdb_mess.__version__ == declared
    assert re.search(rf"^## {re.escape(declared)}\b", (ROOT / "CHANGELOG.md").read_text(), re.M)


def test_the_core_dependency_is_the_core_minor_line():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    core = tomllib.loads((ROOT.parents[1] / "tckdb_core" / "pyproject.toml").read_text())["project"]["version"]
    major, minor = core.split(".")[:2]
    spec = next(d for d in project["dependencies"] if d.startswith("tckdb-adapters-core"))
    assert spec.replace(" ", "").startswith(f"tckdb-adapters-core>={core},<{major}.{int(minor) + 1}"), spec


def test_importing_the_package_loads_no_rdkit():
    """Checked in a fresh interpreter: in a root run other suites have imported RDKit already."""
    code = (
        "import sys, tckdb_mess\n"
        "bad = sorted(n for n in sys.modules if n == 'rdkit' or n.startswith('rdkit.'))\n"
        "print(bad)\n"
        "sys.exit(1 if bad else 0)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stdout + done.stderr
