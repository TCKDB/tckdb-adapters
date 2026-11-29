"""CHEMKIN lexer/parser -> raw AST (stage 1).

Pure text processing: no RDKit, no TCKDB imports. Parses a gas-phase CHEMKIN
mechanism (``ELEMENTS``/``SPECIES``/``THERMO``/``REACTIONS``) plus, optionally,
a separate ``therm.dat`` thermo file. A companion ``tran.dat`` parser lives in
``transport.py``.

The parser is deliberately forgiving about column alignment for reaction lines
(free format) while parsing NASA-7 thermo cards by the fixed-column layout with
a whitespace fallback, so it handles both canonical and loosely-formatted files.
The first line of a card that RMG's or Arkane's writer shifted to the right for a species name
of more than 16 characters is read too (see ``_card_first_line``).
"""

from __future__ import annotations

import math
import re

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
    KNOWN_AUX_KEYWORDS,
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

_A_CONC_TOKENS = {"MOLES", "MOLECULES"}


def _strip_comment(line: str) -> tuple[str, str | None]:
    """Return ``(code, comment)`` splitting on the first unquoted ``!``."""
    idx = line.find("!")
    if idx == -1:
        return line.rstrip("\n"), None
    return line[:idx], line[idx + 1 :].strip() or None


class _BadNumber(ChemkinParseError):
    """A token that is not a number, of a reaction line or a thermo card; the caller adds the line."""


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
        raise _BadNumber(f"{ascii(tok)} is not a number")
    value = float(tok.replace("D", "E").replace("d", "e"))
    if not math.isfinite(value):
        raise _BadNumber(f"{ascii(tok)} is too large to read as a number")
    return value


# ---------------------------------------------------------------------------
# Top-level block splitting
# ---------------------------------------------------------------------------


def _split_blocks(lines: list[str]) -> list[tuple[str, int, list[tuple[int, str]]]]:
    """Split raw lines into ``(block_name, header_line_no, body_lines)`` groups.

    ``body_lines`` are ``(line_no, code_text)`` pairs with comments stripped,
    excluding the block-start keyword line and the terminating ``END``.
    The block-start keyword line's *remainder* (e.g. header units after
    ``REACTIONS``) is retained as the first body entry.
    """
    blocks: list[tuple[str, int, list[tuple[int, str]]]] = []
    current: str | None = None
    header_no = 0
    body: list[tuple[int, str]] = []

    def flush() -> None:
        nonlocal current, body, header_no
        if current is not None:
            blocks.append((current, header_no, body))
        current, body = None, []

    for i, raw in enumerate(lines, start=1):
        code, _comment = _strip_comment(raw)
        stripped = code.strip()
        if not stripped:
            if current is not None:
                body.append((i, ""))
            continue

        first = stripped.split()[0].upper()
        if first in _BLOCK_STARTS:
            flush()
            current = _BLOCK_STARTS[first]
            header_no = i
            remainder = stripped[len(stripped.split()[0]) :].strip()
            body = [(i, remainder)] if remainder else []
            continue

        if first == "END":
            flush()
            continue

        if current is not None:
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


def _parse_species(lines: list[str]) -> list[SpeciesDecl]:
    """Species need their trailing comments, so parse from raw lines."""
    out: list[SpeciesDecl] = []
    for _no, raw in lines:
        code, comment = _strip_comment(raw)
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

