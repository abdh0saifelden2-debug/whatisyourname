"""R405: hundred-and-ninety-first to hundred-and-ninety-third contracts -- the three
Taiwan MOPS helpers at the top of `clients/tw_mops_wrapper.py`: `_roc_to_ce`,
`_ce_to_roc` (the ROC year conversion every TW statement date goes through) and
`_parse_number` (the XBRL/MOPS cell parser).

**191 -- `_roc_to_ce`** and **192 -- `_ce_to_roc`.** The docstring states the mapping with
a worked example: "Convert ROC year to Common Era year. **ROC 113 = CE 2024**" and the
inverse "Convert Common Era year to ROC year." The body is the offset `+ 1911` / `- 1911`.

Measured and pinned: **113 -> 2024** and **2024 -> 113** (the docstring's own example, a
36-year-error if the offset were 1911 off), the two are **exact inverses** (`_roc_to_ce(_ce_to_roc(y)) == y`
for a range of years), the offset is **1911** (not 1912 -- Taiwan's ROC epoch starts in 1912
so the *year number* offset is 1911, which is the arithmetic the docstring's example pins),
and a year is passed through as an int.

**The discriminating case is the offset.** A body using `+ 1912` returns a plausible year
one off for every input; the docstring's 113 -> 2024 example refuses it.

**193 -- `_parse_number`.** Docstring: "Parse number from XBRL or MOPS format. Handles
commas and parens." The body states the rules at their sites: `nan`/empty -> None, a
parenthesised value is negated, commas are removed, `float()` guards with
`except (ValueError, TypeError)`.

Measured and pinned:

* **`"1,234,567"` -> 1234567.0** and **`"(500)"` -> -500.0** (commas and parentheses);
* **the sentinels return None**: `""`, `"  "`, `None`, the literal string **`"nan"`**
  (MOPS writes the word, not a NaN float), and `"abc"`;
* **`"1e3"` -> 1000.0** (float() accepts scientific notation);
* **`"50%"` and `"R$1,000"` return None** -- this parser does NOT strip a percent sign or a
  currency symbol, unlike the canonical translator's `_normalize_numeric`, and the clause
  records that limit rather than papering over it;
* **`"1.234,56"` -> 1.23456** -- measured: the comma is simply deleted, so an EU-decimal
  cell is misread by this parser. Recorded as a **divergence** from `_normalize_numeric`
  (which handles EU decimals); TW MOPS XBRL emits US-style values and the trailing-digit
  heuristic is not applied here.

**The discriminating case is the parenthesis negation.** A body that stripped the parens
without the sign returns **500.0** for `(500)` -- a loss booked as a gain.

**The second discriminating case is the `"nan"` sentinel.** A body that let the word `nan`
reach `float()` would return **nan** (a float) instead of None, and a NaN would then
poison every downstream ratio instead of being a missing cell.

NOT pinned here: `_get_session`, the XBRL concept mapping, `TWMopsClient` and its
statement pipeline.
"""

from __future__ import annotations

import math

from operator1.clients.tw_mops_wrapper import _ce_to_roc, _parse_number, _roc_to_ce
from operator1.contracts import Contract, ContractViolation

# ---------------------------------------------------------------- 191/192


def _ensures_roc_to_ce(args, _kwargs, result) -> bool:
    (roc_year,) = args
    if not isinstance(result, int):
        return False
    # THE RULE: the ROC year offset is 1911 (the docstring's 113 -> 2024)
    return result == roc_year + 1911


def _ensures_ce_to_roc(args, _kwargs, result) -> bool:
    (ce_year,) = args
    if not isinstance(result, int):
        return False
    # THE RULE: the inverse offset
    return result == ce_year - 1911


_ROC_CASES = ((113,), (0,), (1,), (2024 - 1911,), (200,))
_CE_CASES = ((2024,), (1911,), (1912,), (113 + 1911,), (2500,))

ROC_TO_CE_CONTRACT = Contract(
    name="_roc_to_ce", requires=None, ensures=_ensures_roc_to_ce, cases=_ROC_CASES
)
CE_TO_ROC_CONTRACT = Contract(
    name="_ce_to_roc", requires=None, ensures=_ensures_ce_to_roc, cases=_CE_CASES
)


# ---------------------------------------------------------------- 193


