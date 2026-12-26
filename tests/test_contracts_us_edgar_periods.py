"""R414: two-hundred-and-fifth contract -- `clients.us_edgar.USEdgarClient._parse_edgartools_period`,
the period-column decoder that turns an edgartools column name into an ISO period-end date.

The docstring states all three shapes: "edgartools v5.15+ uses names like 'FY 2025',
'Q1 2025', etc. Older versions used actual date strings like '2025-09-30'. Returns an ISO
date string (YYYY-MM-DD) or None if unparseable."

The body states the rules at its sites:

    ^\\d{4}-\\d{2}-\\d{2}$      -> the date unchanged
    ^FY\\s+(\\d{4})$            -> fiscal_year_end MM/DD if given, else 12-31
    ^Q(\\d)\\s+(\\d{4})$        -> QUARTER_END_DAYS[quarter], default (12, 31)
    anything else              -> None

Measured and pinned:

* **an ISO date passes straight through** (`"2025-09-30"` -> `"2025-09-30"`), and the
  `fiscal_year_end` argument does not override it (measured with `03/31`: still 2025-09-30);
* **`"FY 2025"` -> `"2025-12-31"` with no fiscal-year-end**, and **`"FY 2025"` with
  `fiscal_year_end="09/30"` -> `"2025-09-30"`** (the parts are `month/day` in that order);
* **the four quarters** map to the calendar quarter ends (Q1 2025 -> `2025-03-31`, Q2 ->
  `2025-06-30`, Q3 -> `2025-09-30`, Q4 -> `2025-12-31`) from `QUARTER_END_DAYS`;
* **the label is stripped but not case-folded** \u2014 `"  FY 2025  "` -> `2025-12-31`,
  while `"fy 2025"` -> **None** and `"FY2025"` (no space) -> **None** (the patterns are
  case-sensitive and require the space);
* **the sentinels are None** \u2014 `"garbage"`, `""`, and `"Q1 25"` (a two-digit year).

**Two discriminating cases:**

1. **the `(12, 31)` default for an out-of-table quarter** \u2014 measured: `"Q0 2025"` and
   `"Q9 2025"` return **`2025-12-31`** (the `q_ends.get(quarter, (12, 31))` fallback), not
   None and not an exception. A body that raised or returned None for a bad quarter would
   differ, so the clause pins the default.
2. **the case sensitivity** \u2014 a lowercased `"fy 2025"` is None while `"FY 2025"` parses;
   a body using `re.IGNORECASE` accepts the lowercase form.

**RECORDED DIVERGENCE (no edit):** a quarter outside 1..4 is given the year-end date
rather than None \u2014 the quarter pattern is `^Q(\\d)\\s+`, so `Q0`/`Q5`..`Q9` all match and
fall back to `(12, 31)`. Recorded as measured behaviour; a real quarter column never emits
`Q0`, so the fallback is defensive, not a wrong answer for the docs' own shape.

NOT pinned here: `_fetch_statement_edgartools`, `_map_edgartools_concept`,
`_map_xbrl_concept`, `_llm_resolve_unmapped_concepts` and the rest of the client.
"""

from __future__ import annotations

import re

from operator1.clients.us_edgar import USEdgarClient
from operator1.contracts import Contract, ContractViolation
from operator1.freq_constants import QUARTER_END_DAYS


def _expected(col_name, fiscal_year_end: str = "") -> str | None:
    col = str(col_name).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", col):
        return col
    fy_match = re.match(r"^FY\s+(\d{4})$", col)
    if fy_match:
        year = int(fy_match.group(1))
        if fiscal_year_end and "/" in fiscal_year_end:
            parts = fiscal_year_end.split("/")
            month, day = int(parts[0]), int(parts[1])
        else:
            month, day = 12, 31
        return f"{year}-{month:02d}-{day:02d}"
    q_match = re.match(r"^Q(\d)\s+(\d{4})$", col)
    if q_match:
        quarter = int(q_match.group(1))
        year = int(q_match.group(2))
        month, day = QUARTER_END_DAYS.get(quarter, (12, 31))
        return f"{year}-{month:02d}-{day:02d}"
    return None


