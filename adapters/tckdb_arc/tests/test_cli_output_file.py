"""``tckdb-arc-upload --output-file``: another output document, the same project.

The document is read from the path given. The tests run the real adapter against a stub server and
compare what it sends: the ``calcs/...`` logs and ``parser_evidence.json`` are taken from the project
directory (a document outside it has decoys of both beside it), and an upgraded copy keeps its evidence.
The paths ``restart.yml`` and the Arkane files are read from are covered by the adapter's own tests.
"""

import io
import json
import logging
import os
import re
import shutil
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest
import yaml

from _bundle_server import BundleServer
from test_output_logs import FIXTURE, LOG_BYTES, _doc, _log_paths
from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.cli import main
from tckdb_arc.config import TCKDBArtifactConfig, TCKDBConfig
from tckdb_arc.sweep import run_upload_sweep
from tckdb_client.errors import TCKDBConnectionError
from tckdb_core.testing.stubs import SequencedReadyzClient, StubResponse

DECOY_BYTES = b" decoy log that must never be read\n"
EVIDENCE = FIXTURE.parent / "parser_evidence.json"
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def _config(root):
    return TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(root / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="outfile", upload_mode="computed_reaction",
        upload=True, preflight=False, artifacts=TCKDBArtifactConfig(upload=True, kinds=("output_log",)))


def _project(root, doc, *, output_name="output.yml", output_dir="output"):
    """A project directory holding the logs the document names, its evidence file and the document."""
    project = root / "proj"
    (project / "output").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EVIDENCE, project / "output" / "parser_evidence.json")
    for path in _log_paths(doc):
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(LOG_BYTES)
    document = project / output_dir / output_name
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_text(yaml.safe_dump(doc))
    return project, document


def _decoys(directory, doc):
    """Logs of the same relative names, and an evidence file of another document, with other contents."""
    decoy = json.loads(EVIDENCE.read_text())
    decoy["document_id"] = "f" * 32
    (directory / "output").mkdir(parents=True, exist_ok=True)
    (directory / "output" / "parser_evidence.json").write_text(json.dumps(decoy))
    (directory / "parser_evidence.json").write_text(json.dumps(decoy))
    for path in _log_paths(doc):
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(DECOY_BYTES)


def _upload(root, project, **sweep_kwargs):
    """Run the sweep on the real adapter and return what it sent and wrote."""
    config = _config(root)
    server = BundleServer()
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}):
        adapter = TCKDBAdapter(config, project_directory=str(project), client_factory=lambda c, k: server)
        with redirect_stdout(io.StringIO()):
            run_upload_sweep(adapter=adapter, project_directory=str(project), tckdb_config=config, **sweep_kwargs)
    payloads = {p.name: p.read_bytes() for p in sorted((root / "payloads").rglob("*.payload.json"))}
    sidecars = {p.name: p.read_text() for p in sorted((root / "payloads").rglob("*.meta.json"))}
    return server, payloads, sidecars


def _evidence_blocks(payloads):
    """The ``hessian`` and ``irc_result`` blocks of the payloads, each as a sorted JSON text."""
    found = {"hessian": [], "irc_result": []}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in found:
                    found[key].append(json.dumps(value, sort_keys=True))
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for text in payloads.values():
        walk(json.loads(text))
    return {key: sorted(values) for key, values in found.items()}


def _sent(server):
    """Everything that reached the server: method, path, body and idempotency key."""
    return [(c["method"], c["path"], c["json"], c["idempotency_key"]) for c in server.calls]


@pytest.fixture
def reference(tmp_path):
    """The upload of the document read as ``output/output.yml``: the in-process call, no new argument."""
    root = tmp_path / "reference"
    root.mkdir()
    doc = _doc()
    project, _ = _project(root, doc)
    server, payloads, sidecars = _upload(root, project)
    assert payloads and server.artifact_calls()
    # the evidence file was read: the reference payload carries a Hessian and an IRC result
    assert _evidence_blocks(payloads)["hessian"] and _evidence_blocks(payloads)["irc_result"]
    return doc, server, payloads, sidecars


