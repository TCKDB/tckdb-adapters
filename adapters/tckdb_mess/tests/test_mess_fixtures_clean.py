"""Every fixture is free of path-like, host-like and person-like strings (the repository is public).

The patterns are generic: they know what a path, a scheduler job id, a Gaussian link-0 header or a node name
looks like, not any real name. A maintainer who wants the scan to also refuse specific names (a user name, a
cluster) sets ``TCKDB_FIXTURE_DENYLIST`` to a comma-separated list in their own shell. CI does not set it, and no real
value is ever committed.
"""

import os
import re
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FILES = sorted(p for p in FIXTURES.rglob("*") if p.is_file())
#: Files that are about the fixtures, not fixtures: the provenance note and the licence of the upstream example.
PROVENANCE = {FIXTURES / "mess_examples" / "README.md", FIXTURES / "mess_examples" / "LICENSE"}
DATA_FILES = [p for p in FILES if p not in PROVENANCE]

# Each pattern is paired with a synthetic sample it must catch (``test_each_pattern_catches_its_sample``).
# A relative path such as ``scratch/node`` is a keyword value of the program, not a location, and is allowed.
FORBIDDEN = {
    "an absolute path": (
        re.compile(r"(?<![\w.:/-])/(?:home|users?|lustre|storage|scratch\w*|tmp|usr|opt|mnt|var|etc|net|nfs|data|work|"
                   r"srv|root|projects?|export|vol\w*)\b", re.I),
        "/home/someone/run",
    ),
    "a home shorthand": (re.compile(r"(?:^|\s)~/"), "cd ~/code"),
    "a windows path": (re.compile(r"\b[A-Za-z]:\\"), "C:\\Users\\someone"),
    "a Gaussian link-0 header": (re.compile(r"\bGINC-\w+", re.I), "GINC-NODE42"),
    "a host line": (re.compile(r"\bhost(?:name)?\s*=", re.I), "host = example-head"),
    "a node-style name": (re.compile(r"\b(?:[a-z]{1,3}|node|compute|gpu|login)\d{2,4}\b", re.I), "node42"),
    "a host-like suffix": (re.compile(r"\.(?:local|lan|edu|ac\.[a-z]{2})\b|-(?:master|head|login)\b", re.I),
                           "example-head"),
    "an e-mail address": (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "name@example.org"),
    "a url": (re.compile(r"\b(?:https?|ftp|ssh)://", re.I), "ssh://host/x"),
    "a scheduler job id": (re.compile(r"\b\d{5,}\.[a-z][\w-]*", re.I), "123456.example-head"),
}

#: Where a pattern does not apply: ``divsur.inp`` names its coordinates ``r11``, ``r12``, ... which look like node names.
NOT_IN = {"a node-style name": {"divsur.inp"}}


def _denylist() -> list[re.Pattern]:
    """Names a maintainer asks this machine's run to refuse; empty in CI."""
    names = [n.strip() for n in os.environ.get("TCKDB_FIXTURE_DENYLIST", "").split(",") if n.strip()]
    return [re.compile(rf"\b{re.escape(n)}\b", re.I) for n in names]


def test_the_fixtures_are_there():
    assert len(DATA_FILES) >= 20
    assert {p.suffix for p in DATA_FILES} == {".inp", ".out", ".flux", ".dat"}
    assert PROVENANCE <= set(FILES)
    assert {p.name for p in FILES} - {p.name for p in DATA_FILES} == {"README.md", "LICENSE"}


@pytest.mark.parametrize("path", DATA_FILES, ids=lambda p: str(p.relative_to(FIXTURES)))
def test_a_fixture_carries_no_path_host_or_person(path):
    text = path.read_text(encoding="utf-8")
    hits = [(what, match.group()) for what, (pattern, _) in FORBIDDEN.items() if path.name not in NOT_IN.get(what, ())
            for match in pattern.finditer(text)]
    hits += [("a denylisted name", match.group()) for pattern in _denylist() for match in pattern.finditer(text)]
    assert not hits, f"{path.relative_to(FIXTURES)}: {hits[:5]}"


@pytest.mark.parametrize("what", FORBIDDEN)
def test_each_pattern_catches_its_sample(what):
    pattern, sample = FORBIDDEN[what]
    assert pattern.search(sample), (what, sample)


def test_relative_paths_and_chemistry_are_not_flagged():
    allowed = ["work_dir        scratch/node", "File ch3_h_rotd.flux", "Frequencies[1/cm] 9", "UB3LYP/6-31G(d)",
               "ZeroEnergy[kcal/mol] -103.195", "1.25e-10  3.88e-61  1e+03", "Geometry[angstrom] 5", "W1 -> P1 B1/0"]
    for line in allowed:
        assert not [what for what, (pattern, _) in FORBIDDEN.items() if pattern.search(line)], line


def test_the_denylist_comes_from_the_environment_only(monkeypatch):
    monkeypatch.delenv("TCKDB_FIXTURE_DENYLIST", raising=False)
    assert _denylist() == []
    monkeypatch.setenv("TCKDB_FIXTURE_DENYLIST", "alpha, beta")
    assert [bool(p.search("an Alpha here")) for p in _denylist()] == [True, False]
