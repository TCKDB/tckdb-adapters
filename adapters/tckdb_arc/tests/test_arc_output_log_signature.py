"""Every output log the adapter would send is checked with TCKDB's own banner function first.

TCKDB refuses an ``output_log`` whose first ``OUTPUT_LOG_SIGNATURE_WINDOW`` bytes carry no program banner it knows
(``tckdb_schemas.output_log_signature``); the adapter imports that function and never copies the table. A file it
would refuse is sent as ``ancillary`` instead (``test_pyscf_provenance.py`` and ``tckdb_core/tests`` test that
diversion). This file checks the other side: no real log of any program that this repository holds is diverted.
"""

import ast
from pathlib import Path

import pytest
import yaml

import tckdb_schemas.output_log_signature as shipped
from tckdb_core import artifact_signature
from tckdb_core.artifact_signature import output_log_program_of_file

TESTS = Path(__file__).parent
ROOTS = (TESTS / "fixtures", TESTS.parent / "testing")
LOG_SUFFIXES = {".log", ".out", ".orca"}
#: Keys of an ``output.yml`` that name a file the adapter would send as an ``output_log`` (``gsm_log`` is not one: a
#: GSM path search's log is never sent, the adapter reads its points).
LOG_KEYS = ("_log", "_logs", "source_log", "irc_logs", "ess_native_logs", "conformer_ess_native_log")
SKIPPED_KEYS = {"gsm_log"}
HANDOVER_SUFFIXES = {".yml", ".yaml"}
#: The fixture folder that holds a traceback in place of a log, on purpose.
NOT_A_LOG = "arc_1_4_pyscf_failed_exception"


def _named_paths(node, base, found):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in SKIPPED_KEYS:
                continue
            if isinstance(key, str) and key.endswith(LOG_KEYS):
                _collect(value, base, found)
            else:
                _named_paths(value, base, found)
    elif isinstance(node, list):
        for value in node:
            _named_paths(value, base, found)


def _collect(value, base, found):
    if isinstance(value, str):
        path = base / value
        if path.is_file() and path.suffix.lower() not in HANDOVER_SUFFIXES:
            found.add(path)
    elif isinstance(value, list):
        for item in value:
            _collect(item, base, found)
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, base, found)


def _fixture_output_logs():
    """The log files the repository's ARC fixtures hold: named by a fixture ``output.yml``, or named like a log."""
    found = set()
    for root in ROOTS:
        found.update(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in LOG_SUFFIXES
                     and NOT_A_LOG not in p.parts)
    for document in (TESTS / "fixtures").rglob("output.yml"):
        try:
            data = yaml.safe_load(document.read_text())
        except yaml.YAMLError:
            continue
        # A project fixture lays its ``calcs`` folder beside ``output.yml``'s own folder, or in it.
        for base in (document.parent, document.parent.parent):
            _named_paths(data, base, found)
    return sorted(found)


FIXTURE_LOGS = _fixture_output_logs()

#: The program each kind of fixture log is, by its path under ``fixtures/`` or else by its bare name (a bare ``output.out``
#: is every program's: ARC names Q-Chem, CFOUR and xTB logs so too). Any other fixture log need only be recognised.
EXPECTED_PROGRAM = {"pyscf.log": "pyscf", "input.log": "orca", "orca.out": "orca", "terachem/output.out": "terachem"}


def _id(path):
    return str(path.relative_to(TESTS.parent))


def test_the_fixtures_hold_logs_of_the_programs_the_adapter_reads():
    programs = {output_log_program_of_file(path) for path in FIXTURE_LOGS}
    assert {"gaussian", "orca", "pyscf", "terachem"} <= programs, programs
    assert len(FIXTURE_LOGS) >= 10


@pytest.mark.parametrize("path", FIXTURE_LOGS, ids=_id)
def test_every_fixture_output_log_is_recognised_by_tckdbs_own_function(path):
    """No real log of any program in the fixtures is diverted: TCKDB's shipped function names a program for each."""
    head = path.read_bytes()
    program = shipped.output_log_program(head)
    assert program is not None, f"{_id(path)} would be refused by TCKDB as an output_log"
    assert output_log_program_of_file(path) == program
    name = path.relative_to(TESTS / "fixtures").as_posix() if (TESTS / "fixtures") in path.parents else path.name
    expected = EXPECTED_PROGRAM.get(name) or EXPECTED_PROGRAM.get(path.name)
    if expected:
        assert program == expected
    assert program in shipped.OUTPUT_LOG_SIGNATURES


def test_a_terachem_log_is_recognised_as_terachem_from_tckdb_0_218():
    """TCKDB 0.218 added the ``TeraChem v`` banner; ARC's TeraChem jobs write their log as ``output.out``."""
    log = TESTS / "fixtures" / "terachem" / "output.out"
    assert shipped.OUTPUT_LOG_SIGNATURES["terachem"] == b"TeraChem v"
    assert b"TeraChem v" in log.read_bytes()[: shipped.OUTPUT_LOG_SIGNATURE_WINDOW]
    assert output_log_program_of_file(log) == "terachem"


def test_the_core_uses_the_function_tckdb_ships_and_holds_no_copy_of_its_table():
    assert artifact_signature.output_log_program is shipped.output_log_program
    assert artifact_signature.OUTPUT_LOG_SIGNATURE_WINDOW == shipped.OUTPUT_LOG_SIGNATURE_WINDOW == 4096
    core = Path(artifact_signature.__file__).parent
    for name in ("artifact_signature.py", "uploader.py"):
        text = (core / name).read_text()
        assert "OUTPUT_LOG_SIGNATURES =" not in text and "OUTPUT_LOG_SIGNATURES: " not in text, name
        literals = [n.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant) and isinstance(n.value, bytes)]
        assert not set(literals) & set(shipped.OUTPUT_LOG_SIGNATURES.values()), f"{name} copies a banner: {literals}"


def test_a_traceback_written_before_the_banner_is_the_one_fixture_log_that_is_not_recognised():
    traceback = TESTS / "fixtures" / "arc_1_4_pyscf_failed_exception" / "pyscf.log"
    assert traceback.is_file() and output_log_program_of_file(traceback) is None


def test_a_banner_is_found_only_in_the_first_window():
    banner = shipped.OUTPUT_LOG_SIGNATURES["pyscf"]
    assert shipped.output_log_program(banner + b"\n") == "pyscf"
    assert shipped.output_log_program(b"x" * shipped.OUTPUT_LOG_SIGNATURE_WINDOW + banner) is None