def test_default_path_is_unchanged_and_explicit_default_is_the_same(tmp_path, reference):
    doc, server, payloads, _ = reference
    root = tmp_path / "explicit"
    root.mkdir()
    project, document = _project(root, doc)
    again, again_payloads, _ = _upload(root, project, output_path=str(document))
    assert again_payloads == payloads
    assert _sent(again) == _sent(server)


def test_completed_copy_gives_identical_payloads(tmp_path, reference):
    doc, server, payloads, sidecars = reference
    root = tmp_path / "completed"
    root.mkdir()
    # only the copy exists: there is no output.yml to fall back on
    project, document = _project(root, doc, output_name="output_completed.yml")
    assert not (project / "output" / "output.yml").exists()
    again, again_payloads, again_sidecars = _upload(root, project, output_path=str(document))
    assert again_payloads == payloads
    assert _sent(again) == _sent(server)
    # no local path and no other file name reaches a payload or a request
    for text in (*(b.decode() for b in again_payloads.values()), json.dumps(_sent(again), default=str)):
        assert "output_completed" not in text
        assert str(root) not in text
    # a sidecar names the local files it uploaded (the logs), and not the document it was built from
    for text in again_sidecars.values():
        assert "output_completed" not in text
        assert str(document) not in text
    assert set(again_sidecars) == set(sidecars)


def test_document_outside_the_project_resolves_paths_against_the_project(tmp_path, reference, monkeypatch):
    doc, server, payloads, _ = reference
    root = tmp_path / "outside"
    root.mkdir()
    project, _ = _project(root, doc)
    (project / "output" / "output.yml").unlink()
    elsewhere = root / "elsewhere" / "deeper"
    elsewhere.mkdir(parents=True)
    document = elsewhere / "doc.yml"
    document.write_text(yaml.safe_dump(doc))
    # logs of the same names beside the document, and in the working directory, would be read by a wrong base
    _decoys(elsewhere, doc)
    cwd = root / "cwd"
    cwd.mkdir()
    _decoys(cwd, doc)
    monkeypatch.chdir(cwd)
    again, again_payloads, _ = _upload(root, project, output_path=str(document))
    assert again_payloads == payloads
    assert _sent(again) == _sent(server)
    assert again.posted() == server.posted() and server.posted()


def _normalised(sidecars):
    return {name: _STAMP.sub("<time>", text) for name, text in sidecars.items()}


def test_sidecars_of_the_copy_match_the_original_in_the_same_root(tmp_path):
    doc = _doc()
    project, document = _project(tmp_path, doc)
    copy = document.with_name("output_completed.yml")
    shutil.copyfile(document, copy)
    _, payloads, sidecars = _upload(tmp_path, project)
    shutil.rmtree(tmp_path / "payloads")
    _, again_payloads, again_sidecars = _upload(tmp_path, project, output_path=str(copy))
    assert sidecars and again_payloads == payloads
    assert _normalised(again_sidecars) == _normalised(sidecars)
    assert not any("output_completed" in text for text in again_sidecars.values())


def _upgraded(doc, **changes):
    """The document as ARC's upgrader leaves a 1.3 one: schema 1.4, ``upgraded_from`` 1.3, descriptor kept."""
    upgraded = json.loads(json.dumps(doc))
    upgraded.update(schema_version="1.4", upgraded_from="1.3", **changes)
    return upgraded


def test_upgraded_copy_keeps_the_evidence_of_the_original(tmp_path, reference):
    doc, _, payloads, _ = reference
    root = tmp_path / "upgraded"
    root.mkdir()
    project, document = _project(root, _upgraded(doc), output_name="output_completed.yml")
    _, again_payloads, _ = _upload(root, project, output_path=str(document))
    assert _evidence_blocks(again_payloads) == _evidence_blocks(payloads)


def test_upgraded_copy_with_another_document_id_loses_the_evidence(tmp_path, reference):
    doc, _, payloads, _ = reference
    root = tmp_path / "upgraded"
    root.mkdir()
    other = _upgraded(doc)
    other["parser_evidence"] = dict(other["parser_evidence"], document_id="f" * 32)
    project, document = _project(root, other, output_name="output_completed.yml")
    _, again_payloads, _ = _upload(root, project, output_path=str(document))
    assert _evidence_blocks(again_payloads) == {"hessian": [], "irc_result": []}


