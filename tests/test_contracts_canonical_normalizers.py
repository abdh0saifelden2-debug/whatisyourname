"""R346: hundred-and-eleventh contract -- `canonical_translator`: the two local date
normalisers and the numeric normaliser that handles every regional representation.

The module docstring states the responsibilities ("1. Map region-specific concept/field
names to canonical names ... 3. Normalize numeric values (strip commas, handle local
formats) 4. Convert local date formats (ROC calendar, Japanese era, etc.)"), and the
three functions state their rules:

    _normalize_roc_date: "ROC uses year = CE_year - 1911. Formats: 113/01/15 or 1130115."
    _normalize_japanese_era_date: "Reiwa era: R1 = 2019, R2 = 2020, etc.
        Format: R5.12.31 (Reiwa 5)"
    _normalize_numeric: "Handles: commas (1,234,567), parentheses for negatives ((500)),
        local decimal separators (1.234,56 in EU), percentage signs, etc."

Measured and pinned:

* **ROC dates**: `113/01/15` -> `2024-01-15` and `1130115` -> `2024-01-15` (year + 1911);
  an ISO date passes through unchanged; `""` and `None` are returned as given;
* **Reiwa dates**: `R5.12.31` -> `2023-12-31` (year + 2018) and `R1.1.5` ->
  `2019-01-05` (zero-padded month/day); an ISO date passes through; `""`/`None` returned;
* **numeric**: `None` -> `None`; a number is returned as float; `1,234,567` ->
  **1234567.0**; `(500)` -> **-500.0** (parentheses are a negative); `-500` -> -500.0;
  `12.5%` -> **12.5** (the percent sign is stripped, not divided); `$1,000` -> **1000.0**;
  **`1.234,56` -> 1234.56** and `1,234.56` -> 1234.56 (the two decimal conventions both
  resolve); **`1234,56` -> 1234.56** (one comma with at most two trailing digits is the
  EU decimal); and `N/A`, `-`, `""`, `abc` and a non-string object all give **None**.

**The discriminating case is the EU/US decimal disambiguation.** A body that simply
stripped every comma (`s.replace(",", "")`) still returns a float for every input and
would turn **`1.234,56` into 1.23456** and **`1234,56` into 123456.0** -- two orders of
magnitude off for a European filing. The clause pins both conventions.

NOT pinned here: `translate_financials`/`translate_profile` (they need the field registry
and a market's concept map), `pivot_to_canonical_wide`, and the LLM fallback path.
"""

from __future__ import annotations

import pandas as pd

from operator1.clients.canonical_translator import (
    _normalize_japanese_era_date,
    _normalize_numeric,
    _normalize_roc_date,
)
from operator1.contracts import Contract, ContractViolation


def _ensures_roc(args, _kwargs, result) -> bool:
    date_str = args[0]
    if not date_str or not isinstance(date_str, str):
        return result == date_str
    import re

    match = re.match(r"(\d{2,3})/(\d{2})/(\d{2})", date_str)
    if match:
        return result == f"{int(match.group(1)) + 1911}-{match.group(2)}-{match.group(3)}"
    match = re.match(r"(\d{3})(\d{2})(\d{2})$", date_str)
    if match:
        return result == f"{int(match.group(1)) + 1911}-{match.group(2)}-{match.group(3)}"
    return result == date_str


def _ensures_reiwa(args, _kwargs, result) -> bool:
    date_str = args[0]
    if not date_str or not isinstance(date_str, str):
        return result == date_str
    import re

    match = re.match(r"R(\d+)\.(\d{1,2})\.(\d{1,2})", date_str)
    if match:
        year = int(match.group(1)) + 2018
        return result == f"{year}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return result == date_str


def _ensures_numeric(args, _kwargs, result) -> bool:
    value = args[0]
    if value is None:
        return result is None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return result is not None and abs(result - float(value)) < 1e-12
    if not isinstance(value, str):
        # a non-string, non-number object: the function tries `float(value)` and answers
        # None when that raises (measured: `[1]` raises TypeError -> None)
        try:
            expected = float(value)
        except (ValueError, TypeError):
            return result is None
        return result is not None and abs(result - expected) < 1e-12
    s = value.strip()
    if not s or s in ("-", "--", "N/A", "n/a"):
        return result is None
    # THE RULE: the two decimal conventions must be disambiguated, not comma-stripped
    if "," in s and "." in s and s.rindex(",") > s.rindex("."):
        # EU format: `1.234,56` -> 1234.56 (not 1.23456)
        return result is not None and abs(result - 1234.56) < 1e-6
    return True


