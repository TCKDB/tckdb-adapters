"""``tckdb-mess-upload``: offline runs on every fixture deposit, exit codes, options and messages."""

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from tckdb_core.constants import COMPUTED_REACTION_ENDPOINT
from tckdb_core.testing.stubs import StubResponse
from tckdb_mess import TCKDBMessUploader
from tckdb_mess.cli import main, parse_args
from tckdb_mess.uploader import REFUSED_SUFFIX

RUNS = ["vrctst_ch3_h", "vrctst_ch3_h/rerun_sigma", "vrctst_ch3_ch3", "vrctst_ch3_ch3/rerun_sigma", "pst_ch3_h",
        "pst_ch3_h/rerun_sigma", "variational_ch4"]
PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
KEY_ENV = "TCKDB_MESS_CLI_KEY"


@pytest.fixture
def work(tmp_path, fx):
    target = tmp_path / "fx"
    shutil.copytree(fx, target)
    return target


def run_cli(capsys, *argv):
    code = main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("run", RUNS)
def test_offline_writes_the_payload_the_sidecar_and_the_plan_for_every_fixture_deposit(tmp_path, fx, capsys, run):
    code, out, err = run_cli(capsys, fx / run / "deposit.yml", "--offline", "--payload-dir", tmp_path / "p")
    assert code == 0 and err == ""
    files = sorted(p.name for p in (tmp_path / "p" / "computed_reaction").iterdir())
    assert files == ["deposit.artifact_plan.json", "deposit.meta.json", "deposit.payload.json"]
    sidecar = json.loads((tmp_path / "p/computed_reaction/deposit.meta.json").read_text(encoding="utf-8"))
    assert sidecar["status"] == "skipped" and sidecar["endpoint"] == COMPUTED_REACTION_ENDPOINT
    assert f"idempotency_key={sidecar['idempotency_key']}" in out and "status=skipped" in out and "upload=False" in out
    assert out.isascii()


def test_the_default_payload_dir_is_under_the_deposit_maps_directory(work, capsys):
    code, _, _ = run_cli(capsys, work / "pst_ch3_h/deposit.yml", "--offline")
    assert code == 0
    assert (work / "pst_ch3_h/tckdb_payloads/computed_reaction/deposit.payload.json").is_file()


def test_two_runs_give_one_key(tmp_path, fx, capsys):
    keys = []
    for _ in range(2):
        run_cli(capsys, fx / "vrctst_ch3_h/deposit.yml", "--offline", "--payload-dir", tmp_path / "p")
        keys.append(json.loads((tmp_path / "p/computed_reaction/deposit.meta.json").read_text())["idempotency_key"])
    assert keys[0] == keys[1]


# ------------------------------------------------------------------------------------------------ exit codes


def test_a_missing_deposit_map_is_exit_2(tmp_path, capsys):
    code, _, err = run_cli(capsys, tmp_path / "nope.yml", "--offline")
    assert code == 2 and err.startswith("error: deposit map not found:") and err.isascii()


def test_without_a_server_address_a_real_upload_is_exit_2(fx, tmp_path, capsys):
    code, _, err = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--payload-dir", tmp_path / "p")
    assert code == 2 and "base_url is required" in err and not (tmp_path / "p").exists()


@pytest.mark.parametrize("text, message", [("tckdb: {strcit: true}\n", "unknown key"), ("tckdb:\n", "no tckdb block"),
                                           ("tckdb: {enabled: false}\n", "enabled is false"), ("a: [\n", "not valid YAML")])
def test_an_invalid_config_is_exit_2(tmp_path, fx, capsys, text, message):
    config = tmp_path / "tckdb.yml"
    config.write_text(text, encoding="utf-8")
    code, _, err = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--config", config, "--offline",
                             "--payload-dir", tmp_path / "p")
    assert code == 2 and err.startswith("error: invalid tckdb config:") and message in err


