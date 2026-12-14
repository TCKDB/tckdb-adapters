"""Every energy or frequency source of a species-owned thermo or statmech record reaches its own opt.

TCKDB judges the geometry validation of a species record's sources (thermo, statmech, transport, as for kinetics) on
the optimization each source ran on: the source itself when it is an opt, else the parent of its own ``freq_on`` or
``single_point_on`` edge, owned by the same species entry. A freq or sp that names no such edge reads as a source that
reaches no opt. The two bundle routes declare the edge on each calculation (``depends_on``); the conformer route has
no ``depends_on`` field, and the server infers the edge from the request's primary calculation when it is an opt. This
checks both, over the thermo and statmech links of the 1.3 thermo fixture on every route.
"""

import pytest

from test_arc_schema_1_3_thermo import _doc, build

EDGE_ROLES = {"freq": "freq_on", "sp": "single_point_on"}
ROUTES = ["computed_species", "conformer", "computed_reaction"]
LABELS = {"computed_species": ["sBuOH"], "conformer": ["sBuOH"], "computed_reaction": ["sBuOH", "nBuOH"]}


def _calcs(built):
    """``({key: calculation}, primary key)`` of one species' request."""
    if built.route == "computed_species":
        block = built.block["conformers"][0]
        primary = block["primary_calculation"]
        calcs = [primary, *block["additional_calculations"]]
    elif built.route == "computed_reaction":
        primary = built.block["conformers"][0]["calculation"]
        calcs = [primary, *built.block.get("calculations", [])]
    else:
        primary = built.block["calculation"]
        calcs = [primary, *built.block.get("additional_calculations", [])]
    return {c["key"]: c for c in calcs}, primary["key"]


@pytest.mark.parametrize("route", ROUTES)
def test_thermo_and_statmech_sources_reach_their_own_opt(tmp_path, route):
    checked = 0
    non_opt = 0
    for label in LABELS[route]:
        built = build(tmp_path, route, _doc(), label=label)
        calcs, primary_key = _calcs(built)
        assert calcs[primary_key]["type"] == "opt"
        for part in (built.thermo, built.statmech):
            links = (part or {}).get("source_calculations") or []
            for link in links:
                calc = calcs[link["calculation_key"]]
                if calc["type"] == "opt":
                    checked += 1
                    continue
                assert calc["type"] in EDGE_ROLES, calc["type"]
                non_opt += 1
                if route == "conformer":
                    # No depends_on on this route: the server infers the edge to the primary, which is an opt.
                    assert "depends_on" not in calc and calcs[primary_key]["type"] == "opt"
                else:
                    edges = [(e["role"], calcs[e["parent_calculation_key"]]["type"]) for e in calc["depends_on"]]
                    assert edges == [(EDGE_ROLES[calc["type"]], "opt")], (label, part is built.thermo, calc["key"])
                checked += 1
    assert checked >= 3 and non_opt >= 2, "the fixture must link a freq and an sp for this to mean anything"