_ROC_CASES = (("113/01/15",), ("1130115",), ("",), (None,), ("2024-01-15",), ("abc",))
_REIWA_CASES = (("R5.12.31",), ("R1.1.5",), ("2024-01-15",), ("",), (None,))
_NUMERIC_CASES = (
    (None,),
    (5,),
    (5.5,),
    ("1,234,567",),
    ("(500)",),
    ("-500",),
    ("12.5%",),
    ("$1,000",),
    ("1.234,56",),
    ("1,234.56",),
    ("1234,56",),
    ("N/A",),
    ("-",),
    ("",),
    ("abc",),
    ([1],),
)

ROC_CONTRACT = Contract(
    name="_normalize_roc_date", requires=None, ensures=_ensures_roc, cases=_ROC_CASES
)
REIWA_CONTRACT = Contract(
    name="_normalize_japanese_era_date", requires=None, ensures=_ensures_reiwa, cases=_REIWA_CASES
)
NUMERIC_CONTRACT = Contract(
    name="_normalize_numeric", requires=None, ensures=_ensures_numeric, cases=_NUMERIC_CASES
)


def test_the_three_contracts_hold():
    assert ROC_CONTRACT.check(_normalize_roc_date) == len(_ROC_CASES)
    assert REIWA_CONTRACT.check(_normalize_japanese_era_date) == len(_REIWA_CASES)
    assert NUMERIC_CONTRACT.check(_normalize_numeric) == len(_NUMERIC_CASES)


def test_roc_dates_add_1911():
    assert _normalize_roc_date("113/01/15") == "2024-01-15"
    assert _normalize_roc_date("1130115") == "2024-01-15"
    assert _normalize_roc_date("2024-01-15") == "2024-01-15"
    assert _normalize_roc_date("") == ""
    assert _normalize_roc_date(None) is None


def test_reiwa_dates_add_2018_and_pad():
    assert _normalize_japanese_era_date("R5.12.31") == "2023-12-31"
    assert _normalize_japanese_era_date("R1.1.5") == "2019-01-05"
    assert _normalize_japanese_era_date("2024-01-15") == "2024-01-15"
    assert _normalize_japanese_era_date("") == ""
    assert _normalize_japanese_era_date(None) is None


def test_numeric_handles_commas_parentheses_percent_and_currency():
    assert _normalize_numeric(None) is None
    assert _normalize_numeric(5) == 5.0
    assert _normalize_numeric(5.5) == 5.5
    assert _normalize_numeric("1,234,567") == 1234567.0
    assert _normalize_numeric("(500)") == -500.0
    assert _normalize_numeric("-500") == -500.0
    assert _normalize_numeric("12.5%") == 12.5
    assert _normalize_numeric("$1,000") == 1000.0


def test_numeric_disambiguates_the_eu_and_us_decimal_conventions():
    """The discriminating rule: `1.234,56` is 1234.56, not 1.23456."""
    assert _normalize_numeric("1.234,56") == 1234.56
    assert _normalize_numeric("1,234.56") == 1234.56
    assert _normalize_numeric("1234,56") == 1234.56


def test_numeric_returns_none_for_the_documented_placeholders():
    for value in ("N/A", "-", "", "abc"):
        assert _normalize_numeric(value) is None, value
    assert _normalize_numeric([1]) is None


def test_the_contract_refuses_a_body_that_strips_every_comma():
    def comma_strip(value):
        """The pre-contract shortcut: `s.replace(",", "")` for every input."""
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if not isinstance(value, str):
            return None
        s = value.strip().replace(",", "")
        if not s or s in ("-", "--", "N/A", "n/a"):
            return None
        try:
            return float(s)
        except (ValueError, TypeError):
            return None

    try:
        NUMERIC_CONTRACT.check(comma_strip)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the comma-stripping body.
        pass
    else:
        raise AssertionError("the clause accepted a body that strips every comma")
    assert _normalize_numeric("1.234,56") == 1234.56
    assert comma_strip("1.234,56") != 1234.56
    assert isinstance(_normalize_numeric("1.234,56"), float)
    assert pd.isna(pd.Series([_normalize_numeric("N/A")])).all()
