"""R411: two-hundredth and two-hundred-and-first contracts --
`clients.bundesanzeiger_scraper._parse_fiscal_dates` (the German filing-title fiscal-year
extractor) and `_classify_filing` (konzernabschluss / jahresabschluss /
halbjahresbericht / other).

**200 -- `_parse_fiscal_dates`.** The docstring gives the title shape with an example:
"Titles look like: `Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022`".
The body matches `vom DD.MM.YYYY bis (?:zum )?DD.MM.YYYY` and re-orders each date from
`DD.MM.YYYY` to ISO, returning `(start, end)`; nothing matched -> `("", "")`.

Measured and pinned:

* **the docstring's example** -> `("2021-10-01", "2022-09-30")` (a German fiscal year, not
  a calendar one), and a calendar year `01.01.2023 .. 31.12.2023` -> `("2023-01-01",
  "2023-12-31")`;
* **`zum` is optional** \u2014 `bis 30.09.2022` (no `zum`) gives the same pair (the pattern
  is `bis\\s+(?:zum\\s+)?`);
* **the day-month order is German**, not US: `01.10.2021` -> **2021-10-01**, not 2021-01-10;
* **a title with one-digit components (`1.1.2021`) does not match** \u2014 the pattern is
  `\\d{2}\\.\\d{2}\\.\\d{4}` and the body returns `("", "")` (measured);
* **no dates / empty string -> `("", "")`**.

**The discriminating case is the DD.MM -> ISO re-ordering.** A body that kept the German
order (`2021-10-01` written as `2021-01-10` since it slices `[6:]`, `[3:5]`, `[:2]` into
YYYY-MM-DD) \u2014 the real body maps day->last. A U.S. reading (`MM.DD`) would put **10** in
the month position, so `01.10.2021` would come out as 2021-01-10; the clause pins the
German reading.

**The second discriminating case is the optional `zum`.** A body requiring the literal
`bis zum` returns `("", "")` for the `bis 30.09.2022` form, which is a title shape
Bundesanzeiger actually serves; the clause pins the pair.

**201 -- `_classify_filing`.** Docstring: "Classify filing type from title." The body:

    "konzernabschluss" in lower  -> "konzernabschluss"
    "jahresabschluss" in lower   -> "jahresabschluss"
    "halbjahres" in lower        -> "halbjahresbericht"
    otherwise                    -> "other"

Measured and pinned: the three German forms ("Konzernabschluss 2023" ->
`konzernabschluss`, "Jahresabschluss 2022" -> `jahresabschluss`, "Halbjahresbericht
2023" -> `halbjahresbericht`), case-insensitivity (`KONZERNABSCHLUSS` -> konzernabschluss),
and an unrecognised title and the empty string -> **`other`**. **The discriminating case is
the `other` fall-through.** The HKEX classifier falls through to `annual` and the BSE one
to `quarterly` (R398/R409 pin those); this one **declares a real fourth value `other`**,
so an unrecognised German title must NOT be labelled a filing type \u2014 the clause pins it.

**A measured ordering note (not a defect):** `konzernabschluss` is tested first, so a title
mentioning both words (a consolidated statement that says `Konzernabschluss` and also
contains `Jahresabschluss`) classifies as `konzernabschluss`. The caller in
`search_bundesanzeiger` asserts that ordering elsewhere (`konzern = [f for f in filings if
f.filing_type == "konzernabschluss"]`), so the clause pins the priority order too.

NOT pinned here: `_detect_unit_multiplier` and the scraper's HTTP paths.
"""

from __future__ import annotations

import re

from operator1.clients.bundesanzeiger_scraper import _classify_filing, _parse_fiscal_dates
from operator1.contracts import Contract, ContractViolation


def _expected_dates(title: str) -> tuple[str, str]:
    match = re.search(
        r"vom\s+(\d{2}\.\d{2}\.\d{4})\s+bis\s+(?:zum\s+)?(\d{2}\.\d{2}\.\d{4})",
        title,
    )
    if not match:
        return "", ""
    start_de, end_de = match.group(1), match.group(2)
    return (
        f"{start_de[6:]}-{start_de[3:5]}-{start_de[:2]}",
        f"{end_de[6:]}-{end_de[3:5]}-{end_de[:2]}",
    )


_DATE_CASES = (
    "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022",
    "Konzernabschluss zum Geschäftsjahr vom 01.01.2023 bis zum 31.12.2023",
    "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis 30.09.2022",
    "Jahresabschluss vom 1.1.2021 bis 31.12.2021",
    "no dates here",
    "",
)

FISCAL_DATES_CONTRACT = Contract(
    name="_parse_fiscal_dates",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_dates(args[0]),
    cases=tuple((t,) for t in _DATE_CASES),
)


def _ensures_classify(args, _kwargs, result) -> bool:
    (title,) = args
    if result not in ("konzernabschluss", "jahresabschluss", "halbjahresbericht", "other"):
        return False
    lower = title.lower()
    # THE RULE: the priority order is konzern -> jahres -> halbjahr -> other
    if "konzernabschluss" in lower:
        return result == "konzernabschluss"
    if "jahresabschluss" in lower:
        return result == "jahresabschluss"
    if "halbjahres" in lower:
        return result == "halbjahresbericht"
    return result == "other"


