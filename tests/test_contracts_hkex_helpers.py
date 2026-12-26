"""R409: hundred-and-ninety-seventh and hundred-and-ninety-eighth contracts --
`clients.hkex_scraper._parse_report_date` (the HKEX filing-title fiscal-period parser) and
`_classify_filing_type` (annual / interim / quarterly), the two helpers HKEX discovery
derives `report_date` and `filing_type` from (`hkex_scraper.py:210-211`).

Ledger R131 already established these two are the **live** copy: the duplicates in
`filing_discoverer.py` had zero callers and were deleted, and HKEX discovery delegates to
`HKEXScraper`. They had no contract until now.

**197 -- `_parse_report_date`.** The docstring gives the two formats with examples:
"Annual Results for the Year Ended **31 December 2024**" and "Interim Results for the Six
Months Ended **June 30, 2024**". The body has two patterns (day-month-year and
month-day-year) and a **full-name month table**.

Measured and pinned:

* **`"Annual Results for the Year Ended 31 December 2024"` -> `2024-12-31`** and
  **`"Interim Results for the Six Months Ended June 30, 2024"` -> `2024-06-30`** (both
  docstring examples);
* both word orders parse \u2014 `"Ended 30 June 2024"` -> `2024-06-30`, and a lowercase
  `"ended 1 January 2025"` -> `2025-01-01` (the pattern is `[Ee]nded`);
* **a title with no date, and the empty string, give `""`** \u2014 never a guess;
* **an abbreviated month is not supported** \u2014 `"Ended 31 Dec 2024"` -> `""` (the
  month table holds full names only; recorded as a limit);
* **a two-digit year is not accepted** \u2014 `"Ended 30 June 24"` -> `""`.

**The discriminating case is the two-digit year / abbreviated month.** A body that
accepted `\\d{2,4}` years or a 3-letter month returns a plausible date where the real body
returns `""`; the clause pins the empty strings.

**198 -- `_classify_filing_type`.** Docstring: "Classify filing as annual, interim, or
quarterly from its title." The body:

    "annual" in lower or "year ended" in lower   -> "annual"
    "interim" in lower or "half" in lower or "six months" in lower -> "interim"
    "quarter" in lower or "three months" in lower -> "quarterly"
    otherwise                                     -> "annual"   # the fall-through

Measured and pinned: `"Annual Results"` -> annual, `"Interim Results"` -> interim,
`"Quarterly Report"` -> quarterly, `"Six Months Ended"` and `"Half Year Report"` ->
interim, `"Three Months Ended"` -> quarterly, `"Year Ended 31 Dec"` -> annual; **the
three values are the only outputs**; and an unrecognised title (`"Financial Results"`,
`"something else"`, the empty string) is **`"annual"`**.

**The discriminating case is the `"annual"` fall-through.** The sibling BSE classifier in
`filing_discoverer` falls through to **`quarterly`** (R398 pins that), so the two clients
disagree on an unrecognised title. The clause pins the measured HKEX answer so a future
edit cannot silently change it.

**RECORDED DIVERGENCE (no edit) \u2014 the fall-through default.** An unrecognised title
is labelled **`"annual"`** with no log line and no qualifier. This is a silent default of
the "silence reads as data" shape, BUT measured for downstream harm: `filing_type` is
consumed only by `FilingDiscovery.annual_filings()` / `quarterly_filings()` (which the
discoverer uses to **log counts**, `filing_discoverer.py:700-701`) and by the shareholding
fallback `annual_filings()[:2]` (`:2719`); no statement or ratio is derived from the
classification, and `HKEXScraper.search_filings` already filters every record through
`_is_financial_filing` (title must contain `result`/`financial`/`annual report` or the
record must carry `[results]`). Changing the default would move those two counts and the
shareholding candidates with no demonstrated wrong output \u2014 an owner decision, not a
proven bug. Recorded rather than changed.

NOT pinned here: `_parse_api_record` (the release-date DD/MM/YYYY conversion and the
file-link/format handling), `_is_financial_filing` and `HKEXScraper`.
"""

from __future__ import annotations

import re

from operator1.clients.hkex_scraper import _classify_filing_type, _parse_report_date
from operator1.contracts import Contract, ContractViolation

_MONTHS = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
}


def _expected_date(title: str) -> str:
    """The rule the docstring states: two patterns over the full-name month table."""
    for pattern in (
        r"[Ee]nded\s+(\d{1,2})\s+(\w+)\s+(\d{4})",
        r"[Ee]nded\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})",
    ):
        match = re.search(pattern, title, re.IGNORECASE)
        if not match:
            continue
        groups = match.groups()
        if groups[1].lower() in _MONTHS:
            return f"{groups[2]}-{_MONTHS[groups[1].lower()]}-{int(groups[0]):02d}"
        if groups[0].lower() in _MONTHS:
            return f"{groups[2]}-{_MONTHS[groups[0].lower()]}-{int(groups[1]):02d}"
    return ""


_DATE_CASES = (
    "Annual Results for the Year Ended 31 December 2024",
    "Interim Results for the Six Months Ended June 30, 2024",
    "Ended 30 June 2024",
    "ended 1 January 2025",
    "Quarter Ended 31 March 2025",
    "Ended 31 Dec 2024",
    "Ended 30 June 24",
    "no date",
    "",
)

