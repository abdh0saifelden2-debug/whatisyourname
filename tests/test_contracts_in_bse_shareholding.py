"""R403: hundred-and-ninetieth contract -- `clients.in_bse._parse_shareholding_text`, the
SEBI Reg. 31 category shareholding parser, **plus two real defects found and fixed**.

The docstring names the categories the parser looks for, and lists the custodians form it
claims to support: `- Custodians (for GDR/ADR)`. The body is a pattern/category table and
one append per hit, guarded by `(0.01 < pct < 100)` and a name-dedup.

**THE TWO DEFECTS (R403), both measured:**

1. **The FII and DII patterns cross-matched each other.** The qualifiers were **optional**
   -- `(?:Foreign\\s+)?(?:Institutional\\s+Investor|FII|FPI)` and
   `(?:Domestic\\s+)?(?:Institutional\\s+Investor|DII)` -- so on a document containing only
   `Domestic Institutional Investors 20.3%` the parser produced **two rows both carrying
   20.3**: a "Foreign Institutional Investors" and a "Domestic Institutional Investors". A
   category that was absent was reported, with the other category's percentage. Fixed by
   requiring the qualifier for the long form and keeping only the bare acronyms standalone
   (`Foreign Institutional Investors | FII | FPI` and `Domestic Institutional Investors | DII`).
2. **`Custodians (for GDR/ADR)` never parsed.** The pattern required `for|of` with no
   parentheses, so the exact form the docstring lists returned **zero** rows, while
   `Custodian for GDR` parsed. Fixed by allowing an optional `(` before the instrument.

Measured after the fix (a full nine-category document): all nine rows, each with its own
percentage, **`Custodians (GDR/ADR)` included**. Measured before: **eight** rows, DII
carrying the FII value and no custodians row at all.

**What else is pinned** (the unchanged rules of the function):

* the **`0.01 < pct < 100` band** -- 100 and 0.005 and an unparseable `abc%` all add
  nothing, while 0.01..99.99 do;
* **percentages are rounded to 2 dp** (`8.123` -> `8.12`) and the value is a float;
* **a category already present is not added again** (measured: two parses of the same text
  leave the first percentage, 8.12 rather than 9.999);
* **the record shape** is fixed: `name`, `shares` 0, `percentage`, `holder_type`
  `"category"`, `date_reported` from `meeting["Fin_Year"]` (the empty string when absent),
  `source` `"bse_sast_pdf"`;
* the function returns `None` and appends in place.

**The discriminating case is the FII/DII qualifier.** The cross-match body returns a
well-formed list of well-formed dicts with in-range percentages -- nothing about the
output's shape reveals it, only the **value-to-category pairing**.

**The second discriminating case is the custodians form.** A body whose pattern cannot match
the docstring's own rendering publishes a shareholding breakdown that is missing the
GDR/ADR holder entirely.

**Falsification** (against the real module, bytecode cleared): re-optionalise the qualifier
and re-restrict the custodian form -> the pairing and custodians tests fail.

NOT pinned here: `_extract_holders_from_sast`, `_parse_sast_pdf_text`, the BSE session and
`INBseClient`.
"""

from __future__ import annotations

import pytest

from operator1.clients.in_bse import _parse_shareholding_text
from operator1.contracts import Contract, ContractViolation

#: The docstring's own category list, rendered the way the SEBI Reg. 31 tables read.
_FULL_TEXT = """
Promoter & Promoter Group 55.20%
Public Shareholding 44.80%
Foreign Institutional Investors 12.5%
Domestic Institutional Investors 20.3%
Mutual Funds 8.1%
Insurance Companies 4.2%
Banks & Financial Institutions 1.5%
Non-Resident Indians 2.0%
Custodians (for GDR/ADR) 0.5%
"""

_EXPECTED_NAMES = (
    "Promoter & Promoter Group",
    "Public Shareholding",
    "Foreign Institutional Investors",
    "Domestic Institutional Investors",
    "Mutual Funds",
    "Insurance Companies",
    "Banks & Financial Institutions",
    "Non-Resident Indians",
    "Custodians (GDR/ADR)",
)

#: (text, meeting) cases -- a fresh holders list is built per case because the function
#: APPENDS to its argument.
_CASES = (
    (_FULL_TEXT, {"Fin_Year": "2024"}),
    ("Domestic Institutional Investors 20.3%", {"Fin_Year": "2024"}),
    ("Foreign Institutional Investors 12.5%", {"Fin_Year": "2024"}),
    ("FII 5.5%", {"Fin_Year": "2024"}),
    ("Custodians (for GDR/ADR) 0.5%", {"Fin_Year": "2024"}),
    ("Promoter & Promoter Group 100%", {"Fin_Year": "2024"}),
    ("Promoter & Promoter Group 0.005%", {"Fin_Year": "2024"}),
    ("Mutual Funds 8.123%", {"Fin_Year": "2024"}),
    ("Mutual Funds 8.1%", {}),
    ("no categories here", {"Fin_Year": "2024"}),
)