_TYPE_CASES = (
    "Konzernabschluss 2023",
    "Jahresabschluss 2022",
    "Halbjahresbericht 2023",
    "KONZERNABSCHLUSS",
    "something",
    "",
    "Konzernabschluss und Jahresabschluss 2023",
)

CLASSIFY_CONTRACT = Contract(
    name="_classify_filing",
    requires=None,
    ensures=_ensures_classify,
    cases=tuple((t,) for t in _TYPE_CASES),
)


def test_the_two_german_filing_contracts_hold():
    assert FISCAL_DATES_CONTRACT.check(_parse_fiscal_dates) == len(_DATE_CASES)
    assert CLASSIFY_CONTRACT.check(_classify_filing) == len(_TYPE_CASES)


def test_the_docstring_example_is_a_german_fiscal_year():
    assert _parse_fiscal_dates(
        "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022"
    ) == ("2021-10-01", "2022-09-30")
    assert _parse_fiscal_dates(
        "Konzernabschluss zum Geschäftsjahr vom 01.01.2023 bis zum 31.12.2023"
    ) == ("2023-01-01", "2023-12-31")


def test_zum_is_optional_and_the_day_month_order_is_german():
    """The discriminating rules: `bis 30.09.2022` works, and 01.10 is 1 October."""
    assert _parse_fiscal_dates(
        "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis 30.09.2022"
    ) == ("2021-10-01", "2022-09-30")
    start, end = _parse_fiscal_dates(
        "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022"
    )
    assert start == "2021-10-01", "the day is 01 and the month 10 (German), not US"
    assert end == "2022-09-30"


def test_one_digit_components_and_missing_dates_give_empty_strings():
    assert _parse_fiscal_dates("Jahresabschluss vom 1.1.2021 bis 31.12.2021") == ("", "")
    assert _parse_fiscal_dates("no dates here") == ("", "")
    assert _parse_fiscal_dates("") == ("", "")


def test_the_classifier_returns_the_declared_four_values():
    assert _classify_filing("Konzernabschluss 2023") == "konzernabschluss"
    assert _classify_filing("Jahresabschluss 2022") == "jahresabschluss"
    assert _classify_filing("Halbjahresbericht 2023") == "halbjahresbericht"
    assert _classify_filing("KONZERNABSCHLUSS") == "konzernabschluss"
    assert _classify_filing("something") == "other"
    assert _classify_filing("") == "other"
    # the priority order: konzern wins when both words are present
    assert _classify_filing("Konzernabschluss und Jahresabschluss 2023") == "konzernabschluss"


def test_the_date_contract_refuses_a_us_month_day_reading():
    def us_reading(title: str) -> tuple[str, str]:
        """The broken shape: MM.DD.YYYY, so 01.10.2021 becomes 2021-01-10."""
        match = re.search(
            r"vom\s+(\d{2})\.(\d{2})\.(\d{4})\s+bis\s+(?:zum\s+)?(\d{2})\.(\d{2})\.(\d{4})", title
        )
        if not match:
            return "", ""
        g = match.groups()
        return f"{g[2]}-{g[0]}-{g[1]}", f"{g[5]}-{g[3]}-{g[4]}"

    got = us_reading("Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022")
    assert got == ("2021-01-10", "2022-30-09"), got
    assert _parse_fiscal_dates(
        "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis zum 30.09.2022"
    ) == ("2021-10-01", "2022-09-30")
    try:
        FISCAL_DATES_CONTRACT.check(us_reading)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the U.S. reading.
        pass
    else:
        raise AssertionError("the clause accepted a U.S. month-day reading")


def test_the_date_contract_refuses_a_body_that_requires_zum():
    def requires_zum(title: str) -> tuple[str, str]:
        """The broken shape: the literal `bis zum` required, so `bis ` never parses."""
        match = re.search(r"vom\s+(\d{2}\.\d{2}\.\d{4})\s+bis\s+zum\s+(\d{2}\.\d{2}\.\d{4})", title)
        if not match:
            return "", ""
        a, b = match.group(1), match.group(2)
        return (
            f"{a[6:]}-{a[3:5]}-{a[:2]}",
            f"{b[6:]}-{b[3:5]}-{b[:2]}",
        )

    assert requires_zum("Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis 30.09.2022") == (
        "",
        "",
    )
    assert _parse_fiscal_dates(
        "Jahresabschluss zum Geschäftsjahr vom 01.10.2021 bis 30.09.2022"
    ) == ("2021-10-01", "2022-09-30")
    try:
        FISCAL_DATES_CONTRACT.check(requires_zum)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the zum-only body.
        pass
    else:
        raise AssertionError("the clause accepted a body that requires `bis zum`")


def test_the_classify_contract_refuses_the_unknown_default_of_the_siblings():
    def annual_default(title: str) -> str:
        """The broken shape: the HKEX-style `annual` default for an unrecognised title."""
        lower = title.lower()
        if "konzernabschluss" in lower:
            return "konzernabschluss"
        if "jahresabschluss" in lower:
            return "jahresabschluss"
        if "halbjahres" in lower:
            return "halbjahresbericht"
        return "annual"

    assert annual_default("something") == "annual", "the real body returns `other`"
    try:
        CLASSIFY_CONTRACT.check(annual_default)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the borrowed `annual` default.
        pass
    else:
        raise AssertionError("the clause accepted an `annual` fall-through")