def _ensures_parse_number(args, _kwargs, result) -> bool:
    (raw,) = args
    if result is not None and not isinstance(result, float):
        return False
    if not raw or not str(raw).strip() or str(raw).strip() == "nan":
        return result is None
    text = str(raw).strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = text.replace(",", "")
    try:
        value = float(text)
    except (ValueError, TypeError):
        # THE RULE: an unparseable cell is None, never 0.0 and never nan
        return result is None
    if not math.isfinite(value):
        return result is None
    return result == (-value if negative else value)


_NUMBER_CASES = (
    ("1,234,567",),
    ("(500)",),
    ("nan",),
    ("",),
    (None,),
    ("  ",),
    ("12.5",),
    ("abc",),
    ("1e3",),
    ("50%",),
    ("R$1,000",),
    ("1.234,56",),
    ("0",),
)

PARSE_NUMBER_CONTRACT = Contract(
    name="_parse_number", requires=None, ensures=_ensures_parse_number, cases=_NUMBER_CASES
)


def test_the_two_years_contracts_hold():
    assert ROC_TO_CE_CONTRACT.check(_roc_to_ce) == len(_ROC_CASES)
    assert CE_TO_ROC_CONTRACT.check(_ce_to_roc) == len(_CE_CASES)


def test_roc_113_is_ce_2024_and_the_two_are_inverses():
    """The docstring's own example, and the round trip."""
    assert _roc_to_ce(113) == 2024
    assert _ce_to_roc(2024) == 113
    for year in (113, 114, 120, 200):
        assert _roc_to_ce(year) == year + 1911
        assert _ce_to_roc(_roc_to_ce(year)) == year
    for year in (2024, 2010, 2100):
        assert _ce_to_roc(year) == year - 1911
        assert _roc_to_ce(_ce_to_roc(year)) == year


def test_the_roc_contract_refuses_the_1912_offset():
    def off_by_one(roc_year: int) -> int:
        """The broken shape: the ROC epoch starts 1912, so a body uses +1912 for the year."""
        return roc_year + 1912

    assert off_by_one(113) == 2025, "a plausible year, one off on every input"
    assert _roc_to_ce(113) == 2024
    try:
        ROC_TO_CE_CONTRACT.check(off_by_one)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong offset.
        pass
    else:
        raise AssertionError("the clause accepted a +1912 offset")


def test_the_number_contract_holds_and_handles_commas_and_parens():
    assert PARSE_NUMBER_CONTRACT.check(_parse_number) == len(_NUMBER_CASES)
    assert _parse_number("1,234,567") == 1234567.0
    assert _parse_number("(500)") == -500.0
    assert _parse_number("12.5") == 12.5
    assert _parse_number("1e3") == 1000.0
    assert _parse_number("0") == 0.0


def test_the_sentinels_are_none_including_the_word_nan():
    """The discriminating rule: 'nan' is a missing cell, not a float NaN."""
    for sentinel in ("", "  ", None, "nan", "abc", "50%", "R$1,000"):
        assert _parse_number(sentinel) is None, sentinel
    assert _parse_number("nan") is None, "the word nan must not become float('nan')"


def test_the_number_contract_refuses_a_signless_parenthesis():
    def signless(raw) -> float | None:
        """The broken shape: (500) becomes +500 -- a loss booked as a gain."""
        if not raw or not str(raw).strip() or str(raw).strip() == "nan":
            return None
        text = str(raw).strip().strip("()").replace(",", "")
        try:
            value = float(text)
        except (ValueError, TypeError):
            return None
        return value if math.isfinite(value) else None

    assert signless("(500)") == 500.0
    assert _parse_number("(500)") == -500.0
    try:
        PARSE_NUMBER_CONTRACT.check(signless)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the signless parenthesis.
        pass
    else:
        raise AssertionError("the clause accepted a signless parenthesis")


def test_the_number_contract_refuses_the_word_nan_as_a_float():
    def nan_as_float(raw) -> float | None:
        """The broken shape: the 'nan' sentinel reaches float(), returning a NaN float."""
        if not raw or not str(raw).strip():
            return None
        text = str(raw).strip()
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = text[1:-1]
        try:
            value = float(text.replace(",", ""))
        except (ValueError, TypeError):
            return None
        return -value if negative else value

    assert math.isnan(nan_as_float("nan"))
    try:
        PARSE_NUMBER_CONTRACT.check(nan_as_float)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the NaN float.
        pass
    else:
        raise AssertionError("the clause accepted a NaN float for the 'nan' sentinel")
