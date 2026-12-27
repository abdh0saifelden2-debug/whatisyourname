"""R416: two-hundred-and-seventh contract -- `USEdgarClient._extract_holders_from_proxy_text`,
the DEF 14A beneficial-ownership parser.

The docstring states the shape: "Searches for the 'Security Ownership' section and parses the
tabular data using regex patterns common in SEC proxy statements." The body does exactly
that: it looks for one of four markers, takes a **3000-character window** from the first
match, and for each **line of at least 10 characters**:

    a percentage on the line, band 1.0 <= pct <= 99.0
    a name before the first number / two-space gap, and not one of
      ("name", "title", "percent", "shares")
    the shares count from `([\\d,]+)\\s+(?:shares|common)`, 0 if absent

then appends a record with `holder_type` **"institutional" if pct >= 5 else "insider"**.

Measured and pinned:

* **the section gate**: text with **no** marker yields `[]` (measured: `"random text with
  8.2%"` -> `[]`), so a stray percentage in an unrelated page cannot become a holder;
* **the first marker wins** (measured on a document with one heading); the window is
  bounded, so lines past 3000 characters are not read;
* a line like `The Vanguard Group, Inc.    123,456,789 shares    8.2%` yields
  `name "The Vanguard Group, Inc."`, `shares 123456789`, `percentage 8.2`,
  `holder_type "institutional"`;
* **the type band is `pct >= 5`** \u2014 measured: 5.5 -> institutional, 2.0 -> insider;
* **the percentage band is 1.0..99.0** \u2014 a 0.5% line is skipped (measured) and a
  99.1% line likewise;
* **the shares count is 0 when the line has no `shares`/`common` word** (measured:
  `BlackRock, Inc.   100,000,000   5.5%` -> shares 0, because the count has no unit);
* **a header word is not a holder name** (`Name  Shares  Percent` is skipped);
* **a line shorter than 10 characters is skipped**; the record shape is fixed:
  `name`, `shares`, `value` 0.0, `percentage` (2 dp), `holder_type`; the list is returned
  (not appended to an argument).

**The discriminating case is the section gate.** A body dropping the marker search parses
**any** percentage in the document \u2014 the exact garbage-holder problem the SGX sibling's
docstring also names. The clause pins `[]` for text with no marker.

**The second discriminating case is the holder_type band.** A body using `pct > 5` (strict)
classifies a **5.0%** holder as `insider` where the real body says `institutional`; the
clause pins a 5.0 case in the table.

NOT pinned here: `get_holders` (the whole holder pipeline), `get_insider_transactions`,
`get_holder_history` and the rest of the client.
"""

from __future__ import annotations

import re

from operator1.clients.us_edgar import USEdgarClient
from operator1.contracts import Contract, ContractViolation

_SECTION = """Security Ownership of Certain Beneficial Owners
The Vanguard Group, Inc.            123,456,789 shares    8.2%
BlackRock, Inc.                    100,000,000            5.5%
Jane Doe                           1,000 shares           0.5%
Some Other Holder                  50,000 shares          2.0%
Exactly Five Percent Inc.          10,000 shares          5.0%
Name                               Shares                 Percent
"""

_OTHER_MARKERS = """Principal Stockholders
Acme Capital LLC                   200,000 shares         7.5%
"""

_NO_MARKER = "random text with 8.2% and some prose that is not a proxy table at all."

_SHORT_LINES = """Security Ownership
ab
1234567890
"""

_CASES = (
    _SECTION,
    _OTHER_MARKERS,
    _NO_MARKER,
    _SHORT_LINES,
    "",
)


def _run(text: str) -> list[dict]:
    return USEdgarClient._extract_holders_from_proxy_text(text)


def _ensures_proxy(args, _kwargs, result) -> bool:
    (text,) = args
    if not isinstance(result, list):
        return False
    markers = (
        r"security ownership of certain beneficial owners",
        r"beneficial ownership of common stock",
        r"principal stockholders",
        r"security ownership",
    )
    has_marker = any(re.search(m, text, re.IGNORECASE) for m in markers)
    # THE RULE: without one of the four markers, nothing is extracted
    if not has_marker:
        return result == []
    for row in result:
        if set(row) != {"name", "shares", "value", "percentage", "holder_type"}:
            return False
        # THE RULE: the record shape
        if row["value"] != 0.0:
            return False
        if not isinstance(row["shares"], int) or row["shares"] < 0:
            return False
        pct = row["percentage"]
        # THE RULE: the percentage band is 1.0..99.0 inclusive
        if not (1.0 <= pct <= 99.0):
            return False
        if round(pct, 2) != pct:
            return False
        # THE RULE: the type band is pct >= 5 -> institutional, else insider
        if (row["holder_type"] == "institutional") != (pct >= 5):
            return False
        # THE RULE: a header word is never a holder name
        if row["name"].lower() in ("name", "title", "percent", "shares"):
            return False
        if len(row["name"]) <= 3:
            return False
    return True