def test_a_missing_config_file_is_exit_2(tmp_path, fx, capsys):
    code, _, err = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--config", tmp_path / "none.yml", "--offline",
                             "--payload-dir", tmp_path / "p")
    assert code == 2 and "invalid tckdb config" in err


def test_a_refused_deposit_is_exit_1_with_the_refusal_sidecar_and_no_payload(work, tmp_path, capsys):
    deposit = work / "vrctst_ch3_h/deposit.yml"
    deposit.write_text(deposit.read_text(encoding="utf-8").replace(
        '  CH3: {smiles: "[CH3]", log: ../g16_ch4/ch3_opt_freq.log}\n', ""), encoding="utf-8")
    code, out, err = run_cli(capsys, deposit, "--offline", "--payload-dir", tmp_path / "p")
    assert code == 1 and err.startswith("error: deposit refused, nothing was posted: [mess_species_not_mapped]")
    assert err.isascii() and "status=" not in out
    assert sorted(p.name for p in (tmp_path / "p/computed_reaction").iterdir()) == ["deposit" + REFUSED_SUFFIX]


def test_a_map_that_fails_to_load_is_exit_1_with_the_refusal_sidecar(work, tmp_path, capsys):
    deposit = work / "vrctst_ch3_h/deposit.yml"
    deposit.write_text("mess_input: [unclosed\n", encoding="utf-8")
    code, _, err = run_cli(capsys, deposit, "--offline", "--payload-dir", tmp_path / "p")
    assert code == 1 and "mess_deposit_syntax" in err
    assert (tmp_path / "p/computed_reaction" / ("deposit" + REFUSED_SUFFIX)).is_file()


def test_the_map_is_the_depositors_statement_of_the_files_there_is_no_output_file_option(fx, tmp_path, capsys):
    with pytest.raises(SystemExit) as stopped:
        main([str(fx / "pst_ch3_h/deposit.yml"), "--offline", "--output-file", str(tmp_path / "x.out"),
              "--payload-dir", str(tmp_path / "p")])
    assert stopped.value.code == 2 and "unrecognized arguments: --output-file" in capsys.readouterr().err


def test_a_key_file_that_does_not_exist_is_exit_2_before_anything_is_written(fx, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    code, out, err = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--base-url", "http://x.invalid",
                             "--api-key-env", KEY_ENV, "--api-key-file", tmp_path / "no-such-key",
                             "--payload-dir", tmp_path / "p")
    assert code == 2 and err.startswith("error: invalid tckdb config:") and "no-such-key" in err
    assert not (tmp_path / "p").exists() and "TCKDB CLI" not in out


def test_an_offline_run_needs_no_key(fx, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)
    code, _, _ = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--offline", "--api-key-env", KEY_ENV,
                         "--api-key-file", tmp_path / "no-such-key", "--payload-dir", tmp_path / "p")
    assert code == 0


@pytest.mark.parametrize("block, message", [
    ("{base_url: http://x.invalid, strict: 'false'}", "tckdb.strict must be true or false"),
    ("{base_url: http://x.invalid, upload: 'no'}", "tckdb.upload must be true or false"),
    ("{base_url: http://x.invalid, timeout_seconds: abc}", "tckdb.timeout_seconds must be a number"),
    ("{base_url: http://x.invalid, artifacts: {kinds: 7}}", "tckdb.artifacts.kinds"),
    ("{base_url: http://x.invalid, artifacts: {upload: 'false'}}", "tckdb.artifacts.upload must be true or false")])
def test_a_value_of_the_wrong_type_in_the_config_is_exit_2_with_a_message(tmp_path, fx, capsys, block, message):
    config = tmp_path / "tckdb.yml"
    config.write_text(f"tckdb: {block}\n", encoding="utf-8")
    code, _, err = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--config", config,
                             "--payload-dir", tmp_path / "p")
    assert code == 2 and err.startswith("error: invalid tckdb config:") and message in err and "Traceback" not in err


