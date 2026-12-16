"""The ``tckdb`` block of a tckdb-mess configuration file."""

import pytest
import yaml

from tckdb_core.config import UPLOAD_MODE_COMPUTED_REACTION
from tckdb_mess import load_tckdb_block, load_tckdb_config, parse_tckdb_config

GOOD = {"base_url": "http://localhost:8000/api/v1"}


def test_a_minimal_block_takes_the_core_defaults():
    config = parse_tckdb_config(GOOD)
    assert config.enabled and config.base_url == GOOD["base_url"] and config.upload and not config.strict
    assert config.upload_mode == UPLOAD_MODE_COMPUTED_REACTION
    assert config.artifacts.content_encoding == "zstd" and config.artifacts.kinds == ("output_log",)
    assert config.validate_before_upload and config.rights is None and config.api_key_env == "TCKDB_API_KEY"


def test_every_documented_key_is_read():
    config = parse_tckdb_config({
        **GOOD, "api_key_env": "K", "api_key_file": "/k", "api_key_env_file": "/e", "payload_dir": "p", "upload": False,
        "preflight": False, "strict": True, "validate_before_upload": False, "timeout_seconds": 5,
        "retry_max_attempts": 2, "retry_backoff_seconds": 0.5, "project_label": "proj",
        "artifacts": {"upload": False, "kinds": ["output_log", "ancillary"], "max_size_mb": 10,
                      "content_encoding": "identity"}})
    assert (config.api_key_env, config.api_key_file, config.api_key_env_file, config.payload_dir) == ("K", "/k", "/e", "p")
    assert (config.upload, config.preflight, config.strict, config.validate_before_upload) == (False, False, True, False)
    assert (config.timeout_seconds, config.retry_max_attempts, config.retry_backoff_seconds) == (5.0, 2, 0.5)
    assert config.project_label == "proj"
    assert (config.artifacts.upload, config.artifacts.kinds, config.artifacts.max_size_mb,
            config.artifacts.content_encoding) == (False, ("output_log", "ancillary"), 10, "identity")


def test_a_valid_rights_fragment_is_kept_as_the_upload_fragment():
    rights = {"license": "CC-BY-4.0", "depositor_attests_right_to_license": True, "source_terms": None}
    assert parse_tckdb_config({**GOOD, "rights": rights}).rights == {
        "license": "CC-BY-4.0", "depositor_attests_right_to_license": True}


@pytest.mark.parametrize("raw", [None, {}, {"enabled": False, **GOOD}])
def test_an_absent_empty_or_disabled_block_is_no_config(raw):
    assert parse_tckdb_config(raw) is None


def test_an_offline_run_needs_no_base_url():
    assert parse_tckdb_config({"upload": False}, require_base_url=False).base_url is None
    with pytest.raises(ValueError, match="base_url is required"):
        parse_tckdb_config({"upload": False})


@pytest.mark.parametrize("raw, message", [
    ({**GOOD, "strcit": True}, "unknown key"),
    ({**GOOD, "base_url": ""}, "base_url"),
    ({**GOOD, "api_key_file": 3}, "api_key_file"),
    ({**GOOD, "artifacts": {"kinds": ["nope"]}}, "unknown kind"),
    ({**GOOD, "artifacts": {"max_size_mb": 0}}, "max_size_mb"),
    ({**GOOD, "artifacts": {"max_size_mb": True}}, "max_size_mb"),
    ({**GOOD, "artifacts": {"content_encoding": "gzip"}}, "content_encoding"),
    ({**GOOD, "artifacts": {"other": 1}}, "unknown key"),
    ({**GOOD, "artifacts": ["output_log"]}, "mapping"),
    ({**GOOD, "retry_max_attempts": 0}, "retry_max_attempts"),
    ({**GOOD, "rights": {"license": "not-a-license"}}, "rights"),
])
def test_a_wrong_block_is_refused(raw, message):
    with pytest.raises(ValueError, match=message):
        parse_tckdb_config(raw)


def test_the_config_file_is_a_mapping_with_one_tckdb_block(tmp_path):
    path = tmp_path / "tckdb.yml"
    path.write_text(yaml.safe_dump({"tckdb": GOOD}), encoding="utf-8")
    assert load_tckdb_block(path) == GOOD and load_tckdb_config(path).base_url == GOOD["base_url"]
    path.write_text("", encoding="utf-8")
    assert load_tckdb_block(path) is None and load_tckdb_config(path) is None
    for text, message in (("- a\n", "mapping"), ("tckdb: [1]\n", "tckdb block"), ("other: 1\n", "unknown key"),
                          ("tckdb: {a: [\n", "not valid YAML")):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_tckdb_block(path)
