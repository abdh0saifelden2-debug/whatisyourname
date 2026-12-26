"""R406: hundred-and-ninety-fourth contract -- `clients.sg_sgx._parse_sgx_shareholding_text`,
the SGX annual-report shareholding parser, **plus a real defect found and fixed**.

The docstring states the purpose and the guard that shapes the whole function: "IMPORTANT:
This function first isolates the relevant shareholding section(s) before applying regex
extraction. Without section isolation, the loose regex patterns match random text
throughout the 100+ page annual report ... producing garbage 'holders' like 'Wholesale
funding 16%'."

**THE DEFECT (R406), measured:** both name patterns used the character class
`[A-Za-z\\s&.,()'\\-/]`, and **`\\s` matches NEWLINES**. A name could therefore start on
the line *above* the table row and swallow it: on

    Statistics of Shareholdings
    Maju Holdings Pte. Ltd.   484,789,855    -   484,789,855   17.08

the extracted holder name was **`'Statistics of Shareholdings\\nMaju Holdings Pte. Ltd'`**
— the section heading merged into the shareholder's name, with a newline inside it. The
same bleed hits every section (`'Analysis of Shareholdings\\nTemasek Holdings'` measured).
Fixed by making the name class **horizontal-only** (`[ \\t]` instead of `\\s`) in both
`pat_shares_pct` and `pat_top20`.

Measured after the fix: `'Maju Holdings Pte. Ltd'`, `'Temasek Holdings'`,
`'CITIBANK NOMINEES SINGAPORE'`, `'DBS NOMINEES PTE LTD'` — no newline, no heading.

**What else is pinned** (the rules the function already stated):

* **the section-isolation gate**: text with *no* recognised heading yields **nothing**
  (`"Statistics of Shareholdings"`, `"substantial shareholder"`, `"analysis of
  shareholding"`, `"twenty largest shareholder"`, `"top 20 shareholder"` are the five);
* measured: a substantial-shareholder row yields `holder_type "substantial"`, the **last**
  share column as `shares` (`802,972,850` for the four-column form), `percentage` rounded
  to 2 dp, `date_reported` the argument, `source "sgx_filing_pdf"`;
* a top-20 row (rank prefix) yields `holder_type "top20"`, and **a rank over 20 is skipped**;
* **the 0.5 < pct < 100 band** for substantial rows and **0.01 < pct < 100** for top-20 rows;
* **a name already present (case-insensitive) is not appended again**;
* the function returns `None` and appends in place.

**The discriminating case is the newline in the name class.** The buggy class returns a
well-formed record with a plausible percentage — nothing about the record's shape reveals
it except the **name containing a newline / the heading**. The clause checks exactly that:
no name may contain a newline, and no name may be one of the five heading strings.

**Falsification** (against the real module, bytecode cleared): restore `\\s` in the name
class → the multiline-name test and the clause both fail.

NOT pinned here: `_get_securities_directory`, `_search_securities`, `_scrape_sgx_announcement_page`,
the announcement fetchers and `SGSgxClient`.
"""

from __future__ import annotations

from operator1.clients.sg_sgx import _parse_sgx_shareholding_text
from operator1.contracts import Contract, ContractViolation

_HEADINGS = (
    "Statistics of Shareholdings",
    "Substantial Shareholders",
    "ANALYSIS OF SHAREHOLDINGS",
    "Twenty Largest Shareholders",
    "Top 20 Shareholders",
)

_DOC = """Statistics of Shareholdings
Maju Holdings Pte. Ltd.   484,789,855    -   484,789,855   17.08
Temasek Holdings   312,559,831   490,413,019   802,972,850   28.30
Twenty Largest Shareholders
1  CITIBANK NOMINEES SINGAPORE  1,234,567  12.34
2  DBS NOMINEES PTE LTD  999,999  9.87
"""

#: A document with a table directly under the heading -- the exact case the bug hit.
_BLEED_DOC = """Analysis of Shareholdings
Temasek Holdings  312,559,831  28.30
"""

_NO_HEADING_DOC = """Some narrative paragraph quoting Wholesale funding 16% as a figure
and another line 12.5% here.
"""

_CASES = (
    (_DOC, "2024"),
    (_BLEED_DOC, "2024"),
    (_NO_HEADING_DOC, "2024"),
    ("1  CITIBANK NOMINEES SINGAPORE  1,234,567  12.34", "2024"),
    ("Twenty Largest Shareholders\n25  TOO HIGH RANK LTD  100,000  1.0", "2024"),
)


def _run(text: str, date_reported: str) -> list[dict]:
    holders: list[dict] = []
    _parse_sgx_shareholding_text(text, holders, date_reported)
    return holders


