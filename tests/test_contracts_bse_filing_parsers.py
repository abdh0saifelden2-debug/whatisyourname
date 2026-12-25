"""R398: hundred-and-eightieth and hundred-and-eighty-first contracts --
`clients.filing_discoverer._parse_bse_report_date` (the BSE subject-line date parser) and
`_classify_bse_filing_type` (the annual/quarterly/interim classifier).

**180 -- `_parse_bse_report_date`.** The docstring gives two worked examples and names the
pattern: "Pattern: 'Ended Month DD, YYYY' or 'Ended DD Month YYYY'". The body has two
regexes, a month table, and the rule that a subject matching neither yields the **empty
string** (the caller then sets `report_date=""`).

Measured and pinned:

* **'Ended December 31, 2025' -> '2025-12-31'** and **'Ended 31 March 2025' ->
  '2025-03-31'** (both word orders);
* **'Ended June 2024' -> '2024-06-01'** -- the two-group pattern (month + year, no day)
  defaults the day to **01**, which is a deliberate convention in the body;
* the whole subject is case-insensitive and leading text is ignored ('Quarter ended
  September 30, 2024' -> '2024-09-30');
* **a subject with no date, and the empty string, both give `""`** -- not a guess and not
  a default date;
* **an abbreviated month is not parsed** ('Quarter Ended Mar 31 2025' -> `""`): the month
  table only holds full names, and the clause records that limit rather than inventing
  support.

**The discriminating case is the two-group day-01 branch.** A body that dropped it would
return `""` for 'Ended June 2024' (a fiscal-period line with no day) instead of
'2024-06-01'; the clause pins the 01.

**The second discriminating case is the empty-string failure.** A body that defaulted to
today's date or to a fixed year returns a parseable date for a subject it could not read
-- the "silence reads as data" class again. The clause pins `""`.

**181 -- `_classify_bse_filing_type`.** The docstring: "Classify BSE filing as annual,
quarterly, or interim." The body's own comment states an ordering rule -- "Check half
year / six months BEFORE 'year ended' to avoid false match" -- and the chain is:

    "half year" or "six months"          -> "interim"
    "year ended" or "annual"             -> "annual"
    "quarter"                            -> "quarterly"
    otherwise (unreachable `quarter` plus the fall-through) -> "quarterly"

Measured and pinned: 'Half Year Results' and 'Six Months Ended' are **interim**;
**'HALF YEARLY results year ended' is interim** -- the ordering rule, because it contains
both phrases and the half-year branch must win; 'Year Ended March 31' and 'Annual Report'
are annual; 'Quarter ended December 31' is quarterly; and a subject naming none of them
('Board meeting outcome', 'financial results') is **quarterly** by the fall-through.

**The discriminating case is the ordering.** A body testing `"year ended"` first returns
**annual** for a half-yearly filing that also says "year ended" -- which would then be
filed as an annual report and its period-end read as a year end. The clause pins the
ordering.

**The second discriminating case is the fall-through.** A body that returned `""` for an
unrecognised subject would drop the filing from the `annual`/`quarterly` counts the
discoverer logs (measured: both 'Board meeting outcome' and 'financial results' come back
`quarterly`). The clause pins the measured answer, and the docstring's own three-value
promise means `quarterly` is the only remaining member.

NOT pinned here: the six `BSEFilingDiscoverer.discover_filings` implementations in this
module, `_parse_results`, `has_filings`/`annual_filings`/`quarterly_filings` and the HTTP
session.
"""

from __future__ import annotations

from operator1.clients.filing_discoverer import (
    _classify_bse_filing_type,
    _parse_bse_report_date,
)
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


