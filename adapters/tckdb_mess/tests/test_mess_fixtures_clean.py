"""Every fixture is free of path-like, host-like and person-like strings (the repository is public)."""

import re
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FILES = sorted(p for p in FIXTURES.rglob("*") if p.is_file())

# Absolute paths (POSIX and Windows), home shorthands, cluster and host names, e-mail addresses, URLs and
# scheduler job ids. A relative path such as ``scratch/node`` is a keyword value of the program, not a location.
FORBIDDEN = {
    "an absolute path": re.compile(r"(?<![\w.])/(?:home|gpfs|tmp|usr|opt|scratch|mnt|var|etc|net|users?|data|work|srv)\b"),
    "a home shorthand": re.compile(r"(?:^|\s)~/"),
    "a windows path": re.compile(r"\b[A-Za-z]:\\"),
    "a cluster or host name": re.compile(r"(?i)\b(?:zeus|master|login\d*|node\d{2,}|hpc|cluster)\b|\.(?:local|lan|edu|ac\.[a-z]{2})\b"),
    "an e-mail address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "a url": re.compile(r"(?i)\b(?:https?|ftp|ssh)://"),
    "a scheduler job id": re.compile(r"\b\d{6,}\.[A-Za-z][\w-]*\b"),
    "a user name": re.compile(r"(?i)\b(?:calvin|pieters)\b"),
}


def test_the_fixtures_are_there():
    assert len(FILES) >= 20
    assert {p.suffix for p in FILES} == {".inp", ".out", ".flux", ".dat"}


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(FIXTURES)))
def test_a_fixture_carries_no_path_host_or_person(path):
    text = path.read_text(encoding="utf-8")
    hits = [(what, match.group()) for what, pattern in FORBIDDEN.items() for match in pattern.finditer(text)]
    assert not hits, f"{path.relative_to(FIXTURES)}: {hits[:5]}"


def test_the_scan_catches_what_it_is_for():
    bad = ["/home/someone/run", "/gpfs/scratch/x", "C:\\Users\\x", "name@example.org", "job 5029744.zeus-master",
           "ssh://host/x", "node07 finished", "~/code", "/tmp/x"]
    for sample in bad:
        assert any(pattern.search(sample) for pattern in FORBIDDEN.values()), sample
    assert not any(pattern.search("work_dir        scratch/node") for pattern in FORBIDDEN.values())
