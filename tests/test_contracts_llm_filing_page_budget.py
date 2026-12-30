"""R508: three-hundred-and-second contract -- `operator1.clients.llm_filing_extractor.
_select_top_pages`.

**DEFECT FOUND AND FIXED (R508): page 0 was added without checking the character
budget, so a long cover page blew past `max_chars`.**

`_select_top_pages` docstring says "Score pages and select the highest-scoring
ones up to max_chars", and the caller at `llm_filing_extractor.py:798` passes
`max_chars=12000` with the comment "select the top-scoring ones (up to 12K
chars)". But the page-0 block appended the page unconditionally:

    page_zero = next((s for s in scored if s[0] == 0), None)
    if page_zero:
        selected.append((page_zero[0], page_zero[1]))
        total_chars += len(page_zero[1])

Measured pre-fix: a 24 000-char page 0 with `max_chars=12000` returned
**24 015 chars** -- 12 015 over budget -- and that text goes straight to the
LLM prompt. Fixed by truncating page 0 to `max_chars`.

Measured and pinned after the fix:

| case | pre-fix | fixed |
|---|---|---|
| 24 000-char page 0, budget 12 000 | 24 015 chars | 12 015 chars |
| normal pages (3 small) | all included, ordered | all included, ordered |
| page 0 exactly at budget | 12 015 | 12 015 |
| budget 100 with a 500-char page 0 | 515 | 115 |

The residual 15 chars are the `--- Page N ---` headers, which the function
never counted (it budgets page CONTENT); that is stated rather than hidden.

**Discriminating case:** a page 0 larger than the budget must be truncated
(pre-fix it was returned whole).

NOT pinned here: the PDF text extraction and the LLM call itself.
"""

from __future__ import annotations

from operator1.clients.llm_filing_extractor import _select_top_pages
from operator1.contracts import Contract

_HEADER_ALLOWANCE = 20  # "\n\n--- Page N ---\n" per page
_BIG0 = "cover " * 4000
_CASES = (
    ([(0, "cover"), (2, "revenue 100"), (1, "net income 50")], 12000),
    ([(0, _BIG0), (1, "revenue 100")], 12000),
    ([(0, "x" * 12000)], 12000),
    ([(0, "a" * 500)], 100),
    ([(1, "zzz")], 12000),
    ([], 12000),
)

_CONTRACT = Contract(
    name="_select_top_pages",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        isinstance(result, str) and len(result) <= args[1] + _HEADER_ALLOWANCE * 8
    ),
    cases=_CASES,
)


def test_the_contract_holds():
    assert _CONTRACT.check(_select_top_pages) == len(_CASES)


def test_a_large_page_zero_is_truncated_to_the_budget():
    """The discriminator: pre-fix this returned 24 015 chars for a 12 000 budget."""
    out = _select_top_pages([(0, _BIG0), (1, "revenue 100")], max_chars=12000)
    assert len(out) <= 12000 + _HEADER_ALLOWANCE
    assert len(out) < 24000


def test_the_small_budget_case_is_bounded():
    out = _select_top_pages([(0, "a" * 500)], max_chars=100)
    assert len(out) <= 100 + _HEADER_ALLOWANCE


def test_normal_pages_still_all_appear_in_reading_order():
    out = _select_top_pages([(0, "cover"), (2, "revenue 100"), (1, "net income 50")])
    headers = [line for line in out.splitlines() if line.startswith("--- Page")]
    assert headers == ["--- Page 1 ---", "--- Page 2 ---", "--- Page 3 ---"]


def test_page_zero_is_kept_for_metadata():
    out = _select_top_pages([(0, "cover page text"), (1, "revenue 100")])
    assert "cover page text" in out


def test_the_empty_and_no_score_cases():
    assert _select_top_pages([]) == ""
    assert _select_top_pages([(1, "zzz")]) == ""


def test_the_contract_refuses_the_unbudgeted_page_zero():
    """The pre-fix body: page 0 appended without a budget check."""

    def old(page_texts, max_chars=12000):
        scored = sorted(
            ((pn, text, 1.0) for pn, text in page_texts), key=lambda x: x[2], reverse=True
        )
        selected = []
        total = 0
        zero = next((s for s in scored if s[0] == 0), None)
        if zero:
            selected.append((zero[0], zero[1]))
            total += len(zero[1])
        for pn, text, score in scored:
            if pn == 0 or score <= 0:
                continue
            if total + len(text) > max_chars:
                break
            selected.append((pn, text))
            total += len(text)
        selected.sort(key=lambda x: x[0])
        return "\n\n".join(f"--- Page {pn + 1} ---\n{t}" for pn, t in selected)

    got = old([(0, _BIG0), (1, "revenue 100")], 12000)
    assert len(got) > 24000  # the pre-fix overshoot
    # the fixed function stays inside the budget
    fixed = _select_top_pages([(0, _BIG0), (1, "revenue 100")], 12000)
    assert len(fixed) <= 12000 + _HEADER_ALLOWANCE
