"""How ``tckdb-qcschema export`` meets a transient failure while it walks a scan's points.

TCKDB answers a statement timeout while it reads a page with 503 ``query_timeout``; it answers 422
``invalid_cursor`` only for a cursor whose values do not fit the sort. The export pages a scan with
``offset`` and ``limit`` (never a cursor), so ``invalid_cursor`` cannot arise here, but a timeout can.
The command's client carries the client's ``RetryPolicy``, which replays a GET on 503: the same page is
requested again and the walk is not started over.

A real local HTTP server rather than a stub client: the retry is the real ``tckdb_client`` logic, and
the command builds its own client.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from tckdb_qcschema import scan_export
from tckdb_qcschema.cli import main

CASE = Path(__file__).parent / "fixtures" / "reads_scan" / "torsiondrive_v1"
TIMEOUT_BODY = {
    "code": "query_timeout",
    "message": "The database cancelled the statement because it ran too long.",
}


class _Backend:
    """The pinned read bodies of one scan, served by the paths the client requests."""

    def __init__(self, *, fail_page: tuple[int, int] | None = None, fail_code: str = "query_timeout") -> None:
        self.calculation = json.loads((CASE / "calculation.json").read_text())
        self.scan = json.loads((CASE / "scan.json").read_text())
        self.geometries = json.loads((CASE / "geometries.json").read_text())
        self.legacy = json.loads((CASE / "legacy_geometries.json").read_text())
        #: ``(offset, number of times to fail)``: that page of the scan answers 503 so many times.
        self.fail_page = fail_page
        self.fail_code = fail_code
        self.scan_offsets: list[int] = []

    def answer(self, path: str) -> tuple[int, dict]:
        split = urlsplit(path)
        query = parse_qs(split.query)
        route = split.path.removeprefix("/api/v1")
        if route.endswith("/scan"):
            offset, limit = int(query["offset"][0]), int(query["limit"][0])
            self.scan_offsets.append(offset)
            if self.fail_page and self.fail_page[0] == offset and self.fail_page[1] > 0:
                self.fail_page = (offset, self.fail_page[1] - 1)
                return 503, {**TIMEOUT_BODY, "code": self.fail_code}
            page = json.loads(json.dumps(self.scan))
            points = page["points"]
            page["points"] = points[offset : offset + limit]
            page["pagination"] = dict(
                page["pagination"], offset=offset, limit=limit, returned=len(page["points"]), total=len(points)
            )
            return 200, page
        if route.startswith("/scientific/calculations/"):
            return 200, self.calculation
        if route.startswith("/scientific/geometries/"):
            return 200, self.geometries[route.rsplit("/", 1)[1]]
        if route == "/geometries":
            return 200, self.legacy[f"/geometries?{split.query}"]
        return 404, {"code": "resource_not_found", "message": route}


@pytest.fixture
def serve() -> Iterator:
    servers: list[ThreadingHTTPServer] = []

    def start(backend: _Backend) -> str:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server API
                status, body = backend.answer(self.path)
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}/api/v1"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _export(base_url: str, capsys) -> tuple[int, dict | None, str]:
    code = main(["export", "calc_scan", "--base-url", base_url, "--json"])
    captured = capsys.readouterr()
    document = json.loads(captured.out) if code == 0 else None
    return code, document, captured.err


@pytest.fixture(autouse=True)
def _two_points_a_page(monkeypatch):
    # The fixture scan has four points; two a page makes the walk cross a page boundary.
    monkeypatch.setattr(scan_export, "_PAGE_LIMIT", 2)
    # The per-atom isotope read is a legacy route, which wants a key.
    monkeypatch.setenv("TCKDB_API_KEY", "test-key")


def test_a_scan_with_no_timeout_walks_each_page_once(serve, capsys):
    backend = _Backend()
    code, document, err = _export(serve(backend), capsys)
    assert code == 0, err
    assert backend.scan_offsets == [0, 2]
    assert document is not None and document["schema_name"] == "qcschema_torsion_drive_result"


def test_a_503_query_timeout_on_a_later_page_replays_that_page_and_not_the_walk(serve, capsys):
    clean = _Backend()
    _, expected, _ = _export(serve(clean), capsys)

    backend = _Backend(fail_page=(2, 1))
    code, document, err = _export(serve(backend), capsys)

    assert code == 0, err
    # The page at offset 2 was asked twice (the 503, then the replay); the first page was not asked again.
    assert backend.scan_offsets == [0, 2, 2]
    assert document == expected


def test_a_timeout_that_persists_ends_the_export_with_one_error_line(serve, capsys):
    # The client's policy makes three attempts; a fourth answer is never asked for.
    backend = _Backend(fail_page=(2, 99))
    code, document, err = _export(serve(backend), capsys)

    assert code == 1 and document is None
    assert backend.scan_offsets == [0, 2, 2, 2]
    assert "Traceback" not in err
    assert "query_timeout" in err


def test_a_422_on_a_page_is_requested_once_and_not_replayed(serve, capsys):
    # TCKDB answers 422 ``invalid_cursor`` for a cursor whose values do not fit the sort; such a page can never
    # succeed, so the client's policy (which replays only a 503) requests it once. This export pages by offset, so
    # the body is served on its scan route to stand for any 422.
    class _Invalid(_Backend):
        def answer(self, path):
            status, body = super().answer(path)
            if status == 503:
                return 422, body
            return status, body

    backend = _Invalid(fail_page=(2, 99), fail_code="invalid_cursor")
    code, _, err = _export(serve(backend), capsys)

    assert code == 1
    assert backend.scan_offsets == [0, 2]
    assert "invalid_cursor" in err


# --- the routes an export reads, and the reference-tier wall -------------------------------------------------
#
# TCKDB's reference-tier wall (``include_reference``) covers product records: thermo, kinetics, statmech,
# transport and network solves. An export reads a calculation, its geometries and its Hessian, and searches for a
# same-level single point, none of which is a product record, so no request carries ``include_reference`` and
# nothing reads ``reference_*``. The test runs the real client over a mock transport, so a parameter the client no
# longer takes, or one the adapter starts sending, shows up here.

READS = Path(__file__).parent / "fixtures" / "reads"
WALL_PARAMETERS = {"include_reference", "include_reported", "reference_offset", "reference_limit", "reference_cursor"}


def _mock_backend(case: str, requests: list[tuple[str, dict]], search=None, methods: list[str] | None = None):
    """The read bodies of ``case`` over ``httpx.MockTransport``; ``search(request)`` answers the single-point search."""
    import httpx

    calculation = json.loads((READS / case / "calculation.json").read_text())
    geometries = json.loads((READS / case / "geometries.json").read_text())
    hessian = json.loads((READS / case / "hessian.json").read_text())
    legacy = json.loads((READS / case / "legacy_geometry.json").read_text())
    methods = methods if methods is not None else []  # the HTTP method of each request, in order

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        requests.append((path, dict(request.url.params)))
        methods.append(request.method)
        if path.startswith("/scientific/calculations/search"):
            return search(request) if search else httpx.Response(200, json={"records": []})
        if path.startswith("/scientific/calculations/"):
            return httpx.Response(200, json=calculation)
        if path.startswith("/scientific/geometries/"):
            return httpx.Response(200, json=geometries[path.rsplit("/", 1)[1]])
        if path.endswith("/hessian"):
            return httpx.Response(hessian["status_code"], json=hessian["body"])
        full = path + ("?" + str(request.url.query, "ascii") if request.url.query else "")
        if full == legacy["request_path"]:
            return httpx.Response(200, json=legacy["response"])
        return httpx.Response(404, json={"code": "resource_not_found", "message": full})

    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    "case, calculation_ref, routes",
    [
        (
            "energy_v1",
            "calc_energy",
            {"/scientific/calculations/", "/scientific/geometries/", "/geometries", "/status"},
        ),
        (
            "hessian_v1",
            2,
            {
                "/scientific/calculations/",
                "/scientific/geometries/",
                "/geometries/",
                "/calculations/",
                "/scientific/calculations/search",
                "/status",
            },
        ),
    ],
)
def test_an_export_reads_no_product_record_and_sends_no_wall_parameter(case, calculation_ref, routes):
    from tckdb_client import TCKDBClient
    from tckdb_client.retry import RetryPolicy

    from tckdb_qcschema.exporter import export_calculation

    requests: list[tuple[str, dict]] = []
    with TCKDBClient(
        "http://tckdb.invalid/api/v1",
        api_key="test-key",
        transport=_mock_backend(case, requests),
        retry=RetryPolicy(sleep=lambda _s: None),
    ) as client:
        export_calculation(client, calculation_ref)

    assert requests
    for path, params in requests:
        assert not WALL_PARAMETERS & set(params), (path, params)
        assert not any(segment in path for segment in ("/thermo", "/kinetics", "/statmech", "/transport", "/solves")), path
        assert any(path.startswith(route) for route in routes), path


# --- the single-point search of a freq export -----------------------------------------------------------------
#
# A freq export looks for an sp calculation at the same level on the same conformer observation, to state
# ``properties.return_energy``. The client's ``search_calculations`` defaults to POST, which its RetryPolicy never
# replays, so the export asks with GET.

SP_FOUND = {"records": [{"results": {"sp": {"electronic_energy_hartree": -154.321}}}]}
SEARCH_PATH = "/scientific/calculations/search"


def _freq_export(search):
    from tckdb_client import TCKDBClient
    from tckdb_client.retry import RetryPolicy

    from tckdb_qcschema.exporter import export_calculation

    requests: list[tuple[str, dict]] = []
    methods: list[str] = []
    transport = _mock_backend("hessian_v1", requests, search, methods)
    with TCKDBClient(
        "http://tckdb.invalid/api/v1", api_key="test-key", transport=transport, retry=RetryPolicy(sleep=lambda _s: None)
    ) as client:
        document = export_calculation(client, 2)
    searches = [(m, p) for m, (path, p) in zip(methods, requests) if path == SEARCH_PATH]
    return document, searches


def test_a_503_on_the_single_point_search_is_replayed_and_the_energy_is_kept():
    import httpx

    answers = iter([httpx.Response(503, json=TIMEOUT_BODY), httpx.Response(200, json=SP_FOUND)])
    document, searches = _freq_export(lambda _request: next(answers))

    assert document["properties"]["return_energy"] == -154.321
    assert [method for method, _ in searches] == ["GET", "GET"]
    first = searches[0][1]
    assert first["calculation_type"] == "sp" and first["include"] == "results"
    assert {"conformer_observation_ref", "lot_ref"} <= set(first)
    assert searches[1][1] == first


def test_a_search_that_keeps_failing_leaves_the_energy_out_and_says_so(caplog):
    import httpx

    with caplog.at_level("WARNING", logger="tckdb_qcschema.exporter"):
        document, searches = _freq_export(lambda _request: httpx.Response(503, json=TIMEOUT_BODY))

    assert "return_energy" not in document["properties"]
    assert len(searches) == 3
    (message,) = [r.getMessage() for r in caplog.records if r.name == "tckdb_qcschema.exporter"]
    assert "return_energy" in message and "TCKDBHTTPError" in message
    assert message.isascii()


def test_a_422_from_the_search_is_not_replayed():
    import httpx

    document, searches = _freq_export(
        lambda _request: httpx.Response(422, json={"code": "invalid_query", "message": "no"})
    )
    assert "return_energy" not in document["properties"]
    assert len(searches) == 1


def test_a_defect_in_the_search_is_not_hidden(monkeypatch):
    from tckdb_client import TCKDBClient

    from tckdb_qcschema.exporter import export_calculation

    requests: list[tuple[str, dict]] = []

    def broken(*_args, **_kwargs):
        raise TypeError("search_calculations() got an unexpected keyword argument")

    with TCKDBClient("http://tckdb.invalid/api/v1", api_key="test-key", transport=_mock_backend("hessian_v1", requests)) as client:
        monkeypatch.setattr(client, "search_calculations", broken)
        with pytest.raises(TypeError):
            export_calculation(client, 2)
