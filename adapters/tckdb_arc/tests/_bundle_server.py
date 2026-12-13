"""A stub TCKDB for the bundle routes: it names every calculation of a bundle and takes its logs afterwards.

``BundleServer`` stands in for ``TCKDBClient`` (hand it to the adapter through ``client_factory``).
A POST to ``/uploads/computed-reaction`` is answered with ``calculation_key_refs`` (one ``calc_`` ref per
calculation of the request), a POST to ``/uploads/computed-species`` with the conformer's primary and
additional calculations, and a POST to ``/calculations/<ref>/artifacts`` with an accepted batch, so a test
sees which files reached which calculation. ``refuse`` maps a calculation key (or ``"*"``) to the error
the artifact route raises for it, ``no_refs`` withholds the refs, and ``bundle_error`` makes the bundle
POST itself fail.
"""

from __future__ import annotations

from typing import Any

from tckdb_core.testing.stubs import StubResponse


def calculations_of(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Every calculation block of a bundle request (a dict with a ``key``, a ``type`` and a software release)."""
    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "key" in node and "type" in node and "software_release" in node:
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return found


def ref_for(key: str) -> str:
    return f"calc_{key}"


class BundleServer:
    def __init__(self, *, refuse=None, no_refs=False, bundle_error=None):
        self.calls: list[dict[str, Any]] = []
        self.refuse = dict(refuse or {})
        self.no_refs = no_refs
        self.bundle_error = bundle_error
        self.closed = False

    # -- what a test reads --------------------------------------------------------------
    def bundle_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["path"].startswith("/uploads/")]

    def artifact_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["path"].startswith("/calculations/")]

    def posted(self) -> dict[str, list[str]]:
        """Calculation ref -> the file names posted to it (every attempt, in order)."""
        out: dict[str, list[str]] = {}
        for call in self.artifact_calls():
            ref = call["path"].split("/")[2]
            out.setdefault(ref, []).extend(a["filename"] for a in call["json"]["artifacts"])
        return out

    # -- the client interface -----------------------------------------------------------
    def request_json(self, method, path, *, json=None, authenticated=True, idempotency_key=None):
        self.calls.append(dict(method=method, path=path, json=json, idempotency_key=idempotency_key))
        if path == "/readyz":
            return StubResponse({"status": "ready", "alembic_revision": "test"}, status_code=200)
        if path.startswith("/uploads/"):
            if self.bundle_error is not None:
                raise self.bundle_error
            return StubResponse(self._bundle_response(path, json))
        if path.startswith("/calculations/"):
            ref = path.split("/")[2]
            key = ref.removeprefix("calc_")
            error = self.refuse.get(key) or self.refuse.get("*")
            if error is not None:
                raise error
            return StubResponse({
                "calculation_ref": ref,
                "artifacts": [{"artifact_ref": f"art_{ref}_{i}"} for i, _ in enumerate(json["artifacts"])],
                "warnings": [],
            })
        raise AssertionError(f"unexpected path {path}")

    def _bundle_response(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        keys = list(dict.fromkeys(calc["key"] for calc in calculations_of(payload)))
        if "computed-reaction" in path:
            refs = {} if self.no_refs else {key: ref_for(key) for key in keys}
            return {"type": "computed_reaction", "submission_ref": "sub_1", "calculation_key_refs": refs}
        calcs = [
            {"key": key, "calculation_id": n, "type": "opt", "role": "additional",
             **({} if self.no_refs else {"calculation_ref": ref_for(key)})}
            for n, key in enumerate(keys)
        ]
        primary, additional = (calcs[0], calcs[1:]) if calcs else (None, [])
        return {
            "species_entry_id": 1, "type": "computed_species", "submission_ref": "sub_1",
            "conformers": [{"key": "conf0", "primary_calculation": primary, "additional_calculations": additional}],
        }

    def close(self):
        self.closed = True