def _unreachable_upload(root, project, caplog, **sweep_kwargs):
    """Run the sweep against a server that never answers its readiness probe; return the warnings logged."""
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(root / "payloads"),
        api_key_env="X_TCKDB_API_KEY", project_label="outfile", upload_mode="computed_reaction",
        upload=True, preflight=True, strict=False)
    client = SequencedReadyzClient(readyz_sequence=[TCKDBConnectionError("down")], response=StubResponse({}))
    with mock.patch.dict(os.environ, {"X_TCKDB_API_KEY": "tck_x"}), \
            mock.patch("tckdb_arc.adapter._preflight_sleep"), \
            redirect_stdout(io.StringIO()), caplog.at_level(logging.WARNING, logger="tckdb_arc"):
        adapter = TCKDBAdapter(config, project_directory=str(project), client_factory=lambda c, k: client)
        run_upload_sweep(adapter=adapter, project_directory=str(project), tckdb_config=config, **sweep_kwargs)
    return caplog.text


def test_recovery_command_names_the_output_file_that_was_given(tmp_path, caplog):
    project, document = _project(tmp_path, _doc(), output_name="output_completed.yml")
    log = _unreachable_upload(tmp_path, project, caplog, output_path=str(document))
    assert "Re-run the upload once it is up" in log
    assert f"-p {project} --upload-mode computed_reaction --output-file {document}" in log


def test_recovery_command_of_the_default_path_has_no_output_file(tmp_path, caplog):
    project, _ = _project(tmp_path, _doc())
    log = _unreachable_upload(tmp_path, project, caplog)
    assert f"-p {project} --upload-mode computed_reaction" in log
    assert "--output-file" not in log


def test_a_missing_output_path_is_an_error_not_a_skip(tmp_path):
    root = tmp_path / "missing"
    root.mkdir()
    project, _ = _project(root, _doc())
    config = _config(root)
    with pytest.raises(FileNotFoundError, match="output file not found"):
        run_upload_sweep(adapter=object(), project_directory=str(project), tckdb_config=config,
                         output_path=str(root / "nope.yml"))
    # a directory is not a document either
    with pytest.raises(FileNotFoundError):
        run_upload_sweep(adapter=object(), project_directory=str(project), tckdb_config=config,
                         output_path=str(project / "output"))


def test_default_path_missing_stays_a_soft_skip(tmp_path):
    config = _config(tmp_path)
    out = io.StringIO()
    with redirect_stdout(out):
        assert run_upload_sweep(adapter=object(), project_directory=str(tmp_path), tckdb_config=config) is None
    assert "not found (run did not complete?)" in out.getvalue()


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def _write_input(project):
    path = project / "input.yml"
    path.write_text(yaml.safe_dump({"project": "cli", "tckdb": {
        "enabled": True, "base_url": "http://localhost:8000/api/v1", "upload_mode": "computed_reaction",
        "upload": False}}))
    return path


def test_cli_reads_a_relative_output_file_against_the_working_directory(tmp_path, monkeypatch):
    doc = _doc()
    project, _ = _project(tmp_path, doc, output_name="output_completed.yml")
    input_path = _write_input(project)
    seen = []
    monkeypatch.chdir(project / "output")
    out = io.StringIO()
    with mock.patch("tckdb_arc.adapter.TCKDBAdapter"), \
            mock.patch("tckdb_arc.cli.run_upload_sweep", side_effect=lambda **kw: seen.append(kw)), \
            redirect_stdout(out):
        rc = main([str(input_path), "--output-file", "output_completed.yml"])
    assert rc == 0
    assert seen[0]["output_path"] == str(project / "output" / "output_completed.yml")
    assert f"TCKDB CLI: output file={project / 'output' / 'output_completed.yml'}" in out.getvalue()


def test_cli_without_the_option_passes_no_output_path_and_prints_no_extra_line(tmp_path):
    project, _ = _project(tmp_path, _doc())
    input_path = _write_input(project)
    seen = []
    out = io.StringIO()
    with mock.patch("tckdb_arc.adapter.TCKDBAdapter"), \
            mock.patch("tckdb_arc.cli.run_upload_sweep", side_effect=lambda **kw: seen.append(kw)), \
            redirect_stdout(out):
        assert main([str(input_path)]) == 0
    assert seen[0]["output_path"] is None
    assert "output file" not in out.getvalue()


