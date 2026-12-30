"""R505: two-hundred-and-ninety-ninth contract -- `operator1.clients.cn_sse`.
`_to_yfinance_ticker` / `_to_baostock_code`.

**DEFECT FOUND AND FIXED (R505): the sh./sz. prefix test was case-sensitive, so an
uppercase prefix was wrapped again (and a Shenzhen ticker got the Shanghai suffix).**

Both converters tested `ticker.startswith(("sh.", "sz."))` -- lowercase only. An
uppercase prefix failed every branch and fell through to the default:

| input | pre-fix `_to_yfinance_ticker` | pre-fix `_to_baostock_code` |
|---|---|---|
| `"SH.600519"` | **`"SH.600519.SS"`** (no venue knows it) | **`"sh.SH.600519"`** |
| `"SZ.000001"` | **`"SZ.000001.SS"`** (Shenzhen -> Shanghai!) | **`"sh.SZ.000001"`** |
| `"600519.ss"` | `"600519.ss"` (suffix case preserved) | `"sh.600519"` |

**Reachable.** `resolve_ticker` uppercases every ticker it is given
(`t = (ticker or "").strip().upper()`), and `main.py:845` falls back to
`company_info = {"ticker": company_id}` with the RAW CLI value when the search
finds nothing -- so `--market cn_sse --company SH.600519` passes the uppercase
prefix straight into `get_profile` -> `_enrich_from_yfinance` and
`_enrich_from_baostock`. A wrong yfinance symbol silently yields a profile with
no name/sector/industry/market_cap.

Fixed: compare the prefix case-insensitively and normalise the emitted prefix /
suffix case (digits keep their meaning).

Measured and pinned after the fix:

| input | yfinance | baostock |
|---|---|---|
| `sh.600519` / `SH.600519` | `600519.SS` | `sh.600519` |
| `sz.000001` / `SZ.000001` | `000001.SZ` | `sz.000001` |
| `600519` | `600519.SS` | `sh.600519` |
| `000001` | `000001.SZ` | `sz.000001` |
| `600519.SS` / `600519.ss` | `600519.SS` | `sh.600519` |

**Discriminating case:** `_to_yfinance_ticker("SZ.000001")` must be
`"000001.SZ"` (pre-fix it was `"SZ.000001.SS"`, the wrong exchange).

NOT pinned here: the baostock/akshare/yfinance network calls themselves.
"""

from __future__ import annotations

import pytest

from operator1.clients.cn_sse import _to_baostock_code, _to_yfinance_ticker
from operator1.contracts import Contract, ContractViolation

_CASES = (
    ("sh.600519",),
    ("SH.600519",),
    ("sz.000001",),
    ("SZ.000001",),
    ("600519",),
    ("000001",),
    ("600519.SS",),
    ("600519.ss",),
)

_YF_CONTRACT = Contract(
    name="_to_yfinance_ticker",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        isinstance(result, str) and result[-3:].upper() in (".SS", ".SZ") and result[:-3].isdigit()
    ),
    cases=_CASES,
)

_BAO_CONTRACT = Contract(
    name="_to_baostock_code",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        isinstance(result, str) and result[:3] in ("sh.", "sz.") and result[3:].isdigit()
    ),
    cases=_CASES,
)


def test_both_contracts_hold():
    assert _YF_CONTRACT.check(_to_yfinance_ticker) == len(_CASES)
    assert _BAO_CONTRACT.check(_to_baostock_code) == len(_CASES)


def test_an_uppercase_prefix_is_the_same_as_lowercase():
    """The discriminator: pre-fix the uppercase form was mangled."""
    assert _to_yfinance_ticker("SH.600519") == "600519.SS"
    assert _to_yfinance_ticker("sh.600519") == "600519.SS"
    assert _to_baostock_code("SH.600519") == "sh.600519"
    assert _to_baostock_code("sh.600519") == "sh.600519"


def test_a_shenzhen_ticker_keeps_the_shenzhen_suffix():
    """Pre-fix `SZ.000001` -> `SZ.000001.SS`, the Shanghai suffix."""
    assert _to_yfinance_ticker("SZ.000001") == "000001.SZ"
    assert _to_baostock_code("SZ.000001") == "sz.000001"


def test_a_lowercase_suffix_is_normalised():
    assert _to_yfinance_ticker("600519.ss") == "600519.SS"
    assert _to_baostock_code("600519.ss") == "sh.600519"


def test_the_plain_ticker_forms_are_unchanged():
    assert _to_yfinance_ticker("600519") == "600519.SS"
    assert _to_yfinance_ticker("000001") == "000001.SZ"
    assert _to_baostock_code("600519") == "sh.600519"
    assert _to_baostock_code("000001") == "sz.000001"


def test_the_contract_refuses_the_case_sensitive_prefix_mutation():
    """The pre-fix body: lowercase-only `startswith`, no suffix normalisation."""

    def old_yf(ticker: str) -> str:
        ticker = ticker.strip()
        if ticker.endswith((".SS", ".SZ")):
            return ticker
        if ticker.startswith("sh."):
            return f"{ticker[3:]}.SS"
        if ticker.startswith("sz."):
            return f"{ticker[3:]}.SZ"
        if ticker.startswith("6"):
            return f"{ticker}.SS"
        elif ticker.startswith(("0", "3")):
            return f"{ticker}.SZ"
        return f"{ticker}.SS"

    assert old_yf("SZ.000001") == "SZ.000001.SS"  # the pre-fix defect: wrong venue
    assert old_yf("SH.600519") == "SH.600519.SS"
    assert old_yf("600519.ss") == "600519.ss.SS"  # lowercase suffix not normalised
    with pytest.raises(ContractViolation):
        _YF_CONTRACT.check(old_yf)
    # the fixed function satisfies the same clause
    assert _YF_CONTRACT.check(_to_yfinance_ticker) == len(_CASES)
