"""R376: hundred-and-forty-first contract -- `filing_discoverer`'s JSE fiscal-period date
parser, its day-first pattern and its three documented examples.

The docstring states the job with three examples:

    "Extract fiscal period end date from JSE SENS filing title.
      'Results for the Year Ended 31 December 2025'
      'Interim Results for the Six Months Ended 30 June 2025'
      'Financial Results for Year Ending 28 February 2026'"

and the body has ONE pattern, `End[ed|ing] <DD> <Month> <YYYY>` (note `End(?:ed|ing)` so
both "Ended" and "Ending" match), a 12-month map and an empty string when nothing matches.

Measured and pinned:

* **all three docstring examples**: `Ended 31 December 2025` -> **2025-12-31**, `Ended 30
  June 2025` -> **2025-06-30** and (the "Ending" spelling) `Year Ending 28 February 2026` ->
  **2026-02-28**;
* **the day is zero-padded**: `Ended 5 March 2024` -> **2024-03-05**;
* **a month-only title yields `""`** (there is no day-less pattern here, unlike the BSE
  parser) -- measured: `Ended July 2025` -> `""`;
* no date and `""` -> `""`; the month lookup is case-insensitive.

**The discriminating case is the `Ending` spelling.** The docstring's third example is
`Year Ending 28 February 2026`, which only matches because the pattern is
`End(?:ed|ing)`. A body that matched only `Ended` still returns dates for the first two
examples and would return **`""`** for every "Year Ending" filing. The clause pins it.

NOT pinned here: the JSE discoverer's WCF calls, `_classify_jse_filing_type` (its own
contract) and `try_filing_extraction`.
"""

from __future__ import annotations

import re

from operator1.clients.filing_discoverer import _parse_jse_report_date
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
_PATTERN = r"[Ee]nd(?:ed|ing)\s+(\d{1,2})\s+(\w+)\s+(\d{4})"


def _ensures_jse_date(args, _kwargs, result) -> bool:
    title = args[0]
    if not isinstance(result, str):
        return False
    # THE RULE: ONE day-first pattern matching Ended AND Ending; `""` otherwise
    match = re.search(_PATTERN, title, re.IGNORECASE)
    if match:
        groups = match.groups()
        if groups[1].lower() in _MONTHS:
            return result == f"{groups[2]}-{_MONTHS[groups[1].lower()]}-{int(groups[0]):02d}"
    return result == ""


_TITLES = (
    "Results for the Year Ended 31 December 2025",
    "Interim Results for the Six Months Ended 30 June 2025",
    "Financial Results for Year Ending 28 February 2026",
    "Ended 5 March 2024",
    "Ended July 2025",
    "no date",
    "",
)

JSE_DATE_CONTRACT = Contract(
    name="_parse_jse_report_date",
    requires=None,
    ensures=_ensures_jse_date,
    cases=tuple((t,) for t in _TITLES),
)


def test_the_jse_date_contract_holds():
    assert JSE_DATE_CONTRACT.check(_parse_jse_report_date) == len(_TITLES)


def test_the_docstrings_three_examples():
    assert _parse_jse_report_date("Results for the Year Ended 31 December 2025") == "2025-12-31"
    assert _parse_jse_report_date("Interim Results for the Six Months Ended 30 June 2025") == (
        "2025-06-30"
    )
    assert _parse_jse_report_date("Financial Results for Year Ending 28 February 2026") == (
        "2026-02-28"
    )


def test_the_day_is_zero_padded():
    assert _parse_jse_report_date("Ended 5 March 2024") == "2024-03-05"


def test_a_month_only_title_yields_empty():
    assert _parse_jse_report_date("Ended July 2025") == ""
    assert _parse_jse_report_date("no date") == ""
    assert _parse_jse_report_date("") == ""


def test_the_contract_refuses_a_body_that_only_matches_ended():
    def ended_only(title: str) -> str:
        """The pre-contract shortcut: `Ended` only, so `Year Ending` yields nothing."""
        match = re.search(r"[Ee]nded\s+(\d{1,2})\s+(\w+)\s+(\d{4})", title, re.IGNORECASE)
        if match:
            groups = match.groups()
            if groups[1].lower() in _MONTHS:
                return f"{groups[2]}-{_MONTHS[groups[1].lower()]}-{int(groups[0]):02d}"
        return ""

    ending = "Financial Results for Year Ending 28 February 2026"
    assert ended_only(ending) == ""
    assert _parse_jse_report_date(ending) == "2026-02-28"
    try:
        JSE_DATE_CONTRACT.check(ended_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the Ending-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that cannot match 'Ending'")
    assert not _ensures_jse_date((ending,), {}, ended_only(ending)), (
        "the clause accepted an empty date for a `Year Ending` filing"
    )
