"""The live gate's reads under TCKDB's reference-tier wall.

A thermo, kinetics, statmech, transport or network solve record that no calculation with an output file backs
is reference tier. TCKDB leaves it out of every list (and counts it in ``reference_tier.not_shown``) and answers a
read of it by id with 404 ``record_is_reference_tier`` unless the request says ``include_reference=true``. The gate
reads back what an upload stored and counts rows before and after a replay, so a record that is reference tier
must neither fail the read nor go uncounted.

The real client over a mock transport: the mapping from the 404 to ``TCKDBReferenceTierError`` is the client's.
"""

from __future__ import annotations

import time

import httpx
import pytest
from tckdb_client import TCKDBClient
from tckdb_client.errors import TCKDBReferenceTierError

from tckdb_core.testing.live import LiveTCKDB

REFERENCE_TIER_404 = {
    "code": "record_is_reference_tier",
    "message": "The record exists and is reference tier; read it with include_reference=true.",
    "context": {"record_type": "thermo", "include_with": "include_reference=true"},
}


def _gate(handler) -> tuple[LiveTCKDB, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = TCKDBClient("http://tckdb.invalid/api/v1", api_key="k", transport=httpx.MockTransport(recording))
    return LiveTCKDB(url="http://tckdb.invalid/api/v1", client=client), seen


def test_a_read_by_id_of_a_reference_tier_record_is_not_retried_as_if_it_were_not_yet_committed(monkeypatch):
    # ``get`` retries a 404 for up to READ_TIMEOUT_S because a commit may lag the response; this 404 is an answer.
    monkeypatch.setattr(time, "sleep", lambda _s: pytest.fail("a reference-tier 404 was waited on"))
    gate, seen = _gate(lambda request: httpx.Response(404, json=REFERENCE_TIER_404))

    with pytest.raises(TCKDBReferenceTierError) as raised:
        gate.get("/thermo/7")

    assert len(seen) == 1
    assert raised.value.record_type == "thermo"


def test_a_plain_404_is_still_retried_until_the_commit_lands(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    answers = iter([httpx.Response(404, json={"code": "resource_not_found", "message": "no"}),
                    httpx.Response(200, json={"id": 7})])
    gate, seen = _gate(lambda request: next(answers))

    assert gate.get("/thermo/7") == {"id": 7}
    assert len(seen) == 2


def test_the_switch_reads_a_reference_tier_record_in_the_ordinary_body():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("include_reference") == "true":
            return httpx.Response(200, json={"id": 7}, headers={"X-TCKDB-Record-Tier": "reference"})
        return httpx.Response(404, json=REFERENCE_TIER_404)

    gate, seen = _gate(handler)

    assert gate.get("/thermo/7", include_reference="true") == {"id": 7}
    assert seen[0].url.params["include_reference"] == "true"


def test_a_count_of_a_product_list_includes_the_records_the_wall_left_out():
    body = {"items": [], "total": 3, "skip": 0, "limit": 1, "reference_tier": {"not_shown": 2}}
    gate, _ = _gate(lambda request: httpx.Response(200, json=body))

    assert gate.total("/thermo") == 5


def test_a_count_of_a_list_with_no_wall_is_its_total():
    body = {"items": [], "total": 3, "skip": 0, "limit": 1}
    gate, _ = _gate(lambda request: httpx.Response(200, json=body))

    assert gate.total("/calculations") == 3


def _browse(count_reference_only: int) -> dict:
    return {"records": [], "request": {"reference_tier": {"not_shown": count_reference_only, "counted": "entries"}}}


def test_a_snapshot_counts_the_species_and_reaction_entries_the_wall_left_out(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/scientific/species/browse"):
            return httpx.Response(200, json=_browse(4))
        if path.endswith("/scientific/reactions/browse"):
            return httpx.Response(200, json=_browse(1))
        if path.endswith("/scientific/artifacts/search"):
            return httpx.Response(200, json={"pagination": {"total": 0}})
        if path.endswith("/calculations"):
            return httpx.Response(200, json={"items": [], "total": 0})
        return httpx.Response(200, json={"items": [], "total": 0})

    gate, _ = _gate(handler)
    snapshot = gate.counts()

    assert snapshot["species_entries_reference_only"] == 4
    assert snapshot["reaction_entries_reference_only"] == 1

