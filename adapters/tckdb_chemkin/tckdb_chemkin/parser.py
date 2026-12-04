"""CHEMKIN lexer/parser -> raw AST (stage 1).

Pure text processing: no RDKit, no TCKDB imports. Parses a gas-phase CHEMKIN
mechanism (``ELEMENTS``/``SPECIES``/``THERMO``/``REACTIONS``) plus, optionally,
a separate ``therm.dat`` thermo file. A companion ``tran.dat`` parser lives in
``transport.py``.

The parser is deliberately forgiving about column alignment for reaction lines
(free format). A NASA-7 thermo card is read by its layout: a coefficient line is either
fixed-width (its numbers sit in 15-column fields) or free-format (whitespace-separated numbers),
decided once for the line and never mixed (see ``_read_coefficient_line``). The first line of a
card that RMG's or Arkane's writer shifted to the right for a species name of more than 16
characters is read too (see ``_first_line_layouts``).
"""

from __future__ import annotations

import functools
import math
import re

from .warning_codes import ChemkinWarning, coded
from .ast import (
    ChebyshevBlock,
    Mechanism,
    PlogPoint,
    Reaction,
    SpeciesDecl,
    ThermoEntry,
)
from .forms import (
    DEFAULT_A_CONC_BASIS,
    DEFAULT_EA_TOKEN,
    EA_TOKEN_TO_KJ_MOL,
    KNOWN_AUX_KEYWORDS,
    SURFACE_AUX_KEYWORDS,
    UNSUPPORTED_AUX_KEYWORDS,
)


class ChemkinParseError(ValueError):
    """Raised for structural problems the parser cannot recover from."""


_BLOCK_STARTS = {
    "ELEMENTS": "ELEMENTS",
    "ELEM": "ELEMENTS",
    "SPECIES": "SPECIES",
    "SPEC": "SPECIES",
    "THERMO": "THERMO",
    "THERM": "THERMO",  # RMG emits "THERM ALL"
    "THER": "THERMO",
    "REACTIONS": "REACTIONS",
    "REAC": "REACTIONS",
    "TRANSPORT": "TRANSPORT",
    "TRAN": "TRANSPORT",
}

# The sections of a surface mechanism (CHEMKIN's surface input): the sites and the bulk phases.
# A gas-phase mechanism has neither.
_SURFACE_SECTIONS = frozenset({"SITE", "BULK"})
# The sections that are a list of words: a whole-word ``END`` anywhere on a line of one closes it.
_WORD_LISTS = frozenset({"SPECIES", "ELEMENTS"})
_END_WORD_RE = re.compile(r"(?<!\S)END(?!\S)", re.IGNORECASE)
# The word ``SDEN`` of a site density (``SDEN/2.4830E-09/``), as a word of its own: at the start of the
# line or after a blank or a slash (not after ``-``, ``(`` or ``.``), and not the start of a longer word.
_SITE_DENSITY_RE = re.compile(r"(?<![^\s/])SDEN(?![A-Za-z0-9_])", re.IGNORECASE)
# A ``/name/`` group: a name between two slashes, as the section name of ``SITE/PT_SURFACE/``.
_SURFACE_NAME_RE = re.compile(r"/[^/]*/")
# What may follow the keyword after blanks in a header: a ``/name/`` group or the site density.
_SURFACE_HEADER_TAIL_RE = re.compile(r"\s+(?:/[^/]*/|SDEN(?![A-Za-z0-9_]))", re.IGNORECASE)
# A whole line of ``name/value/`` groups whose values are written like numbers (the digits, a point, an
# exponent letter and signs), whether or not the reader takes them for numbers: the shape of a list of
# collider efficiencies. A value such as ``PT`` (``SITE/PT/SDEN/2.7E-9/``) is not written like a number.
_EFFICIENCY_SHAPE_RE = re.compile(r"(?:\s*[^\s/]+\s*/\s*[+-]?[0-9.][0-9.EeDd+\-]*\s*/)+\s*")
# A slash group whose content is written like a number (``BULK C(D)/3.52/``, ``SITE PT(S)/1/``): the density
# of a site or a bulk phase. A title such as ``Site mechanism for Pt/Rh/Al2O3`` has no such group.
_NUMBER_GROUP_RE = re.compile(r"(?=(/\s*[+-]?[0-9.][0-9.EeDd+\-]*\s*/))")


def _has_a_named_number_group(rest: str) -> bool:
    """True when ``rest`` holds a slash group written like a number whose preceding token is a name.

    The token glued to the opening slash, or the one before it when only blanks sit between, must
    be a name: it is not written as a number (``C(D)/3.52/``, ``2C(D)/3.52/``, ``_PT(S)/1/`` and
    ``SDEN/2.7E-9/`` count; ``1/2/2020``, where ``/2/`` follows the number ``1``, does not) and
    holds no slash (a group glued to the one before it does not count).
    """
    for match in _NUMBER_GROUP_RE.finditer(rest):
        tokens = rest[: match.start()].split()
        if not tokens or "/" in tokens[-1]:
            continue
        try:
            _number(tokens[-1])
        except _BadNumber:
            return True
    return False


def _surface_section_keyword(stripped: str, current: str | None, end_follows: bool = False) -> str | None:
    """``SITE`` or ``BULK`` when ``stripped`` (a line without its comment) is the header of that section.

    The first word, up to a blank or a slash and in any case, must be the keyword. Where no
    section is open the line is a header when the keyword stands alone, or is followed directly
    by a name between slashes (``SITE/PT_SURFACE/``: a closing slash is required, so ``Bulk/gas
    mechanism`` is not one), or by blanks and then ``SDEN`` or a ``/name/`` group. A line that
    names no section is a header too when it carries a slash group written like a number
    whose token before the opening slash is a name, not a number (``BULK C(D)/3.52/``,
    ``SITE PT(S) H(S) SDEN/2.7E-9/``), or when its last word is ``END``
    (``BULK SI(D) END``), or when ``end_follows`` is true: the first later line whose first word
    is ``END``, a section keyword, ``SITE`` or ``BULK`` is an ``END`` (``BULK C(D) SI(D)`` and an
    ``END`` line after it), as a list of site or bulk species ends in CHEMKIN's surface input.
    Anything else that starts with the word (a title line such as ``Site mechanism for H2`` or
    ``Site mechanism for Pt/Rh/Al2O3``, or ``site measurements 1/2/2020``) is not a header and is ignored, as any line outside a
    section is.

    Inside an open section the keyword alone stays what it was: a species named ``SITE`` in a
    SPECIES section, or a card, reaction or efficiency list that starts with the name. There a
    line is a header when the keyword is followed directly by a ``/name/`` group or by blanks and a
    ``/name/`` group, or when the line states ``SDEN`` (so a header after a section that has no
    ``END`` is found whatever its form). In a REACTIONS section a line that is a list of
    efficiencies of species (``SITE/2.0/``, see :func:`_as_efficiency_list`), or has the shape of
    one (every group ``name/value/`` with a value written like a number, so ``SITE/1.0/ AR/0.7e/``
    is reported by the efficiency reader as a value that is not a number), is not a header.
    """
    word = re.split(r"[\s/]", stripped, maxsplit=1)[0].upper()
    if word not in _SURFACE_SECTIONS:
        return None
    rest = stripped[len(word) :]
    if not rest.strip():
        return word if current is None else None
    named = _SURFACE_NAME_RE.match(rest) is not None or _SURFACE_HEADER_TAIL_RE.match(rest) is not None
    if current is None:
        if named or end_follows or _has_a_named_number_group(rest) or rest.split()[-1].upper() == "END":
            return word
        return None
    if not (named or _SITE_DENSITY_RE.search(stripped)):
        return None
    if current == "REACTIONS" and (
        _as_efficiency_list(stripped) is not None or _EFFICIENCY_SHAPE_RE.fullmatch(stripped)
    ):
        return None
    return word


def _strip_comment(line: str) -> tuple[str, str | None]:
    """Return ``(code, comment)`` splitting on the first unquoted ``!``."""
    idx = line.find("!")
    if idx == -1:
        return line.rstrip("\n"), None
    return line[:idx], line[idx + 1 :].strip() or None


_MAX_SHOWN = 80


def _show(text: str) -> str:
    """Input echoed in an error: ``ascii`` of at most 80 characters, then ``...`` when there were more."""
    if len(text) > _MAX_SHOWN:
        return ascii(text[:_MAX_SHOWN]) + "..."
    return ascii(text)


class _BadNumber(ChemkinParseError):
    """A token that is not a number, of a reaction line or a thermo card; the caller adds the line.

    ``token`` is the text read and ``reason`` the rest of the message (``is not a number`` or
    ``is too large to read as a number``).
    """

    def __init__(self, token: str, reason: str) -> None:
        super().__init__(f"{_show(token)} {reason}")
        self.token = token
        self.reason = reason


# A plain decimal number in ASCII: an optional sign, digits with an optional point (or a
# point and digits), and an optional exponent whose letter is E or D in either case.
_NUMBER_RE = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[EeDd][+-]?[0-9]+)?")


def _number(tok: str) -> float:
    """Read a number of a reaction line or a thermo card, or raise a :class:`_BadNumber` naming the token.

    Only a plain decimal number is read (``1``, ``1.``, ``.5``, ``+1.5``, ``1.0E+13``,
    ``1.0D13``). Python's own ``float`` also takes ``inf``, ``nan``, ``1_000`` and
    non-ASCII digits, none of which is a CHEMKIN number. A value too large for a
    float is refused rather than read as infinity.
    """
    if not _NUMBER_RE.fullmatch(tok):
        raise _BadNumber(tok, "is not a number")
    value = float(tok.replace("D", "E").replace("d", "e"))
    if not math.isfinite(value):
        raise _BadNumber(tok, "is too large to read as a number")
    return value


# ---------------------------------------------------------------------------
# Top-level block splitting
# ---------------------------------------------------------------------------


def _before_end(no: int, text: str, line: str) -> tuple[str, bool]:
    """The part of ``text`` (a line of a SPECIES or ELEMENTS section, without its comment) before a whole-word ``END``.

    Returns ``(text, False)`` when the line has no ``END`` word, and ``(text before it, True)``
    when it has one. Anything after ``END`` on the line is refused, naming line ``no`` and echoing ``line``.
    """
    match = _END_WORD_RE.search(text)
    if match is None:
        return text, False
    after = text[match.end() :].strip()
    if after:
        raise ChemkinParseError(
            f"Line {no}: text after END on the same line ({_show(after)}); tckdb-chemkin reads nothing "
            f"after END on a line -- {_show(line)}"
        )
    return text[: match.start()].rstrip(), True


def _split_blocks(
    lines: list[str], surface_headers: bool = True
) -> list[tuple[str, int, list[tuple[int, str]]]]:
    """Split raw lines into ``(block_name, header_line_no, body_lines)`` groups.

    ``body_lines`` are ``(line_no, code_text)`` pairs with comments stripped,
    excluding the block-start keyword line and the terminating ``END``.
    The block-start keyword line's *remainder* (e.g. header units after
    ``REACTIONS``) is retained as the first body entry.

    In a SPECIES or ELEMENTS section a whole-word ``END`` anywhere on a line closes the section
    (``SPECIES H2 O2 END``, ``H O OH END``): the words before it stay in the body and text after
    it on the line is refused, naming the line (see :func:`_before_end`).

    A ``SITE`` or ``BULK`` section header (see :func:`_surface_section_keyword` for the forms,
    which depend on whether a section is open) raises :class:`ChemkinParseError` when
    ``surface_headers`` is true: the file is a surface mechanism. A bare ``SITE`` or ``BULK`` on a
    line of its own inside an open SPECIES section stays a species name, as it parses today, and a
    gas species with that name in a THERMO or REACTIONS section is read as a species. A thermo
    file has no sections of its own to open, so :func:`parse_thermo_file` turns the check off.
    """
    blocks: list[tuple[str, int, list[tuple[int, str]]]] = []
    current: str | None = None
    header_no = 0
    body: list[tuple[int, str]] = []

    # end_follows[i]: the first later line whose first word is END, a section keyword, SITE or BULK
    # is an END line (one backward pass; blank lines and comments are not lines of interest).
    end_follows = [False] * (len(lines) + 1)
    next_is_end = False
    for i in range(len(lines), 0, -1):
        end_follows[i] = next_is_end
        words = _strip_comment(lines[i - 1])[0].split()
        if words:
            word = words[0].upper()
            if word == "END":
                next_is_end = True
            elif word in _BLOCK_STARTS or re.split(r"[\s/]", words[0], maxsplit=1)[0].upper() in _SURFACE_SECTIONS:
                next_is_end = False

    def flush() -> None:
        nonlocal current, body, header_no
        if current is not None:
            blocks.append((current, header_no, body))
        current, body = None, []

    # ``(section, header line)`` of a SPECIES or ELEMENTS section closed by an END that shares its line with
    # other words, until the next section keyword: nothing but blanks and comments may stand between.
    inline_closed: tuple[str, int] | None = None
    for i, raw in enumerate(lines, start=1):
        code, _comment = _strip_comment(raw)
        stripped = code.strip()
        if not stripped:
            if current is not None:
                body.append((i, ""))
            continue

        first = stripped.split()[0].upper()
        if surface_headers:
            surface = _surface_section_keyword(stripped, current, end_follows[i])
            if surface is not None:
                raise ChemkinParseError(
                    f"Line {i}: {_show(stripped)} starts a {surface} section of a surface mechanism; "
                    "tckdb-chemkin reads gas-phase mechanisms only"
                )
        if inline_closed is not None:
            if first not in _BLOCK_STARTS:
                raise ChemkinParseError(
                    f"Line {i}: text after the END that closed the {inline_closed[0]} section on line "
                    f"{inline_closed[1]}; tckdb-chemkin reads nothing between that END and the next "
                    f"section keyword -- {_show(stripped)}"
                )
            inline_closed = None
        if first in _BLOCK_STARTS:
            flush()
            current = _BLOCK_STARTS[first]
            header_no = i
            remainder = stripped[len(stripped.split()[0]) :].strip()
            if current in _WORD_LISTS:
                remainder, closed = _before_end(i, remainder, stripped)
                if closed:
                    body = [(i, remainder)] if remainder else []
                    inline_closed = (current, i)
                    flush()
                    continue
            body = [(i, remainder)] if remainder else []
            continue

        if first == "END":
            if current in _WORD_LISTS:
                _before_end(i, stripped, stripped)
            flush()
            continue

        if current is not None:
            if current in _WORD_LISTS:
                text, closed = _before_end(i, code.rstrip(), stripped)
                if text.strip():
                    body.append((i, text))
                if closed:
                    inline_closed = (current, header_no)
                    flush()
                continue
            body.append((i, code.rstrip()))

    flush()
    return blocks


