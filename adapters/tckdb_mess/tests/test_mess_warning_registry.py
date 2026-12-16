"""The warning-code registry, the generated ``MESS_WARNING_CODES.md`` and the way readers use the codes."""

import ast
import re
from pathlib import Path

import tckdb_mess
from tckdb_mess import warning_codes
from tckdb_mess.warning_codes import MessReadErrorCode, MessWarning
from tckdb_core.ess_logs import EssLogReadCode
from tckdb_core.warning_codes import CoreWarning

REPO = Path(__file__).resolve().parents[3]
PACKAGE = Path(tckdb_mess.__file__).resolve().parent
ALIASES = {"E": MessReadErrorCode, "MessReadErrorCode": MessReadErrorCode, "W": MessWarning, "MessWarning": MessWarning}


def _sources():
    return {p: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(PACKAGE.glob("*.py")) if p.name != "warning_codes.py"}


def test_the_registries_are_well_formed_and_disjoint():
    codes = [m.value for enum in (MessReadErrorCode, MessWarning) for m in enum]
    assert len(codes) == len(set(codes)), "a code is registered twice"
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", c) for c in codes)
    assert not set(codes) & {m.value for m in CoreWarning}, "a code is in the core registry too"
    for enum in (MessReadErrorCode, MessWarning):
        for member in enum:
            assert member.description.strip() and "\n" not in member.description, member.name
            assert member.description.isascii() and member.value.isascii(), member.name
            assert type(member.value) is str


def test_error_codes_carry_their_tool_prefix():
    """``ess_log_not_usable`` and ``barrierless_method_not_supported`` are the two codes the design names without the
    tool's prefix (the first is about the ESS log, the second about the TCKDB method)."""
    for member in MessReadErrorCode:
        assert member.value.startswith(("mess_", "varecof_", "ess_log_", "barrierless_")), member.name
    assert [m.value for m in MessReadErrorCode if not m.value.startswith(("mess_", "varecof_"))] == [
        "ess_log_not_usable", "barrierless_method_not_supported"]


def test_the_generated_page_is_current():
    page = REPO / warning_codes.DOC_RELATIVE_PATH
    assert page.read_text(encoding="utf-8") == warning_codes.render_markdown(), (
        "docs/contract/MESS_WARNING_CODES.md is stale; run `python tools/gen_warning_codes.py`")


def test_the_page_lists_every_code_then_the_cores_then_the_log_readers():
    text = warning_codes.render_markdown()
    for enum in (MessReadErrorCode, MessWarning, CoreWarning, EssLogReadCode):
        for member in enum:
            assert f"| `{member.value}` |" in text, member.name
    assert (text.index("## Read errors") < text.index("## Read findings") < text.index("## Shared upload code")
            < text.index("## ESS log read codes"))


def test_the_ess_log_read_codes_are_well_formed_and_not_the_packages_own():
    """The package surfaces the core's reader codes as ``context.reader_code`` of ``ess_log_not_usable``."""
    own = {m.value for enum in (MessReadErrorCode, MessWarning) for m in enum}
    values = [m.value for m in EssLogReadCode]
    assert len(values) == len(set(values)) and not set(values) & own
    for member in EssLogReadCode:
        assert member.description.strip() and "\n" not in member.description and member.description.isascii(), member.name
    assert not set(values) & {m.value for m in CoreWarning}


def test_every_registered_code_is_used_by_a_reader():
    used = {enum_name: set() for enum_name in ("MessReadErrorCode", "MessWarning")}
    for tree in _sources().values():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ALIASES:
                enum = ALIASES[node.value.id]
                assert hasattr(enum, node.attr), f"{node.value.id}.{node.attr} is not a registered code"
                used[enum.__name__].add(node.attr)
    assert used["MessReadErrorCode"] == {m.name for m in MessReadErrorCode}, (
        {m.name for m in MessReadErrorCode} - used["MessReadErrorCode"])
    assert used["MessWarning"] == {m.name for m in MessWarning}, {m.name for m in MessWarning} - used["MessWarning"]


def test_every_finding_and_every_error_names_a_registry_member():
    """``warn(...)`` takes a MessWarning member and ``MessReadError(...)``/``fail(...)`` a MessReadErrorCode member:
    never a literal string, never a variable that could hold one."""
    checked = 0
    for path, tree in _sources().items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if func == "warn":
                index, enum = 1, "W"
            elif func == "find":  # ``_Sink.find(W.X, ...)`` of checks.py
                index, enum = 0, "W"
            elif func in ("MessReadError", "fail", "_fail", "reject", "Refusal") and path.name != "errors.py":
                index, enum = 0, "E"
            else:
                continue
            first = node.args[index]
            member = (isinstance(first, ast.Attribute) and isinstance(first.value, ast.Name)
                      and first.value.id in ALIASES and ALIASES[first.value.id] is ALIASES[enum])
            # the helpers that take the code as a parameter (``def _fail(self, code, ...)``) pass it on, as does a
            # refusal that raises itself (``self.code``)
            forwarded = ((isinstance(first, ast.Name) and first.id == "code")
                         or (isinstance(first, ast.Attribute) and isinstance(first.value, ast.Name)
                             and first.value.id == "self" and first.attr == "code"))
            assert member or forwarded, f"{path.name}:{node.lineno}"
            checked += 1
    assert checked >= 100


def test_no_reader_builds_a_warning_dict_by_hand():
    for path, tree in _sources().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
                assert not {"code", "message", "field", "context"} <= keys, f"{path.name}:{node.lineno}"
