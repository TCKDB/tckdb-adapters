"""The CHEMKIN warning-code registry, its generated page and the shape of what is emitted."""

import ast
import dataclasses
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
    "duplicate_group_not_sent",
    "duplicate_marker_without_partner",
    "undeclared_repeat",
    "kinetics_not_sent_a_not_positive",
    "kinetics_not_sent_sum_not_positive",
    "kinetics_not_sent_sum_units_differ",
    "kinetics_sum_not_positive_in_window",
    "kinetics_sum_near_cancellation",
    "kinetics_not_sent_server_rule",
    "kinetics_server_warning",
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


def _coded_calls():
    """``(module name, Call)`` for every call of ``coded`` in the package."""
    for path, tree in _sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "coded":
                yield path.name, node


def _code_argument(call):
    """The node passed as ``coded``'s ``code``, positionally or by keyword."""
    if call.args:
        return call.args[0]
    for keyword in call.keywords:
        if keyword.arg == "code":
            return keyword.value
    return None


def _member_name(code):
    """``X`` for the node ``ChemkinWarning.X``, else ``None``."""
    if isinstance(code, ast.Attribute) and isinstance(code.value, ast.Name) and code.value.id == "ChemkinWarning":
        return code.attr
    return None


def test_the_code_of_a_call_is_read_whether_it_is_positional_or_a_keyword():
    for source in ("coded(ChemkinWarning.UNDECLARED_REPEAT, 'm')",
                   "coded(code=ChemkinWarning.UNDECLARED_REPEAT, message='m')",
                   "coded(message='m', code=ChemkinWarning.UNDECLARED_REPEAT)"):
        call = ast.parse(source, mode="eval").body
        assert _member_name(_code_argument(call)) == "UNDECLARED_REPEAT", source


def test_every_registered_code_is_emitted_somewhere_in_the_adapter():
    """No dead entries: each member is passed to ``coded`` by some module of the package."""
    emitted = {_member_name(_code_argument(call)) for _, call in _coded_calls()}
    registered = {member.name for member in ChemkinWarning}
    assert registered - emitted == set(), f"registered but never emitted: {sorted(registered - emitted)}"


def test_every_emission_names_a_registered_member():
    calls = list(_coded_calls())
    assert len(calls) >= len(ChemkinWarning)
    for name, call in calls:
        member = _member_name(_code_argument(call))
        assert member in ChemkinWarning.__members__, f"{name} line {call.lineno}: the code is not a ChemkinWarning member"


#: The names a warning list is held under in the package: ``warnings`` (a local list, ``BuiltPayloads``,
#: ``NormalizedReaction``), ``parse_warnings`` (``Mechanism``) and, in the parser only, the ``notes`` parameter
#: that ``Mechanism.parse_warnings`` is passed as. The ``notes`` of ``cli.py`` (lines printed to stderr) and of
#: ``payloads.py`` (the notes column of a result row) are not warnings.
WARNING_LISTS = {"warnings", "parse_warnings"}
NOTES_ARE_WARNINGS_IN = {"parser.py"}

#: Functions that return coded warning text (a string) or a list of it; each is checked below.
CODED_TEXT_HELPERS = {"_orphan_message", "_ruled_note", "_skipped_note", "withheld_message", "stored_warning_message"}
CODED_LIST_HELPERS = {"duplicate_flag_warnings", "one_species_warnings"}


def _receiver_name(call):
    receiver = call.func.value
    if isinstance(receiver, ast.Name):
        return receiver.id
    if isinstance(receiver, ast.Attribute):
        return receiver.attr
    return None


def _is_coded_text(node):
    """Whether ``node`` is a ``coded(...)`` call, a known helper's result or a pass-through of a warning list."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id == "coded" or node.func.id in CODED_TEXT_HELPERS | CODED_LIST_HELPERS
    # ``rxn.warnings``, ``m.warnings``, ``mech.parse_warnings``: lists whose members were checked where they were added.
    return isinstance(node, ast.Attribute) and node.attr in WARNING_LISTS


def _warning_sink_calls():
    for path, tree in _sources():
        sinks = WARNING_LISTS | ({"notes"} if path.name in NOTES_ARE_WARNINGS_IN else set())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("append", "extend") and _receiver_name(node) in sinks):
                yield path.name, node


def test_every_warning_added_to_a_warning_list_is_coded_text():
    """An uncoded ``warnings.append("text")``, or a hand-built ``f"[{code}] text"``, is not caught by a run."""
    calls = list(_warning_sink_calls())
    assert len(calls) >= 12, "the scan found too few warning sinks; the receiver names changed"
    for name, call in calls:
        assert call.args and _is_coded_text(call.args[0]), (
            f"{name} line {call.lineno}: a warning is added that is not coded(...), a known helper or a warning list")


def test_the_helpers_that_return_coded_text_return_nothing_else():
    functions = {node.name: node for _, tree in _sources() for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name in CODED_TEXT_HELPERS | CODED_LIST_HELPERS}
    assert set(functions) == CODED_TEXT_HELPERS | CODED_LIST_HELPERS
    for name in CODED_TEXT_HELPERS:
        returns = [n for n in ast.walk(functions[name]) if isinstance(n, ast.Return)]
        assert returns, name
        for node in returns:
            assert (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "coded"), f"{name} line {node.lineno} returns text that is not coded(...)"
    # The list helpers build their list only through the checked sinks above (``warnings``).
    for name in CODED_LIST_HELPERS:
        assert any(isinstance(n, ast.Return) and isinstance(n.value, ast.Name) and n.value.id == "warnings"
                   for n in ast.walk(functions[name])), name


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
    mech.reactions.append(dataclasses.replace(mech.reactions[0], line_no=99))  # an undeclared repeat of R1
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
