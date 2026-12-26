"""R407: hundred-and-ninety-fifth contract -- `clients.fuzzy_pdf_parser._parse_indian_number`,
the number parser for Indian filing PDF text (lakh/crore comma grouping).

The docstring names each convention it handles:

    - Parenthetical negatives: (1,234) -> -1234
    - Indian commas: 1,00,000 -> 100000
    - Regular commas: 1,234,567 -> 1234567
    - Spaces as thousands separators
    - Negative signs

The body states the order of operations at its sites: strip -> sentinel -> the sign
(parens or a leading `-`) -> remove commas and spaces -> require at least one digit ->
the anchored match `^(\\d+\\.?\\d*)$` -> float and re-apply the sign.

Measured and pinned, each form the docstring names:

* **`"(1,234)"` -> -1234.0**, **`"1,00,000"` -> 100000.0**, **`"1,234,567"` -> 1234567.0**,
  **`"1 234 567"` -> 1234567.0`** (spaces as separators), **`"-500"` -> -500.0** and
  **`"- 500"` -> -500.0`** (the strip after the sign), `"500"` -> 500.0, `"0"` -> 0.0,
  `"12.5"` -> 12.5, `" 42 "` -> 42.0;
* **the sentinels return None** -- `""`, `"   "`, the **mismatched-parenthesis** forms
  `"(500"` and `"500)"`, and `"-"` (a sign with no digits);
* **a value with two decimal points is None** -- `"1.2.3"` and `"1234.56.78"` are not
  numbers (the anchored `^(\\d+\\.?\\d*)$` rejects the second dot);
* **scientific notation is NOT accepted** -- `"1e3"` -> **None** (unlike `float()`), and
  **`"lakh 5"` -> None** (no unit words are interpreted here);
* the sign is re-applied after the digits are cleaned (so `"(1,00,000)"` -> -100000.0).

**The discriminating case is the parenthetical sign.** A body that stripped the
parentheses without setting the flag returns **1234.0** for `"(1,234)"` -- a loss booked
as a gain.

**The second discriminating case is the anchored match.** A body calling `float(text)`
directly after removing separators returns **1e3 = 1000.0** for `"1e3"` and accepts
`"1.2.3"`-style partial parses via `figures`-free paths -- the clause pins the None for
both, which is what the anchored regex gives.

**RECORDED DIVERGENCE (no edit):** nothing in the docstring claims scientific notation or
unit words are supported; the code rejects them. Recorded as measured behaviour rather
than changed, because the Indian PDF format this parses does not emit them and changing
the accept-set would be a data-behaviour change.

NOT pinned here: `_page_score`, `_extract_with_camelot`, `_find_financial_pages`,
`_parse_segment_descriptions`, `_parse_segment_subassets`, `_parse_hkex_revenue_descriptions`
and `_parse_segment_paragraphs`.
"""

from __future__ import annotations

import re

from operator1.clients.fuzzy_pdf_parser import _parse_indian_number
from operator1.contracts import Contract, ContractViolation


def _expected(raw: str) -> float | None:
    """The rule the docstring states, in the body's own order."""
    text = raw.strip()
    if not text:
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    elif text.startswith("-"):
        negative = True
        text = text[1:].strip()
    text = text.replace(",", "").replace(" ", "")
    if not re.search(r"\d", text):
        return None
    match = re.match(r"^(\d+\.?\d*)$", text)
    if not match:
        return None
    value = float(match.group(1))
    return -value if negative else value


_VALUES = (
    "(1,234)",
    "1,00,000",
    "1,234,567",
    "1 234 567",
    "-500",
    "- 500",
    "500",
    "0",
    "12.5",
    " 42 ",
    "",
    "   ",
    "abc",
    "1.2.3",
    "1234.56.78",
    "1e3",
    "(500",
    "500)",
    "-",
    "(1,00,000)",
    "lakh 5",
)


def _ensures_indian(args, _kwargs, result) -> bool:
    (raw,) = args
    if result is not None and not isinstance(result, float):
        return False
    # THE RULE: the parsed float is the documented chain, and a sentinel is None
    return result == _expected(raw)


INDIAN_NUMBER_CONTRACT = Contract(
    name="_parse_indian_number",
    requires=None,
    ensures=_ensures_indian,
    cases=tuple((v,) for v in _VALUES),
)


def test_the_indian_number_contract_holds():
    assert INDIAN_NUMBER_CONTRACT.check(_parse_indian_number) == len(_VALUES)


def test_each_documented_convention_parses_as_the_docstring_says():
    assert _parse_indian_number("(1,234)") == -1234.0
    assert _parse_indian_number("1,00,000") == 100000.0
    assert _parse_indian_number("1,234,567") == 1234567.0
    assert _parse_indian_number("1 234 567") == 1234567.0
    assert _parse_indian_number("-500") == -500.0
    assert _parse_indian_number("- 500") == -500.0
    assert _parse_indian_number("500") == 500.0
    assert _parse_indian_number("0") == 0.0
    assert _parse_indian_number("12.5") == 12.5
    assert _parse_indian_number(" 42 ") == 42.0
    assert _parse_indian_number("(1,00,000)") == -100000.0


def test_the_sentinels_are_none_including_the_mismatched_parenthesis():
    for sentinel in ("", "   ", "(500", "500)", "-", "abc"):
        assert _parse_indian_number(sentinel) is None, sentinel


def test_the_anchored_match_rejects_two_dots_and_scientific_notation():
    assert _parse_indian_number("1.2.3") is None
    assert _parse_indian_number("1234.56.78") is None
    assert _parse_indian_number("1e3") is None, "scientific notation is not accepted here"
    assert _parse_indian_number("lakh 5") is None


def test_the_contract_refuses_a_signless_parenthesis():
    def signless(raw: str) -> float | None:
        """The broken shape: (1,234) becomes +1234 -- a loss booked as a gain."""
        text = raw.strip()
        if not text:
            return None
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1].strip()
        text = text.replace(",", "").replace(" ", "")
        if not re.search(r"\d", text):
            return None
        match = re.match(r"^(\d+\.?\d*)$", text)
        return float(match.group(1)) if match else None

    assert signless("(1,234)") == 1234.0
    assert _parse_indian_number("(1,234)") == -1234.0
    try:
        INDIAN_NUMBER_CONTRACT.check(signless)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the signless parenthesis.
        pass
    else:
        raise AssertionError("the clause accepted a signless parenthesis")


def test_the_contract_refuses_a_bare_float_body():
    def bare_float(raw: str) -> float | None:
        """The broken shape: separators removed then float() directly -- accepts 1e3."""
        text = raw.strip()
        if not text:
            return None
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = text[1:-1]
        text = text.replace(",", "").replace(" ", "")
        try:
            value = float(text)
        except ValueError:
            return None
        return -value if negative else value

    assert bare_float("1e3") == 1000.0, "the real body returns None"
    try:
        INDIAN_NUMBER_CONTRACT.check(bare_float)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unanchored float().
        pass
    else:
        raise AssertionError("the clause accepted a body that takes scientific notation")
