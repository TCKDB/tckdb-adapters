"""A Gaussian route written ``#B3LYP/def2tzvp`` (no space after the ``#``) names the method ``B3LYP``.

``route_level.route_method_basis`` named it ``#B3LYP``, so ``route_contradicts_level`` reported a route/level
contradiction for the job's own level and the calculation was left out (``level_contradicted_by_route``).
"""

import logging

import pytest

from test_arc_schema_1_3_levels import _adapter, _calcs, _doc13, _species_payload

SP_LEVEL = {"method": "b3lyp", "basis": "def2tzvp"}


def _doc(route, level=None):
    doc = _doc13()
    record = doc["species"][0]
    record["levels"]["sp"] = dict(level or SP_LEVEL)
    record["sp_route"] = route
    record["ess_software"]["sp"] = "gaussian"
    record["ess_versions"]["sp"] = "Gaussian 16, Revision A.03"
    return doc, record["label"]


def _contradicted(tmp_path, caplog, route, level=None):
    """Whether the species builder skipped the sp calculation for a route/level contradiction (it logs it)."""
    doc, label = _doc(route, level)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        _calcs(_species_payload(_adapter(tmp_path), doc, label, []))
    return "level_contradicted_by_route" in caplog.text


@pytest.mark.parametrize("route", [
    "#B3LYP/def2tzvp scf=(tight)", "#b3lyp/def2tzvp", "#P B3LYP/def2tzvp", "#p b3lyp/def2tzvp", "#N b3lyp/def2tzvp",
    "#t b3lyp/def2tzvp", "# b3lyp/def2tzvp", "#UB3LYP/def2tzvp scf=(tight)",
])
def test_a_route_with_or_without_a_space_after_the_hash_does_not_contradict_its_level(tmp_path, caplog, route):
    assert not _contradicted(tmp_path, caplog, route)


@pytest.mark.parametrize("route", ["#B3LYP/def2svp", "#PBE1PBE/def2tzvp", "#P PBE1PBE/def2tzvp", "#rpbe/def2tzvp"])
def test_a_route_naming_another_method_or_basis_is_still_a_contradiction(tmp_path, caplog, route):
    assert _contradicted(tmp_path, caplog, route)


def test_pbe1pbe_with_no_space_after_the_hash_is_the_method_pbe1pbe_not_a_print_level(tmp_path, caplog):
    level = {"method": "pbe1pbe", "basis": "def2tzvp"}
    for route in ("#PBE1PBE/def2tzvp", "#pbe1pbe/def2tzvp", "#P PBE1PBE/def2tzvp"):
        assert not _contradicted(tmp_path, caplog, route, level), route