def _run(text: str, meeting: dict) -> list[dict]:
    holders: list[dict] = []
    _parse_shareholding_text(text, holders, meeting)
    return holders


def _ensures_shareholding(args, _kwargs, result) -> bool:
    text, holders, meeting = args[0], args[1], args[2]
    if result is not None:
        return False
    for row in holders:
        if set(row) != {
            "name",
            "shares",
            "percentage",
            "holder_type",
            "date_reported",
            "source",
        }:
            return False
        if row["shares"] != 0 or row["holder_type"] != "category":
            return False
        if row["source"] != "bse_sast_pdf":
            return False
        if row["date_reported"] != meeting.get("Fin_Year", ""):
            return False
        # THE RULE: the percentage band is (0.01, 100) exclusive, rounded to 2 dp
        pct = row["percentage"]
        if not (0.01 < pct < 100):
            return False
        if round(pct, 2) != pct:
            return False
    # THE RULE: no category appears twice
    names = [r["name"] for r in holders]
    if len(names) != len(set(names)):
        return False
    # THE RULE (R403): the pairings the qualifier fix pins -- a Domestic line never
    # produces a Foreign row and vice versa
    lower = text.lower()
    has_domestic = "domestic institutional" in lower or "dii" in lower
    has_foreign = "foreign institutional" in lower or "fii" in lower or "fpi" in lower
    for row in holders:
        if row["name"] == "Foreign Institutional Investors" and has_domestic and not has_foreign:
            return False
        if row["name"] == "Domestic Institutional Investors" and has_foreign and not has_domestic:
            return False
    # THE RULE (R403): the docstring's own custodians rendering parses
    if "custodians (for gdr/adr)" in lower:
        return any(r["name"] == "Custodians (GDR/ADR)" for r in holders)
    return True


#: A Contract whose cases carry a fresh holders list -- `check` calls `fn(*args)` and the
#: function APPENDS, so a module-level list would be walked twice.
def shareholding_contract() -> Contract:
    return Contract(
        name="_parse_shareholding_text",
        requires=None,
        ensures=_ensures_shareholding,
        cases=tuple((text, [], meeting) for text, meeting in _CASES),
    )


def _append_category(holders: list[dict], category: str, pct: float, meeting: dict) -> None:
    """The append the parser performs on a hit. Written once here so the two broken bodies
    below stay short of the duplicate-code window -- the R0801 cluster came from each of
    them carrying their own verbatim copy of the production block."""
    if (0.01 < pct < 100) and not any(h["name"] == category for h in holders):
        holders.append(
            {
                "name": category,
                "shares": 0,
                "percentage": round(pct, 2),
                "holder_type": "category",
                "date_reported": meeting.get("Fin_Year", ""),
                "source": "bse_sast_pdf",
            }
        )


def test_the_shareholding_contract_holds():
    assert shareholding_contract().check(_parse_shareholding_text) == len(_CASES)


def test_all_nine_documented_categories_parse_with_their_own_percentages():
    """The discriminating case (custodians) and the pairing rule together."""
    rows = _run(_FULL_TEXT, {"Fin_Year": "2024"})
    assert len(rows) == 9, [r["name"] for r in rows]
    assert tuple(r["name"] for r in rows) == _EXPECTED_NAMES
    by_name = {r["name"]: r["percentage"] for r in rows}
    assert by_name["Foreign Institutional Investors"] == 12.5
    assert by_name["Domestic Institutional Investors"] == 20.3, "DII must NOT carry the FII value"
    assert by_name["Custodians (GDR/ADR)"] == 0.5, "the docstring's own form must parse"
    assert by_name["Promoter & Promoter Group"] == 55.2


def test_a_domestic_line_no_longer_creates_a_foreign_row():
    """The R403 defect: the qualifier was optional, so one line produced both rows."""
    rows = _run("Domestic Institutional Investors 20.3%", {"Fin_Year": "2024"})
    assert [r["name"] for r in rows] == ["Domestic Institutional Investors"], rows
    assert rows[0]["percentage"] == 20.3

    rows = _run("Foreign Institutional Investors 12.5%", {"Fin_Year": "2024"})
    assert [r["name"] for r in rows] == ["Foreign Institutional Investors"], rows
    # and the bare acronyms still stand alone
    assert [r["name"] for r in _run("FII 5.5%", {"Fin_Year": "2024"})] == [
        "Foreign Institutional Investors"
    ]
    assert [r["name"] for r in _run("DII 7.7%", {"Fin_Year": "2024"})] == [
        "Domestic Institutional Investors"
    ]