def _ensures_sgx(args, _kwargs, result) -> bool:
    text, holders, date_reported = args[0], args[1], args[2]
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
        # THE RULE (R406): a name never spans lines and never IS a section heading
        name = row["name"]
        if "\n" in name or "\r" in name or "\t" in name:
            return False
        if name.strip().lower() in {h.lower() for h in _HEADINGS}:
            return False
        # THE RULE: the record shape
        if row["source"] != "sgx_filing_pdf":
            return False
        if row["date_reported"] != date_reported:
            return False
        if row["holder_type"] not in ("substantial", "top20"):
            return False
        # THE RULE: the percentage band per holder type
        pct = row["percentage"]
        if row["holder_type"] == "substantial" and not (0.5 < pct < 100):
            return False
        if row["holder_type"] == "top20" and not (0.01 < pct < 100):
            return False
        if round(pct, 2) != pct:
            return False
        if not isinstance(row["shares"], int) or row["shares"] < 0:
            return False
    # THE RULE: no duplicate names (case-insensitive)
    names = [r["name"].lower() for r in holders]
    if len(names) != len(set(names)):
        return False
    # THE RULE: the section-isolation gate -- no recognised heading means nothing at all
    lower = text.lower()
    has_heading = any(
        token in lower
        for token in (
            "substantial shareholder",
            "statistics of shareholding",
            "analysis of shareholding",
            "twenty largest shareholder",
            "top 20 shareholder",
        )
    )
    return True if has_heading else holders == []


def sgx_contract() -> Contract:
    """Fresh holders lists per check -- the function APPENDS to its argument."""
    return Contract(
        name="_parse_sgx_shareholding_text",
        requires=None,
        ensures=_ensures_sgx,
        cases=tuple((text, [], date) for text, date in _CASES),
    )


def test_the_sgx_shareholding_contract_holds():
    assert sgx_contract().check(_parse_sgx_shareholding_text) == len(_CASES)


def test_a_name_never_swallows_the_heading_above_the_table():
    """The R406 defect: `\\s` matched newlines, so the name was the heading plus the name."""
    rows = _run(_DOC, "2024")
    names = [r["name"] for r in rows]
    assert names == [
        "Maju Holdings Pte. Ltd",
        "Temasek Holdings",
        "CITIBANK NOMINEES SINGAPORE",
        "DBS NOMINEES PTE LTD",
    ], names
    for row in rows:
        assert "\n" not in row["name"], row["name"]
        assert not row["name"].lower().startswith("statistics of shareholdings")
        assert not row["name"].lower().startswith("twenty largest")


def test_heading_and_row_on_adjacent_lines_do_not_merge():
    rows = _run(_BLEED_DOC, "2024")
    assert [r["name"] for r in rows] == ["Temasek Holdings"], rows


def test_the_section_isolation_gate_skips_a_document_with_no_heading():
    assert _run(_NO_HEADING_DOC, "2024") == []


def test_the_record_shape_and_the_percentage_bands():
    rows = _run(_DOC, "2024")
    by_name = {r["name"]: r for r in rows}
    substantial = by_name["Temasek Holdings"]
    assert substantial["holder_type"] == "substantial"
    assert substantial["shares"] == 802972850, "the LAST share column is the total"
    assert substantial["percentage"] == 28.3
    assert substantial["date_reported"] == "2024"
    assert substantial["source"] == "sgx_filing_pdf"
    assert by_name["CITIBANK NOMINEES SINGAPORE"]["holder_type"] == "top20"
    assert by_name["CITIBANK NOMINEES SINGAPORE"]["shares"] == 1234567
    assert by_name["CITIBANK NOMINEES SINGAPORE"]["percentage"] == 12.34
    # an unparseable name or a rank over 20 adds nothing
    rows = _run("Twenty Largest Shareholders\n25  TOO HIGH RANK LTD  100,000  1.0", "2024")
    assert rows == [], "rank 25 is outside the top twenty"


def test_the_contract_refuses_the_newline_bleeding_name_class():
    def newline_name(text, holders, date_reported="") -> None:
        """The pre-R406 body: the name class still contains \\s, which matches newlines."""
        import re as _re

        pattern = _re.compile(
            r"^([A-Z][A-Za-z\s&.,()'\-/]+?)"  # the buggy class: \s matches \n
            r"\s+"
            r"([\d,]+(?:\s+[\d,–\-]+)*)"
            r"\s+"
            r"(\d{1,3}\.\d{1,2})"
            r"\s*$",
            _re.MULTILINE,
        )
        section = text[:3000]
        for m in pattern.finditer(section):
            name = m.group(1).strip().rstrip(".,;:")[:80]
            pct = float(m.group(3))
            if not (0.5 < pct < 100):
                continue
            holders.append(
                {
                    "name": name,
                    "shares": 0,
                    "percentage": round(pct, 2),
                    "holder_type": "substantial",
                    "date_reported": date_reported,
                    "source": "sgx_filing_pdf",
                }
            )

    broken: list[dict] = []
    newline_name(_DOC, broken, "2024")
    assert broken and "\n" in broken[0]["name"], broken[:1]
    assert broken[0]["name"].lower().startswith("statistics of shareholdings")
    try:
        sgx_contract().check(newline_name)
    except (ContractViolation, TypeError, ValueError):
        # INTENTIONAL: the clause must refuse the newline-carrying name.
        pass
    else:
        raise AssertionError("the clause accepted a name that swallowed the heading")


def test_the_contract_fixture_never_leaks_between_checks():
    first = sgx_contract().check(_parse_sgx_shareholding_text)
    second = sgx_contract().check(_parse_sgx_shareholding_text)
    assert first == second == len(_CASES)
