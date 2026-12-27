"""R375: hundred-and-fortieth contract -- `filing_discoverer`'s BSE fiscal-period date
parser and its three documented shapes.

The docstring states the job and its two examples:

    "Extract fiscal period end date from BSE filing subject line.
      'Consolidated ... For The Quarter And Nine Months Ended December 31, 2025'
      'Financial Results For The Year Ended March 31, 2025'"

and the body lists the three patterns: `Ended <Month> <DD>, <YYYY>`, `Ended <DD> <Month>
<YYYY>` and (when no day is given) `Ended <Month> <YYYY>`, with a 12-month name->number map
and an empty string when nothing matches.

Measured and pinned:

* **the docstring's own two examples**: `"… Ended December 31, 2025"` -> **2025-12-31** and
  `"… Year Ended March 31, 2025"` -> **2025-03-31**;
* **`"Ended 31 March 2025"` (day first) -> 2025-03-31** -- the second pattern;
* **`"Ended September 2025"` (month only, no day) -> 2025-09-01** -- the month-only shape
  returns day **01** (which is what the body's `:02d`-free branch produces);
* **no date -> `""`** (and `""` -> `""`);
* the month lookup is **case-insensitive** and the day is zero-padded (`int(groups[1]):02d`).

**The discriminating case is the day-first shape.** A body that only parsed `Month DD,
YYYY` still returns a date string for the first two examples and would return **`""`** for
`"Ended 31 March 2025"` -- a filing whose report_date then cannot be fixed, which is one of
the two shapes the docstring's comment names. The clause pins all three.

NOT pinned here: the JSE date parser, the discoverers' network calls and
`try_filing_extraction`.
"""

from __future__ import annotations

import re

from operator1.clients.filing_discoverer import _parse_bse_report_date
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
_PATTERNS = (
    r"[Ee]nded\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})",
    r"[Ee]nded\s+(\d{1,2})\s+(\w+)\s+(\d{4})",
    r"[Ee]nded\s+(\w+)\s+(\d{4})",
)


def _ensures_bse_date(args, _kwargs, result) -> bool:
    subject = args[0]
    if not isinstance(result, str):
        return False
    # THE RULE: the three documented patterns, in order, with an empty string fallback
    for pattern in _PATTERNS:
        match = re.search(pattern, subject, re.IGNORECASE)
        if match:
            groups = match.groups()
            if len(groups) == 3:
                # "Month DD, YYYY": the month is groups[0]; "DD Month YYYY": groups[1]
                month_str = groups[0].lower()
                if month_str in _MONTHS:
                    return result == f"{groups[2]}-{_MONTHS[month_str]}-{int(groups[1]):02d}"
                month_str = groups[1].lower()
                if month_str in _MONTHS:
                    return result == f"{groups[2]}-{_MONTHS[month_str]}-{int(groups[0]):02d}"
            elif len(groups) == 2:
                month_str = groups[0].lower()
                if month_str in _MONTHS:
                    return result == f"{groups[1]}-{_MONTHS[month_str]}-01"
    return result == ""


_SUBJECTS = (
    "Consolidated ... For The Quarter And Nine Months Ended December 31, 2025",
    "Financial Results For The Year Ended March 31, 2025",
    "Results Ended 31 March 2025",
    "Results Ended September 2025",
    "Results ENDED JANUARY 5, 2024",
    "no date here",
    "",
)

BSE_DATE_CONTRACT = Contract(
    name="_parse_bse_report_date",
    requires=None,
    ensures=_ensures_bse_date,
    cases=tuple((s,) for s in _SUBJECTS),
)


def test_the_bse_date_contract_holds():
    assert BSE_DATE_CONTRACT.check(_parse_bse_report_date) == len(_SUBJECTS)


def test_the_docstrings_own_two_examples():
    assert (
        _parse_bse_report_date(
            "Consolidated ... For The Quarter And Nine Months Ended December 31, 2025"
        )
        == "2025-12-31"
    )
    assert _parse_bse_report_date("Financial Results For The Year Ended March 31, 2025") == (
        "2025-03-31"
    )


def test_the_day_first_shape_is_parsed():
    """The discriminating rule: `Ended 31 March 2025` -> 2025-03-31."""
    assert _parse_bse_report_date("Results Ended 31 March 2025") == "2025-03-31"


def test_the_month_only_shape_returns_the_first_of_the_month():
    assert _parse_bse_report_date("Results Ended September 2025") == "2025-09-01"


def test_the_month_lookup_is_case_insensitive_and_no_date_is_empty():
    assert _parse_bse_report_date("Results ENDED JANUARY 5, 2024") == "2024-01-05"
    assert _parse_bse_report_date("no date here") == ""
    assert _parse_bse_report_date("") == ""


def test_the_contract_refuses_a_body_that_skips_the_day_first_pattern():
    def month_first_only(subject: str) -> str:
        """The pre-contract shortcut: only the `Month DD, YYYY` and `Month YYYY` shapes."""
        for pattern in (_PATTERNS[0], _PATTERNS[2]):
            match = re.search(pattern, subject, re.IGNORECASE)
            if match:
                groups = match.groups()
                if len(groups) == 3:
                    month_str = groups[0].lower()
                    if month_str in _MONTHS:
                        return f"{groups[2]}-{_MONTHS[month_str]}-{int(groups[1]):02d}"
                elif len(groups) == 2:
                    month_str = groups[0].lower()
                    if month_str in _MONTHS:
                        return f"{groups[1]}-{_MONTHS[month_str]}-01"
        return ""

    subject = "Results Ended 31 March 2025"
    assert month_first_only(subject) == ""
    try:
        BSE_DATE_CONTRACT.check(month_first_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the day-first-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that cannot parse a day-first date")
    assert not _ensures_bse_date((subject,), {}, month_first_only(subject)), (
        "the clause accepted an empty date for `Ended 31 March 2025`"
    )
