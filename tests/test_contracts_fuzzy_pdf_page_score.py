"""R387: hundred-and-fifty-second contract -- `fuzzy_pdf_parser._page_score`, the page
ranking formula and its three components.

The docstring states the job: "Score a page for financial table content (0-1)." The body
states each term at its site:

    noise: "Penalty for noise pages" -- `noise_count >= 3` returns 0.0
    keyword: "Financial keyword density" -- `min(keyword_hits / 8.0, 1.0)`
    numbers: "Number density (financial tables have lots of numbers)" -- `min(len(numbers)
    / 30.0, 1.0)`
    table: "Table structure indicators" -- `0.2 if "|" in text or "\\t" in text else 0.0`
    combined: `(keyword_score * 0.4 + number_score * 0.4 + table_bonus) * (1.0 - noise_count
    * 0.1)`

Measured and pinned:

* **a short or empty page scores 0.0** (`len(text) < 50`);
* **8 financial keywords and no numbers -> 0.4** (`1.0 * 0.4`);
* **30 numbers and no keywords -> 0.4**;
* **a `|` (or tab) adds the 0.2 bonus** -> **0.6**;
* **one noise keyword multiplies by 0.9** (0.4 * 0.9 = **0.36**);
* **three or more noise keywords return 0.0** outright;
* the score never exceeds 1.0.

**The discriminating case is the noise penalty.** A body that skipped the
`1.0 - noise_count * 0.1` factor still returns a 0-1 float and would rank a **cover or
auditor's report page as a financial statement** (0.4 instead of 0.36), and would return a
full score for a page of three noise keywords that the guard exists to drop. The clause
pins both the multiplicative penalty and the hard 0.0.

NOT pinned here: `_find_financial_pages` (which sorts by this score), `_extract_with_camelot`,
`_extract_with_pdfplumber` and `_extract_from_table`.
"""

from __future__ import annotations

import re

from operator1.clients.fuzzy_pdf_parser import (
    _FINANCIAL_KEYWORDS,
    _NOISE_KEYWORDS,
    _page_score,
)
from operator1.contracts import Contract, ContractViolation

_KEYWORD_TEXT = "revenue profit loss income expense assets liabilities equity cash " * 2
_NUMBERS = " ".join(f"{1000 + i:,}" for i in range(30))


def _ensures_page_score(args, _kwargs, result) -> bool:
    text = args[0]
    if not isinstance(result, float):
        return False
    # THE RULE: a page shorter than 50 chars cannot be a financial table
    if not text or len(text) < 50:
        return result == 0.0
    lower = text.lower()
    noise_count = sum(1 for kw in _NOISE_KEYWORDS if kw in lower)
    # THE RULE: three or more noise keywords is a hard zero
    if noise_count >= 3:
        return result == 0.0
    keyword_hits = sum(1 for kw in _FINANCIAL_KEYWORDS if kw in lower)
    keyword_score = min(keyword_hits / 8.0, 1.0)
    numbers = re.findall(r"\d[\d,]+\.?\d*", text)
    number_score = min(len(numbers) / 30.0, 1.0)
    table_bonus = 0.2 if ("|" in text or "\t" in text) else 0.0
    # THE RULE: the weighted sum scaled by the noise penalty
    expected = (keyword_score * 0.4 + number_score * 0.4 + table_bonus) * (1.0 - noise_count * 0.1)
    return abs(result - expected) < 1e-9 and 0.0 <= result <= 1.0


_CASES = (
    ("",),
    ("short",),
    (_KEYWORD_TEXT,),
    (_NUMBERS,),
    (_NUMBERS + " | ",),
    (_KEYWORD_TEXT + " " + _NOISE_KEYWORDS[0],),
    (_KEYWORD_TEXT + " " + " ".join(_NOISE_KEYWORDS[:3]),),
    (_KEYWORD_TEXT + " " + _NUMBERS + " | ",),
)

PAGE_SCORE_CONTRACT = Contract(
    name="_page_score", requires=None, ensures=_ensures_page_score, cases=_CASES
)


def test_the_page_score_contract_holds():
    assert PAGE_SCORE_CONTRACT.check(_page_score) == len(_CASES)


def test_a_short_or_empty_page_scores_zero():
    assert _page_score("") == 0.0
    assert _page_score("short") == 0.0


def test_eight_keywords_or_thirty_numbers_each_contribute_forty_percent():
    assert abs(_page_score(_KEYWORD_TEXT) - 0.4) < 1e-9, _page_score(_KEYWORD_TEXT)
    assert abs(_page_score(_NUMBERS) - 0.4) < 1e-9, _page_score(_NUMBERS)


def test_a_table_indicator_adds_the_twenty_percent_bonus():
    assert abs(_page_score(_NUMBERS + " | ") - 0.6) < 1e-9
    assert abs(_page_score(_NUMBERS + "\t") - 0.6) < 1e-9


def test_one_noise_keyword_multiplies_by_ninety_percent():
    """The discriminating rule (first half): the multiplicative noise penalty."""
    got = _page_score(_KEYWORD_TEXT + " " + _NOISE_KEYWORDS[0])
    assert abs(got - 0.36) < 1e-9, got


def test_three_noise_keywords_return_zero_outright():
    """The discriminating rule (second half): the hard noise guard."""
    noisy = _KEYWORD_TEXT + " " + " ".join(_NOISE_KEYWORDS[:3])
    assert _page_score(noisy) == 0.0, _page_score(noisy)


def test_the_score_never_exceeds_one():
    best = _KEYWORD_TEXT + " " + _NUMBERS + " | "
    assert 0.0 <= _page_score(best) <= 1.0


def test_the_contract_refuses_a_body_without_the_noise_penalty():
    def no_noise_penalty(text: str) -> float:
        """The pre-contract shortcut: the noise factor and the guard both dropped."""
        if not text or len(text) < 50:
            return 0.0
        lower = text.lower()
        keyword_hits = sum(1 for kw in _FINANCIAL_KEYWORDS if kw in lower)
        keyword_score = min(keyword_hits / 8.0, 1.0)
        numbers = re.findall(r"\d[\d,]+\.?\d*", text)
        number_score = min(len(numbers) / 30.0, 1.0)
        table_bonus = 0.2 if ("|" in text or "\t" in text) else 0.0
        return keyword_score * 0.4 + number_score * 0.4 + table_bonus

    with_one = _KEYWORD_TEXT + " " + _NOISE_KEYWORDS[0]
    with_three = _KEYWORD_TEXT + " " + " ".join(_NOISE_KEYWORDS[:3])
    assert abs(no_noise_penalty(with_one) - 0.4) < 1e-9
    assert no_noise_penalty(with_three) > 0.0
    try:
        PAGE_SCORE_CONTRACT.check(no_noise_penalty)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the noise-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no noise penalty")
    assert not _ensures_page_score((with_three,), {}, no_noise_penalty(with_three)), (
        "the clause accepted a non-zero score for a three-noise-keyword page"
    )
