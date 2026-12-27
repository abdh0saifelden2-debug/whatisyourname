"""R383: hundred-and-forty-eighth contract -- `fuzzy_pdf_parser`'s Indian number parser,
the label cleaner and the text-number extractor.

The docstrings state the rules:

    _parse_indian_number: "Parse a number string handling Indian conventions. Handles:
    Parenthetical negatives: (1,234) -> -1234; Indian commas: 1,00,000 -> 100000; Regular
    commas: 1,234,567 -> 1234567; Spaces as thousands separators; Negative signs."

    _clean_label: "Clean a cell/line into a matchable label." with the comment "Remove
    serial numbers at the start (e.g. \"1.\", \"a)\", \"I.\")".

    _extract_number_from_text: "Extract the first significant number from a text line."
    with the guards `abs(val) >= 0.01` and "Skip years (1900-2100)" when the string has no
    decimal point.

Measured and pinned:

* **the Indian conventions**: `(1,234)` -> **-1234.0**, `1,00,000` -> **100000.0**,
  `1,234,567` -> **1234567.0**, `1 234 567` -> **1234567.0**, `-500` -> **-500.0**,
  `42.5` -> 42.5; `""` and `"abc"` -> **None**;
* **`_clean_label`** lowercases, collapses whitespace, strips a **numeric/Roman** serial
  prefix (`"1. Revenue from operations"` -> `revenue from operations`, `"I. Total"` ->
  `total`) and strips a **trailing amount** (`"Total 1,234"` -> `total`);
* **`_extract_number_from_text`** takes the first number of at least **0.01** magnitude
  (`"Revenue 1,234.56 crore"` -> 1234.56, `"0.001"` -> **None**), and **skips a bare year**
  (`"2024"` -> None while `"2024.5"` -> 2024.5, since the guard is `"." not in num_str`);
  `1900` and `2100` are **not** skipped (the test is `1900 < abs(val) < 2100`, strict).

**RECORDED, not changed (measured):** the `_clean_label` comment says the serial-number
strip handles `"a)"`, but the character class is `[\\divxIVX]` -- it has no `a`/`A`, so
`"a) Other income"` keeps its marker (`'a) other income'`) while `"1) first"` and
`"I. Total"` are stripped. The comment overstates the regex; the behaviour is otherwise
consistent with the docstring's job ("a matchable label") so the clause pins the ACTUAL
behaviour and the row records the mismatch.

**The discriminating case is the trailing-amount strip.** A body that only lowercased and
collapsed whitespace still returns a string and would leave `"Total 1,234"` as
`"total 1,234"`, which then fails to fuzzy-match the `total` concept. The clause pins it.

NOT pinned here: `_extract_with_camelot`/`_extract_with_pdfplumber`, `_page_score`,
`_fuzzy_match_concept` (it needs rapidfuzz/difflib), the segment parsers and the OCR cache.
"""

from __future__ import annotations

import re

from operator1.clients.fuzzy_pdf_parser import (
    _clean_label,
    _extract_number_from_text,
    _parse_indian_number,
)
from operator1.contracts import Contract, ContractViolation


def _ensures_indian(args, _kwargs, result) -> bool:
    text = args[0]
    if result is not None and not isinstance(result, float):
        return False
    stripped = text.strip()
    if not stripped:
        return result is None
    is_negative = False
    # THE RULE: parenthetical and minus negatives
    if stripped.startswith("(") and stripped.endswith(")"):
        is_negative = True
        stripped = stripped[1:-1].strip()
    elif stripped.startswith("-"):
        is_negative = True
        stripped = stripped[1:].strip()
    # THE RULE: commas and spaces are thousands separators, Indian or Western
    stripped = stripped.replace(",", "").replace(" ", "")
    if not re.search(r"\d", stripped):
        return result is None
    match = re.match(r"^(\d+\.?\d*)$", stripped)
    if not match:
        return result is None
    val = float(match.group(1))
    expected = -val if is_negative else val
    return result is not None and abs(result - expected) < 1e-12


def _ensures_clean(args, _kwargs, result) -> bool:
    text = args[0]
    if not isinstance(result, str):
        return False
    # THE RULE: the numeric/Roman serial strip, whitespace collapse, trailing-amount strip
    text = re.sub(r"^\s*[\divxIVX]+[.)]\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+[\d,.()\-]+\s*$", "", text)
    return result == text.lower()


