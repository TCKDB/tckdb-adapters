"""The README's call that writes an imported mechanism back out matches the pinned client.

TCKDB's reference-tier wall keeps an imported mechanism's records (no calculations behind them) out of every
export unless the request names them and sends ``include_reference``. The README shows that call; it is parsed
here and bound to the real ``TCKDBClient.export_chemkin`` signature, so a renamed or removed parameter fails
the suite instead of leaving the README wrong.
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

from tckdb_client import TCKDBClient

README = Path(__file__).resolve().parents[1] / "README.md"


def _documented_export_call() -> ast.Call:
    section = README.read_text(encoding="utf-8").split("## What TCKDB makes of an imported mechanism", 1)[1]
    blocks = re.findall(r"```python\n(.*?)```", section.split("\n## ", 1)[0], flags=re.DOTALL)
    calls = [
        node
        for block in blocks
        for node in ast.walk(ast.parse(block))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "export_chemkin"
    ]
    assert len(calls) == 1, "the README section shows exactly one export_chemkin call"
    return calls[0]


def test_the_documented_export_call_binds_to_the_client_signature():
    call = _documented_export_call()
    keywords = {kw.arg: kw.value for kw in call.keywords}
    inspect.signature(TCKDBClient.export_chemkin).bind(None, *call.args, **{name: None for name in keywords})


def test_the_documented_export_call_names_the_records_and_the_switch():
    keywords = {kw.arg: ast.literal_eval(kw.value) if isinstance(kw.value, ast.Constant) else None
                for kw in _documented_export_call().keywords}
    assert keywords["include_reference"] is True
    assert keywords["min_review_status"] == "not_reviewed"
    assert {"thermo_refs", "kinetics_refs"} <= set(keywords)
