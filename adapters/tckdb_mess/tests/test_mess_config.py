"""The ``tckdb`` block of a tckdb-mess configuration file."""

import pytest
import yaml

from tckdb_core.config import UPLOAD_MODE_COMPUTED_REACTION, InputError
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


# ------------------------------------------------------------------------------------------------ types


@pytest.mark.parametrize("key", ["enabled", "upload", "preflight", "strict", "validate_before_upload"])
@pytest.mark.parametrize("value", ["false", "true", "no", 0, 1, None])
def test_a_boolean_that_is_not_a_boolean_is_refused_not_read_as_true(key, value):
    # ``strict: "false"`` is a non-empty string; reading it as true would run a strict upload the file says it is not.
    with pytest.raises(InputError, match=rf"tckdb\.{key} must be true or false"):
        parse_tckdb_config({**GOOD, key: value})


@pytest.mark.parametrize("value", ["false", 0, "no", None, "True"])
def test_a_quoted_artifacts_upload_is_refused(value):
    with pytest.raises(InputError, match=r"tckdb\.artifacts\.upload must be true or false"):
        parse_tckdb_config({**GOOD, "artifacts": {"upload": value}})


@pytest.mark.parametrize("artifacts, message", [
    ({"kinds": 7}, r"tckdb\.artifacts\.kinds must be a kind name or a list"),
    ({"kinds": [1]}, r"tckdb\.artifacts\.kinds must be a kind name or a list"),
    ({"kinds": {"output_log": True}}, r"tckdb\.artifacts\.kinds must be a kind name or a list"),
    ({"kinds": ["logs"]}, r"unknown kind"),
    ({"max_size_mb": "big"}, r"tckdb\.artifacts\.max_size_mb must be an integer"),
    ({"max_size_mb": 2.5}, r"tckdb\.artifacts\.max_size_mb must be an integer"),
    ({"max_size_mb": True}, r"tckdb\.artifacts\.max_size_mb must be an integer"),
    ({"max_size_mb": 0}, r"max_size_mb must be > 0"),
    ({"content_encoding": 3}, r"content_encoding must be one of"),
    ({"content_encoding": "gzip"}, r"content_encoding must be one of"),
    ({"unknown_key": 1}, r"unknown key"),
    ("zstd", r"tckdb\.artifacts must be a mapping")])
def test_an_artifacts_block_of_the_wrong_shape_is_an_input_error(artifacts, message):
    with pytest.raises(InputError, match=message):
        parse_tckdb_config({**GOOD, "artifacts": artifacts})


@pytest.mark.parametrize("key, value, message", [
    ("timeout_seconds", "soon", r"tckdb\.timeout_seconds must be a number"),
    ("timeout_seconds", [1], r"tckdb\.timeout_seconds must be a number"),
    ("timeout_seconds", True, r"tckdb\.timeout_seconds must be a number"),
    ("api_key_env", 5, r"tckdb\.api_key_env must be a string"),
    ("api_key_file", ["k"], r"tckdb\.api_key_file must be a string"),
    ("payload_dir", 3, r"tckdb\.payload_dir must be a string"),
    ("project_label", 3, r"tckdb\.project_label must be a string"),
    ("base_url", 5, r"tckdb\.base_url must be a non-empty string"),
    ("retry_max_attempts", "many", r"retry_max_attempts"),
    ("retry_backoff_seconds", "long", r"retry_backoff_seconds")])
def test_a_value_of_the_wrong_type_is_an_input_error_naming_the_key(key, value, message):
    with pytest.raises(InputError, match=message):
        parse_tckdb_config({**GOOD, key: value})


def test_the_block_itself_must_be_a_mapping():
    with pytest.raises(InputError, match="must be a mapping"):
        parse_tckdb_config(["base_url"])


def test_a_rights_fragment_that_is_not_valid_is_an_input_error():
    with pytest.raises(InputError, match=r"tckdb\.rights is not a valid rights fragment"):
        parse_tckdb_config({**GOOD, "rights": {"license": 5}})


def test_a_kind_name_alone_is_a_list_of_one():
    assert parse_tckdb_config({**GOOD, "artifacts": {"kinds": "ancillary"}}).artifacts.kinds == ("ancillary",)