# ---------------------------------------------------------------------------
# ELEMENTS / SPECIES
# ---------------------------------------------------------------------------


def _parse_elements(body: list[tuple[int, str]]) -> list[str]:
    out: list[str] = []
    for _no, text in body:
        for tok in text.split():
            if tok.upper() == "END":
                continue
            out.append(tok)
    return out


def _parse_species(lines: list[tuple[int, str, str | None]]) -> list[SpeciesDecl]:
    """The species of a SPECIES section, from ``(line, code, comment)`` rows.

    ``code`` is the text of the section body on the line (the keyword, a comment and what follows an
    ``END`` removed) and ``comment`` the comment of the raw line, which a structure comment needs.
    """
    out: list[SpeciesDecl] = []
    for _no, code, comment in lines:
        tokens = code.split()
        if not tokens:
            continue
        # A species line may carry one name + a structure comment, or several
        # bare names. Attach the comment only when the line has a single name.
        if len(tokens) == 1:
            out.append(SpeciesDecl(name=tokens[0], comment=comment, line_no=_no))
        else:
            for tok in tokens:
                out.append(SpeciesDecl(name=tok, line_no=_no))
    return out


# ---------------------------------------------------------------------------
# THERMO (NASA-7)
# ---------------------------------------------------------------------------

# A token that looks like a number without being one the grammar reads: ``1_000``, ``300,``,
# ``1,5``, and the non-finite words. A line made only of such tokens, or of exactly three
# numbers, is a line of default temperatures (or a malformed one); anything else is a card line.
_NUMBER_LOOKING_RE = re.compile(r"[+-]?[0-9.,;_]*[0-9][0-9.,;_]*(?:[EeDd][+-]?[0-9]+)?")
_NON_FINITE_WORDS = frozenset({"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})
# The count of an element in a composition field: whole-number shapes only (``3``, ``3.``,
# ``3.0``, ``0``); the sign and a fractional part are looked at separately.
_WHOLE_COUNT_RE = re.compile(r"([0-9]+)(?:\.0*)?|\.0+")
_NEGATIVE_COUNT_RE = re.compile(r"-(?:[0-9]+\.?[0-9]*|\.[0-9]+)")
# The whole-number shapes of a negative count (``-1``, ``-1.``, ``-1.0``): the electron count of a cation.
_NEGATIVE_WHOLE_COUNT_RE = re.compile(r"-([0-9]+)(?:\.0*)?")
_FRACTIONAL_COUNT_RE = re.compile(r"(?:[0-9]*\.[0-9]*)")


def _thermo_error(line_no: int, message: str) -> ChemkinParseError:
    return ChemkinParseError(f"Thermo section line {line_no}: {message}")


def _has_non_ascii_digit(text: str) -> bool:
    """True when ``text`` holds a decimal digit that is not ``0``-``9`` (Arabic-Indic, fullwidth, ...)."""
    return any(ch.isdecimal() and not ch.isascii() for ch in text)


def _card_index(text: str) -> int | None:
    """The card index a line states in column 80 (a digit 1-4 after a blank in column 79), or None.

    A digit in column 80 that follows a character with no blank between is part of a loosely
    formatted line, not an index.
    """
    if len(text) >= 80 and text[79] in "1234" and text[78] == " ":
        return int(text[79])
    return None


def _composition_field(field: str, previous: str) -> tuple[str, int] | str | None:
    """Read one five-column composition field: ``None`` (no element), ``(symbol, count)`` or a problem.

    The field is a symbol in its first two columns (one or two ASCII letters, in either
    column; case is not significant) and a count in its last three. Blank is no element. A
    count is a whole number written as digits, with or without a trailing point and zeros after it
    (``3``, ``3.``, ``3.0``), anywhere in its three columns. A count of zero means the element is
    absent when the symbol columns are blank, hold only ``0`` characters (Konnov's files pad an empty
    field as ``0   0``), or hold a letter symbol (``O   0``). A zero count beside any other
    symbol (``.   0``, ``1   0``) is refused, as is a ``0`` symbol with a count that is not zero.
    The symbol ``E`` (the electron, in either case) alone may carry a negative whole count
    (``E  -1``, ``E -1.``): the card of a cation writes one electron fewer, and the count is kept as
    written (``-1``). Any other negative count is refused, and so is a negative count of ``E`` that is
    not whole (``E -.5``).
    Everything else is returned as the text of the problem; ``previous`` is the field to the left,
    to say when a count too wide for its columns has run into this one.
    """
    if _has_non_ascii_digit(field):
        return "a digit that is not 0-9 (only ASCII digits are read)"
    symbol = field[:2].strip()
    count = field[2:5].strip()
    if not symbol and not count:
        return None
    whole = _WHOLE_COUNT_RE.fullmatch(count) if count else None
    value = int(whole.group(1) or 0) if whole else None
    if not symbol:
        if value == 0:
            return None
        if value is not None:
            return "a count with no element symbol"
        return "characters that are neither an element symbol nor a count"
    if value == 0 and set(symbol) == {"0"}:
        return None
    if not (symbol.isascii() and symbol.isalpha()):
        text = f"{_show(symbol)} is not an element symbol"
        if symbol[0].isdigit() and previous[2:5].isdigit():
            text += " (a count of more than 3 digits in the field before it would end here)"
        return text
    if not count:
        return "an element symbol with no count"
    if value is None:
        if _NEGATIVE_COUNT_RE.fullmatch(count):
            if symbol.upper() == "E":
                # The electron count of an ion's card: ``E  -1`` is a cation, ``E   1`` an anion.
                negative = _NEGATIVE_WHOLE_COUNT_RE.fullmatch(count)
                if negative is None:
                    return "a count that is not a whole number"
                return ("E", -int(negative.group(1))) if int(negative.group(1)) else None
            return "a negative count"
        if _FRACTIONAL_COUNT_RE.fullmatch(count) and any(ch.isdigit() for ch in count):
            return "a count that is not a whole number"
        return "characters that are neither an element symbol nor a count"
    return None if value == 0 else (symbol.upper(), value)


def _read_composition(fields: str) -> tuple[dict[str, int], list[str]]:
    """The elemental composition of a first line (in the standard columns) and what is wrong with it.

    Four fields of five columns each, columns 25-44, and a fifth in columns 74-78 that exists
    only when those columns hold a letter (without one they hold the end of a common temperature
    written across column 73). Each field is read by :func:`_composition_field`. Element symbols
    are normalised to CHEMKIN's upper-case form; an element named in two fields is counted in both.
    """
    comp: dict[str, int] = {}
    problems: list[str] = []
    spans = [(24 + 5 * i, 29 + 5 * i) for i in range(4)]
    if re.search("[A-Za-z]", fields[73:78]):
        spans.append((73, 78))
    previous = ""
    for number, (start, stop) in enumerate(spans, start=1):
        field = fields[start:stop].ljust(5)
        got = _composition_field(field, previous)
        previous_field, previous = previous, field
        if isinstance(got, str):
            if (
                number > 1
                and got.endswith("is not an element symbol")
                and field[:2].strip()[:1].isdigit()
                and previous_field[2:5].strip().endswith(".")
            ):
                # ``E -1.0``: the count of the field before ends in a point at the edge and its digits spill over.
                got += f" (the count of field {number - 1} may have run past its 5 columns)"
            problems.append(
                f"composition field {number} (columns {start + 1}-{stop}) holds {_show(field)}: {got}"
            )
        elif got is not None:
            comp[got[0]] = comp.get(got[0], 0) + got[1]
    if len(problems) > 1:
        more = len(problems) - 1
        problems = problems[:1] + [f"{more} more composition field{'s are' if more > 1 else ' is'} unreadable"]
    return comp, problems


def _first_line_layouts(line1: str) -> list[tuple[str, str, str]]:
    """The ways a card's first line can be laid out: ``(layout, name, fields)``, the first being preferred.

    ``fields`` is a line whose columns 25 onward hold the composition, the phase, the
    temperatures, the fifth composition field and the card index at their standard positions, so
    the caller reads one layout.

    RMG's and Arkane's writer puts a species name of more than 16 characters in front of the
    other fields and so moves every one of them to the right by the length of the name
    minus 16 columns. A first line is a candidate for the shifted layout only when all of these
    hold, and the shift is then fixed by the name alone:

    * the name, the first blank-separated token, begins in column 1 and is longer than 16
      characters, ``n`` of them;
    * the line, without trailing blanks, is exactly ``80 + (n - 16)`` characters long, so the
      shift ``k`` is ``n - 16`` and the card index sits in column ``80 + k``;
    * that last character is the card index ``1``;
    * exactly 8 blanks follow the name: the next 8 characters are blank and the one after
      them is not.

    Then the line from column ``25 + k`` on is the standard line from column 25 on. The standard
    layout is always a candidate too (its name is the first token of columns 1 to 24, the name
    field Cantera reads), and :func:`_read_card_first_line` decides between the two.
    """
    body = line1.rstrip()
    name = body.split()[0]
    n = len(name)
    shift = len(body) - 80
    head = line1[:24]
    standard = ("standard", head.split()[0] if head.strip() else name, line1)
    if (
        n > 16
        and shift == n - 16
        and body.startswith(name)
        and body.endswith("1")
        and body[n : n + 8] == " " * 8
        and body[n + 8] != " "
    ):
        return [("shifted", name, " " * 24 + body[24 + shift :]), standard]
    return [standard]


def _read_first_line(
    no: int, line1: str, name: str, fields: str, default_common: float | None
) -> tuple[dict[str, int], str, float, float, float]:
    """Read the composition, phase and temperatures of a card's first line (in ``fields``).

    Returns ``(composition, phase, t_low, t_high, t_common)``. A line that is not the first
    line of a NASA-7 card is refused, naming everything that is missing or unreadable: the
    composition (columns 25-44 and 74-78, see :func:`_read_composition`) must not be empty and
    every field must be well formed, column 45 must hold an ASCII letter (``G``, ``L`` or ``S``,
    in either case, are gas, liquid and solid; any other letter is read and states no phase) or a
    blank or whitespace (some writers leave it blank; such a card is read as gas phase), and the low and
    high temperature must be numbers in their own fields, columns 46-55 and 56-65. The
    common temperature is the number in columns 66-73, or in columns 66-75 when columns
    74-78 hold no element symbol (some writers write it across column 73); it may be blank,
    and then the default temperature after ``THERMO`` is used. The temperatures must satisfy
    low < high and low <= common <= high. Nothing is read from outside these fields, and
    nothing may be written past them: columns 76-79 must be blank, except that real files write
    one stray digit there after a blank (``1385.000    31``, ``1000.00    0 1``) and it is
    accepted and not read. Any other text there is refused, because a common temperature written
    across it would be cut. When columns 74-78 hold a letter, they are a fifth element and its
    count; the common temperature field is then columns 66-73, it must not run into column 74,
    and column 79 must be blank (a digit there may be the end of the count, so none is excepted).
    """
    shown = _show(line1.strip())
    if line1.rstrip().endswith("&"):
        raise _thermo_error(
            no,
            f"the NASA-7 card for {_show(name)} continues its elemental composition on the next "
            "line ('&'), which tckdb-chemkin does not read",
        )
    comp, problems = _read_composition(fields)
    if not comp and not problems:
        problems.append("no element composition in columns 25-44 or 74-78")
    phase = fields[44:45]
    if phase.strip() and not (phase.isascii() and phase.isalpha()):
        problems.append(f"column 45 holds {ascii(phase)}, where a phase letter or a blank belongs")

    has_fifth_element = re.search("[A-Za-z]", fields[73:78]) is not None
    if has_fifth_element:
        # Columns 76-78 hold the count of the fifth element and the common temperature field is
        # columns 66-73; column 79 is left over and must be blank, because a digit there may be the
        # end of the count (``N  12`` and a 3 would be 123), whatever the column before it holds.
        if fields[78:79].strip():
            problems.append(
                f"column 79 holds {_show(fields[78:79])}: with a fifth element in columns 74-78 its count "
                "ends in column 78, so column 79 must be blank (a count running past column 78 is not read)"
            )
    else:
        # What real files write past column 75 is one stray digit with a blank before it (``1000.0    31``,
        # ``1000.00    0 1``); a longer text, or a character touching column 75, may be the end of a number.
        tail = fields[75:79].strip()
        stray_digit = len(tail) == 1 and tail.isascii() and tail.isdigit() and not fields[74:75].strip()
        if tail and not stray_digit:
            problems.append(
                f"columns 76-79 hold {_show(tail)}: the common temperature field ends in "
                "column 75 and a number running past it is not read (columns 76-79 must be blank, or hold "
                "one digit after a blank)"
            )
    if has_fifth_element and fields[72:73].strip() and fields[73:74].strip() and not fields[73:74].isalpha():
        problems.append("the common temperature field ends in column 73 (a fifth element follows) and a number running past it is not read")
    common_cols = "66-73" if has_fifth_element else "66-75"
    common_field = fields[65:73] if has_fifth_element else fields[65:75]
    values: dict[str, float] = {}
    for label, cols, field, required in (
        ("low", "46-55", fields[45:55], True),
        ("high", "56-65", fields[55:65], True),
        ("common", common_cols, common_field, False),
    ):
        token = field.strip()
        if not token:
            if required:
                problems.append(f"no {label} temperature in columns {cols}")
            continue
        try:
            values[label] = _number(token)
        except _BadNumber as exc:
            problems.append(f"the {label} temperature field (columns {cols}) holds {_show(token)}, which {exc.reason}")
    if problems:
        listed = problems[:3] + ([f"and {len(problems) - 3} more"] if len(problems) > 3 else [])
        raise _thermo_error(
            no,
            f"{shown} is not the first line of a NASA-7 card (its name field starts with {_show(name)}): "
            + "; ".join(listed),
        )
    t_low, t_high = values["low"], values["high"]
    t_common = values.get("common")
    if t_common is None:
        t_common = default_common
    if t_common is None:
        raise _thermo_error(
            no,
            f"the NASA-7 card for {_show(name)} has no common temperature on the card and no default "
            f"temperature line after THERMO -- {shown}",
        )
    if not (t_low < t_high and t_low <= t_common <= t_high):
        raise _thermo_error(
            no,
            f"the temperatures of the NASA-7 card for {_show(name)} are not in order (low {t_low!r}, "
            f"common {t_common!r}, high {t_high!r}; the low temperature must be below the high one "
            f"and the common temperature between them) -- {shown}",
        )
    return comp, phase.strip(), t_low, t_high, t_common


def _read_card_first_line(
    no: int, line1: str, default_common: float | None
) -> tuple[str, dict[str, int], str, float, float, float]:
    """The name, composition, phase and temperatures of a card's first line, in the one layout that fits.

    The layouts are those of :func:`_first_line_layouts`. A line that meets the rule of the
    shifted layout is read in both. If only one reading is a first line, that one is taken. If both
    are and they say the same, there is nothing to choose. If both are and they differ, the line
    is refused as ambiguous, naming both readings: no reading is preferred because the shift rule
    happens to hold. (With a phase letter in column 45 at most one reading can be a first line,
    because the letter of one layout falls inside a number field of the other; two readings occur
    when both leave the phase blank.) A line that is not a first line in any layout is refused with
    the problems of the first layout, the shifted one when the line meets its rule.
    """
    readings = []
    first_error: ChemkinParseError | None = None
    for layout, name, fields in _first_line_layouts(line1):
        try:
            readings.append((layout, name, _read_first_line(no, line1, name, fields, default_common)))
        except ChemkinParseError as exc:
            first_error = first_error or exc
    if not readings:
        assert first_error is not None
        raise first_error
    if len(readings) == 1 or readings[0][1:] == readings[1][1:]:
        _layout, name, read = readings[0]
        return (name, *read)
    (layout_a, name_a, read_a), (layout_b, name_b, read_b) = readings

    def describe(layout: str, name: str, read: tuple) -> str:
        comp, _phase, low, high, common = read
        return (
            f"as a {layout} first line it is the card for {_show(name)} with composition {comp!r} "
            f"and temperatures {low!r}, {common!r}, {high!r}"
        )

    raise _thermo_error(
        no,
        f"{_show(line1.strip())} is ambiguous, and tckdb-chemkin does not choose: "
        f"{describe(layout_a, name_a, read_a)}; {describe(layout_b, name_b, read_b)}",
    )


class _CoefficientError(ChemkinParseError):
    """A coefficient line that cannot be read; ``stray`` when it does not look like a coefficient line at all."""

    def __init__(self, message: str, *, stray: bool = False) -> None:
        super().__init__(message)
        self.stray = stray


_FIELD_WIDTH = 15
# A token that begins like a number and holds nothing a number does not (digits, a point, an
# exponent letter and signs): a long prose line is not taken for a number running into column 76.
_RUNS_ON_RE = re.compile(r"[+-]?[0-9.][0-9.EeDd+\-]*")
# A sign that follows a digit or a point starts a new number; the sign of an exponent follows a letter.
_GLUED_SIGN_RE = re.compile(r"(?<=[0-9.])(?=[+-])")


def _split_glued(tok: str) -> list[str]:
    """The numbers written without a blank between them in a token: ``1.0E+00-2.0E+00`` -> two."""
    return _GLUED_SIGN_RE.split(tok)


def _is_fixed_width(text: str) -> bool:
    """True when the numbers of a coefficient line sit in its five 15-column fields (columns 1-75).

    Every field is blank or holds one number, and no number runs across the edge of its field:
    two fields may touch only where the second starts with a sign (a negative number fills its
    whole field in the usual ``E15.8``). A line where this does not hold is not laid out in the
    fields at all. Only columns 1-75 decide: what sits in columns 76-80 (a card index, or text
    glued to the last number) never makes a line free-format, so it cannot change how the
    numbers before it are read.
    """
    text = text[:75]
    for q in range(5):
        start = _FIELD_WIDTH * q
        field = text[start : start + _FIELD_WIDTH].strip()
        if field and not _NUMBER_RE.fullmatch(field):
            return False
        if q > 0 and text[start - 1 : start].strip() and text[start : start + 1].strip() not in ("", "+", "-"):
            return False
    return True


def _read_coefficient_line(text: str, count: int, index: int) -> list[float]:
    """The ``count`` coefficients of card line ``index`` (2 or 3: 5 numbers; 4: 4 numbers).

    A line is either fixed-width or free-format, decided once from the line by
    :func:`_is_fixed_width`, and the two are never mixed.

    A fixed-width line is read by its fields. Columns 1-75 hold five 15-column fields on lines 2
    and 3 and four on line 4, and each of them must hold exactly one number: a blank field is
    refused with its number (1 to ``count``) and no number moves into its place, whatever else
    the line holds. Columns 76-79 must be blank, and column 80 holds the card index. On line 4
    columns 61-75 may hold a fifth number (some writers put one there); it is not a coefficient
    and is ignored.

    A free-format line (one whose numbers are not in the fields) is read as whitespace-separated
    numbers and accepted only when there are exactly ``count`` of them. If its last token is the
    single digit that is this line's card index (``2``, ``3`` or ``4``), wherever it sits (column
    80 or not), that token is the index and is never a number. A free-format line 4 with a fifth
    number is refused: unlike a number in columns 61-75 of a fixed-width line, a fifth token
    cannot be told from a card index written in the wrong place. A number that begins before
    column 76 and ends in one of the columns 76-80 is refused, because it runs into the index
    columns (a number that runs past column 80 leaves no index column at all and is read);
    when it ends in column 80 with an exponent of more than two digits whose last digit is this
    line's card index it is refused as ambiguous (``5.5E-14`` and the index ``2`` written without
    a blank read as ``5.5E-142``). A number token of more than one character that starts in column
    76 or later and ends in column 80 with this line's card index as its last character is refused as
    ambiguous too (``0.02`` in columns 77-80 on line 2 is ``0.0`` and the index, or ``0.02``), and
    only a lone index digit in column 80 after a blank is the index.
    """
    if _is_fixed_width(text):
        values = []
        for q in range(count):
            field = text[_FIELD_WIDTH * q : _FIELD_WIDTH * (q + 1)].strip()
            if not field:
                cols = f"{_FIELD_WIDTH * q + 1}-{_FIELD_WIDTH * (q + 1)}"
                raise _CoefficientError(f"coefficient field {q + 1} (columns {cols}) is blank")
            values.append(_number(field))
        if count == 4 and text[60:75].strip():
            _number(text[60:75].strip())  # the extra number is not used, but must not be too large to be one
        tail = text[75:79].strip()
        if tail:
            raise _CoefficientError(
                f"columns 76-79 hold {_show(tail)}; a coefficient line holds its numbers in columns 1-75 "
                "and the card index in column 80"
            )
        return values

    for m in re.finditer(r"\S+", text):
        tok = m.group()
        if m.start() >= 75 and m.end() == 80 and len(tok) > 1 and tok[-1] == str(index) and _RUNS_ON_RE.fullmatch(tok):
            # A number that starts after column 75 is not caught by the check below. It is a number,
            # or a number with the index written against it without a blank, and the line does not say which.
            raise _CoefficientError(
                f"the token {_show(tok)} ends in column 80 with the digit {index}, this line's card index: "
                f"it is ambiguous whether it is a number ({_show(tok)}) or a number ({_show(tok[:-1])}) "
                "with the card index written against it without a blank"
            )
        if m.start() < 75 < m.end() <= 80 and _RUNS_ON_RE.fullmatch(tok):
            if (
                m.end() == 80
                and tok[-1] == str(index)
                and re.search(r"[0-9.][EeDd][+-]?[0-9]{3,}$", tok)
            ):
                raise _CoefficientError(
                    f"the number {_show(tok)} ends in column 80 with the digit {index}, this line's card index, "
                    "and its exponent has more than two digits: it is ambiguous whether that digit is part of "
                    "the exponent or the index written without a blank"
                )
            raise _CoefficientError(
                f"the number {_show(tok)} runs into columns 76-80, where the card index belongs"
            )

    tokens = text.split()
    removed = bool(tokens) and tokens[-1] == str(index)
    if removed:
        tokens.pop()
    values = []
    bad: _BadNumber | None = None
    for tok in tokens:
        try:
            values.append(_number(tok))
        except _BadNumber as exc:
            bad = bad or exc
    if bad is not None:
        # Numbers written without a blank between them (``E+00-2.0``) are counted as the numbers
        # they are: a line of them is a coefficient line with unreadable fields, not a stray line.
        parts = [part for tok in tokens for part in _split_glued(tok)]
        numbers = sum(1 for part in parts if _NUMBER_RE.fullmatch(part))
        raise _CoefficientError(
            f"{bad}; the line is neither laid out in 15-column fields nor whitespace-separated numbers",
            stray=2 * numbers < len(parts),
        )
    if len(values) != count:
        note = f" (the last token, {index}, was read as the card index)" if removed else ""
        if count == 4 and len(values) == 5:
            note += "; only a fixed-width line may hold a fifth number in columns 61-75"
        raise _CoefficientError(
            f"read as whitespace-separated numbers it holds {len(values)} numbers, {count} expected{note}"
        )
    return values


def _looks_like_a_number(tok: str) -> bool:
    """True for a token written like a number that the grammar does not read (``1_000``, ``300,``, other scripts)."""
    return _NUMBER_LOOKING_RE.fullmatch("".join("0" if ch.isdecimal() else ch for ch in tok)) is not None


def _default_candidate(tokens: list[str]) -> bool:
    """True when the tokens of a line make it a line of default temperatures, well formed or not.

    That is a line of exactly three numbers, or a line of which every token looks numeric (a
    number the grammar reads, or ``nan``, ``1_000``, ``300,``) except a lone number. Any other
    line, and in particular any card line (a name, then a composition, a phase letter and
    temperatures), is not one.
    """
    if not tokens:
        return False
    strict = [_NUMBER_RE.fullmatch(tok) is not None for tok in tokens]
    if len(tokens) == 3 and all(strict):
        return True
    if len(tokens) == 1 and strict[0]:
        return False
    return all(
        is_number or _looks_like_a_number(tok) or tok.lower() in _NON_FINITE_WORDS
        for is_number, tok in zip(strict, tokens)
    )


def _read_default_temperatures(no: int, text: str) -> float:
    """The common temperature of the line ``low common high`` that may follow ``THERMO``.

    The line must hold exactly three numbers in that order (the order CHEMKIN files use), with
    low <= common <= high. The low and high values are not otherwise used.
    """
    shown = _show(text.strip())
    prefix = "the default temperatures after THERMO (low, common, high) cannot be read: "
    tokens = text.split()
    if len(tokens) != 3:
        n = len(tokens)
        raise _thermo_error(no, f"{prefix}it has {n} value{'s' if n != 1 else ''}, 3 expected -- {shown}")
    try:
        low, common, high = (_number(tok) for tok in tokens)
    except _BadNumber as exc:
        raise _thermo_error(no, f"{prefix}{exc} -- {shown}") from None
    if not (low <= common <= high):
        raise _thermo_error(
            no, f"{prefix}they are not in order (low, common and high must not decrease) -- {shown}"
        )
    return common


def _phase_key(phase: str) -> str:
    """A phase column as the payload maps it: without regard to case, and a blank is gas (``G``)."""
    return phase.strip().upper() or "G"


def _same_card(a: ThermoEntry, b: ThermoEntry) -> bool:
    """True when two cards state the same thing (everything but the line they were read from)."""
    return (
        a.composition == b.composition
        and _phase_key(a.phase) == _phase_key(b.phase)
        and (a.t_low, a.t_high, a.t_common) == (b.t_low, b.t_high, b.t_common)
        and a.coeffs_high == b.coeffs_high
        and a.coeffs_low == b.coeffs_low
    )


def _first_difference(a: ThermoEntry, b: ThermoEntry) -> str:
    """What differs first between two cards of one species, with both values and the line of each card.

    The order is the order of the card: composition, phase, low, high and common temperature,
    the seven coefficients of the high-temperature range, then the seven of the low. A numeric
    difference carries its relative size, so a rounding difference can be told from another fit;
    the number of other values that also differ is added.
    """
    items: list[tuple[str, object, object]] = [
        ("composition", a.composition, b.composition),
        ("phase", a.phase, b.phase),
        ("low temperature", a.t_low, b.t_low),
        ("high temperature", a.t_high, b.t_high),
        ("common temperature", a.t_common, b.t_common),
    ]
    for label, xs, ys in (("high", a.coeffs_high, b.coeffs_high), ("low", a.coeffs_low, b.coeffs_low)):
        items += [
            (f"coefficient {k + 1} of the {label}-temperature range", x, y) for k, (x, y) in enumerate(zip(xs, ys))
        ]
    # A phase column is compared as the payload maps it: without regard to case (``G`` and ``g``), and a blank
    # is gas (``G``).
    different = [
        item
        for item in items
        if (_phase_key(item[1]) != _phase_key(item[2]) if item[0] == "phase" else item[1] != item[2])
    ]
    label, x, y = different[0]
    text = f"{label}: {x!r} on line {a.line_no}, {y!r} on line {b.line_no}"
    if isinstance(x, float) and isinstance(y, float) and x != 0.0:
        text += f" (relative difference {abs(y - x) / abs(x):.1E})"
    if len(different) > 1:
        others = len(different) - 1
        text += f"; {others} other value{'s' if others > 1 else ''} also differ{'s' if others == 1 else ''}"
    return text


def _add_thermo(entries: dict[str, ThermoEntry], entry: ThermoEntry) -> None:
    """Add a card; a second card for a species must state the same thing as the first.

    The first card is the one kept, so a message names its line, not the line of the last card
    that agreed with it.
    """
    first = entries.get(entry.name)
    if first is None:
        entries[entry.name] = entry
    elif not _same_card(first, entry):
        raise _thermo_error(
            entry.line_no,
            f"the NASA-7 card for {_show(entry.name)} differs from the card for {_show(entry.name)} "
            f"on line {first.line_no}: {_first_difference(first, entry)}",
        )


def _refuse_a_coefficient_line_at_a_card_start(cards: list[tuple[int, str]], i: int, previous_name: str) -> None:
    """Refuse a line that carries card index 2, 3 or 4 and holds only numbers where a card starts.

    Such a line is a coefficient line of a card, so the card before it (the four lines from
    ``cards[i - 4]``) has an extra line, or the first line of the next card is missing. The message
    names that card; when exactly one of its lines 2-4 carries no card index, that line is named
    as the one that may be the extra line (the card may be complete and the first line of the next
    card missing), and when none of them carries an index it says only that the card may have
    an extra or missing line.
    """
    no, text = cards[i]
    stated = _card_index(text)
    if stated is None or stated == 1:
        return
    tokens = [part for tok in text[:79].split() for part in _split_glued(tok)]
    if len(tokens) < 3 or not all(_NUMBER_RE.fullmatch(part) for part in tokens):
        return
    start_no = cards[i - 4][0]
    name = _show(previous_name)
    without = [q for q in (2, 3, 4) if _card_index(cards[i - 4 + q - 1][1]) is None]
    where = f"the NASA-7 card for {name} that starts on line {start_no}"
    if len(without) == 3:
        cause = f"{where} carries no card indices, so it may have an extra or missing line"
    elif len(without) == 1:
        q = without[0]
        cause = (
            f"{where} may have an extra line (its card line {q}, line {cards[i - 4 + q - 1][0]}, is the one "
            "that carries no card index), or the first line of the next card is missing"
        )
    else:
        cause = f"{where} may have an extra line, or the first line of the next card is missing"
    raise _thermo_error(
        no, f"{_show(text.strip())} carries card index {stated} where a new card starts: {cause}"
    )


def _could_be_a_card_line(text: str) -> bool:
    """True when ``text`` (a line without its comment) has the shape of a line of a NASA-7 card, or of the
    lines that lead up to one.

    A line that follows a ``!`` comment is read as a continuation of that comment (a comment wrapped by
    hand) only when this is false. It is true when any of these holds:

    * the line states a card index: column 80 holds a digit 1-4 after a blank (:func:`_card_index`), or its
      last token is a lone digit 1-4, or it is longer than 80 columns and ends in ``1`` (a first line
      shifted by a long name);
    * at least half of its tokens (numbers written without a blank between them counted apart) are
      numbers, numeric-looking tokens or non-finite words: a coefficient line, or a line of temperatures;
    * columns 46-55 and 56-65 both hold a number: the low and high temperature of a first line;
    * its composition columns (25-44 and 74-78) hold an element (:func:`_read_composition`);
    * it holds ``&`` (a composition continued on the next line) or is ``ALL``.

    Ordinary prose is none of these, but a sentence that happens to put digits and letters in the
    composition columns, or ends in a lone ``1``-``4``, is taken for a card line and refused.
    """
    body = text.rstrip()
    tokens = body.split()
    if not tokens:
        return False
    if _card_index(text) is not None or (len(tokens[-1]) == 1 and tokens[-1] in "1234"):
        return True
    if len(body) > 80 and body.endswith("1"):
        return True
    parts = [part for tok in tokens for part in _split_glued(tok)]
    numeric = sum(
        1
        for part in parts
        if _NUMBER_RE.fullmatch(part) or _looks_like_a_number(part) or part.lower() in _NON_FINITE_WORDS
    )
    if 2 * numeric >= len(parts):
        return True
    if all(_NUMBER_RE.fullmatch(field.strip()) for field in (text[45:55], text[55:65])):
        return True
    if _read_composition(text)[0]:
        return True
    return "&" in text or body.upper() == "ALL"


def _parse_thermo_block(
    body: list[tuple[int, str]],
    header_no: int | None = None,
    commented: frozenset[int] = frozenset(),
    notes: list[str] | None = None,
) -> dict[str, ThermoEntry]:
    """Parse a THERMO section body into name -> ThermoEntry.

    ``header_no`` is the line of the ``THERMO`` keyword when the body starts with what follows it
    on that line.

    The default temperatures, which give the common temperature of a card that states none, are
    looked for in two places only: on the header line after ``THERMO`` or ``THERMO ALL``, and on
    the first non-blank line after the header. They are exactly three numbers (low, common, high)
    and nothing else. A line made only of numbers or of numeric-looking tokens that is not three
    numbers (``300 1000``, ``nan nan nan``, ``300,1000,5000``) is refused as a malformed default
    line; a line of any other shape is not a default line and is read as a card line. Nothing
    is looked for after the first card.

    A card is four non-blank lines. The first line is read by :func:`_read_card_first_line` before
    anything else, so a line that is not the first line of a card is refused as such. Lines 2 to
    4 are read in order by :func:`_read_coefficient_line`. Where a line carries a card index in
    column 80 (a digit 1-4 after a blank in column 79) it must be the number of the line: a line
    with a later index means a line of the card is missing; a line with an earlier index means
    the lines before it that carry no index are not part of the card, and the first of them is
    reported by its own line. A line that cannot be a coefficient line at all is reported by its
    own line, naming the card it interrupts. Where a card should start, a line of numbers that
    carries card index 2, 3 or 4 is refused as the sign of an extra line in the card before it
    (see :func:`_refuse_a_coefficient_line_at_a_card_start`). A card cut short by the end of the
    section is refused. Every number goes through :func:`_number`. Two cards for one species
    must state the same thing (phase columns compared as the payload maps them: without regard to case,
    and a blank is gas, so a ``G`` card and a blank-phase card agree); the first card is the one kept. Each error is a :class:`ChemkinParseError` that names the line (``Thermo
    section line N``) and, where it is known, the species.

    A comment wrapped by hand onto a line with no ``!`` of its own is skipped, in one place only:
    where a card's first line is expected (before the card, between two cards, or among the
    leading lines before the default temperatures). A row there is skipped when the physical line
    before it (``no - 1``) holds a ``!`` (``commented`` is the set of such line numbers) or was itself
    skipped, that line is not the ``THERMO`` header, the row holds no ``!`` of its own, and
    :func:`_could_be_a_card_line` is false. Anything inside a card, after a blank line or after a
    card line with no comment is read as before. The skipped lines are listed in one note appended
    to ``notes`` when it is given.

    A line made only of the characters ``# - = * ~ _``, blanks and tabs (a rule drawn between the
    cards) is skipped in the same places. One that directly follows a comment line or a skipped
    continuation is part of that chain and is counted in the note about wrapped comments, as it
    always was. Any other (after a card, after a blank line, before the first card) is skipped by
    this rule, starts no chain, so the line after it is read as before, and is listed in a note of its
    own, appended after the note about the wrapped comments. Inside a card (between its lines 1 and 4)
    a rule line is refused as any other line.
    """
    rows = [(no, text) for no, text in body if text.strip()]
    skipped: list[int] = []
    skipped_set: set[int] = set()
    ruled: list[int] = []

    def skip_continuations(position: int) -> None:
        """Remove the rows at ``position`` that are a rule line or continue a comment (see the docstring above)."""
        while position < len(rows):
            no, text = rows[position]
            before = no - 1
            if not (
                before == header_no
                or no in commented
                or not (before in commented or before in skipped_set)
                or _could_be_a_card_line(text)
            ):
                skipped.append(no)
                skipped_set.add(no)
                del rows[position]
                continue
            if _is_rule_line(text):
                # A rule line that does not directly follow a comment or one of its continuations (those are
                # skipped above, as they always were). It is never added to ``skipped_set``, so it starts no chain.
                ruled.append(no)
                del rows[position]
                continue
            return

    default_common: float | None = None
    found_default = False
    if header_no is not None and rows and rows[0][0] == header_no:
        hno, htext = rows.pop(0)
        tokens = htext.split()
        if tokens and tokens[0].upper() == "ALL":
            tokens = tokens[1:]
        if tokens and _default_candidate(tokens):
            default_common = _read_default_temperatures(hno, " ".join(tokens))
            found_default = True
        elif tokens:
            rows.insert(0, (hno, " ".join(tokens)))
    skip_continuations(0)
    if not found_default and rows and rows[0][1].strip().upper() == "ALL":
        rows.pop(0)
        skip_continuations(0)
    if not found_default and rows and _default_candidate(rows[0][1].split()):
        default_common = _read_default_temperatures(*rows.pop(0))

    cards = rows
    entries: dict[str, ThermoEntry] = {}
    previous_name = ""
    i = 0
    while i < len(cards):
        skip_continuations(i)
        if i >= len(cards):
            break
        no, line1 = cards[i]
        if i >= 4:
            _refuse_a_coefficient_line_at_a_card_start(cards, i, previous_name)
        name, comp, phase, t_low, t_high, t_common = _read_card_first_line(no, line1, default_common)
        present = len(cards) - i
        if present < 4:
            raise _thermo_error(
                no, f"the NASA-7 card for {_show(name)} has {present} of its 4 lines before the end of the section"
            )
        coeffs: list[float] = []
        for position, count in ((2, 5), (3, 5), (4, 4)):
            n_line, text = cards[i + position - 1]
            stated = _card_index(text)
            if stated is not None and stated != position:
                between = range(stated, position)
                if 2 <= stated < position and all(_card_index(cards[i + q - 1][1]) is None for q in between):
                    n_stray, stray = cards[i + stated - 1]
                    raise _thermo_error(
                        n_stray,
                        f"{_show(stray.strip())} interrupts the NASA-7 card for {_show(name)} that starts on "
                        f"line {no}: it is found where card line {stated} belongs, and line {n_line} "
                        f"carries card index {stated}",
                    )
                raise _thermo_error(
                    n_line,
                    f"expected line {position} of the NASA-7 card that starts on line {no}, "
                    f"found card index {stated} in column 80: {_show(text.strip())}",
                )
            try:
                coeffs += _read_coefficient_line(text, count, position)
            except _CoefficientError as exc:
                if exc.stray:
                    raise _thermo_error(
                        n_line,
                        f"{_show(text.strip())} is not a coefficient line ({exc}); it interrupts the NASA-7 "
                        f"card for {_show(name)} that starts on line {no} (card line {position} belongs here)",
                    ) from None
                raise _thermo_error(
                    n_line,
                    f"card line {position} of the NASA-7 card for {_show(name)} (starts on line {no}): "
                    f"{exc} -- {_show(text.strip())}",
                ) from None
            except _BadNumber as exc:
                raise _thermo_error(
                    n_line,
                    f"card line {position} of the NASA-7 card for {_show(name)} (starts on line {no}): "
                    f"{exc} -- {_show(text.strip())}",
                ) from None

        _add_thermo(
            entries,
            ThermoEntry(
                name=name,
                composition=comp,
                phase=phase,
                t_low=t_low,
                t_high=t_high,
                t_common=t_common,
                coeffs_high=coeffs[0:7],
                coeffs_low=coeffs[7:14],
                line_no=no,
            ),
        )
        previous_name = name
        i += 4
    if skipped and notes is not None:
        notes.append(_skipped_note(skipped))
    if ruled and notes is not None:
        notes.append(_ruled_note(ruled))
    return entries


# A line made only of these characters, blanks and tabs is a rule drawn between the cards of a file.
_RULE_CHARACTERS = frozenset("#-=*~_ \t")


def _is_rule_line(text: str) -> bool:
    """True when ``text`` is not empty after stripping and holds only ``#``, ``-``, ``=``, ``*``, ``~``, ``_``, blanks and tabs."""
    return bool(text.strip()) and set(text) <= _RULE_CHARACTERS


def _ruled_note(numbers: list[int]) -> str:
    """The note about the rule lines of a THERMO section that were skipped where a card's first line belongs."""
    many = len(numbers) > 1
    shown = ", ".join(str(n) for n in numbers[:10])
    if len(numbers) > 10:
        shown += f", and {len(numbers) - 10} more"
    return coded(
        ChemkinWarning.THERMO_RULE_LINES_SKIPPED,
        f"Thermo section: {len(numbers)} line{'s' if many else ''} made only of the characters # - = * ~ _ "
        f"{'were' if many else 'was'} skipped where a card's first line belongs "
        f"({'lines' if many else 'line'} {shown})",
    )


def _skipped_note(numbers: list[int]) -> str:
    """The note about the lines of a THERMO section that were read as the continuation of a comment."""
    many = len(numbers) > 1
    shown = ", ".join(str(n) for n in numbers[:10])
    if len(numbers) > 10:
        shown += f", and {len(numbers) - 10} more"
    return coded(
        ChemkinWarning.THERMO_COMMENT_CONTINUATION_SKIPPED,
        f"Thermo section: {len(numbers)} line{'s' if many else ''} after a '!' comment, with no '!' of "
        f"{'their' if many else 'its'} own and not the shape of a card line, {'were' if many else 'was'} read as "
        f"{'' if many else 'a '}continuation{'s' if many else ''} of the comment and skipped "
        f"({'lines' if many else 'line'} {shown})",
    )


# ---------------------------------------------------------------------------
# REACTIONS
# ---------------------------------------------------------------------------

# ``<=`` is matched so that it is refused as an arrow, not read as ``=`` with a species named ``A <``.
_ARROW_RE = re.compile(r"<=>|=>|<=|=")
_FALLOFF_RE = re.compile(r"\(\+\s*([A-Za-z0-9_\-\(\)\*]+\+*)\s*\)")
_SLASH_TOKEN_RE = re.compile(r"[^/]+")


# A term that starts with a decimal number: digits and a point (with or without digits after
# it) or a point and digits. Whatever follows the number, the term is refused.
_DECIMAL_TERM_RE = re.compile(r"(?:[0-9]+\.|\.[0-9])")
# Digits, whitespace, then a name: a coefficient written apart from its species.
_SPACED_COEFF_RE = re.compile(r"^([0-9]+)\s+(\S.*)$")
_LEADING_DIGITS_RE = re.compile(r"[0-9]+")


# The largest stoichiometric coefficient read. TCKDB stores the number of times a species takes part
# on one side of a reaction in a 16-bit signed integer, so a larger coefficient cannot be stored.
_MAX_COEFFICIENT = 32767


def _coefficient(digits: str) -> int:
    """The value of a run of ASCII digits, as ``int`` reads it, but never above ``_MAX_COEFFICIENT + 1``.

    A run of thousands of digits would make ``int`` raise its own ``ValueError`` (Python limits the digits it
    converts), so a value that cannot be a coefficient is not converted: it is reported as one more than the
    largest, which :func:`_split_side` refuses.
    """
    significant = digits.lstrip("0")
    if len(significant) > len(str(_MAX_COEFFICIENT)):
        return _MAX_COEFFICIENT + 1
    return int(significant or "0")


class _TermError(ChemkinParseError):
    """A reaction term that cannot be read; the caller adds the line number and text."""


class _AmbiguousTermError(_TermError):
    """A term that reads two ways (a coefficient and a name, or the joined name) and does not say which."""


def _split_term(tok: str, declared: frozenset[str]) -> tuple[int, str]:
    """Read one ``+``-separated term as ``(coefficient, species)``.

    ``tok`` is stripped and non-empty; ``declared`` holds the names of the SPECIES
    section. The checks run in this order:

    1. A term that is exactly a declared name is that species with coefficient 1,
       even when a coefficient reading is also possible (``2C2H4(9)`` is the species
       of that name when it is declared). This is how Cantera's ``ck2yaml`` and
       RMG-Py read it.
    2. Digits directly before text: the shortest run of leading ASCII digits whose
       value is not 0 and whose remainder is a declared name is the coefficient
       (``21-C4H9`` is 2 x ``1-C4H9``, ``01A`` is 1 x ``A``, ``222`` is 2 x ``22``
       when ``22`` is declared, and ``21.2-C4H6`` is 2 x ``1.2-C4H6`` when that is
       declared). A run whose value is 0 is not taken, so when a zero-valued prefix and
       a longer prefix both leave a declared name the longer is used (``01A`` is 1 x
       ``A`` when ``A`` and ``1A`` are declared); Cantera 3.2 takes the zero-valued
       prefix there and reads 0 x ``1A``. This runs before the decimal refusal, so
       any declared name that starts with a point lets a decimal term through: a
       species named ``.5H2`` makes ``1.5H2`` 1 x ``.5H2``, and ``.A`` makes ``1.A``
       1 x ``.A``. That is the rule.
    3. A term that starts with a decimal number (digits and a point, with or without
       digits after it, or a point and digits: ``1.5``, ``10.``, ``.5``, ``0.5 O2``,
       ``1.5H2``, ``2.5 1.2-C4H6``) has a non-integer coefficient or is no species,
       and is refused.
    4. Digits, whitespace and a name: the digits are the coefficient. When the
       digits joined to the name spell a declared species (``2 1-C4H9`` with
       ``21-C4H9`` declared), the file does not say which is meant and the term is
       refused, because Cantera and RMG-Py remove the space and would read the
       joined name. (``2 1.2-C4H6`` is 2 x ``1.2-C4H6``.)
    5. A term that starts with digits and has text after them, with no declared
       remainder: the longest run is the coefficient and the rest the name, as it
       always was (so ``0H2`` is split into 0 and ``H2``; :func:`_split_side` refuses
       a coefficient of 0).
    6. Anything else, including a term of only digits and a term that starts with a
       non-ASCII digit, is one species with coefficient 1.

    Only slicing and ``re`` are used, so nothing here can raise ``IndexError``.
    """
    if tok in declared:
        return 1, tok
    run = _LEADING_DIGITS_RE.match(tok)
    if run:
        # A term of only digits can split too (222 is 2 x 22 when 22 is declared), but
        # never leaves an empty name.
        for k in range(1, min(run.end(), len(tok) - 1) + 1):
            if tok[k:] in declared and _coefficient(tok[:k]) != 0:
                return _coefficient(tok[:k]), tok[k:]
    if _DECIMAL_TERM_RE.match(tok):
        raise _TermError(
            f"the term {ascii(tok)} starts with a decimal number, a non-integer "
            "stoichiometric coefficient, which tckdb-chemkin does not read"
        )
    spaced = _SPACED_COEFF_RE.match(tok)
    if spaced:
        digits, name = spaced.group(1), spaced.group(2)
        if digits + name in declared:
            raise _AmbiguousTermError(
                f"the term {ascii(tok)} reads as {digits.lstrip('0') or '0'} x {ascii(name)} or, with the "
                "space removed as Cantera and RMG read it, as the declared species "
                f"{ascii(digits + name)}; the file does not say which is meant"
            )
        return _coefficient(digits), name
    if run and run.end() < len(tok):
        return _coefficient(run.group()), tok[run.end() :].strip()
    return 1, tok


@functools.lru_cache(maxsize=8)
def _max_plus_in_a_name(declared: frozenset[str]) -> int:
    """The largest number of ``+`` characters in any declared species name."""
    return max((name.count("+") for name in declared), default=0)


_DECLARED, _AMBIGUOUS, _UNDECLARED = 0, 1, 2


def _no_reading_error(side: str, declared: frozenset[str]) -> _TermError:
    """The side has a ``+`` with no name beside it and no reading of it uses only declared species.

    The message says what is wrong, reading the side with the declared names that contain a ``+``
    taken whole (longest first), so that it never names a fragment of a declared ion. A name that
    is not declared is named as written, without a coefficient that a blank separates from it
    (``2 X+`` names ``X+``; ``2X+`` and ``13C4H6`` keep their digits), with the ``+`` that touches it when that ``+`` has no name
    after it (``X++B`` has the undeclared name ``X+``); a ``+`` with nothing beside it is placed
    (at the start or the end of the side, or two in a row after a name).
    """
    pieces = side.split("+")
    count = len(pieces)
    q = _max_plus_in_a_name(declared)

    def declared_term(term: str) -> bool:
        found = _candidate(term, declared, [])
        return found is not None and found[0] in (_DECLARED, _AMBIGUOUS)

    def written_name(term: str) -> str:
        """A term as the message names it: a coefficient is dropped only when a blank separates it from the name.

        ``2 X+`` names ``X+``; digits written against the name (``2X+``, ``13C4H6``) are part of it.
        """
        spaced = _SPACED_COEFF_RE.match(term)
        return spaced.group(2).strip() if spaced else term

    # items: (kind, text, glued): kind is "decl", "undecl" or "empty"; glued says that no blank
    # follows the text before the next ``+``.
    items: list[tuple[str, str, bool]] = []
    i = 0
    while i < count:
        for j in range(min(count, i + q + 1), i + 1, -1):
            term = "+".join(pieces[i:j]).strip()
            if term and declared_term(term):
                items.append(("decl", term, False))
                i = j
                break
        else:
            text = pieces[i].strip()
            if not text:
                items.append(("empty", "", False))
            else:
                glued = not pieces[i][-1:].isspace()
                items.append(("decl" if declared_term(text) else "undecl", text, glued))
            i += 1
    undeclared: list[str] = []
    recognised: list[str] = []
    empties: list[str] = []
    previous = ""
    k = 0
    # the index of the first piece of each item, to place an empty term
    starts = []
    position = 0
    for kind, text, _glued in items:
        starts.append(position)
        position += text.count("+") + 1 if kind != "empty" else 1
    while k < len(items):
        kind, text, glued = items[k]
        if kind == "empty":
            if starts[k] == 0:
                empties.append("at the start of the side")
            elif starts[k] == count - 1:
                empties.append("at the end of the side")
            else:
                empties.append(f"two in a row after {ascii(previous)}" if previous else "two in a row")
        else:
            previous = written_name(text)
            if glued and k + 1 < len(items) and items[k + 1][0] == "empty":
                # `X++B`: the name is `X+`, written as it is, and it is not declared.
                undeclared.append(written_name(text + "+"))
                previous = written_name(text + "+")
                k += 1
            elif kind == "undecl":
                undeclared.append(written_name(text))
            else:
                recognised.append(text)
        k += 1
    parts = []
    if undeclared:
        parts.append("not declared: " + ", ".join(ascii(name) for name in undeclared[:5]) + (", ..." if len(undeclared) > 5 else ""))
    if empties:
        parts.append("a '+' with no name beside it " + ", ".join(empties[:5]))
    if not parts:
        parts.append("declared names recognised in it: " + (", ".join(ascii(name) for name in recognised[:5]) or "none"))
    return _TermError(
        f"no reading of the side {ascii(side.strip())} uses only declared species ({'; '.join(parts)}); "
        "a species whose name ends in '+' must be declared in SPECIES"
    )


def _candidate(term: str, declared: frozenset[str], reasons: list[_TermError]) -> tuple[int, _TermError | None] | None:
    """How ``term`` can take part in a reading of a side, or None when it cannot.

    ``(_DECLARED, None)``: :func:`_split_term` reads it as a declared species (with or without a
    coefficient) or a third body. ``(_AMBIGUOUS, error)``: it is refused as ambiguous (the coefficient
    and name of a spaced term, or the joined name); a reading that uses it is refused with that
    error. ``(_UNDECLARED, None)``: it reads as a name that is not declared. Any other refusal
    means the term is not a candidate, and the error is kept in ``reasons``.
    """
    try:
        _coeff, name = _split_term(term, declared)
    except _AmbiguousTermError as exc:
        return _AMBIGUOUS, exc
    except _TermError as exc:
        reasons.append(exc)
        return None
    if name in declared or name in ("M", "m"):
        return _DECLARED, None
    return _UNDECLARED, None


def _count_readings(edges: dict, count: int, q: int) -> tuple[int, list]:
    """The full segmentations of ``count`` pieces over ``edges``: ``(number up to 2, up to 2 readings)``.

    ``edges[(i, j)]`` is ``(term, kind, error)`` for the term made of pieces ``i`` to ``j - 1``. A reading is
    a linked list ``(previous reading, term, error)``, so none is copied. An undeclared name is never an
    edge. The longest term is tried first, so that a reading with an ion name is listed before one without.
    """
    ways = [0] * (count + 1)
    readings: list[list] = [[] for _ in range(count + 1)]
    ways[0], readings[0] = 1, [None]
    for j in range(1, count + 1):
        for i in range(j - 1, max(-1, j - q - 2), -1):
            edge = edges.get((i, j))
            if ways[i] == 0 or edge is None:
                continue
            term, kind, error = edge
            if kind == _UNDECLARED:
                continue
            ways[j] = min(2, ways[j] + ways[i])
            for previous in readings[i]:
                if len(readings[j]) < 2:
                    readings[j].append((previous, term, error))
    return ways[count], readings[count]


def _unwind(node) -> list[tuple[str, _TermError | None]]:
    """The ``(term, error)`` pairs of a reading, in the order written."""
    walk = []
    while node is not None:
        node, term, error = node
        walk.append((term, error))
    return walk[::-1]


def _segment_side(side: str, declared: frozenset[str]) -> list[str]:
    """The ``+``-separated terms of one side of a reaction, each stripped and non-empty.

    A name may contain ``+`` (``CH+``, ``H3O+``), so a ``+`` is a separator only where the
    declared names say so. The side is cut at ``+`` characters only. A term is a candidate when
    it is non-empty after stripping and :func:`_split_term` reads it as a declared species or ``M``,
    or refuses it as ambiguous (see :func:`_candidate`). The full segmentations of the side into
    candidate terms are counted (up to 2, keeping 2 readings) by dynamic programming over the ``+``
    positions, a term spanning at most ``q + 1`` of the pieces between them where ``q`` is the
    largest number of ``+`` in a declared name:

    * a candidate that no full reading uses does not matter, even an ambiguous one;
    * a reading that uses an ambiguous term refuses the side with that term's own message, whether
      it is the only reading or one of several (the first ambiguous term of the first such reading
      is reported);
    * exactly one reading, with no ambiguous term: that one is used;
    * more than one reading, none with an ambiguous term: the file does not say which is meant, and
      the side is refused naming two readings;
    * none: when a candidate term was refused for a specific reason (a decimal coefficient), that
      reason is reported. Otherwise the side is split at every ``+``; when that split has an empty
      term (a ``+`` with no name beside it) the side is refused (:func:`_no_reading_error`). A name
      that is not declared is not refused here: the caller checks every name against SPECIES.

    When no declared name contains a ``+`` the only reading is the split at every ``+``.
    """
    pieces = side.split("+")
    plain = [piece.strip() for piece in pieces]
    q = _max_plus_in_a_name(declared)
    has_empty_term = len(pieces) > 1 and not all(plain)
    if q > 0 and len(pieces) > 1:
        count = len(pieces)
        reasons: list[_TermError] = []
        edges: dict[tuple[int, int], tuple[str, int, _TermError | None]] = {}
        for j in range(1, count + 1):
            for i in range(j - 1, max(-1, j - q - 2), -1):
                term = "+".join(pieces[i:j]).strip()
                found = _candidate(term, declared, reasons) if term else None
                if found is not None:
                    edges[(i, j)] = (term, found[0], found[1])
        ways, found_readings = _count_readings(edges, count, q)
        if ways:
            walks = [_unwind(node) for node in found_readings]
            for walk in walks:
                for _term, error in walk:
                    if error is not None:
                        raise error
            if ways == 1:
                return [term for term, _error in walks[0]]
            shown = [" + ".join(ascii(term) for term, _error in walk) for walk in walks]
            raise _TermError(
                f"the side {ascii(side.strip())} can be read in more than one way as declared species "
                f"({'; '.join(shown)}); the file does not say which is meant"
            )
        if reasons:
            raise reasons[0]
    if has_empty_term:
        raise _no_reading_error(side, declared)
    return [tok for tok in plain if tok]


def _split_side(side: str, declared: frozenset[str] = frozenset()) -> list[tuple[int, str]]:
    """Split one side of a reaction into ``(coefficient, species)`` pairs.

    Each term (see :func:`_segment_side`: a ``+`` separates two terms unless the declared
    names make it part of one) is read by :func:`_split_term` against the declared
    species names. A bare ``M`` term is left in place here; the caller strips it.

    :raises _TermError: when a term has a stoichiometric coefficient of 0 or above
        ``_MAX_COEFFICIENT``. The reaction would not be the one written if a term of 0 were
        dropped, and TCKDB can store neither a participant that takes part 0 times nor one that
        takes part more than ``_MAX_COEFFICIENT`` times.
    """
    out: list[tuple[int, str]] = []
    for tok in _segment_side(side, declared):
        coeff, name = _split_term(tok, declared)
        if coeff == 0:
            raise _TermError(
                f"the term {ascii(tok)} has a stoichiometric coefficient of 0, "
                "which tckdb-chemkin does not read"
            )
        if coeff > _MAX_COEFFICIENT:
            raise _TermError(
                f"the term {ascii(tok)} has a stoichiometric coefficient above {_MAX_COEFFICIENT}, "
                "the largest TCKDB stores"
            )
        out.append((coeff, name))
    return out


def _collider_key(name: str) -> str:
    """A fall-off collider as the two sides of a reaction are compared: ``M`` and ``m`` are one, other names are exact."""
    return "M" if name.upper() == "M" else name


def _parse_equation(
    equation: str,
    declared: frozenset[str] = frozenset(),
) -> tuple[list[tuple[int, str]], list[tuple[int, str]], bool, bool, bool, str | None]:
    """Parse a reaction equation string.

    :param declared: The SPECIES names, used to read terms that start with a digit.
    :returns: ``(reactants, products, reversible, is_third_body, is_falloff,
        falloff_collider)`` with the third-body / falloff markers stripped from
        the species lists.
    """
    # A collider name has no ``=``, so the arrow of the equation with its fall-off groups is the arrow
    # of the equation as written, and each group belongs to the side it stands on.
    arrow = _ARROW_RE.search(equation)
    if not arrow:
        raise ChemkinParseError(f"No reaction arrow in equation: {ascii(equation)}")
    token = arrow.group(0)
    if token == "<=":
        raise _TermError("'<=' is not a CHEMKIN arrow (the arrows are '=', '<=>' and '=>')")
    reversible = token in ("<=>", "=")
    lhs = equation[: arrow.start()]
    rhs = equation[arrow.end() :]

    groups = {
        "left": [m.group(1).strip() for m in _FALLOFF_RE.finditer(lhs)],
        "right": [m.group(1).strip() for m in _FALLOFF_RE.finditer(rhs)],
    }
    for side, names in groups.items():
        if len(names) > 1:
            raise _TermError(
                f"the {side} side states more than one fall-off collider "
                f"({', '.join(ascii(name) for name in names)}); tckdb-chemkin does not choose"
            )
    left, right = groups["left"], groups["right"]
    if left and right and _collider_key(left[0]) != _collider_key(right[0]):
        raise _TermError(
            f"the fall-off collider differs between the two sides ({ascii(left[0])} and {ascii(right[0])}); "
            "tckdb-chemkin does not choose"
        )
    is_falloff = bool(left or right)
    falloff_collider: str | None = (left or right or [None])[0]
    lhs = _FALLOFF_RE.sub("", lhs)
    rhs = _FALLOFF_RE.sub("", rhs)

    reactants = _split_side(lhs, declared)
    products = _split_side(rhs, declared)

    is_third_body = False

    def _strip_m(pairs: list[tuple[int, str]]) -> list[tuple[int, str]]:
        nonlocal is_third_body
        kept = []
        for coeff, name in pairs:
            if name.upper() == "M":
                is_third_body = True
                continue
            kept.append((coeff, name))
        return kept

    reactants = _strip_m(reactants)
    products = _strip_m(products)

    return reactants, products, reversible, is_third_body, is_falloff, falloff_collider


def _slash_floats(text: str) -> list[float]:
    """Extract the numbers between the first pair of slashes."""
    inner = text[text.find("/") + 1 : text.rfind("/")]
    return [_number(t) for t in inner.split()]


def _parse_efficiency_line(text: str) -> dict[str, float]:
    """Parse a collider efficiency list like ``H2O/6.0/ AR/0.7/``."""
    tokens = [t.strip() for t in _SLASH_TOKEN_RE.findall(text)]
    tokens = [t for t in tokens if t]
    effs: dict[str, float] = {}
    for i in range(0, len(tokens) - 1, 2):
        name = tokens[i]
        value = _number(tokens[i + 1])
        effs[name] = value
    return effs


def _read_efficiency_line(no: int, text: str, already: dict[str, float]) -> dict[str, float]:
    """The efficiencies of the efficiency line ``no`` of a reaction that already has ``already``.

    The line is recognised and its values are read by :func:`_parse_efficiency_line`; this refuses what
    that reader skips or overwrites, naming the line: a last token with no efficiency after it (a name
    with no number, or a number left over when a list is split across lines), and a collider the reaction
    already has, on this line or an earlier one, whatever its value.
    """
    tokens = [t.strip() for t in _SLASH_TOKEN_RE.findall(text)]
    tokens = [t for t in tokens if t]
    where = f"Reaction section line {no}: "
    echo = f" -- {_show(text.strip())}"
    if len(tokens) % 2:
        raise ChemkinParseError(
            f"{where}the efficiency line ends with {ascii(tokens[-1])} and no efficiency after it "
            f"(a collider is written NAME/value/){echo}"
        )
    found: dict[str, float] = {}
    for name, value_text in zip(tokens[0::2], tokens[1::2]):
        value = _number(value_text)
        previous = found.get(name, already.get(name))
        if previous is not None:
            raise ChemkinParseError(
                f"{where}the collider {ascii(name)} is given an efficiency twice for this reaction "
                f"({previous!r} and {value!r}); tckdb-chemkin does not choose{echo}"
            )
        found[name] = value
    return found


def _as_efficiency_list(text: str) -> dict[str, float] | None:
    """The efficiencies of a line that is a collider efficiency list, or None when it is not one.

    It is read by :func:`_parse_efficiency_line`, the reader of efficiency lines, so a line is a
    list exactly when that reader takes it: each value is a number (``COV/H/`` is not a list) and
    there is at least one entry. A name that holds a blank is no species (``SITE   SDEN/2.4E-9/`` is
    one name and one value to that reader), so it does not make a list either.
    """
    if "/" not in text:
        return None
    try:
        efficiencies = _parse_efficiency_line(text)
    except _BadNumber:
        return None
    if not efficiencies or any(re.search(r"\s", name) for name in efficiencies):
        return None
    return efficiencies


def _looks_like_reaction(line: str) -> bool:
    return bool(_ARROW_RE.search(line))


def _aux_keyword(line: str) -> str | None:
    """Return the leading aux keyword (upper-case) if the line is an aux line."""
    stripped = line.strip()
    if not stripped:
        return None
    first = re.split(r"[\s/]", stripped, maxsplit=1)[0].upper()
    if first in KNOWN_AUX_KEYWORDS or first in UNSUPPORTED_AUX_KEYWORDS or first in SURFACE_AUX_KEYWORDS:
        return first
    return None


# The quantity words of the REACTIONS line (the unit of the concentration in an A-factor).
_QUANTITY_WORDS = {
    "MOL": "MOLES",
    "MOLE": "MOLES",
    "MOLES": "MOLES",
    "MOLEC": "MOLECULES",
    "MOLECULE": "MOLECULES",
    "MOLECULES": "MOLECULES",
}
# The four-character energy words CHEMKIN reads, each stored as the key of ``EA_TOKEN_TO_KJ_MOL`` it
# stands for, because the normalizer knows only those keys. Only these exact words are read: a longer
# word that starts like one (``CAL/MOLECULE``, ``KJOULES/KMOL``, ``KCALORIES``) says something else.
_ENERGY_FORMS = {
    "CAL/": "CAL/MOLE",
    "KCAL": "KCAL/MOLE",
    "JOUL": "JOULES/MOLE",
    "KJOU": "KJOULES/MOLE",
    "KELV": "KELVINS",
    "EVOL": "EVOLTS",
}


def _read_unit_words(no: int, remainder: str, line: str) -> tuple[str, str]:
    """The ``(energy units, concentration basis)`` of the words on the REACTIONS line ``no``.

    ``remainder`` is what follows the keyword and ``line`` the line, echoed in an error. A word is a
    quantity word (:data:`_QUANTITY_WORDS`) or an energy word: a key of ``EA_TOKEN_TO_KJ_MOL``,
    stored as written in upper case, or one of the four-character forms of
    :data:`_ENERGY_FORMS`, stored as the key that form stands for. A line may hold one word of
    each kind; a second word of a kind and a word of neither kind are refused, naming the line. A
    kind the line does not state keeps its default.
    """
    ea_units = DEFAULT_EA_TOKEN
    a_basis = DEFAULT_A_CONC_BASIS
    energy: str | None = None
    quantity: str | None = None
    where = f"Reaction section line {no}: "
    echo = f" -- {_show(line)}"
    for word in remainder.split():
        up = word.upper()
        if up in _QUANTITY_WORDS:
            if quantity is not None:
                raise ChemkinParseError(
                    f"{where}the REACTIONS line states two quantity units, {ascii(quantity)} and {ascii(word)}; "
                    f"tckdb-chemkin does not choose{echo}"
                )
            quantity = word
            a_basis = _QUANTITY_WORDS[up]
        elif up in EA_TOKEN_TO_KJ_MOL or up in _ENERGY_FORMS:
            if energy is not None:
                raise ChemkinParseError(
                    f"{where}the REACTIONS line states two energy units, {ascii(energy)} and {ascii(word)}; "
                    f"tckdb-chemkin does not choose{echo}"
                )
            energy = word
            ea_units = up if up in EA_TOKEN_TO_KJ_MOL else _ENERGY_FORMS[up]
        else:
            raise ChemkinParseError(
                f"{where}{ascii(word)} on the REACTIONS line is not a unit word (an energy unit such as "
                f"CAL/MOLE or KCAL/MOLE, or MOLES or MOLECULES){echo}"
            )
    return ea_units, a_basis


def _refuse_undeclared(
    no: int, names: list[str], declared: frozenset[str], species_section: bool, line: str
) -> None:
    """Refuse a reaction line that names a species the SPECIES section does not declare.

    ``names`` are the names the line uses, in the order written; each is checked once. The message names
    the line and up to five of the names, and says so when nothing at all is declared.
    """
    missing = [name for name in dict.fromkeys(names) if name not in declared]
    if not missing:
        return
    shown = ", ".join(ascii(name) for name in missing[:5]) + (", ..." if len(missing) > 5 else "")
    verb = "is" if len(missing) == 1 else "are"
    message = (
        f"Reaction section line {no}: {shown} {verb} not declared in the SPECIES section; "
        f"a reaction may name only declared species -- {line}"
    )
    if not declared:
        message += " (the SPECIES section declares no species)" if species_section else " (the file has no SPECIES section)"
    raise ChemkinParseError(message)


def _parse_reactions_block(
    body: list[tuple[int, str]],
    declared: frozenset[str] = frozenset(),
    header_no: int | None = None,
    header_line: str = "",
    species_section: bool = True,
) -> tuple[list[Reaction], str, str]:
    """Parse a REACTIONS section into reactions + header units.

    ``declared`` is the set of SPECIES names; it decides how a term that starts with
    a digit is read (see :func:`_split_term`), and a reaction or an efficiency list may name no other
    species (see :func:`_refuse_undeclared`; ``species_section`` says whether the file has a SPECIES
    section, for the message when ``declared`` is empty). ``header_no`` is the line of the ``REACTIONS``
    keyword and ``header_line`` that line without its comment: the unit words (see
    :func:`_read_unit_words`) are read from what follows the keyword on that line and from nowhere else.
    """
    ea_units = DEFAULT_EA_TOKEN
    a_basis = DEFAULT_A_CONC_BASIS

    rows = [(no, text) for no, text in body if text.strip()]
    start = 0
    # The unit words are read from the REACTIONS line itself: the first row is that line's remainder
    # only when it sits on the line of the keyword. A line after a bare ``REACTIONS`` is an
    # auxiliary line before any reaction, whatever it holds. That line carries unit words only: a reaction
    # equation on it is refused rather than read with the default units.
    if rows and header_no is not None and rows[0][0] == header_no:
        if _looks_like_reaction(rows[0][1]):
            raise ChemkinParseError(
                f"Reaction section line {header_no}: the REACTIONS line holds a reaction equation; that line "
                "carries unit words only (an energy unit such as CAL/MOLE or KCAL/MOLE, and MOLES or "
                f"MOLECULES) -- {_show(header_line.strip())}"
            )
        ea_units, a_basis = _read_unit_words(header_no, rows[0][1], header_line.strip())
        start = 1

    reactions: list[Reaction] = []
    current: Reaction | None = None
    # Pending Chebyshev accumulation across CHEB continuation lines.
    cheb_state: dict | None = None
    # The lines of the rate-form keywords of the current reaction (see _check_reaction_forms) and its text.
    forms: dict[str, list[int]] = {}
    current_text = ""

    for no, text in rows[start:]:
        try:
            if _looks_like_reaction(text):
                # New reaction main line: "<equation>  A  n  Ea"
                _check_reaction_forms(current, current_text, forms)
                _finalize_cheb(current, cheb_state)
                cheb_state = None
                forms = {}
                current_text = text
                tokens = text.split()
                if len(tokens) < 3:
                    raise ChemkinParseError(
                        f"Reaction line {no} has too few tokens: {ascii(text)}"
                    )
                a, n, ea = (_number(t) for t in tokens[-3:])
                equation = " ".join(tokens[:-3])
                try:
                    (
                        reactants,
                        products,
                        reversible,
                        is_tb,
                        is_fo,
                        collider,
                    ) = _parse_equation(equation, declared)
                except _TermError as exc:
                    raise ChemkinParseError(
                        f"Reaction section line {no}: {exc} -- {ascii(text.strip())}"
                    ) from None
                used = [name for _coeff, name in reactants] + [name for _coeff, name in products]
                if collider is not None and collider.upper() != "M":
                    used.append(collider)
                _refuse_undeclared(no, used, declared, species_section, ascii(text.strip()))
                current = Reaction(
                    reactants=reactants,
                    products=products,
                    reversible=reversible,
                    a=a,
                    n=n,
                    ea=ea,
                    is_third_body=is_tb,
                    is_falloff=is_fo,
                    falloff_collider=collider,
                    line_no=no,
                )
                reactions.append(current)
                continue

            if current is None:
                raise ChemkinParseError(
                    f"Auxiliary line {no} before any reaction: {ascii(text)}"
                )

            kw = _aux_keyword(text)
            if kw in SURFACE_AUX_KEYWORDS and _as_efficiency_list(text.strip()) is None:
                raise ChemkinParseError(
                    f"Reaction section line {no}: {kw} is a surface-reaction keyword; "
                    f"tckdb-chemkin reads gas-phase mechanisms only -- {_show(text.strip())}"
                )
            if kw in UNSUPPORTED_AUX_KEYWORDS:
                current.unsupported_aux.append(text.strip())
                continue
            if kw in ("DUP", "DUPLICATE"):
                current.duplicate = True
                current.duplicate_line_no = no
                continue
            if kw in _FORM_KEYWORDS:
                forms.setdefault(kw, []).append(no)
            if kw == "LOW":
                vals = _slash_floats(text)
                current.low = (vals[0], vals[1], vals[2])
                continue
            if kw == "HIGH":
                # A chemically activated rate: the reaction is refused when its lines are checked.
                continue
            if kw == "TROE":
                current.troe = _slash_floats(text)
                continue
            if kw == "SRI":
                current.sri = _slash_floats(text)
                continue
            if kw == "REV":
                vals = _slash_floats(text)
                current.rev = (vals[0], vals[1], vals[2])
                continue
            if kw == "PLOG":
                vals = _slash_floats(text)
                current.plog.append(
                    PlogPoint(pressure_atm=vals[0], a=vals[1], n=vals[2], ea=vals[3])
                )
                continue
            if kw in ("CHEB", "TCHEB", "PCHEB"):
                cheb_state = _accumulate_cheb(cheb_state, kw, text, no)
                continue

            # No recognised keyword and contains '/' -> collider efficiency list.
            if "/" in text:
                efficiencies = _read_efficiency_line(no, text, current.efficiencies)
                _refuse_undeclared(no, list(efficiencies), declared, species_section, _show(text.strip()))
                current.efficiencies.update(efficiencies)
                continue

            raise ChemkinParseError(f"Unrecognised reaction aux line {no}: {ascii(text)}")
        except _BadNumber as exc:
            raise ChemkinParseError(
                f"Reaction section line {no}: {exc} -- {ascii(text.strip())}"
            ) from None
        except IndexError:
            # A keyword line with fewer values than it needs (LOW, TROE, PLOG, CHEB, ...).
            raise ChemkinParseError(
                f"Reaction section line {no} has too few values: {ascii(text.strip())}"
            ) from None

    _check_reaction_forms(current, current_text, forms)
    _finalize_cheb(current, cheb_state)
    return reactions, ea_units, a_basis


# The keywords that state a form of a reaction's rate or a falloff shape: ``LOW`` (with ``TROE`` or
# ``SRI``) makes a falloff, ``PLOG`` a pressure-logarithmic rate, ``TCHEB``/``PCHEB``/``CHEB`` a
# Chebyshev fit; ``HIGH`` is a chemically activated rate, which is not read.
_FORM_KEYWORDS = frozenset({"LOW", "HIGH", "TROE", "SRI", "PLOG", "CHEB", "TCHEB", "PCHEB"})
_CHEB_KEYWORDS = ("CHEB", "TCHEB", "PCHEB")


def _check_reaction_forms(reaction: Reaction | None, text: str, forms: dict[str, list[int]]) -> None:
    """Refuse a reaction that states more than one form of its rate, or a form its equation does not allow.

    ``forms`` holds the lines of each keyword of :data:`_FORM_KEYWORDS` the reaction has. A reaction is
    refused, naming its line and the lines of the keywords, when it states:

    * ``HIGH`` (a chemically activated rate, which would be sent as a falloff with the wrong ``k0``);
    * ``LOW``, ``TROE``, ``SRI`` or ``HIGH`` more than once (the last would win silently);
    * two families among ``PLOG``, the Chebyshev group (named by its first ``TCHEB``, ``PCHEB`` or
      ``CHEB`` line as written) and ``LOW``;
    * ``TROE`` with ``SRI``, or either without ``LOW``;
    * ``LOW``, ``TROE`` or ``SRI`` on a reaction that has no falloff mark (``(+M)`` or ``(+species)``);
    * ``PLOG`` or a Chebyshev block on a reaction with a plain third body (``+M``);
    * ``PLOG`` on a reaction with a falloff mark.

    A falloff reaction with a Chebyshev block (``R(+M)<=>P(+M)`` as RMG writes it) is read.
    """
    if reaction is None or not forms:
        return

    def refuse(message: str) -> ChemkinParseError:
        return ChemkinParseError(f"Reaction section line {reaction.line_no}: {message} -- {_show(text.strip())}")

    def earliest(keywords: tuple[str, ...]) -> tuple[int, str] | None:
        found = [(line, kw) for kw in keywords for line in forms.get(kw, [])]
        return min(found) if found else None

    if "HIGH" in forms:
        raise refuse(f"a chemically activated rate (HIGH) is not supported (HIGH on line {forms['HIGH'][0]})")
    for kw in ("LOW", "TROE", "SRI"):
        lines = forms.get(kw, [])
        if len(lines) > 1:
            where = (
                f"twice (lines {lines[0]} and {lines[1]})"
                if len(lines) == 2
                else f"{len(lines)} times (lines {', '.join(str(n) for n in lines)})"
            )
            raise refuse(f"{kw} is stated {where}; tckdb-chemkin does not choose")
    families = sorted(f for f in (earliest(("PLOG",)), earliest(_CHEB_KEYWORDS), earliest(("LOW",))) if f)
    if len(families) > 1:
        (line_a, kw_a), (line_b, kw_b) = families[:2]
        raise refuse(
            f"the reaction states {kw_a} (line {line_a}) and {kw_b} (line {line_b}), two forms of its rate; "
            "tckdb-chemkin does not choose"
        )
    if "TROE" in forms and "SRI" in forms:
        first, second = sorted([(forms["TROE"][0], "TROE"), (forms["SRI"][0], "SRI")])
        raise refuse(
            f"the reaction states {first[1]} (line {first[0]}) and {second[1]} (line {second[0]}), two shapes of "
            "its falloff; tckdb-chemkin does not choose"
        )
    for kw in ("TROE", "SRI"):
        if kw in forms and "LOW" not in forms:
            raise refuse(f"the reaction states {kw} (line {forms[kw][0]}) but no LOW line; a falloff shape needs LOW")
    shape = earliest(("LOW", "TROE", "SRI"))
    if shape is not None and not reaction.is_falloff:
        line, kw = shape
        if reaction.is_third_body:
            raise refuse(
                f"the reaction states {kw} (line {line}) and has a plain third body (+M) in its equation, "
                f"not a falloff mark; {kw} belongs to a falloff reaction written with (+M)"
            )
        raise refuse(
            f"the reaction states {kw} (line {line}) but is not a falloff reaction (its equation has no (+M) "
            "or (+species))"
        )
    pressure = earliest(("PLOG", *_CHEB_KEYWORDS))
    if pressure is not None and reaction.is_third_body:
        line, kw = pressure
        raise refuse(
            f"the reaction states {kw} (line {line}) and has a plain third body (+M) in its equation: a "
            "pressure-dependent form does not take a plain third body"
        )
    if "PLOG" in forms and reaction.is_falloff:
        raise refuse(
            f"the reaction states PLOG (line {forms['PLOG'][0]}) and has the falloff mark "
            f"(+{reaction.falloff_collider}), two forms of its rate; tckdb-chemkin does not choose"
        )


def _cheb_error(no: int, text: str, message: str) -> ChemkinParseError:
    return ChemkinParseError(f"Reaction section line {no}: {message} -- {_show(text.strip())}")


def _cheb_values(kw: str, no: int, text: str) -> list[float]:
    """The numbers of a ``TCHEB``, ``PCHEB`` or ``CHEB`` line, which is ``KW/ values /`` and nothing else.

    The keyword, an optional blank, a slash, the values, a slash and the end of the line: a line
    that has no closing slash, or holds text after it (another group on the same line, for
    one), is refused rather than read in part. At least one value is required, and each is read
    by :func:`_number`.
    """
    match = re.fullmatch(rf"{kw}\s*/([^/]*)/", text.strip(), re.IGNORECASE)
    if match is None:
        raise _cheb_error(
            no, text, f"a {kw} line must be written {kw}/ values / with nothing else on the line"
        )
    values = [_number(tok) for tok in match.group(1).split()]
    if not values:
        raise _cheb_error(no, text, f"the {kw} line has no values")
    return values


def _accumulate_cheb(state: dict | None, kw: str, text: str, no: int) -> dict:
    """Add one ``TCHEB``, ``PCHEB`` or ``CHEB`` line (line ``no``) to the block of a reaction.

    A line is refused here when it is the only one at fault: a ``TCHEB`` or ``PCHEB`` must hold
    exactly 2 values with 0 < min < max, and a reaction may state each once; the first ``CHEB``
    line must hold at least 2 values, N and M, both whole numbers of at least 1. What only the
    whole block can say (the count of coefficients, a missing keyword) is refused by
    :func:`_finalize_cheb`.
    """
    if state is None:
        state = {"tmin": None, "tmax": None, "pmin": None, "pmax": None, "n_t": None, "n_p": None,
                 "coeffs": [], "t_line": None, "p_line": None, "cheb_line": None}
    vals = _cheb_values(kw, no, text)
    if kw in ("TCHEB", "PCHEB"):
        key = "t_line" if kw == "TCHEB" else "p_line"
        if state[key] is not None:
            raise _cheb_error(no, text, f"a second {kw} line for this reaction (the first is on line {state[key]})")
        if len(vals) != 2:
            raise _cheb_error(no, text, f"{kw} needs exactly 2 values (a minimum and a maximum), found {len(vals)}")
        if not 0 < vals[0] < vals[1]:
            raise _cheb_error(no, text, f"{kw} needs 0 < min < max, found {vals[0]!r} and {vals[1]!r}")
        state[key] = no
        if kw == "TCHEB":
            state["tmin"], state["tmax"] = vals
        else:
            state["pmin"], state["pmax"] = vals
    elif state["cheb_line"] is None:
        if len(vals) < 2:
            raise _cheb_error(no, text, "the first CHEB line must hold at least 2 values, N and M")
        if not all(v.is_integer() and v >= 1 for v in vals[:2]):
            raise _cheb_error(
                no, text, f"N and M of the first CHEB line must be whole numbers of at least 1, found {vals[0]!r} and {vals[1]!r}"
            )
        state["cheb_line"] = no
        state["n_t"], state["n_p"] = int(vals[0]), int(vals[1])
        state["coeffs"].extend(vals[2:])
    else:
        state["coeffs"].extend(vals)
    return state


def _finalize_cheb(reaction: Reaction | None, state: dict | None) -> None:
    """Close the Chebyshev block of ``reaction`` (the lines gathered in ``state``), or refuse it.

    The block needs a ``TCHEB``, a ``PCHEB`` and a ``CHEB`` group, none filled in, and N x M
    coefficients exactly. An error names the line of the reaction and the line of the ``CHEB``
    header.
    """
    if reaction is None or state is None:
        return
    where = f"Reaction section line {reaction.line_no}"
    if state["cheb_line"] is None:
        lines = ", ".join(str(state[k]) for k in ("t_line", "p_line") if state[k] is not None)
        words = " and ".join(w for w, k in (("TCHEB", "t_line"), ("PCHEB", "p_line")) if state[k] is not None)
        raise ChemkinParseError(
            f"{where}: the reaction states {words} (on line {lines}) but has no CHEB line; a Chebyshev "
            "reaction needs TCHEB, PCHEB and CHEB"
        )
    missing = [w for w, k in (("TCHEB", "t_line"), ("PCHEB", "p_line")) if state[k] is None]
    if missing:
        raise ChemkinParseError(
            f"{where}: the CHEB block that starts on line {state['cheb_line']} has no "
            + " and no ".join(missing)
            + " line; the file must state the temperature and pressure range of a Chebyshev fit"
        )
    n_t, n_p = state["n_t"], state["n_p"]
    flat = state["coeffs"]
    if len(flat) != n_t * n_p:
        raise ChemkinParseError(
            f"{where}: the CHEB block that starts on line {state['cheb_line']} states N={n_t} and M={n_p}, "
            f"so {n_t * n_p} coefficients are needed, but it has {len(flat)}"
        )
    matrix = [flat[r * n_p : (r + 1) * n_p] for r in range(n_t)]
    reaction.chebyshev = ChebyshevBlock(
        n_temperature=n_t,
        n_pressure=n_p,
        tmin=state["tmin"],
        tmax=state["tmax"],
        pmin_atm=state["pmin"],
        pmax_atm=state["pmax"],
        coefficients=matrix,
    )


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def _refuse_a_repeated_section(blocks: list[tuple[str, int, list[tuple[int, str]]]]) -> None:
    """Refuse a second ELEMENTS, SPECIES or REACTIONS section, naming its line and the first one's.

    CHEMKIN concatenates repeated sections, but only the last one was kept here, so the others were
    lost without a word. Several THERMO sections are merged, as they always were.
    """
    first: dict[str, int] = {}
    for name, header_no, _body in blocks:
        if name not in ("ELEMENTS", "SPECIES", "REACTIONS"):
            continue
        if name in first:
            raise ChemkinParseError(
                f"Line {header_no}: a second {name} section (the first starts on line {first[name]}); "
                f"tckdb-chemkin reads one {name} section"
            )
        first[name] = header_no


def parse_mechanism(text: str, thermo_text: str | None = None) -> Mechanism:
    """Parse a CHEMKIN mechanism string into a :class:`Mechanism` AST.

    :param text: Contents of ``chem.inp`` (ELEMENTS/SPECIES/THERMO?/REACTIONS).
    :param thermo_text: Optional separate ``therm.dat`` contents (NASA-7). Used
        when the mechanism has no inline THERMO block, or merged with it.
    """
    lines = text.splitlines()
    blocks = _split_blocks(lines)
    _refuse_a_repeated_section(blocks)
    commented = frozenset(i for i, raw in enumerate(lines, start=1) if "!" in raw)

    mech = Mechanism()
    raw_line_index: dict[int, str] = {i: raw for i, raw in enumerate(lines, start=1)}

    # SPECIES is read first, whatever the order of the blocks: the declared names
    # decide how a reaction term that starts with a digit is read.
    for name, _header_no, body in blocks:
        if name == "SPECIES":
            species_rows = [
                (no, text, _strip_comment(raw_line_index[no])[1]) for no, text in body if no in raw_line_index
            ]
            mech.species = _parse_species(species_rows)
    declared = frozenset(mech.species_names)

    for name, header_no, body in blocks:
        if name == "ELEMENTS":
            mech.elements = _parse_elements(body)
        elif name == "THERMO":
            for entry in _parse_thermo_block(body, header_no, commented, mech.parse_warnings).values():
                _add_thermo(mech.thermo, entry)
        elif name == "REACTIONS":
            reactions, ea_units, a_basis = _parse_reactions_block(
                body,
                declared,
                header_no,
                _strip_comment(lines[header_no - 1])[0],
                species_section=any(block_name == "SPECIES" for block_name, _no, _body in blocks),
            )
            mech.reactions = reactions
            mech.ea_units = ea_units
            mech.a_conc_basis = a_basis

    if thermo_text is not None:
        mech.thermo.update(parse_thermo_file(thermo_text, notes=mech.parse_warnings))

    return mech


def parse_thermo_file(text: str, notes: list[str] | None = None) -> dict[str, ThermoEntry]:
    """Parse a standalone ``therm.dat`` NASA-7 file into name -> ThermoEntry.

    ``notes`` receives one note when lines were read as the continuation of a ``!`` comment and
    skipped (see :func:`_parse_thermo_block`).
    """
    lines = text.splitlines()
    commented = frozenset(i for i, raw in enumerate(lines, start=1) if "!" in raw)
    # A therm.dat may or may not have a THERMO header; normalise by wrapping.
    blocks = _split_blocks(lines, surface_headers=False)
    for name, header_no, body in blocks:
        if name == "THERMO":
            return _parse_thermo_block(body, header_no, commented, notes)
    # No THERMO header: treat all non-empty lines as the block body.
    body = [
        (i, _strip_comment(raw)[0].rstrip())
        for i, raw in enumerate(lines, start=1)
        if _strip_comment(raw)[0].strip()
        and _strip_comment(raw)[0].strip().upper() not in {"END"}
    ]
    return _parse_thermo_block(body, None, commented, notes)