def _ensures_text_number(args, _kwargs, result) -> bool:
    line = args[0]
    if result is not None and not isinstance(result, float):
        return False
    numbers = re.findall(r"[\(\-]?[\d,]+\.?\d*\)?", line)
    for num_str in numbers:
        val = _parse_indian_number(num_str)
        if val is None or abs(val) < 0.01:
            continue
        # THE RULE: a bare integer year between 1900 and 2100 is skipped
        if 1900 < abs(val) < 2100 and "." not in num_str:
            continue
        return result is not None and abs(result - val) < 1e-12
    return result is None


_INDIAN_CASES = tuple(
    (s,) for s in ("(1,234)", "1,00,000", "1,234,567", "1 234 567", "-500", "42.5", "", "abc")
)
_CLEAN_CASES = tuple(
    (s,) for s in ("1. Revenue from operations", "I. Total", "Total 1,234", "  spaced   text  ")
)
_TEXT_CASES = tuple(
    (s,) for s in ("Revenue 1,234.56 crore", "0.001", "2024", "2024.5", "1900", "2100", "abc")
)

INDIAN_CONTRACT = Contract(
    name="_parse_indian_number", requires=None, ensures=_ensures_indian, cases=_INDIAN_CASES
)
CLEAN_CONTRACT = Contract(
    name="_clean_label", requires=None, ensures=_ensures_clean, cases=_CLEAN_CASES
)
TEXT_NUMBER_CONTRACT = Contract(
    name="_extract_number_from_text", requires=None, ensures=_ensures_text_number, cases=_TEXT_CASES
)


def test_the_three_contracts_hold():
    assert INDIAN_CONTRACT.check(_parse_indian_number) == len(_INDIAN_CASES)
    assert CLEAN_CONTRACT.check(_clean_label) == len(_CLEAN_CASES)
    assert TEXT_NUMBER_CONTRACT.check(_extract_number_from_text) == len(_TEXT_CASES)


def test_the_indian_number_conventions():
    assert _parse_indian_number("(1,234)") == -1234.0
    assert _parse_indian_number("1,00,000") == 100000.0
    assert _parse_indian_number("1,234,567") == 1234567.0
    assert _parse_indian_number("1 234 567") == 1234567.0
    assert _parse_indian_number("-500") == -500.0
    assert _parse_indian_number("42.5") == 42.5
    assert _parse_indian_number("") is None
    assert _parse_indian_number("abc") is None


def test_the_label_cleaner_strips_the_serial_prefix_and_the_trailing_amount():
    """The discriminating rule: `Total 1,234` must lose the amount."""
    assert _clean_label("1. Revenue from operations") == "revenue from operations"
    assert _clean_label("I. Total") == "total"
    assert _clean_label("Total 1,234") == "total"
    assert _clean_label("  spaced   text  ") == "spaced text"


def test_the_comment_overstates_the_serial_strip_recorded():
    """RECORDED: the comment names "a)" but the class has no `a` -- behaviour is pinned."""
    assert _clean_label("1) first") == "first"
    assert _clean_label("a) Other income") == "a) other income", (
        "the letter marker is NOT stripped -- the `[\\divxIVX]` class has no `a`"
    )


def test_the_text_extractor_floors_at_one_hundredth_and_skips_bare_years():
    assert _extract_number_from_text("Revenue 1,234.56 crore") == 1234.56
    assert _extract_number_from_text("0.001") is None
    assert _extract_number_from_text("2024") is None, "a bare year was taken as a value"
    assert _extract_number_from_text("2024.5") == 2024.5
    assert _extract_number_from_text("1900") == 1900.0
    assert _extract_number_from_text("2100") == 2100.0
    assert _extract_number_from_text("abc") is None


def test_the_contract_refuses_a_body_without_the_trailing_amount_strip():
    def no_trailing_strip(text: str) -> str:
        """The pre-contract shortcut: lowercase + whitespace collapse only."""
        return re.sub(r"\s+", " ", text).strip().lower()

    got = no_trailing_strip("Total 1,234")
    assert got == "total 1,234"
    try:
        CLEAN_CONTRACT.check(no_trailing_strip)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the strip-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body that keeps the trailing amount")
    assert not _ensures_clean(("Total 1,234",), {}, got), (
        "the clause accepted `total 1,234` where `total` is documented"
    )
