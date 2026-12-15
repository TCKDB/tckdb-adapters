"""``ancillary`` is an implemented artifact kind, asked for by name, by ``output_log`` or by ``input``."""

from tckdb_core.config import DEFAULT_ARTIFACT_KINDS, IMPLEMENTED_ARTIFACT_KINDS, VALID_ARTIFACT_KINDS, artifact_kind_enabled


def test_ancillary_is_implemented_and_a_kind_tckdb_accepts():
    assert "ancillary" in IMPLEMENTED_ARTIFACT_KINDS <= VALID_ARTIFACT_KINDS


def test_a_kind_is_enabled_by_its_name():
    assert artifact_kind_enabled(("output_log", "input"), "input")
    assert artifact_kind_enabled(("ancillary",), "ancillary")
    assert not artifact_kind_enabled(("output_log",), "input")


def test_ancillary_goes_with_the_output_log_or_the_input_deck_and_nothing_else_goes_with_anything():
    assert artifact_kind_enabled(DEFAULT_ARTIFACT_KINDS, "ancillary")
    assert artifact_kind_enabled(("input",), "ancillary")
    assert not artifact_kind_enabled(("ancillary",), "input")
    assert not artifact_kind_enabled(("ancillary",), "output_log")
    assert not artifact_kind_enabled((), "ancillary")
