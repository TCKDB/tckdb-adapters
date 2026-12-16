"""Every Gaussian fixture is free of path-like, host-like, user-like and process-like strings (the repository is public).

The patterns are generic: they know what a path, a scheduler job id, a Gaussian link-0 header or a node name looks
like, not any real name. A maintainer who wants the scan to also refuse specific names (a user name, a cluster) sets
``TCKDB_FIXTURE_DENYLIST`` to a comma-separated list in their own shell. CI does not set it, and no real value is
ever committed.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gaussian"
FILES = sorted(p for p in FIXTURES.rglob("*") if p.is_file())

# Each pattern is paired with a synthetic sample it must catch (``test_each_pattern_catches_its_sample``).
_NODE = r"(?:[a-z]{1,3}|node|compute|gpu|login)\d{2,4}"
FORBIDDEN = {
    "an absolute path": (
        re.compile(r"(?<![\w.:/-])/(?:home|users?|lustre|storage|scratch\w*|tmp|gtmp|usr|opt|mnt|var|etc|net|nfs|data|"
                   r"work|srv|root|projects?|export|vol\w*)\b", re.I),
        "/home/someone/run",
    ),
    "a home shorthand": (re.compile(r"(?:^|\s)~/"), "cd ~/code"),
    "a windows path": (re.compile(r"\b[A-Za-z]:\\"), "C:\\Users\\someone"),
    "a Gaussian link-0 header": (re.compile(r"\bGINC-\w+", re.I), "GINC-NODE42"),
    "a Gaussian scratch file": (re.compile(r"\bGau-\d+"), "Gau-2505021.inp"),
    "a process id": (re.compile(r"\bPID=\s*\d+"), "PID=   2505034."),
    "a host line": (re.compile(r"\bhost(?:name)?\s*=", re.I), "host = example-head"),
    "a node-style name": (re.compile(rf"(?:\bhost(?:name)?\s*=\s*|@|GINC-){_NODE}\b|\b{_NODE}(?=\.[a-z][\w-]*\.[a-z]{{2,}})",
                                    re.I), "ran on node42.example.org"),
    "a host-like suffix": (re.compile(r"\.(?:local|lan|edu|ac\.[a-z]{2})\b", re.I), "build.example.edu"),
    "a head-node name": (re.compile(r"(?:\bhost(?:name)?\s*=\s*|@|\d\.)[\w.-]*-(?:master|head|login)\b", re.I),
                         "host = example-head"),
    "an e-mail address": (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "name@example.org"),
    "a url": (re.compile(r"\b(?:https?|ftp|ssh)://", re.I), "ssh://host/x"),
    "a scheduler job id": (re.compile(r"\b\d{5,}\.[a-z][\w-]*", re.I), "123456.example-head"),
    # The archive entry of a job names the user in capitals as ``NAME.X`` between backslashes.
    "an archive user field": (re.compile(r"\\[A-Z][A-Z0-9_]*\.[A-Z]\\"), "\\SOMEONE.P\\"),
}


def _denylist() -> list[re.Pattern]:
    """Names a maintainer asks this machine's run to refuse; empty in CI."""
    names = [n.strip() for n in os.environ.get("TCKDB_FIXTURE_DENYLIST", "").split(",") if n.strip()]
    return [re.compile(rf"\b{re.escape(n)}\b", re.I) for n in names]


def test_the_fixtures_are_there():
    assert {p.suffix for p in FILES} == {".log"}
    assert len(FILES) >= 6


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_a_fixture_carries_no_path_host_user_or_process(path):
    text = path.read_text(encoding="utf-8")
    hits = [(what, match.group()) for what, (pattern, _) in FORBIDDEN.items() for match in pattern.finditer(text)]
    hits += [("a denylisted name", match.group()) for pattern in _denylist() for match in pattern.finditer(text)]
    assert not hits, f"{path.name}: {hits[:5]}"


@pytest.mark.parametrize("what", FORBIDDEN)
def test_each_pattern_catches_its_sample(what):
    pattern, sample = FORBIDDEN[what]
    assert pattern.search(sample), (what, sample)


def test_placeholders_and_chemistry_are_not_flagged():
    allowed = [
        " Entering Gaussian System, Link 0=<path>/g16",
        ' <path>/l1.exe "<path>/Gau-<pid>.inp" -scrdir="<path>/"',
        " Entering Link 1 = <path>/l1.exe PID=   <pid>.",
        " 1\\1\\GINC-<host>\\Freq\\UB3LYP\\6-31G(d)\\C1H4\\<user>\\15-Dec-2026\\0\\\\#p ub3",
        " SCF Done:  E(UB3LYP) =  -40.5183833138     A.U. after    1 cycles",
        " Frequencies --   1373.2487              1373.2487              1373.2487",
        " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.",
    ]
    for line in allowed:
        assert not [what for what, (pattern, _) in FORBIDDEN.items() if pattern.search(line)], line


def test_the_denylist_comes_from_the_environment_only(monkeypatch):
    monkeypatch.delenv("TCKDB_FIXTURE_DENYLIST", raising=False)
    assert _denylist() == []
    monkeypatch.setenv("TCKDB_FIXTURE_DENYLIST", "alpha, beta")
    assert [bool(p.search("an Alpha here")) for p in _denylist()] == [True, False]
