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
_NODE = r"(?:[a-z]{1,3}|node|compute|gpu|login)\d{2,4}"
FORBIDDEN = {
    "an absolute path": (
        re.compile(r"(?<![\w.:/-])/(?:home|users?|lustre|storage|scratch\w*|tmp|usr|opt|mnt|var|etc|net|nfs|data|work|"
                   r"srv|root|projects?|export|vol\w*)\b", re.I),
        "/home/someone/run",
    ),
    "a home shorthand": (re.compile(r"(?:^|\s)~/"), "cd ~/code"),
    "a windows path": (re.compile(r"\b[A-Za-z]:\\"), "C:\\Users\\someone"),
    "a Gaussian link-0 header": (re.compile(r"\bGINC-\w+", re.I), "GINC-NODE42"),
    "a Gaussian scratch file": (re.compile(r"\bGau-\d+"), "Gau-1234567.inp"),
    "a process id": (re.compile(r"\bPID=\s*\d+"), "PID=   7654321."),
    # The archive entry of a Gaussian job names the user in capitals as ``NAME.X`` between backslashes.
    "an archive user field": (re.compile(r"\\[A-Z][A-Z0-9_]*\.[A-Z]\\"), "\\SOMEONE.P\\"),
    "a host line": (re.compile(r"\bhost(?:name)?\s*=", re.I), "host = example-head"),
    # A node-style name is a letters-and-digits label such as ``node42``, and only where a host is named: after
    # ``host =``, ``@`` or ``GINC-``, or as the first label of a dotted host name. Species and barrier labels
    # (``W10``, ``P12``, ``B12``, ``TS101``) and coordinates (``r11``) are not host names.
    "a node-style name": (re.compile(rf"(?:\bhost(?:name)?\s*=\s*|@|GINC-){_NODE}\b|\b{_NODE}(?=\.[a-z][\w-]*\.[a-z]{{2,}})",
                                    re.I), "ran on node42.example.org"),
    "a host-like suffix": (re.compile(r"\.(?:local|lan|edu|ac\.[a-z]{2})\b", re.I), "build.example.edu"),
    "a head-node name": (re.compile(r"(?:\bhost(?:name)?\s*=\s*|@|\d\.)[\w.-]*-(?:master|head|login)\b", re.I),
                         "host = example-head"),
    "an e-mail address": (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "name@example.org"),
    "a url": (re.compile(r"\b(?:https?|ftp|ssh)://", re.I), "ssh://host/x"),
    "a scheduler job id": (re.compile(r"\b\d{5,}\.[a-z][\w-]*", re.I), "123456.example-head"),
}



def _denylist() -> list[re.Pattern]:
    """Names a maintainer asks this machine's run to refuse; empty in CI."""
    names = [n.strip() for n in os.environ.get("TCKDB_FIXTURE_DENYLIST", "").split(",") if n.strip()]
    return [re.compile(rf"\b{re.escape(n)}\b", re.I) for n in names]


def test_the_fixtures_are_there():
    assert len(DATA_FILES) >= 50
    assert {p.suffix for p in DATA_FILES} == {".inp", ".out", ".flux", ".dat", ".log", ".yml"}
    logs = [p for p in DATA_FILES if p.suffix == ".log"]
    assert len([p for p in logs if p.parent.name.startswith("g16_")]) == 18  # the Gaussian logs
    assert len(logs) == 20  # and the two MESS logs of the PST runs
    assert max(p.stat().st_size for p in logs) < 300_000
    assert len([p for p in DATA_FILES if p.name == "deposit.yml"]) == 7
    assert PROVENANCE <= set(FILES)
    assert {p.name for p in FILES} - {p.name for p in DATA_FILES} == {"README.md", "LICENSE"}


@pytest.mark.parametrize("path", DATA_FILES, ids=lambda p: str(p.relative_to(FIXTURES)))
def test_a_fixture_carries_no_path_host_or_person(path):
    text = path.read_text(encoding="utf-8")
    hits = [(what, match.group()) for what, (pattern, _) in FORBIDDEN.items() for match in pattern.finditer(text)]
    hits += [("a denylisted name", match.group()) for pattern in _denylist() for match in pattern.finditer(text)]
    assert not hits, f"{path.relative_to(FIXTURES)}: {hits[:5]}"


@pytest.mark.parametrize("what", FORBIDDEN)
def test_each_pattern_catches_its_sample(what):
    pattern, sample = FORBIDDEN[what]
    assert pattern.search(sample), (what, sample)


def test_relative_paths_and_chemistry_are_not_flagged():
    allowed = ["Well W10", "Barrier B12 W10 P3", "TS101", "# CH3 + CH3, head-to-head", "r11  r12", "W10.dat",
               "Bimolecular P12", "head-to-tail", "master equation", "ts101.flux", "work_dir        scratch/node", "File ch3_h_rotd.flux", "Frequencies[1/cm] 9", "UB3LYP/6-31G(d)",
               "ZeroEnergy[kcal/mol] -103.195", "1.25e-10  3.88e-61  1e+03", "Geometry[angstrom] 5", "W1 -> P1 B1/0",
               " Entering Gaussian System, Link 0=<path>/g16", ' <path>/l1.exe "<path>/Gau-<pid>.inp" -scrdir="<path>/"',
               " Entering Link 1 = <path>/l1.exe PID=   <pid>.",
               " 1\\1\\GINC-<host>\\Freq\\UB3LYP\\6-31G(d)\\C1H4\\<user>\\15-Dec-2026\\0\\\\#p ub3",
               " Normal termination of Gaussian 16 at Tue Dec 15 14:28:32 2026.", "mess_input: ../g16_ch4/ch4_opt_freq.log",
               "            TST level: EJ"]
    for line in allowed:
        assert not [what for what, (pattern, _) in FORBIDDEN.items() if pattern.search(line)], line


def test_the_denylist_comes_from_the_environment_only(monkeypatch):
    monkeypatch.delenv("TCKDB_FIXTURE_DENYLIST", raising=False)
    assert _denylist() == []
    monkeypatch.setenv("TCKDB_FIXTURE_DENYLIST", "alpha, beta")
    assert [bool(p.search("an Alpha here")) for p in _denylist()] == [True, False]


@pytest.mark.parametrize("sample", ["123456.example-head", "/home/someone/run", "GINC-NODE42", "host = node42",
                                    "user@node07", "node42.example.org", "host = example-head", "Gau-1234567.inp",
                                    "PID=   7654321.", "\\SOMEONE.P\\"])
def test_the_synthetic_samples_are_still_caught(sample):
    assert [what for what, (pattern, _) in FORBIDDEN.items() if pattern.search(sample)], sample


def test_no_run_has_left_a_payload_directory_in_the_fixtures(fx):
    """``conftest.py`` fails the test that writes under the fixtures (a run with no ``payload_dir`` writes
    ``tckdb_payloads/`` beside its deposit map); this is the same check on the tree as it stands."""
    assert not [p for p in fx.rglob("*") if p.name in {"tckdb_payloads", "computed_reaction", "archive"}]