REPORT_DATE_CONTRACT = Contract(
    name="_parse_report_date",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        isinstance(result, str) and result == _expected_date(args[0])
    ),
    cases=tuple((t,) for t in _DATE_CASES),
)


def _ensures_classify(args, _kwargs, result) -> bool:
    (title,) = args
    if result not in ("annual", "interim", "quarterly"):
        return False
    lower = title.lower()
    if "annual" in lower or "year ended" in lower:
        return result == "annual"
    if "interim" in lower or "half" in lower or "six months" in lower:
        return result == "interim"
    if "quarter" in lower or "three months" in lower:
        return result == "quarterly"
    # THE RULE: the fall-through is `annual` (not quarterly -- the BSE sibling differs)
    return result == "annual"


_TYPE_CASES = (
    "Annual Results",
    "Interim Results",
    "Quarterly Report",
    "Six Months Ended",
    "Half Year Report",
    "Three Months Ended",
    "Year Ended 31 Dec",
    "Financial Results",
    "something else",
    "",
    "ANNUAL RESULTS",
)

TYPE_CONTRACT = Contract(
    name="_classify_filing_type",
    requires=None,
    ensures=_ensures_classify,
    cases=tuple((t,) for t in _TYPE_CASES),
)


def test_the_two_hkex_contracts_hold():
    assert REPORT_DATE_CONTRACT.check(_parse_report_date) == len(_DATE_CASES)
    assert TYPE_CONTRACT.check(_classify_filing_type) == len(_TYPE_CASES)


def test_both_docstring_examples_parse():
    assert _parse_report_date("Annual Results for the Year Ended 31 December 2024") == "2024-12-31"
    assert (
        _parse_report_date("Interim Results for the Six Months Ended June 30, 2024") == "2024-06-30"
    )


def test_both_word_orders_parse_and_unparseable_titles_are_empty():
    assert _parse_report_date("Ended 30 June 2024") == "2024-06-30"
    assert _parse_report_date("ended 1 January 2025") == "2025-01-01"
    assert _parse_report_date("Quarter Ended 31 March 2025") == "2025-03-31"
    assert _parse_report_date("no date") == ""
    assert _parse_report_date("") == ""


def test_an_abbreviated_month_and_a_two_digit_year_are_not_accepted():
    """The discriminating rules: the month table holds full names; the year is 4 digits."""
    assert _parse_report_date("Ended 31 Dec 2024") == ""
    assert _parse_report_date("Ended 30 June 24") == ""


def test_the_classifier_covers_each_documented_type():
    assert _classify_filing_type("Annual Results") == "annual"
    assert _classify_filing_type("Interim Results") == "interim"
    assert _classify_filing_type("Quarterly Report") == "quarterly"
    assert _classify_filing_type("Six Months Ended") == "interim"
    assert _classify_filing_type("Half Year Report") == "interim"
    assert _classify_filing_type("Three Months Ended") == "quarterly"
    assert _classify_filing_type("Year Ended 31 Dec") == "annual"
    assert _classify_filing_type("ANNUAL RESULTS") == "annual"


def test_an_unrecognised_title_falls_through_to_annual():
    """The discriminating rule: HKEX falls through to `annual` (the BSE sibling to quarterly)."""
    for title in ("Financial Results", "something else", ""):
        assert _classify_filing_type(title) == "annual", title


def test_the_date_contract_refuses_a_two_digit_year_body():
    def lax_year(title: str) -> str:
        """The broken shape: accepts a 2-digit year, so '30 June 24' becomes 2024-06-30."""
        for pattern in (
            r"[Ee]nded\s+(\d{1,2})\s+(\w+)\s+(\d{2,4})",
            r"[Ee]nded\s+(\w+)\s+(\d{1,2}),?\s+(\d{2,4})",
        ):
            match = re.search(pattern, title, re.IGNORECASE)
            if not match:
                continue
            groups = match.groups()
            year = groups[2] if len(groups[2]) == 4 else f"20{groups[2]}"
            if groups[1].lower() in _MONTHS:
                return f"{year}-{_MONTHS[groups[1].lower()]}-{int(groups[0]):02d}"
            if groups[0].lower() in _MONTHS:
                return f"{year}-{_MONTHS[groups[0].lower()]}-{int(groups[1]):02d}"
        return ""

    assert lax_year("Ended 30 June 24") == "2024-06-30", "the real body returns ''"
    try:
        REPORT_DATE_CONTRACT.check(lax_year)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the lax year.
        pass
    else:
        raise AssertionError("the clause accepted a two-digit year")


def test_the_type_contract_refuses_a_quarterly_fall_through():
    def bse_style(title: str) -> str:
        """The broken shape: the BSE sibling's `quarterly` fall-through."""
        lower = title.lower()
        if "annual" in lower or "year ended" in lower:
            return "annual"
        if "interim" in lower or "half" in lower or "six months" in lower:
            return "interim"
        if "quarter" in lower or "three months" in lower:
            return "quarterly"
        return "quarterly"

    assert bse_style("something else") == "quarterly", "HKEX returns annual here"
    try:
        TYPE_CONTRACT.check(bse_style)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the BSE-style fall-through.
        pass
    else:
        raise AssertionError("the clause accepted the quarterly fall-through")