# ------------------------------------------------------------------------------------------------ options


def test_the_options_override_the_config_block(tmp_path, fx, capsys):
    config = tmp_path / "tckdb.yml"
    config.write_text(yaml.safe_dump({"tckdb": {
        "base_url": "http://one.invalid", "payload_dir": "from-config", "project_label": "cfg", "strict": False,
        "upload": True, "api_key_env": "A_KEY"}}), encoding="utf-8")
    code, out, _ = run_cli(capsys, fx / "pst_ch3_h/deposit.yml", "--config", config, "--offline", "--strict",
                           "--base-url", "http://two.invalid", "--payload-dir", tmp_path / "p", "--project-label", "cli")
    assert code == 0 and "base_url=http://two.invalid  upload=False  strict=True" in out
    sidecar = json.loads((tmp_path / "p/computed_reaction/deposit.meta.json").read_text())
    assert sidecar["base_url"] == "http://two.invalid" and sidecar["idempotency_key"].startswith("mess:cli:")


def test_the_api_key_options_reach_the_config():
    args = parse_args(["d.yml", "--api-key-env", "X", "--api-key-file", "f", "--api-key-env-file", "e"])
    assert (args.api_key_env, args.api_key_file, args.api_key_env_file) == ("X", "f", "e")


# ------------------------------------------------------------------------------------------------ through the stub


class _Server:
    def __init__(self, error=None, artifact_error=None):
        self.calls, self.error, self.artifact_error = [], error, artifact_error

    def request_json(self, method, path, *, json=None, authenticated=True, idempotency_key=None):
        self.calls.append(path)
        if path == "/readyz":
            return StubResponse({"status": "ready"}, status_code=200)
        if self.error is not None and path == COMPUTED_REACTION_ENDPOINT:
            raise self.error
        if path == COMPUTED_REACTION_ENDPOINT:
            keys = [c["key"] for s in json["species"] for c in s["calculations"]]
            return StubResponse({"calculation_key_refs": {k: f"calc_{k}" for k in keys}})
        if self.artifact_error is not None:
            raise self.artifact_error
        return StubResponse({"artifacts": [{"artifact_ref": "a"}]})

    def close(self):
        pass


def _factory(server):
    return lambda config, directory: TCKDBMessUploader(config, project_directory=directory,
                                                        client_factory=lambda *a, **k: server)


def test_an_upload_through_the_cli_reports_each_posted_log(tmp_path, fx, capsys, monkeypatch):
    monkeypatch.setenv(KEY_ENV, "k")
    server = _Server()
    code = main([str(fx / "pst_ch3_h/deposit.yml"), "--base-url", "http://x.invalid", "--api-key-env", KEY_ENV,
                 "--payload-dir", str(tmp_path / "p")], uploader_factory=_factory(server))
    out = capsys.readouterr().out
    assert code == 0 and "status=uploaded" in out and "artifact output_log: uploaded" in out
    assert server.calls.count(COMPUTED_REACTION_ENDPOINT) == 1


def test_a_failed_upload_is_exit_1_and_strict_is_exit_1_too(tmp_path, fx, capsys, monkeypatch):
    from tckdb_client.client import TCKDBClient
    body = {"code": "request_invalid", "detail": "refused"}
    error = TCKDBClient._build_http_error(status_code=422, parsed=body, text=json.dumps(body), headers={})
    monkeypatch.setenv(KEY_ENV, "k")
    base = [str(fx / "pst_ch3_h/deposit.yml"), "--base-url", "http://x.invalid", "--api-key-env", KEY_ENV]
    code = main([*base, "--payload-dir", str(tmp_path / "a")], uploader_factory=_factory(_Server(error)))
    captured = capsys.readouterr()
    assert code == 1 and "status=failed" in captured.out and captured.err.startswith("error: the upload failed")
    code = main([*base, "--payload-dir", str(tmp_path / "b"), "--strict"], uploader_factory=_factory(_Server(error)))
    captured = capsys.readouterr()
    assert code == 1 and captured.err.startswith("error: ") and "status=" not in captured.out
    assert "refused" in captured.err or "422" in captured.err