def _expected_date(subject: str) -> str:
    """The rule the docstring states: two patterns over the full-name month table."""
    import re

    for pattern in (
        r"[Ee]nded\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})",
        r"[Ee]nded\s+(\d{1,2})\s+(\w+)\s+(\d{4})",
        r"[Ee]nded\s+(\w+)\s+(\d{4})",
    ):
        match = re.search(pattern, subject, re.IGNORECASE)
        if not match:
            continue
        groups = match.groups()
        if len(groups) == 3:
            month = groups[0].lower()
            if month in _MONTHS:
                return f"{groups[2]}-{_MONTHS[month]}-{int(groups[1]):02d}"
            month = groups[1].lower()
            if month in _MONTHS:
                return f"{groups[2]}-{_MONTHS[month]}-{int(groups[0]):02d}"
        elif len(groups) == 2:
            month = groups[0].lower()
            if month in _MONTHS:
                return f"{groups[1]}-{_MONTHS[month]}-01"
    return ""


def _ensures_report_date(args, _kwargs, result) -> bool:
    (subject,) = args
    if not isinstance(result, str):
        return False
    # THE RULE: the date is either YYYY-MM-DD or the EMPTY STRING -- never a guess
    if result == "":
        return _expected_date(subject) == ""
    return result == _expected_date(subject)


_DATE_CASES = (
    ("Consolidated ... For The Quarter And Nine Months Ended December 31, 2025",),
    ("Financial Results For The Year Ended March 31, 2025",),
    ("Results Ended 31 March 2025",),
    ("Quarter ended September 30, 2024",),
    ("Ended June 2024",),
    ("Ended December 31, 2025",),
    ("no date here",),
    ("",),
    ("Quarter Ended Mar 31 2025",),
)

REPORT_DATE_CONTRACT = Contract(
    name="_parse_bse_report_date", requires=None, ensures=_ensures_report_date, cases=_DATE_CASES
)


def _ensures_filing_type(args, _kwargs, result) -> bool:
    (subject,) = args
    if result not in ("annual", "quarterly", "interim"):
        return False
    lower = subject.lower()
    # THE RULE: the half-year branch is tested FIRST, so it wins over "year ended"
    if "half year" in lower or "six months" in lower:
        return result == "interim"
    if "year ended" in lower or "annual" in lower:
        return result == "annual"
    # THE RULE: everything else -- "quarter" or nothing recognisable -- is quarterly
    return result == "quarterly"


_TYPE_CASES = (
    ("Half Year Results",),
    ("Six Months Ended",),
    ("HALF YEARLY results year ended",),
    ("Year Ended March 31",),
    ("Annual Report",),
    ("Quarter ended December 31",),
    ("Board meeting outcome",),
    ("financial results",),
    ("",),
)

TYPE_CONTRACT = Contract(
    name="_classify_bse_filing_type", requires=None, ensures=_ensures_filing_type, cases=_TYPE_CASES
)


def test_the_two_bse_contracts_hold():
    assert REPORT_DATE_CONTRACT.check(_parse_bse_report_date) == len(_DATE_CASES)
    assert TYPE_CONTRACT.check(_classify_bse_filing_type) == len(_TYPE_CASES)


def test_both_word_orders_and_the_month_only_day_one_convention():
    assert _parse_bse_report_date("Ended December 31, 2025") == "2025-12-31"
    assert _parse_bse_report_date("Results Ended 31 March 2025") == "2025-03-31"
    assert _parse_bse_report_date("Quarter ended September 30, 2024") == "2024-09-30"
    # the two-group pattern defaults the day to 01
    assert _parse_bse_report_date("Ended June 2024") == "2024-06-01"
    # the documented example lines still parse
    assert (
        _parse_bse_report_date(
            "Consolidated ... For The Quarter And Nine Months Ended December 31, 2025"
        )
        == "2025-12-31"
    )
    assert (
        _parse_bse_report_date("Financial Results For The Year Ended March 31, 2025")
        == "2025-03-31"
    )


