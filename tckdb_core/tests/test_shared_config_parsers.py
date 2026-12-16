"""``parse_rights`` and ``parse_artifacts_config``: the pieces of a producer's ``tckdb`` block every producer reads alike."""

import pytest

from tckdb_core.config import TCKDBArtifactConfig, parse_artifacts_config, parse_rights


def test_no_rights_is_none_and_a_valid_fragment_drops_its_unset_fields():
    assert parse_rights(None) is None
    assert parse_rights({"license": "CC-BY-4.0", "depositor_attests_right_to_license": True, "source_terms": None}) == {
        "license": "CC-BY-4.0", "depositor_attests_right_to_license": True}


def test_a_rights_fragment_that_is_not_valid_names_the_block():
    with pytest.raises(ValueError, match=r"tckdb\.rights is not a valid rights fragment"):
        parse_rights({"license": 5})


@pytest.mark.parametrize("raw", [None, {}])
def test_an_absent_artifacts_block_is_the_defaults(raw):
    assert parse_artifacts_config(raw) == TCKDBArtifactConfig()


def test_every_artifacts_key_is_read():
    assert parse_artifacts_config({"upload": False, "kinds": ["output_log", "input"], "max_size_mb": 7,
                                   "content_encoding": "identity"}) == TCKDBArtifactConfig(
        upload=False, kinds=("output_log", "input"), max_size_mb=7, content_encoding="identity")


@pytest.mark.parametrize("raw, message", [
    ({"upload": "false"}, r"upload must be true or false"),
    ({"kinds": 3}, r"kinds must be a kind name or a list"),
    ({"kinds": ["nope"]}, r"unknown kind"),
    ({"max_size_mb": "x"}, r"max_size_mb must be an integer"),
    ({"max_size_mb": -1}, r"max_size_mb must be > 0"),
    ({"content_encoding": "gzip"}, r"content_encoding must be one of"),
    ("zstd", r"must be a mapping")])
def test_a_wrong_artifacts_block_is_a_value_error_naming_the_key(raw, message):
    with pytest.raises(ValueError, match=message):
        parse_artifacts_config(raw)


@pytest.mark.parametrize("value, expected", [(25, 25), (25.0, 25), ("25", 25)])
def test_a_size_written_as_a_whole_number_is_read(value, expected):
    assert parse_artifacts_config({"max_size_mb": value}).max_size_mb == expected
