"""R336: hundred-and-first contract -- the `ethical_filters` verdict bands and the
NaN-safe coercion.

The module docstring states the four filters ("1. **Purchasing Power** -- inflation-
adjusted real return vs nominal. 2. **Solvency** -- debt-to-equity fragility assessment.
3. **Gharar** -- volatility-based speculation vs calculated risk. 4. **Cash is King** --
free cash flow yield quality. Each filter produces a verdict string and supporting
metrics that are injected into the company profile and displayed in the final report"),
and two of them state their thresholds verbatim in the docstrings:

    Solvency: < 1.0 PASS - Conservative; < 2.0 PASS - Stable;
              < 3.0 WARNING - Elevated; >= 3.0 FAIL - Fragile
    Gharar:   < 0.15 LOW - Stable (score 9); < 0.25 MODERATE - Calculated Risk (7);
              < 0.40 HIGH - Speculation (4); >= 0.40 EXTREME - Gambling (2)

Measured and pinned:

* **Solvency** answers exactly the four documented verdicts with **inclusive lower bounds
  and exclusive upper** (0.99 -> Conservative, **1.0 -> Stable**, 1.99 -> Stable, **2.0 ->
  WARNING**, 2.99 -> WARNING, **3.0 -> FAIL**) and reports `threshold: 3.0`;
* **Gharar** answers the four documented verdicts with the **documented stability scores
  9 / 7 / 4 / 2** at the same band edges (0.149 -> LOW, 0.15 -> MODERATE, 0.25 -> HIGH,
  0.40 -> EXTREME);
* **Purchasing Power** is `UNAVAILABLE` with `available=False` when close is absent or
  has fewer than 2 valid points, **falls back to `equity_value`** when close is missing,
  is `UNAVAILABLE` when the first value is 0, and answers `PASS` / `FAIL - Negative
  returns` by the sign of the nominal return;
* each filter reports `available: False` and its own `UNAVAILABLE` verdict when its input
  column is missing (gharar falls back from `volatility_21d` to `financial_volatility`);
* `_safe` returns **None for NaN, Inf and None**, and the float otherwise;
* `compute_all_ethical_filters` returns the four keys.

**The discriminating case is the band edge.** A body using `<=` instead of `<` at the
boundaries still returns the same four verdict strings over most inputs and would call a
company **exactly at D/E 3.0** "WARNING" instead of the documented "FAIL - Fragile", and
volatility **exactly 0.40** "HIGH" instead of "EXTREME". The clause pins every edge.

NOT pinned here: the `interpretation` prose (a display string) and the Cash-is-King band
thresholds (they read `fcf_yield`, and their wording is not in a docstring table).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.ethical_filters import (
    _safe,
    compute_all_ethical_filters,
    compute_gharar_filter,
    compute_purchasing_power_filter,
    compute_solvency_filter,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=5, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_solvency(args, _kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, dict):
        return False
    if "debt_to_equity_abs" not in cache.columns and "debt_to_equity" not in cache.columns:
        return result["verdict"] == "UNAVAILABLE" and result["available"] is False
    col = "debt_to_equity_abs" if "debt_to_equity_abs" in cache.columns else "debt_to_equity"
    series = cache[col].dropna()
    if series.empty:
        return result["verdict"] == "UNAVAILABLE"
    d2e = float(series.iloc[-1])
    # THE RULE: strict `<` at each edge, so the boundary belongs to the HIGHER band
    if d2e < 1.0:
        expected = "PASS - Conservative"
    elif d2e < 2.0:
        expected = "PASS - Stable"
    elif d2e < 3.0:
        expected = "WARNING - Elevated"
    else:
        expected = "FAIL - Fragile"
    return result["verdict"] == expected and result["threshold"] == 3.0


def _ensures_gharar(args, _kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, dict):
        return False
    series = None
    for col in ("volatility_21d", "financial_volatility"):
        if col in cache.columns and not cache[col].dropna().empty:
            series = cache[col].dropna()
            break
    if series is None:
        return result["verdict"] == "UNAVAILABLE" and result["available"] is False
    vol = float(series.iloc[-1])
    # THE RULE: the band AND its documented stability score
    if vol < 0.15:
        expected, score = "LOW - Stable", 9
    elif vol < 0.25:
        expected, score = "MODERATE - Calculated Risk", 7
    elif vol < 0.40:
        expected, score = "HIGH - Speculation", 4
    else:
        expected, score = "EXTREME - Gambling", 2
    return result["verdict"] == expected and result["stability_score"] == score


def _ensures_purchasing_power(args, _kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, dict):
        return False
    for col in ("close", "equity_value"):
        series = cache.get(col)
        if series is not None and len(series.dropna()) >= 2:
            break
    else:
        return result["verdict"] == "UNAVAILABLE" and result["available"] is False
    first = series.dropna().iloc[0]
    last = series.dropna().iloc[-1]
    if first == 0:
        return result["verdict"] == "UNAVAILABLE"
    nominal = (last / first) - 1.0
    if nominal <= 0:
        return result["verdict"] == "FAIL - Negative returns"
    return result["verdict"] in {"PASS", "FAIL - Nominal gain, real loss"}


def _ensures_safe(args, _kwargs, result) -> bool:
    value = args[0]
    if value is None:
        return result is None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return result is None
    if np.isnan(f) or np.isinf(f):
        return result is None
    return result is not None and abs(result - f) < 1e-12


_SOLVENCY_LEVELS = (0.5, 0.99, 1.0, 1.99, 2.0, 2.99, 3.0, 5.0)
_SOLVENCY_CASES = [
    *((_frame(debt_to_equity_abs=[d] * 5),) for d in _SOLVENCY_LEVELS),
    (_frame(x=[1.0] * 5),),
]
_GHARAR_LEVELS = (0.05, 0.149, 0.15, 0.249, 0.25, 0.399, 0.40, 0.9)
_GHARAR_CASES = [
    *((_frame(volatility_21d=[v] * 5),) for v in _GHARAR_LEVELS),
    (_frame(financial_volatility=[0.1] * 5),),
    (_frame(x=[1.0] * 5),),
]
_PP_CASES = (
    (_frame(x=[1.0, 2.0, 3.0, 4.0, 5.0]),),
    (_frame(close=[100.0, 101.0, 102.0, 103.0, 110.0]),),
    (_frame(close=[110.0, 105.0, 100.0, 95.0, 90.0]),),
    (_frame(equity_value=[100.0, 110.0, 120.0, 130.0, 140.0]),),
    (_frame(close=[0.0, 1.0, 2.0, 3.0, 4.0]),),
)
_SAFE_CASES = ((float("nan"),), (float("inf"),), (1.5,), (None,), (-0.0,))

SOLVENCY_CONTRACT = Contract(
    name="compute_solvency_filter", requires=None, ensures=_ensures_solvency, cases=_SOLVENCY_CASES
)
GHARAR_CONTRACT = Contract(
    name="compute_gharar_filter", requires=None, ensures=_ensures_gharar, cases=_GHARAR_CASES
)
PP_CONTRACT = Contract(
    name="compute_purchasing_power_filter",
    requires=None,
    ensures=_ensures_purchasing_power,
    cases=_PP_CASES,
)
SAFE_CONTRACT = Contract(name="_safe", requires=None, ensures=_ensures_safe, cases=_SAFE_CASES)


def test_the_four_contracts_hold():
    assert SOLVENCY_CONTRACT.check(compute_solvency_filter) == len(_SOLVENCY_CASES)
    assert GHARAR_CONTRACT.check(compute_gharar_filter) == len(_GHARAR_CASES)
    assert PP_CONTRACT.check(compute_purchasing_power_filter) == len(_PP_CASES)
    assert SAFE_CONTRACT.check(_safe) == len(_SAFE_CASES)


def test_the_solvency_bands_and_their_inclusive_lower_bounds():
    for dte, verdict in (
        (0.99, "PASS - Conservative"),
        (1.0, "PASS - Stable"),
        (1.99, "PASS - Stable"),
        (2.0, "WARNING - Elevated"),
        (2.99, "WARNING - Elevated"),
        (3.0, "FAIL - Fragile"),
    ):
        got = compute_solvency_filter(_frame(debt_to_equity_abs=[dte] * 5))
        assert got["verdict"] == verdict, (dte, got["verdict"])
        assert got["threshold"] == 3.0


def test_the_gharar_bands_carry_the_documented_stability_scores():
    for vol, verdict, score in (
        (0.149, "LOW - Stable", 9),
        (0.15, "MODERATE - Calculated Risk", 7),
        (0.25, "HIGH - Speculation", 4),
        (0.40, "EXTREME - Gambling", 2),
    ):
        got = compute_gharar_filter(_frame(volatility_21d=[vol] * 5))
        assert got["verdict"] == verdict, (vol, got["verdict"])
        assert got["stability_score"] == score, (vol, got["stability_score"])


def test_each_filter_reports_unavailable_when_its_column_is_missing():
    empty = _frame(x=[1.0] * 5)
    for fn in (
        compute_purchasing_power_filter,
        compute_solvency_filter,
        compute_gharar_filter,
    ):
        got = fn(empty)
        assert got["available"] is False
        assert got["verdict"] == "UNAVAILABLE"


def test_purchasing_power_falls_back_to_equity_value_and_rejects_a_zero_start():
    assert (
        compute_purchasing_power_filter(_frame(equity_value=[100.0, 110.0, 120.0, 130.0, 140.0]))[
            "verdict"
        ]
        == "PASS"
    )
    assert (
        compute_purchasing_power_filter(_frame(close=[0.0, 1.0, 2.0, 3.0, 4.0]))["verdict"]
        == "UNAVAILABLE"
    )


def test_safe_returns_none_for_nan_inf_and_none():
    assert _safe(float("nan")) is None
    assert _safe(float("inf")) is None
    assert _safe(None) is None
    assert _safe(1.5) == 1.5


def test_the_combined_call_returns_the_four_filters():
    got = compute_all_ethical_filters(
        _frame(
            close=[100.0, 110.0, 120.0, 130.0, 140.0],
            debt_to_equity_abs=[0.5] * 5,
            volatility_21d=[0.1] * 5,
            fcf_yield=[0.05] * 5,
        )
    )
    assert set(got) == {"purchasing_power", "solvency", "gharar", "cash_is_king"}


def test_the_contract_refuses_a_body_that_treats_the_band_edges_as_inclusive():
    def inclusive_bands(cache: pd.DataFrame) -> dict:
        """The pre-contract shortcut: `<=` at each edge, so 3.0 becomes WARNING."""
        series = cache.get("debt_to_equity_abs")
        if series is None or series.dropna().empty:
            return {"available": False, "verdict": "UNAVAILABLE", "threshold": 3.0}
        d2e = float(series.dropna().iloc[-1])
        if d2e <= 1.0:
            verdict = "PASS - Conservative"
        elif d2e <= 2.0:
            verdict = "PASS - Stable"
        elif d2e <= 3.0:
            verdict = "WARNING - Elevated"
        else:
            verdict = "FAIL - Fragile"
        return {"available": True, "verdict": verdict, "threshold": 3.0}

    frame = _frame(debt_to_equity_abs=[3.0] * 5)
    try:
        SOLVENCY_CONTRACT.check(inclusive_bands)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the inclusive-edge body.
        pass
    else:
        raise AssertionError("the clause accepted an inclusive band edge")
    assert not _ensures_solvency((frame,), {}, inclusive_bands(frame)), (
        "the clause accepted WARNING at exactly D/E 3.0"
    )