def test_cli_uploads_the_completed_copy_offline_with_the_real_adapter(tmp_path):
    doc = _doc()
    project, document = _project(tmp_path, doc, output_name="output_completed.yml")
    input_path = _write_input(project)
    with redirect_stdout(io.StringIO()):
        rc = main([str(input_path), "--output-file", str(document)])
    assert rc == 0
    written = sorted((project / "tckdb_payloads").rglob("*.payload.json"))
    assert written and "output_completed" not in written[0].read_text()


@pytest.mark.parametrize("make_target", [
    lambda project: project / "output" / "nope.yml",
    lambda project: project / "output",
])
def test_cli_missing_output_file_is_an_error_with_exit_2(tmp_path, make_target):
    project, _ = _project(tmp_path, _doc())
    input_path = _write_input(project)
    target = make_target(project)
    factory = mock.Mock()
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main([str(input_path), "--output-file", str(target)], adapter_factory=factory)
    assert rc == 2
    assert f"error: output file not found: {target}" in err.getvalue()
    assert "skipped" not in out.getvalue()
    factory.assert_not_called()


@pytest.mark.parametrize("content", ["just: [unclosed", "- a\n- list\n", "schema_version: '9.9'\nspecies: []\n", "plain text, not yaml: [\n"])
def test_cli_file_that_is_not_an_arc_output_document_is_an_error_with_exit_2(tmp_path, content):
    project, _ = _project(tmp_path, _doc())
    input_path = _write_input(project)
    wrong = tmp_path / "notes.yml"
    wrong.write_text(content)
    factory = mock.Mock()
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main([str(input_path), "--output-file", str(wrong)], adapter_factory=factory)
    assert rc == 2
    assert f"error: {wrong} is not a supported ARC output document" in err.getvalue()
    assert "Traceback" not in err.getvalue()
    factory.assert_not_called()


def test_an_output_file_upload_goes_through_the_signature_screen(tmp_path):
    """A log TCKDB would refuse as an ``output_log`` is sent as ancillary ``.txt`` on the ``--output-file`` path too."""
    doc = _doc()
    clean_root = tmp_path / "clean"
    clean_root.mkdir()
    project, document = _project(clean_root, doc, output_name="output_completed.yml")
    assert not (project / "output" / "output.yml").exists()
    clean, _, _ = _upload(clean_root, project, output_path=str(document))
    clean_inline = [a for a in _inline_entries_all(clean) if a["kind"] == "output_log"]
    clean_posted = [a for call in clean.artifact_calls() for a in call["json"]["artifacts"]]
    assert clean_inline and clean_posted and not any(a["filename"].endswith(".txt") for a in clean_posted)

    root = tmp_path / "diverted"
    root.mkdir()
    project, document = _project(root, doc, output_name="output_completed.yml")
    assert not (project / "output" / "output.yml").exists()
    victim = next(path for path in sorted(_log_paths(doc)) if Path(path).name == "freq.out")
    (project / victim).write_bytes(b"Traceback (most recent call last):\nValueError: not a program log\n")
    server, _, sidecars = _upload(root, project, output_path=str(document))
    posted = [a for call in server.artifact_calls() for a in call["json"]["artifacts"]]
    diverted = [a for a in posted if a["filename"] == "freq.out.txt"]
    assert len(diverted) == 1 and diverted[0]["kind"] == "ancillary"
    # one freq log fewer is inline (the diverted one never is), and every other posted log is as before
    inline = [a for a in _inline_entries_all(server) if a["kind"] == "output_log"]
    assert len(inline) == len(clean_inline) - 1
    assert not [a for a in _inline_entries_all(server) if a["filename"].endswith(".txt")]
    assert sorted(a["filename"] for a in posted if a is not diverted[0]) == sorted(a["filename"] for a in clean_posted)
    assert any("output_log_signature_unrecognized" in text for text in sidecars.values())


def _inline_entries(request):
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("kind") in {"output_log", "ancillary", "input"} and "filename" in node:
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(request)
    return found


def _inline_entries_all(server):
    return [a for call in server.bundle_calls() for a in _inline_entries(call["json"])]