def test_an_unparseable_subject_is_empty_not_a_guess():
    """The discriminating rule: no date means no date, not today and not a fixed year."""
    assert _parse_bse_report_date("no date here") == ""
    assert _parse_bse_report_date("") == ""
    # the month table holds full names only -- an abbreviation is a recorded limit
    assert _parse_bse_report_date("Quarter Ended Mar 31 2025") == ""


def test_the_report_date_contract_refuses_a_body_without_the_day_one_branch():
    def no_day_branch(subject: str) -> str:
        """The broken shape: the two-group (month + year) pattern dropped."""
        import re

        for pattern in (r"[Ee]nded\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})",):
            match = re.search(pattern, subject, re.IGNORECASE)
            if not match:
                continue
            groups = match.groups()
            month = groups[0].lower()
            if month in _MONTHS:
                return f"{groups[2]}-{_MONTHS[month]}-{int(groups[1]):02d}"
            month = groups[1].lower()
            if month in _MONTHS:
                return f"{groups[2]}-{_MONTHS[month]}-{int(groups[0]):02d}"
        return ""

    assert no_day_branch("Ended June 2024") == "", "the real body gives 2024-06-01"
    try:
        REPORT_DATE_CONTRACT.check(no_day_branch)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body without the month-only branch.
        pass
    else:
        raise AssertionError("the clause accepted a body that drops the month-only branch")


def test_the_report_date_contract_refuses_a_default_date():
    def default_date(subject: str) -> str:
        """The broken shape: silence becomes data -- a fixed date for an unreadable subject."""
        parsed = _parse_bse_report_date(subject)
        return parsed if parsed else "1970-01-01"

    assert default_date("no date here") == "1970-01-01"
    try:
        REPORT_DATE_CONTRACT.check(default_date)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the fabricated date.
        pass
    else:
        raise AssertionError("the clause accepted a fabricated date")


def test_the_half_year_branch_wins_over_year_ended():
    """The discriminating rule the body's own comment states."""
    assert _classify_bse_filing_type("Half Year Results") == "interim"
    assert _classify_bse_filing_type("Six Months Ended") == "interim"
    # contains BOTH "half yearly" and "year ended" -- the half-year branch must win
    assert _classify_bse_filing_type("HALF YEARLY results year ended") == "interim"
    assert _classify_bse_filing_type("Year Ended March 31") == "annual"
    assert _classify_bse_filing_type("Annual Report") == "annual"
    assert _classify_bse_filing_type("Quarter ended December 31") == "quarterly"


def test_an_unrecognised_subject_is_quarterly_not_empty():
    assert _classify_bse_filing_type("Board meeting outcome") == "quarterly"
    assert _classify_bse_filing_type("financial results") == "quarterly"
    assert _classify_bse_filing_type("") == "quarterly"


def test_the_type_contract_refuses_year_ended_first():
    def year_first(subject: str) -> str:
        """The broken shape: 'year ended' tested before 'half year'."""
        lower = subject.lower()
        if "year ended" in lower or "annual" in lower:
            return "annual"
        if "half year" in lower or "six months" in lower:
            return "interim"
        if "quarter" in lower:
            return "quarterly"
        return "quarterly"

    assert year_first("HALF YEARLY results year ended") == "annual", "the real answer is interim"
    try:
        TYPE_CONTRACT.check(year_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong ordering.
        pass
    else:
        raise AssertionError("the clause accepted the year-first ordering")


def test_the_type_contract_refuses_an_empty_fall_through():
    def empty_fallthrough(subject: str) -> str:
        """The broken shape: an unrecognised subject drops out of the counts."""
        lower = subject.lower()
        if "half year" in lower or "six months" in lower:
            return "interim"
        if "year ended" in lower or "annual" in lower:
            return "annual"
        if "quarter" in lower:
            return "quarterly"
        return ""

    assert empty_fallthrough("Board meeting outcome") == ""
    try:
        TYPE_CONTRACT.check(empty_fallthrough)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the empty fall-through.
        pass
    else:
        raise AssertionError("the clause accepted an empty fall-through")