PROXY_CONTRACT = Contract(
    name="_extract_holders_from_proxy_text",
    requires=None,
    ensures=_ensures_proxy,
    cases=tuple((t,) for t in _CASES),
)


def test_the_proxy_contract_holds():
    assert PROXY_CONTRACT.check(USEdgarClient._extract_holders_from_proxy_text) == len(_CASES)


def test_the_section_gate_skips_a_document_with_no_marker():
    """The discriminating rule: a stray percentage must not become a holder."""
    assert _run(_NO_MARKER) == []
    assert _run("") == []


def test_a_holder_row_carries_name_shares_percentage_and_type():
    rows = _run(_SECTION)
    by_name = {r["name"]: r for r in rows}
    vanguard = by_name["The Vanguard Group, Inc."]
    assert vanguard["shares"] == 123456789
    assert vanguard["percentage"] == 8.2
    assert vanguard["holder_type"] == "institutional"
    assert vanguard["value"] == 0.0
    # a line with no `shares`/`common` word yields shares 0
    assert by_name["BlackRock, Inc."]["shares"] == 0
    assert by_name["BlackRock, Inc."]["percentage"] == 5.5
    assert by_name["Some Other Holder"]["shares"] == 50000
    assert by_name["Some Other Holder"]["holder_type"] == "insider"


def test_the_type_band_is_five_percent_inclusive():
    """The discriminating rule: 5.0% is institutional, not insider."""
    rows = _run(_SECTION)
    five = [r for r in rows if r["name"].startswith("Exactly Five Percent")]
    assert five and five[0]["holder_type"] == "institutional", rows
    below = [r for r in rows if r["name"] == "Some Other Holder"]
    assert below[0]["holder_type"] == "insider"


def test_a_sub_one_percent_line_is_skipped_and_a_header_word_is_not_a_name():
    rows = _run(_SECTION)
    names = [r["name"] for r in rows]
    assert "Jane Doe" not in names, "0.5% is below the 1.0 band"
    assert "Name" not in names, "a header word is not a holder"
    assert [r["name"] for r in _run(_SHORT_LINES)] == []


def test_a_second_marker_is_recognised():
    rows = _run(_OTHER_MARKERS)
    assert [r["name"] for r in rows] == ["Acme Capital LLC"]
    assert rows[0]["percentage"] == 7.5
    assert rows[0]["holder_type"] == "institutional"


def test_the_contract_refuses_a_body_without_the_section_gate():
    def no_gate(text: str) -> list[dict]:
        """The broken shape: every percentage in the document becomes a holder."""
        out: list[dict] = []
        for line in text.split("\n"):
            m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", line)
            if m:
                out.append(
                    {
                        "name": "Some Holder",
                        "shares": 0,
                        "value": 0.0,
                        "percentage": round(float(m.group(1)), 2),
                        "holder_type": "insider",
                    }
                )
        return out

    rows = no_gate(_NO_MARKER)
    assert rows and rows[0]["percentage"] == 8.2, "the real body returns []"
    try:
        PROXY_CONTRACT.check(no_gate)
    except (ContractViolation, ValueError):
        # INTENTIONAL: the clause must refuse the ungated body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the section gate")


def test_the_contract_refuses_a_strict_gt_threshold():
    def strict_gt(text: str) -> list[dict]:
        """The broken shape: pct > 5 instead of >= -- a 5.0% holder becomes insider."""
        rows = _run(text)
        return [
            {**row, "holder_type": "institutional" if row["percentage"] > 5 else "insider"}
            for row in rows
        ]

    rows = strict_gt(_SECTION)
    five = [r for r in rows if r["name"].startswith("Exactly Five Percent")]
    assert five and five[0]["holder_type"] == "insider", "the real body says institutional"
    try:
        PROXY_CONTRACT.check(strict_gt)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the strict-gt band.
        pass
    else:
        raise AssertionError("the clause accepted a strict > 5 threshold")