_CASES = (
    ("2025-09-30", ""),
    ("2025-09-30", "03/31"),
    ("FY 2025", ""),
    ("FY 2025", "09/30"),
    ("  FY 2025  ", ""),
    ("fy 2025", ""),
    ("FY2025", ""),
    ("Q1 2025", ""),
    ("Q2 2025", ""),
    ("Q3 2025", ""),
    ("Q4 2025", ""),
    ("Q0 2025", ""),
    ("Q9 2025", ""),
    ("Q1 25", ""),
    ("garbage", ""),
    ("", ""),
)

PERIOD_CONTRACT = Contract(
    name="_parse_edgartools_period",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == _expected(args[0], args[1] if len(args) > 1 else "")
    ),
    cases=_CASES,
)


def test_the_period_contract_holds():
    assert PERIOD_CONTRACT.check(USEdgarClient._parse_edgartools_period) == len(_CASES)


def test_the_three_documented_shapes():
    p = USEdgarClient._parse_edgartools_period
    assert p("2025-09-30") == "2025-09-30"
    assert p("FY 2025") == "2025-12-31"
    assert p("FY 2025", "09/30") == "2025-09-30"
    assert p("Q1 2025") == "2025-03-31"
    assert p("Q2 2025") == "2025-06-30"
    assert p("Q3 2025") == "2025-09-30"
    assert p("Q4 2025") == "2025-12-31"


def test_an_iso_date_is_never_overridden_by_the_fiscal_year_end():
    p = USEdgarClient._parse_edgartools_period
    assert p("2025-09-30", "03/31") == "2025-09-30"


def test_the_label_is_stripped_but_not_case_folded():
    p = USEdgarClient._parse_edgartools_period
    assert p("  FY 2025  ") == "2025-12-31"
    assert p("fy 2025") is None, "the patterns are case-sensitive"
    assert p("FY2025") is None, "the space is required"


def test_the_sentinels_are_none():
    p = USEdgarClient._parse_edgartools_period
    for bad in ("garbage", "", "Q1 25"):
        assert p(bad) is None, bad


def test_an_out_of_table_quarter_falls_back_to_the_year_end():
    """RECORDED: Q0 / Q9 match the pattern and get the (12, 31) default."""
    p = USEdgarClient._parse_edgartools_period
    assert p("Q0 2025") == "2025-12-31"
    assert p("Q9 2025") == "2025-12-31"


def test_the_contract_refuses_a_case_insensitive_body():
    def ignorecase(col_name: str, fiscal_year_end: str = "") -> str | None:
        """The broken shape: re.IGNORECASE accepts a lowercase 'fy 2025'."""
        col = str(col_name).strip()
        m = re.match(r"^fy\s+(\d{4})$", col, re.IGNORECASE)
        if m:
            return f"{int(m.group(1))}-12-31"
        return None

    assert ignorecase("fy 2025") == "2025-12-31", "the real body returns None"
    try:
        PERIOD_CONTRACT.check(ignorecase)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the case-insensitive body.
        pass
    else:
        raise AssertionError("the clause accepted a case-insensitive body")


def test_the_contract_refuses_a_body_that_returns_none_for_a_bad_quarter():
    def strict_quarter(col_name: str, fiscal_year_end: str = "") -> str | None:
        """The broken shape: a quarter outside 1..4 is rejected instead of defaulted."""
        col = str(col_name).strip()
        m = re.match(r"^Q(\d)\s+(\d{4})$", col)
        if m:
            quarter = int(m.group(1))
            year = int(m.group(2))
            if quarter not in QUARTER_END_DAYS:
                return None
            month, day = QUARTER_END_DAYS[quarter]
            return f"{year}-{month:02d}-{day:02d}"
        return None

    assert strict_quarter("Q0 2025") is None, "the real body defaults to 2025-12-31"
    try:
        PERIOD_CONTRACT.check(strict_quarter)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the None-for-bad-quarter body.
        pass
    else:
        raise AssertionError("the clause accepted a body that rejects Q0")