_COMP_RE = re.compile(r"([A-Za-z][A-Za-z]?)\s*(-?[0-9]+)")
# A first token that is written as a number (or as a non-finite word): a line that starts with
# one is the line of default temperatures, not the first line of a card.
_NUMBER_LIKE_RE = re.compile(r"[+-]?[0-9.,;]+(?:[EeDd][+-]?[0-9]+)?")
_NON_FINITE_WORDS = frozenset({"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})


def _has_non_ascii_digit(text: str) -> bool:
    """True when ``text`` holds a decimal digit that is not ``0``-``9`` (Arabic-Indic, fullwidth, ...)."""
    return any(ch.isdecimal() and not ch.isascii() for ch in text)


def _thermo_error(line_no: int, message: str) -> ChemkinParseError:
    return ChemkinParseError(f"Thermo section line {line_no}: {message}")


def _parse_composition(card1: str) -> dict[str, int]:
    """Parse the elemental composition from a NASA card's first line.

    Standard layout: four 5-char (element[2] + count[3]) fields in columns
    25-44, plus an optional fifth field in columns 74-78. Zero counts are
    dropped. Element symbols are normalised to CHEMKIN's upper-case form. A count
    written with a digit that is not ``0``-``9`` raises a :class:`_BadNumber`: it
    is neither read nor dropped.
    """
    comp: dict[str, int] = {}
    fields = [card1[24:29], card1[29:34], card1[34:39], card1[39:44]]
    if len(card1) >= 78:
        fields.append(card1[73:78])
    for field in fields:
        chunk = field.strip()
        if not chunk:
            continue
        if _has_non_ascii_digit(chunk):
            raise _BadNumber(f"{ascii(chunk)} holds a digit that is not 0-9")
        m = _COMP_RE.fullmatch(chunk.replace(" ", ""))
        if not m:
            # Loose fallback: try scanning the raw chunk.
            m = _COMP_RE.search(chunk)
            if not m:
                continue
        sym = m.group(1).upper()
        count = int(m.group(2))
        if count != 0:
            comp[sym] = comp.get(sym, 0) + count
    return comp


def _card_first_line(line1: str) -> tuple[str, str]:
    """The species name of a NASA-7 card and its first line laid out in the standard columns.

    Returns ``(name, fields)``; ``fields`` is a line whose columns 25 onward hold the
    composition, the phase, the temperatures, the fifth composition field and the card
    index at their standard positions, so the caller reads one layout.

    RMG's and Arkane's writer puts a species name of more than 16 characters in front of the
    other fields and so moves every one of them to the right by the length of the name
    minus 16 columns. Such a first line is read as a shifted one only when all of these
    hold, and the shift is then fixed by the name alone:

    * the name, the first blank-separated token, begins in column 1 and is longer than 16
      characters, ``n`` of them;
    * the line, without trailing blanks, is ``80 + (n - 16)`` characters long, so the shift
      ``k`` is ``n - 16`` and the card index sits in column ``80 + k``;
    * that last character is the card index ``1``;
    * exactly 8 blanks follow the name: the next 8 characters are blank and the one after
      them is not.

    Then the line from column ``25 + k`` on is the standard line from column 25 on. Any
    other first line is read in the standard columns, and its name is the first token of
    columns 1 to 24 (the name field Cantera reads).
    """
    body = line1.rstrip()
    tokens = body.split()
    name = tokens[0]
    n = len(name)
    shift = len(body) - 80
    if (
        n > 16
        and shift == n - 16
        and body.startswith(name)
        and body.endswith("1")
        and body[n : n + 8] == " " * 8
        and body[n + 8] != " "
    ):
        return name, " " * 24 + body[24 + shift :]
    head = line1[:24]
    return (head.split()[0] if head.strip() else name), line1


def _read_first_line(
    no: int, line1: str, name: str, fields: str, default_common: float | None
) -> tuple[dict[str, int], str, float, float, float]:
    """Read the composition, phase and temperatures of a card's first line (in ``fields``).

    Returns ``(composition, phase, t_low, t_high, t_common)``. A line that is not the first
    line of a NASA-7 card is refused, naming everything that is missing: the composition
    (columns 25-44 and 74-78) must not be empty, column 45 must hold a letter (``G``, ``L``
    or ``S`` in either case; any other letter is read and the payload leaves the phase
    undeclared) or a blank (some writers leave it blank), and the low and
    high temperature must be numbers in their own fields, columns 46-55 and 56-65. The
    common temperature is the number in columns 66-73, or in columns 66-75 when columns
    74-78 hold no element symbol (some writers write it across column 73); it may be blank,
    and then the default temperature after ``THERMO`` is used. The temperatures must satisfy
    low < high and low <= common <= high. Nothing is read from outside these fields.
    """
    shown = ascii(line1.strip())
    if line1.rstrip().endswith("&"):
        raise _thermo_error(
            no,
            f"the NASA-7 card for {ascii(name)} continues its elemental composition on the next "
            "line ('&'), which tckdb-chemkin does not read",
        )
    try:
        comp = _parse_composition(fields)
    except _BadNumber as exc:
        raise _thermo_error(
            no,
            f"cannot read the elemental composition of the NASA-7 card for {ascii(name)}: {exc} -- {shown}",
        ) from None
    problems: list[str] = []
    if not comp:
        problems.append("no element composition in columns 25-44 or 74-78")
    phase = fields[44:45]
    if phase.strip() and not (phase.isascii() and phase.isalpha()):
        problems.append(f"column 45 holds {ascii(phase)}, where a phase letter (G, L or S) or a blank belongs")

    has_fifth_element = re.search("[A-Za-z]", fields[73:78]) is not None
    common_cols = "66-73" if has_fifth_element else "66-75"
    common_field = fields[65:73] if has_fifth_element else fields[65:75]
    values: dict[str, float] = {}
    unreadable: list[tuple[str, str, _BadNumber]] = []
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
            unreadable.append((label, cols, exc))
    if problems:
        problems += [f"columns {cols} hold {exc}" for _label, cols, exc in unreadable]
        raise _thermo_error(
            no, f"{shown} is not the first line of a NASA-7 card for {ascii(name)} ({'; '.join(problems)})"
        )
    if unreadable:
        raise _thermo_error(
            no,
            f"cannot read the temperatures of the NASA-7 card for {ascii(name)}: "
            f"{unreadable[0][2]} -- {shown}",
        )
    t_low, t_high = values["low"], values["high"]
    t_common = values.get("common")
    if t_common is None:
        t_common = default_common
    if t_common is None:
        raise _thermo_error(
            no,
            f"the NASA-7 card for {ascii(name)} has no common temperature on the card and no default "
            f"temperature line after THERMO -- {shown}",
        )
    if not (t_low < t_high and t_low <= t_common <= t_high):
        raise _thermo_error(
            no,
            f"the temperatures of the NASA-7 card for {ascii(name)} are not in order (low {t_low!r}, "
            f"common {t_common!r}, high {t_high!r}; the low temperature must be below the high one "
            f"and the common temperature between them) -- {shown}",
        )
    return comp, phase.strip(), t_low, t_high, t_common


def _read_coefficient_line(text: str, count: int) -> list[float]:
    """The ``count`` coefficients of line 2, 3 (5 each) or 4 (4) of a NASA-7 card.

    A coefficient line is read from its fields only. In the fixed layout columns 1-75 hold five
    15-column fields on lines 2 and 3, and columns 1-60 hold four on line 4; each of them must
    hold a number, so a blank or unreadable field is refused with its number (1 to ``count``),
    and the others never move into its place. Column 80 holds the card index, and columns 76-79
    must be blank. On line 4 columns 61-75 may hold a fifth number (some writers put one there);
    it is not a coefficient and is ignored, and anything else there is refused.

    A line that is not fixed-width is read as whitespace-separated numbers, and only when it
    yields exactly ``count`` numbers once a card index is removed, which is a single digit 2-4 in
    column 80 that follows a blank in column 79. Nothing else is accepted: the index is never
    taken for a number, and a line with fewer or more numbers is refused.
    """
    problem: str | None = None
    values: list[float] = []
    for q in range(count):
        cols = f"{15 * q + 1}-{15 * q + 15}"
        field = text[15 * q : 15 * q + 15].strip()
        if not field:
            problem = f"coefficient field {q + 1} (columns {cols}) is blank"
            break
        try:
            values.append(_number(field))
        except _BadNumber as exc:
            problem = f"coefficient field {q + 1} (columns {cols}): {exc}"
            break
    if problem is None and count == 4:
        extra = text[60:75].strip()
        if extra:
            try:
                _number(extra)
            except _BadNumber:
                problem = f"columns 61-75 hold {ascii(extra)}, which is not a number"
    if problem is None:
        tail = text[75:79].strip()
        if tail:
            problem = (
                f"columns 76-79 hold {ascii(tail)}; a coefficient line holds its numbers in columns 1-75 "
                "and the card index in column 80"
            )
    if problem is None:
        return values

    has_index = len(text) >= 80 and text[79] in "234" and text[78] == " "
    body = text[:79] if has_index else text
    try:
        loose = [_number(tok) for tok in body.split()]
    except _BadNumber:
        raise _BadNumber(problem) from None
    if len(loose) == count:
        return loose
    n = len(loose)
    raise _BadNumber(f"{problem}; read as whitespace-separated numbers it holds {n} numbers, {count} expected")


def _is_temperature_line(text: str) -> bool:
    """True for the first line after ``THERMO`` when it is the default temperatures and no card.

    A card's first line starts with a species name and has a card index in column 80; this line
    starts with a number (or a non-finite word such as ``nan``) and is shorter than 80 columns.
    """
    stripped = text.strip()
    if not stripped or len(text.rstrip()) >= 80:
        return False
    first = stripped.split()[0]
    return _NUMBER_LIKE_RE.fullmatch(first) is not None or first.lower() in _NON_FINITE_WORDS


def _read_default_temperatures(no: int, text: str) -> float:
    """The common temperature of the line ``low common high`` that may follow ``THERMO``.

    The line must hold exactly three numbers in that order (the order CHEMKIN files use), with
    low <= common <= high. The low and high values are not otherwise used.
    """
    shown = ascii(text.strip())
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


def _same_card(a: ThermoEntry, b: ThermoEntry) -> bool:
    """True when two cards state the same thing (everything but the line they were read from)."""
    return (
        a.composition == b.composition
        and a.phase == b.phase
        and (a.t_low, a.t_high, a.t_common) == (b.t_low, b.t_high, b.t_common)
        and a.coeffs_high == b.coeffs_high
        and a.coeffs_low == b.coeffs_low
    )


def _add_thermo(entries: dict[str, ThermoEntry], entry: ThermoEntry) -> None:
    """Add a card; a second card for a species must state the same thing as the first."""
    first = entries.get(entry.name)
    if first is not None and not _same_card(first, entry):
        raise _thermo_error(
            entry.line_no,
            f"the NASA-7 card for {ascii(entry.name)} differs from the card for {ascii(entry.name)} "
            f"on line {first.line_no}",
        )
    entries[entry.name] = entry


def _parse_thermo_block(
    body: list[tuple[int, str]],
) -> dict[str, ThermoEntry]:
    """Parse a THERMO section body into name -> ThermoEntry.

    The optional line of default temperatures right after ``THERMO``/``THERMO ALL`` (a first
    line that starts with a number, exactly ``low common high``) gives the common temperature
    of a card that states none; any other line that starts with a number there is refused.

    A card is four non-blank lines. The first line is read by :func:`_card_first_line` and
    :func:`_read_first_line` (standard columns, or shifted for a long name) before anything else, so
    a line that is not the first line of a card is refused as such. Where lines 2 to 4 carry a
    card index in column 80 (a digit 1-4 after a blank in column 79) it must be the number of
    the line, so a card with a line missing is refused at the first line that does not fit. The
    coefficient lines are read by :func:`_read_coefficient_line`. A card cut short by the end
    of the section is refused. Every number goes through :func:`_number`. Two cards for one
    species must state the same thing. Each error is a :class:`ChemkinParseError` that names the
    line (``Thermo section line N``) and, where it is known, the species.
    """
    rows = [(no, text) for no, text in body if text.strip()]
    default_common: float | None = None
    start = 0
    if rows and rows[0][1].strip().upper() in {"ALL", ""}:
        start = 1
    if len(rows) > start and _is_temperature_line(rows[start][1]):
        default_common = _read_default_temperatures(*rows[start])
        start += 1

    cards = rows[start:]
    entries: dict[str, ThermoEntry] = {}
    i = 0
    while i < len(cards):
        no, line1 = cards[i]
        name, fields = _card_first_line(line1)
        comp, phase, t_low, t_high, t_common = _read_first_line(no, line1, name, fields, default_common)
        present = len(cards) - i
        if present < 4:
            raise _thermo_error(
                no, f"the NASA-7 card for {ascii(name)} has {present} of its 4 lines before the end of the section"
            )
        # The card index in column 80, where a line states one, is the number of the line.
        # A digit in column 80 that follows a number with no blank between is part of
        # a loosely formatted line, not an index.
        for j in (1, 2, 3):
            nj, lj = cards[i + j]
            if len(lj) >= 80 and lj[79] in "1234" and lj[78] == " " and lj[79] != str(j + 1):
                raise _thermo_error(
                    nj,
                    f"expected line {j + 1} of the NASA-7 card that starts on line {no}, "
                    f"found card index {lj[79]} in column 80: {ascii(lj.strip())}",
                )
        coeffs: list[float] = []
        for k, count in ((1, 5), (2, 5), (3, 4)):
            n_line, text = cards[i + k]
            try:
                coeffs += _read_coefficient_line(text, count)
            except _BadNumber as exc:
                raise _thermo_error(
                    n_line, f"the NASA-7 card for {ascii(name)}: {exc} -- line {k + 1} {ascii(text.strip())}"
                ) from None
        if len(coeffs) != 14:
            raise _thermo_error(
                no, f"the NASA-7 card for {ascii(name)} has {len(coeffs)} coefficients; 14 are expected"
            )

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
        i += 4
    return entries


# ---------------------------------------------------------------------------
# REACTIONS
# ---------------------------------------------------------------------------

_ARROW_RE = re.compile(r"<=>|=>|<=|=")
_FALLOFF_RE = re.compile(r"\(\+\s*([A-Za-z0-9_\-\(\)\*]+)\s*\)")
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
            raise _TermError(
                f"the term {ascii(tok)} reads as {digits.lstrip('0') or '0'} x {ascii(name)} or, with the "
                "space removed as Cantera and RMG read it, as the declared species "
                f"{ascii(digits + name)}; the file does not say which is meant"
            )
        return _coefficient(digits), name
    if run and run.end() < len(tok):
        return _coefficient(run.group()), tok[run.end() :].strip()
    return 1, tok


def _split_side(side: str, declared: frozenset[str] = frozenset()) -> list[tuple[int, str]]:
    """Split one side of a reaction into ``(coefficient, species)`` pairs.

    Each ``+``-separated term is read by :func:`_split_term` against the declared
    species names. A bare ``M`` term is left in place here; the caller strips it.

    :raises _TermError: when a term has a stoichiometric coefficient of 0 or above
        ``_MAX_COEFFICIENT``. The reaction would not be the one written if a term of 0 were
        dropped, and TCKDB can store neither a participant that takes part 0 times nor one that
        takes part more than ``_MAX_COEFFICIENT`` times.
    """
    out: list[tuple[int, str]] = []
    for term in re.split(r"\+", side):
        tok = term.strip()
        if not tok:
            continue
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
    is_falloff = False
    falloff_collider: str | None = None
    m = _FALLOFF_RE.search(equation)
    if m:
        is_falloff = True
        falloff_collider = m.group(1).strip()
        equation = _FALLOFF_RE.sub("", equation)

    arrow = _ARROW_RE.search(equation)
    if not arrow:
        raise ChemkinParseError(f"No reaction arrow in equation: {ascii(equation)}")
    token = arrow.group(0)
    reversible = token in ("<=>", "=")
    lhs = equation[: arrow.start()]
    rhs = equation[arrow.end() :]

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


def _looks_like_reaction(line: str) -> bool:
    return bool(_ARROW_RE.search(line))


def _aux_keyword(line: str) -> str | None:
    """Return the leading aux keyword (upper-case) if the line is an aux line."""
    stripped = line.strip()
    if not stripped:
        return None
    first = re.split(r"[\s/]", stripped, maxsplit=1)[0].upper()
    if first in KNOWN_AUX_KEYWORDS or first in UNSUPPORTED_AUX_KEYWORDS:
        return first
    return None


def _parse_reactions_block(
    body: list[tuple[int, str]],
    declared: frozenset[str] = frozenset(),
) -> tuple[list[Reaction], str, str]:
    """Parse a REACTIONS section into reactions + header units.

    ``declared`` is the set of SPECIES names; it decides how a term that starts with
    a digit is read (see :func:`_split_term`).
    """
    ea_units = DEFAULT_EA_TOKEN
    a_basis = DEFAULT_A_CONC_BASIS

    rows = [(no, text) for no, text in body if text.strip()]
    start = 0
    if rows:
        header_tokens = rows[0][1].split()
        # Header line: only unit tokens, no reaction arrow.
        if header_tokens and not _looks_like_reaction(rows[0][1]):
            for tok in header_tokens:
                up = tok.upper()
                if up in _A_CONC_TOKENS:
                    a_basis = up
                else:
                    ea_units = up
            start = 1

    reactions: list[Reaction] = []
    current: Reaction | None = None
    # Pending Chebyshev accumulation across CHEB continuation lines.
    cheb_state: dict | None = None

    for no, text in rows[start:]:
        try:
            if _looks_like_reaction(text):
                # New reaction main line: "<equation>  A  n  Ea"
                _finalize_cheb(current, cheb_state)
                cheb_state = None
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
            if kw in UNSUPPORTED_AUX_KEYWORDS:
                current.unsupported_aux.append(text.strip())
                continue
            if kw in ("DUP", "DUPLICATE"):
                current.duplicate = True
                current.duplicate_line_no = no
                continue
            if kw == "LOW":
                vals = _slash_floats(text)
                current.low = (vals[0], vals[1], vals[2])
                continue
            if kw == "HIGH":
                # Chemically-activated high-pressure limit; store like LOW for now.
                vals = _slash_floats(text)
                current.low = (vals[0], vals[1], vals[2])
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
                cheb_state = _accumulate_cheb(cheb_state, kw, text)
                continue

            # No recognised keyword and contains '/' -> collider efficiency list.
            if "/" in text:
                current.efficiencies.update(_parse_efficiency_line(text))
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

    _finalize_cheb(current, cheb_state)
    return reactions, ea_units, a_basis


def _accumulate_cheb(state: dict | None, kw: str, text: str) -> dict:
    if state is None:
        state = {"tmin": None, "tmax": None, "pmin": None, "pmax": None,
                 "n_t": None, "n_p": None, "coeffs": []}
    vals = _slash_floats(text)
    if kw == "TCHEB":
        state["tmin"], state["tmax"] = vals[0], vals[1]
    elif kw == "PCHEB":
        state["pmin"], state["pmax"] = vals[0], vals[1]
    else:  # CHEB
        if state["n_t"] is None and len(vals) >= 2 and float(vals[0]).is_integer():
            state["n_t"] = int(vals[0])
            state["n_p"] = int(vals[1])
            state["coeffs"].extend(vals[2:])
        else:
            state["coeffs"].extend(vals)
    return state


def _finalize_cheb(reaction: Reaction | None, state: dict | None) -> None:
    if reaction is None or state is None or state["n_t"] is None:
        return
    n_t, n_p = state["n_t"], state["n_p"]
    flat = state["coeffs"]
    matrix = [flat[r * n_p : (r + 1) * n_p] for r in range(n_t)]
    reaction.chebyshev = ChebyshevBlock(
        n_temperature=n_t,
        n_pressure=n_p,
        tmin=state["tmin"] if state["tmin"] is not None else 300.0,
        tmax=state["tmax"] if state["tmax"] is not None else 2500.0,
        pmin_atm=state["pmin"] if state["pmin"] is not None else 0.001,
        pmax_atm=state["pmax"] if state["pmax"] is not None else 100.0,
        coefficients=matrix,
    )


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def parse_mechanism(text: str, thermo_text: str | None = None) -> Mechanism:
    """Parse a CHEMKIN mechanism string into a :class:`Mechanism` AST.

    :param text: Contents of ``chem.inp`` (ELEMENTS/SPECIES/THERMO?/REACTIONS).
    :param thermo_text: Optional separate ``therm.dat`` contents (NASA-7). Used
        when the mechanism has no inline THERMO block, or merged with it.
    """
    lines = text.splitlines()
    blocks = _split_blocks(lines)

    mech = Mechanism()
    raw_line_index: dict[int, str] = {i: raw for i, raw in enumerate(lines, start=1)}

    # SPECIES is read first, whatever the order of the blocks: the declared names
    # decide how a reaction term that starts with a digit is read.
    for name, _header_no, body in blocks:
        if name == "SPECIES":
            species_raw = [(no, raw_line_index[no]) for no, _t in body if no in raw_line_index]
            mech.species = _parse_species(species_raw)
    declared = frozenset(mech.species_names)

    for name, header_no, body in blocks:
        if name == "ELEMENTS":
            mech.elements = _parse_elements(body)
        elif name == "THERMO":
            for entry in _parse_thermo_block(body).values():
                _add_thermo(mech.thermo, entry)
        elif name == "REACTIONS":
            reactions, ea_units, a_basis = _parse_reactions_block(body, declared)
            mech.reactions = reactions
            mech.ea_units = ea_units
            mech.a_conc_basis = a_basis

    if thermo_text is not None:
        mech.thermo.update(parse_thermo_file(thermo_text))

    return mech


def parse_thermo_file(text: str) -> dict[str, ThermoEntry]:
    """Parse a standalone ``therm.dat`` NASA-7 file into name -> ThermoEntry."""
    lines = text.splitlines()
    # A therm.dat may or may not have a THERMO header; normalise by wrapping.
    blocks = _split_blocks(lines)
    for name, _no, body in blocks:
        if name == "THERMO":
            return _parse_thermo_block(body)
    # No THERMO header: treat all non-empty lines as the block body.
    body = [
        (i, _strip_comment(raw)[0].rstrip())
        for i, raw in enumerate(lines, start=1)
        if _strip_comment(raw)[0].strip()
        and _strip_comment(raw)[0].strip().upper() not in {"END"}
    ]
    return _parse_thermo_block(body)