def test_the_custodian_form_in_the_docstring_parses():
    rows = _run("Custodians (for GDR/ADR) 0.5%", {"Fin_Year": "2024"})
    assert [r["name"] for r in rows] == ["Custodians (GDR/ADR)"], rows
    # the parenthesis-free rendering still works
    rows = _run("Custodian for GDR 0.5%", {"Fin_Year": "2024"})
    assert [r["name"] for r in rows] == ["Custodians (GDR/ADR)"]


def test_the_percentage_band_dedup_and_record_shape():
    assert _run("Promoter & Promoter Group 100%", {"Fin_Year": "2024"}) == []
    assert _run("Promoter & Promoter Group 0.005%", {"Fin_Year": "2024"}) == []
    assert _run("Promoter & Promoter Group 0.01%", {"Fin_Year": "2024"}) == []
    rows = _run("Mutual Funds 8.123%", {"Fin_Year": "2024"})
    assert rows[0]["percentage"] == 8.12, "rounded to 2 dp"
    assert set(rows[0]) == {
        "name",
        "shares",
        "percentage",
        "holder_type",
        "date_reported",
        "source",
    }
    assert rows[0]["shares"] == 0
    assert rows[0]["holder_type"] == "category"
    assert rows[0]["source"] == "bse_sast_pdf"
    assert rows[0]["date_reported"] == "2024"
    # the meeting's Fin_Year may be absent -> the empty string
    assert _run("Mutual Funds 8.1%", {})[0]["date_reported"] == ""
    # a category already present is not appended again
    holders: list[dict] = []
    _parse_shareholding_text("Mutual Funds 8.123%", holders, {"Fin_Year": "2024"})
    _parse_shareholding_text("Mutual Funds 9.999%", holders, {"Fin_Year": "2024"})
    assert len(holders) == 1 and holders[0]["percentage"] == 8.12


def test_the_contract_refuses_the_optional_qualifier_body():
    def optional_qualifier(text, holders, meeting):
        """The pre-R403 body: both qualifiers optional, so a line matches both patterns."""
        import re

        pairs = (
            (
                r"(?:Foreign\s+)?(?:Institutional\s+Investor|FII|FPI)[^\d]*([\d.]+)\s*%?",
                "Foreign Institutional Investors",
            ),
            (
                r"(?:Domestic\s+)?(?:Institutional\s+Investor|DII)[^\d]*([\d.]+)\s*%?",
                "Domestic Institutional Investors",
            ),
        )
        for pattern, category in pairs:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                _append_category(holders, category, float(match.group(1)), meeting)

    rows = _run("Domestic Institutional Investors 20.3%", {"Fin_Year": "2024"})
    broken: list[dict] = []
    optional_qualifier("Domestic Institutional Investors 20.3%", broken, {"Fin_Year": "2024"})
    assert len(broken) == 2 == len(rows) + 1, "one line, two categories -- the defect"
    try:
        shareholding_contract().check(optional_qualifier)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the cross-matching body.
        pass
    else:
        raise AssertionError("the clause accepted the optional qualifier")


def test_the_contract_refuses_the_parenthesis_free_custodian_body():
    def strict_custodian(text, holders, meeting):
        """The pre-R403 body: `for|of` required with no parentheses allowed."""
        import re

        # the old pattern simply cannot match the parenthesised rendering, so there is
        # nothing to simulate beyond running it
        pattern = r"Custodian[s]?\s*(?:for|of)?\s*(?:GDR|ADR|DR)[^\d]*([\d.]+)\s*%?"
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            _append_category(holders, "Custodians (GDR/ADR)", float(match.group(1)), meeting)

    broken: list[dict] = []
    strict_custodian("Custodians (for GDR/ADR) 0.5%", broken, {"Fin_Year": "2024"})
    assert broken == [], "the old pattern produced no custodians row for the documented form"
    assert len(_run("Custodians (for GDR/ADR) 0.5%", {"Fin_Year": "2024"})) == 1
    try:
        shareholding_contract().check(strict_custodian)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body that cannot match the docstring form.
        pass
    else:
        raise AssertionError("the clause accepted the parenthesis-free custodian pattern")


def test_a_contract_fixture_never_leaks_between_checks():
    """Each check gets its own holders list: the function appends to its argument."""
    first = shareholding_contract().check(_parse_shareholding_text)
    second = shareholding_contract().check(_parse_shareholding_text)
    assert first == second == len(_CASES)

    with pytest.raises(ContractViolation):
        shareholding_contract().check(lambda text, holders, meeting: [].append(1))
