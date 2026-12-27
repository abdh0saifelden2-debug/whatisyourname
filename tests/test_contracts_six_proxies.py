"""R354: hundred-and-nineteenth contract -- `six_derived_proxies`' precise CAGR and the
dividend-frequency detector.

The two functions state their rules:

    _precise_cagr: "Compute CAGR using actual date difference for the exponent." with the
    guards `len < 2 -> 0.0`, `first_val <= 0 or years_elapsed <= 0.5 -> 0.0`, and
    `(last/first) ** (1/years_elapsed) - 1`.

    detect_dividend_frequency: "Detect whether dividend payments are annual, semi-annual,
    or quarterly. Returns One of: ``\"annual\"``, ``\"semiannual\"``, ``\"quarterly\"``,
    ``\"unknown\"``" with the median-gap bands `< 120 quarterly`, `< 250 semiannual`,
    `< 500 annual`, else `unknown`.

Measured and pinned:

* **CAGR**: a 3-year 100 -> 121 series gives **0.0656** (`1.21 ** (1/3) - 1`); a
  single-point series, a non-positive first value, and a **span of 0.5 years or less**
  each give **0.0**; and `max_years=1` restricts the window (100 -> 121 over 3 years
  becomes 110 -> 121 over 1 year, **0.1001**);
* **dividend frequency**: 90-day spacing is **quarterly**, 182-day **semiannual**,
  365-day **annual**, fewer than 3 dates is **unknown**, and a **730-day gap is
  `unknown`** (beyond the 500-day band).

**The discriminating case is the `<= 0.5` year guard.** A body that only guarded
`years_elapsed <= 0` still returns a float and would annualise a **two-month** price move
into an absurd CAGR (`(110/100) ** (1/0.16) - 1` is over 100% per year). The clause pins
the 0.0.

NOT pinned here: `_calibrated_score`, `_exponential_stability`, the Kalman/L1/Merton
estimators and `generate_synthetic_financials` (they need a full cache or the SIX API).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.six_derived_proxies import _precise_cagr, detect_dividend_frequency

_INDEX = pd.to_datetime(["2023-01-01", "2022-01-01", "2021-01-01", "2020-01-01"])
_SERIES = pd.Series([121.0, 110.0, 105.0, 100.0], index=_INDEX)
# newest-first, as `_precise_cagr` documents ("Sorted newest-first"): index[0] is the
# NEWEST date and iloc[0] its value. A first draft had these reversed, so both the
# real function AND my broken body read a negative span and returned 0.0 -- the
# falsification could not tell them apart.
_SHORT = pd.Series([110.0, 100.0], index=pd.to_datetime(["2023-06-01", "2023-01-01"]))


def _ensures_cagr(args, kwargs, result) -> bool:
    dividends = args[0]
    max_years = args[1] if len(args) > 1 else kwargs.get("max_years")
    if not isinstance(result, float):
        return False
    if len(dividends) < 2:
        return result == 0.0
    series = dividends.copy()
    if max_years and len(series) > 2:
        cutoff = series.index[0] - pd.Timedelta(days=365.25 * max_years)
        series = series[series.index >= cutoff]
        if len(series) < 2:
            return result == 0.0
    years_elapsed = (series.index[0] - series.index[-1]).days / 365.25
    first_val = float(series.iloc[-1])
    last_val = float(series.iloc[0])
    # THE RULE: a non-positive start or a sub-half-year span is 0.0, never annualised
    if first_val <= 0 or years_elapsed <= 0.5:
        return result == 0.0
    expected = (last_val / first_val) ** (1.0 / years_elapsed) - 1.0
    return abs(result - expected) < 1e-9


def _ensures_frequency(args, _kwargs, result) -> bool:
    dividends = args[0]
    if result not in {"annual", "semiannual", "quarterly", "unknown"}:
        return False
    if len(dividends) < 3:
        return result == "unknown"
    dates = sorted(dividends.index)
    gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
    median_gap = float(np.median(gaps))
    # THE RULE: the three bands, with everything else unknown
    if median_gap < 120:
        return result == "quarterly"
    if median_gap < 250:
        return result == "semiannual"
    if median_gap < 500:
        return result == "annual"
    return result == "unknown"


_CAGR_CASES = (
    (_SERIES,),
    (_SERIES, 1),
    (pd.Series([1.0], index=_INDEX[:1]),),
    (pd.Series([10.0, 0.0], index=_INDEX[:2]),),
    (_SHORT,),
)
_FREQ_CASES = (
    (pd.Series([1.0] * 9, index=pd.date_range("2020-01-01", periods=9, freq="90D")),),
    (pd.Series([1.0] * 5, index=pd.date_range("2020-01-01", periods=5, freq="182D")),),
    (pd.Series([1.0] * 4, index=pd.date_range("2020-01-01", periods=4, freq="365D")),),
    (pd.Series([1.0, 2.0], index=_INDEX[:2]),),
    (
        pd.Series(
            [1.0] * 4,
            index=pd.to_datetime(["2020-01-01", "2022-01-01", "2024-01-01", "2026-01-01"]),
        ),
    ),
)

CAGR_CONTRACT = Contract(
    name="_precise_cagr", requires=None, ensures=_ensures_cagr, cases=_CAGR_CASES
)
FREQ_CONTRACT = Contract(
    name="detect_dividend_frequency", requires=None, ensures=_ensures_frequency, cases=_FREQ_CASES
)


def test_the_two_contracts_hold():
    assert CAGR_CONTRACT.check(_precise_cagr) == len(_CAGR_CASES)
    assert FREQ_CONTRACT.check(detect_dividend_frequency) == len(_FREQ_CASES)


def test_the_cagr_uses_the_actual_date_difference():
    got = _precise_cagr(_SERIES)
    assert abs(got - 0.0656) < 1e-3, got
    assert abs(got - (1.21 ** (1.0 / 3.0) - 1.0)) < 1e-3


def test_the_cagr_guards_return_zero():
    assert _precise_cagr(pd.Series([1.0], index=_INDEX[:1])) == 0.0
    assert _precise_cagr(pd.Series([10.0, 0.0], index=_INDEX[:2])) == 0.0
    assert _precise_cagr(_SHORT) == 0.0, "a sub-half-year span was annualised"


def test_the_cagr_honours_the_max_years_window():
    got = _precise_cagr(_SERIES, max_years=1)
    assert abs(got - 0.1001) < 1e-3, got


def test_the_dividend_frequency_bands():
    assert (
        detect_dividend_frequency(
            pd.Series([1.0] * 9, index=pd.date_range("2020-01-01", periods=9, freq="90D"))
        )
        == "quarterly"
    )
    assert (
        detect_dividend_frequency(
            pd.Series([1.0] * 5, index=pd.date_range("2020-01-01", periods=5, freq="182D"))
        )
        == "semiannual"
    )
    assert (
        detect_dividend_frequency(
            pd.Series([1.0] * 4, index=pd.date_range("2020-01-01", periods=4, freq="365D"))
        )
        == "annual"
    )
    assert detect_dividend_frequency(pd.Series([1.0, 2.0], index=_INDEX[:2])) == "unknown"
    assert (
        detect_dividend_frequency(
            pd.Series(
                [1.0] * 4,
                index=pd.to_datetime(["2020-01-01", "2022-01-01", "2024-01-01", "2026-01-01"]),
            )
        )
        == "unknown"
    )


def test_the_contract_refuses_a_body_that_annualises_a_short_span():
    def no_span_guard(dividends: pd.Series, max_years: int | None = None) -> float:
        """The pre-contract shortcut: only `years_elapsed <= 0` is guarded."""
        if len(dividends) < 2:
            return 0.0
        series = dividends
        years = (series.index[0] - series.index[-1]).days / 365.25
        first_val = float(series.iloc[-1])
        last_val = float(series.iloc[0])
        if first_val <= 0 or years <= 0:
            return 0.0
        return (last_val / first_val) ** (1.0 / years) - 1.0

    try:
        CAGR_CONTRACT.check(no_span_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the span-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that annualises a short span")
    assert not _ensures_cagr((_SHORT,), {}, no_span_guard(_SHORT)), (
        "the clause accepted an annualised two-month move"
    )
