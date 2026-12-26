"""R410: hundred-and-ninety-ninth contract -- `clients.bundesanzeiger_scraper._parse_german_number`,
the number parser for German annual-report text (Bundesanzeiger).

The docstring states the convention it implements, with a worked example:

    Parse a German-formatted number (e.g. '1.234.567,89' or '-123,45').
    German number format uses:
    - '.' as thousands separator
    - ',' as decimal separator
    - '-' or brackets for negative values

The body states the transformations at its sites: strip -> empty -> parentheses sign ->
leading `-` sign -> **remove every `.`** -> **replace `,` with `.`** -> drop any remaining
non-digit/non-dot chars -> float, re-applying the sign.

Measured and pinned:

* **`"1.234.567,89"` -> 1234567.89** and **`"-123,45"` -> -123.45** (the docstring's own
  examples), **`"(123,45)"` -> -123.45`** (the bracket sign), `"1234,56"` -> 1234.56,
  `"0"` -> 0.0, `"12"` -> 12.0;
* **a thousands separator is dropped, not read as a decimal point** \u2014 `"1.234"` ->
  **1234.0** and `"1.234.567"` -> 1234567.0;
* **currency and unit words are stripped** \u2014 `"EUR 1.234,56"` -> 1234.56,
  `"TEUR 500"` -> 500.0, `"1.234,56 EUR"` -> 1234.56, `"Mio. 5"` -> 5.0;
* **the sentinels return None** \u2014 `""`, `"   "`, `"abc"`, `"-"` (a sign with no
  digits) and `"1,2,3"` (the comma replacement leaves two dots, so `float` raises);
* **two decimal commas is None** \u2014 `"1,2,3"` -> None (measured: `1.2.3` after the
  replacement, so `float` fails and the handler returns None).

**The discriminating case is the dot removal.** A body that treats `.` as the decimal
separator (the US reading) returns **1.234** for `"1.234"` and **1234.56** for
`"1.234.567,89"` in the wrong order \u2014 the first is a thousand-fold error on a German
statement. The clause pins the German interpretation.

**The second discriminating case is the comma replacement.** A body that strips a comma
like a U.S. thousands separator deletes the decimal point entirely, returning **123456.0**
for `"1234,56"` (the digits run together) and **1234.56**'s sibling **1234.56** for
`"1.234,56"`; the clause pins the 2-dp value.

**Two measured limits (recorded, not defects in the stated rule):**

1. **a Unicode minus (`\u2212123,45`, U+2212) is NOT treated as a sign** \u2014 the body
   strips the character as non-numeric and returns **123.45** (positive). The docstring
   says `'-' or brackets`; the U+2212 glyph is not the `-` it names.
2. **a leading `+` is likewise stripped** \u2014 `"+123,45"` -> 123.45 (positive, which is
   correct by accident).

Both are pinned as measured behaviour so a future change to the character handling is a
deliberate act.

NOT pinned here: `_detect_unit_multiplier`, `_parse_fiscal_dates` and the scraper's HTTP
paths.
"""

from __future__ import annotations

import re

from operator1.clients.bundesanzeiger_scraper import _parse_german_number
from operator1.contracts import Contract, ContractViolation


def _expected(raw: str) -> float | None:
    """The rule the docstring states, in the body's own order."""
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()
    elif cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:].strip()
    cleaned = cleaned.replace(".", "").replace(",", ".")
    cleaned = re.sub(r"[^\d.]", "", cleaned)
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return -value if negative else value


_VALUES = (
    "1.234.567,89",
    "-123,45",
    "(123,45)",
    "1234,56",
    "1.234",
    "1.234.567",
    "EUR 1.234,56",
    "TEUR 500",
    "1.234,56 EUR",
    "Mio. 5",
    "(1.234,56)",
    "0",
    "12",
    "+123,45",
    "",
    "   ",
    "abc",
    "-",
    "1,2,3",
    "123.45",
    "\u2212123,45",
)


def _ensures_german(args, _kwargs, result) -> bool:
    (raw,) = args
    if result is not None and not isinstance(result, float):
        return False
    # THE RULE: the parsed float is the documented chain, and a sentinel is None
    return result == _expected(raw)


GERMAN_NUMBER_CONTRACT = Contract(
    name="_parse_german_number",
    requires=None,
    ensures=_ensures_german,
    cases=tuple((v,) for v in _VALUES),
)


def test_the_german_number_contract_holds():
    assert GERMAN_NUMBER_CONTRACT.check(_parse_german_number) == len(_VALUES)


def test_the_docstring_examples_and_the_bracket_sign():
    assert _parse_german_number("1.234.567,89") == 1234567.89
    assert _parse_german_number("-123,45") == -123.45
    assert _parse_german_number("(123,45)") == -123.45
    assert _parse_german_number("1234,56") == 1234.56
    assert _parse_german_number("0") == 0.0
    assert _parse_german_number("12") == 12.0


def test_a_dot_is_a_thousands_separator_not_a_decimal_point():
    """The discriminating rule: a German statement's dots are grouping."""
    assert _parse_german_number("1.234") == 1234.0
    assert _parse_german_number("1.234.567") == 1234567.0
    assert _parse_german_number("(1.234,56)") == -1234.56


def test_a_comma_is_the_decimal_separator():
    """The second discriminating rule: the comma must NOT be stripped."""
    assert _parse_german_number("1234,56") == 1234.56
    assert _parse_german_number("EUR 1.234,56") == 1234.56
    assert _parse_german_number("1.234,56 EUR") == 1234.56


def test_currency_and_unit_words_are_stripped():
    assert _parse_german_number("TEUR 500") == 500.0
    assert _parse_german_number("Mio. 5") == 5.0


def test_the_sentinels_are_none():
    for sentinel in ("", "   ", "abc", "-", "1,2,3"):
        assert _parse_german_number(sentinel) is None, sentinel


def test_the_measured_limits_of_the_character_handling():
    """RECORDED: a Unicode minus is stripped (positive), not read as a sign."""
    assert _parse_german_number("\u2212123,45") == 123.45
    assert _parse_german_number("+123,45") == 123.45


def test_the_contract_refuses_a_dot_as_decimal_body():
    def us_reading(raw: str) -> float | None:
        """The broken shape: `.` read as the decimal point (the U.S. convention)."""
        if not raw or not raw.strip():
            return None
        cleaned = raw.strip().replace(",", "")
        cleaned = re.sub(r"[^\d.\-]", "", cleaned)
        try:
            return float(cleaned)
        except ValueError:
            return None

    assert us_reading("1.234") == 1.234, "the real body returns 1234.0"
    try:
        GERMAN_NUMBER_CONTRACT.check(us_reading)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the U.S. decimal reading.
        pass
    else:
        raise AssertionError("the clause accepted a dot-as-decimal body")


def test_the_contract_refuses_a_body_that_strips_the_comma():
    def strip_comma(raw: str) -> float | None:
        """The broken shape: the comma stripped with the grouping, so the fraction is lost."""
        if not raw or not raw.strip():
            return None
        cleaned = re.sub(r"[^\d.\-]", "", raw.strip().replace(",", ""))
        try:
            return float(cleaned)
        except ValueError:
            return None

    # stripping the comma from "1234,56" yields 123456.0 (the digits run together);
    # the real body returns 1234.56
    assert strip_comma("1234,56") == 123456.0
    try:
        GERMAN_NUMBER_CONTRACT.check(strip_comma)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the comma-stripping body.
        pass
    else:
        raise AssertionError("the clause accepted a body that strips the decimal comma")
