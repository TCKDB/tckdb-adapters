"""The kinetics blocks the ARC adapter builds from its fixtures, pinned.

The producer-agnostic parts of the kinetics block live in ``tckdb_core.kinetics_block``; this pins what the
adapter sends through them: the kinetics blocks of the three fixture documents that carry a rate, the sidecar
warnings that concern the kinetics block, and the idempotency key of each upload (a hash of the whole payload,
so a change to anything in the payload moves it). A change to a block is a change to what the adapter sends: read
the diff, update ``docs/contract/ARC_MAPPING.md`` and regenerate the snapshot with
``TCKDB_UPDATE_SNAPSHOT=1 python -m pytest -p no:xdist -p no:cacheprovider tests/test_kinetics_block_snapshot.py``.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

from tckdb_arc.adapter import TCKDBAdapter
from tckdb_arc.config import TCKDBConfig
from tckdb_arc.sweep import run_upload_sweep

FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOT = FIXTURES / "kinetics_blocks_snapshot.json"
DOCUMENTS = [
    "arc_1_3_samples/reaction_kinetics.output.yml",
    "arc_1_3_samples_ebc88ec8/reaction_kinetics.output.yml",
    "arc_1_4_qchem_spin/output.yml",
]


class _NoClient:
    def __getattr__(self, name):
        raise AssertionError(f"offline sweep used the client: {name}")


def _built(document: str, tmp_path: Path) -> dict:
    source = FIXTURES / document
    project = tmp_path / "project"
    shutil.copytree(source.parent, project)
    (project / "output").mkdir(exist_ok=True)
    for extra in ("parser_evidence.json", "tckdb_evidence.json"):
        if (source.parent / extra).exists():
            shutil.copy(source.parent / extra, project / "output" / extra)
    payload_dir = tmp_path / "payloads"
    config = TCKDBConfig(
        enabled=True, base_url="http://localhost:8000/api/v1", payload_dir=str(payload_dir),
        api_key_env="X_NO_SUCH_API_KEY", project_label="snapshot", upload_mode="computed_reaction",
        upload=False, preflight=False)
    adapter = TCKDBAdapter(config, project_directory=str(project), client_factory=lambda c, k: _NoClient())
    run_upload_sweep(adapter=adapter, project_directory=str(project), tckdb_config=config,
                     output_path=str(project / source.name))
    out = {}
    for payload_path in sorted((payload_dir / "computed_reaction").glob("*.payload.json")):
        sidecar = json.loads(payload_path.with_name(payload_path.name.replace(".payload.", ".meta.")).read_text())
        payload = json.loads(payload_path.read_text())
        out[payload_path.name.removesuffix(".payload.json")] = {
            "kinetics": payload.get("kinetics"),
            "kinetics_warnings": [w for w in sidecar["warnings"] if str(w.get("field") or "").startswith("kinetics[")],
            "idempotency_key": sidecar["idempotency_key"],
        }
    return out


def _current(tmp_path: Path) -> dict:
    result = {}
    for index, document in enumerate(DOCUMENTS):
        result[document] = _built(document, tmp_path / str(index))
    return result


def test_the_kinetics_blocks_the_adapter_builds_from_its_fixtures_are_unchanged(tmp_path):
    current = _current(tmp_path)
    # the fixtures must carry rates, or the snapshot pins nothing
    assert sum(len(r["kinetics"] or []) for doc in current.values() for r in doc.values()) == 3
    if os.environ.get("TCKDB_UPDATE_SNAPSHOT") == "1":
        SNAPSHOT.write_text(json.dumps(current, indent=1, sort_keys=False) + "\n")
        pytest.skip("snapshot regenerated")
    assert current == json.loads(SNAPSHOT.read_text())
