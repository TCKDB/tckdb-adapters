"""The CHEMKIN warning-code registry, its generated page and the shape of what is emitted."""

import ast
import re
from pathlib import Path

import pytest

from conftest import read
from tckdb_chemkin import warning_codes
from tckdb_chemkin.identity import IdentityResolver, parse_species_dictionary
from tckdb_chemkin.parser import parse_mechanism
from tckdb_chemkin.payloads import ImportConfig, build_all_payloads
from tckdb_chemkin.warning_codes import ChemkinWarning, coded

PACKAGE = Path(warning_codes.__file__).resolve().parent
REPO = Path(__file__).resolve().parents[3]
PREFIX = re.compile(r"^\[([a-z][a-z0-9_]*)\] ")

#: The codes this release registers, as sent. A change to this list is a change to the contract.
EXPECTED_CODES = [
    "thermo_not_sent_not_gas_phase",
    "thermo_blank_phase_read_as_gas",
    "thermo_comment_continuation_skipped",
    "thermo_rule_lines_skipped",
    "explicit_reverse_rate_dropped",
    "unsupported_aux_skipped",
    "duplicate_group_not_collapsed",
    "duplicate_marker_without_partner",
    "undeclared_repeat",
    "species_stored_as_one",
]


def _sources():
    """``(path, tree)`` of every module of the package except the registry itself."""
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name != "warning_codes.py":
            yield path, ast.parse(path.read_text())


def test_the_registry_is_well_formed():
    codes = [member.value for member in ChemkinWarning]
    assert codes == EXPECTED_CODES
    assert len(codes) == len(set(codes)), "a code is registered twice"
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", code) for code in codes)
    for member in ChemkinWarning:
        assert member.description.strip() and "\n" not in member.description, member.name
        assert member.description.isascii(), member.name
        assert type(member.value) is str


def test_every_registered_code_is_emitted_somewhere_in_the_adapter():
    """No dead entries: each member is passed to ``coded`` by some module of the package."""
    emitted = set()
    for _, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "coded":
                code = node.args[0]
                if isinstance(code, ast.Attribute) and isinstance(code.value, ast.Name) and code.value.id == "ChemkinWarning":
                    emitted.add(code.attr)
    registered = {member.name for member in ChemkinWarning}
    assert registered - emitted == set(), f"registered but never emitted: {sorted(registered - emitted)}"


def test_every_emission_names_a_registered_member():
    calls = []
    for path, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "coded":
                calls.append((path.name, node))
    assert len(calls) >= len(ChemkinWarning)
    for name, call in calls:
        code = call.args[0]
        ok = (isinstance(code, ast.Attribute) and isinstance(code.value, ast.Name)
              and code.value.id == "ChemkinWarning" and code.attr in ChemkinWarning.__members__)
        assert ok, f"{name} line {call.lineno}: the code is not a ChemkinWarning member"


def test_no_module_writes_a_code_prefix_by_hand():
    """A literal that starts ``[some_code] `` outside the registry would be a code the registry does not own."""
    for path, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not PREFIX.match(node.value), f"{path.name} line {node.lineno}: {node.value[:40]!r}"


def test_coded_prefixes_the_code_and_refuses_a_bare_string():
    assert coded(ChemkinWarning.UNDECLARED_REPEAT, "text.") == "[undeclared_repeat] text."
    with pytest.raises(TypeError):
        coded("undeclared_repeat", "text.")


def test_every_warning_a_run_emits_starts_with_a_registered_code():
    """A mechanism that draws most of the conditions: its warnings each carry a registry code."""
    mech = parse_mechanism(read("mini.inp"), thermo_text=read("therm.dat"))
    mech.thermo["H2O"].phase = "L"
    mech.thermo["CH4"].phase = ""
    resolver = IdentityResolver(rmg_dict=parse_species_dictionary(read("species_dictionary.txt")))
    built = build_all_payloads(mech, resolver, ImportConfig())
    codes = {PREFIX.match(w).group(1) for w in built.warnings}
    assert codes == {"undeclared_repeat", "unsupported_aux_skipped", "thermo_not_sent_not_gas_phase",
                     "thermo_blank_phase_read_as_gas"}
    assert codes <= {member.value for member in ChemkinWarning}
    assert all(w.isascii() for w in built.warnings)


def test_the_generated_document_is_current():
    path = REPO / warning_codes.DOC_RELATIVE_PATH
    if not path.parent.is_dir():
        pytest.skip("the repository's docs are not beside this package (installed from an sdist)")
    assert path.read_text() == warning_codes.render_markdown(), (
        f"{warning_codes.DOC_RELATIVE_PATH} is stale; run `python tools/gen_warning_codes.py`")
    for member in ChemkinWarning:
        assert f"| `{member.value}` |" in path.read_text()


def test_the_generator_lists_the_chemkin_document():
    """A forgotten ``DOCUMENTS`` entry would leave the page unchecked and unregenerated.

    The generator's source is read, not imported: importing it needs every listed adapter installed.
    """
    generator = REPO / "tools" / "gen_warning_codes.py"
    if not generator.is_file():
        pytest.skip("the repository's tools are not beside this package (installed from an sdist)")
    source = generator.read_text()
    assert "(chemkin_warning_codes.DOC_RELATIVE_PATH, chemkin_warning_codes.render_markdown)" in source
    assert "from tckdb_chemkin import warning_codes as chemkin_warning_codes" in source
    assert warning_codes.DOC_RELATIVE_PATH == "docs/contract/CHEMKIN_WARNING_CODES.md"