def _log_posts_refused():
    from tckdb_client.client import TCKDBClient
    body = {"code": "request_invalid", "detail": "refused"}
    return TCKDBClient._build_http_error(status_code=422, parsed=body, text=json.dumps(body), headers={})


def test_a_log_that_is_not_attached_after_the_bundle_is_exit_0_when_lax_and_each_one_is_named(
        tmp_path, fx, capsys, monkeypatch):
    # The ARC command does the same: the bundle is deposited, the sidecar records what was not attached, exit 0.
    monkeypatch.setenv(KEY_ENV, "k")
    code = main([str(fx / "pst_ch3_h/deposit.yml"), "--base-url", "http://x.invalid", "--api-key-env", KEY_ENV,
                 "--payload-dir", str(tmp_path / "p")],
                uploader_factory=_factory(_Server(artifact_error=_log_posts_refused())))
    captured = capsys.readouterr()
    sidecar = tmp_path / "p/computed_reaction/deposit.meta.json"
    assert code == 0 and "status=uploaded" in captured.out and "artifact output_log: failed" in captured.out
    assert captured.err.count("warning: not attached: output_log ") >= 1 and "(failed)" in captured.err
    assert "the bundle was uploaded" in captured.err and str(sidecar) in captured.err and captured.err.isascii()
    document = json.loads(sidecar.read_text(encoding="utf-8"))
    assert document["status"] == "uploaded"
    named = [w for w in document["warnings"] if (w.get("context") or {}).get("action") == "artifact_not_attached"]
    assert captured.err.count("warning: not attached:") == len(named) >= 1


def test_a_log_that_is_not_attached_after_the_bundle_is_exit_1_when_strict_and_says_the_bundle_was_uploaded(
        tmp_path, fx, capsys, monkeypatch):
    monkeypatch.setenv(KEY_ENV, "k")
    code = main([str(fx / "pst_ch3_h/deposit.yml"), "--base-url", "http://x.invalid", "--api-key-env", KEY_ENV,
                 "--payload-dir", str(tmp_path / "p"), "--strict"],
                uploader_factory=_factory(_Server(artifact_error=_log_posts_refused())))
    captured = capsys.readouterr()
    sidecar = tmp_path / "p/computed_reaction/deposit.meta.json"
    assert code == 1 and captured.err.startswith("error: ")
    assert "the bundle WAS uploaded" in captured.err and str(sidecar) in captured.err
    assert "warning: not attached: output_log " in captured.err and captured.err.isascii()
    assert json.loads(sidecar.read_text(encoding="utf-8"))["status"] == "uploaded"


def test_strict_when_the_bundle_itself_is_refused_does_not_claim_an_upload(tmp_path, fx, capsys, monkeypatch):
    monkeypatch.setenv(KEY_ENV, "k")
    code = main([str(fx / "pst_ch3_h/deposit.yml"), "--base-url", "http://x.invalid", "--api-key-env", KEY_ENV,
                 "--payload-dir", str(tmp_path / "p"), "--strict"],
                uploader_factory=_factory(_Server(error=_log_posts_refused())))
    captured = capsys.readouterr()
    assert code == 1 and "WAS uploaded" not in captured.err


# ------------------------------------------------------------------------------------------------ packaging


def test_the_console_script_is_declared_and_runs():
    scripts = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts == {"tckdb-mess-upload": "tckdb_mess.cli:main"}
    done = subprocess.run([sys.executable, "-m", "tckdb_mess.cli", "--help"], capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "--offline" in done.stdout and "--output-file" not in done.stdout
    assert "--strict" in done.stdout and "--config" in done.stdout and "--api-key-file" in done.stdout
