"""R447: two-hundred-and-thirty-ninth contract -- `analysis.ethical_filters.
compute_cash_is_king_filter`, the FCF-yield quality filter (spec Section G
filter 4).

The body:

* `cache.get("fcf_yield")` absent or all-NaN -> the **UNAVAILABLE** dict
  (`available: False`, `fcf_yield: None`, `fcf_margin: None`, verdict
  "UNAVAILABLE");
* otherwise `fcf_yield = last non-NaN value` and, when `fcf_margin` exists with
  any non-NaN, its last non-NaN value (else None);
* the verdict ladder is **strictly greater than**:
  `> 0.05` -> "PASS - Strong"; `> 0.02` -> "PASS - Healthy"; `> 0.0` ->
  "WARNING - Weak"; else -> "FAIL - Burning Cash";
* returns `{available, verdict, fcf_yield, fcf_margin, interpretation}` with the
  numbers passed through `_safe`.

Measured and pinned (last-value semantics):

* missing column / all-NaN / empty frame -> UNAVAILABLE, `available: False`,
  yield None, margin None;
* yields [0.06, 0.08] of the **last value 0.08** -> "PASS - Strong";
  [0.03, 0.04] -> "PASS - Healthy"; [0.01, 0.005] -> "WARNING - Weak";
  [-0.01] -> "FAIL - Burning Cash"; [0.0] -> "FAIL - Burning Cash";
* **the boundaries are exclusive**: 0.05 -> "PASS - Healthy" (not Strong),
  0.02 -> "WARNING - Weak" (not Healthy);
* a frame with `fcf_margin` [0.012] -> margin 0.012, verdict Strong;
* the returned dict has exactly the keys available/fcf_margin/fcf_yield/
  interpretation/verdict.

**Discriminating cases:** the two strict boundaries (0.05 and 0.02), the zero ->
FAIL row, the last-value semantics, the UNAVAILABLE fallback and the margin
enrichment.

NOT pinned here: the other ethical filters and the combined runner.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.ethical_filters import compute_cash_is_king_filter
from operator1.contracts import Contract, ContractViolation


def _df(vals, margin=None):
    d = {"fcf_yield": vals}
    if margin is not None:
        d["fcf_margin"] = margin
    return pd.DataFrame(d)


_MISSING = pd.DataFrame({"x": [1.0]})
_ALL_NAN = _df([np.nan, np.nan])
_STRONG = _df([0.06, 0.08])
_HEALTHY = _df([0.03, 0.04])
_WEAK = _df([0.01, 0.005])
_BURNING = _df([-0.01])
_ZERO = _df([0.0])
_B05 = _df([0.05])
_B02 = _df([0.02])
_MARGIN = _df([0.06], [0.012])
_EMPTY = pd.DataFrame()

_CASES = (
    _MISSING,
    _ALL_NAN,
    _STRONG,
    _HEALTHY,
    _WEAK,
    _BURNING,
    _ZERO,
    _B05,
    _B02,
    _MARGIN,
    _EMPTY,
)


def _expected(cache: pd.DataFrame) -> dict:
    series = cache.get("fcf_yield")
    if series is None or series.dropna().empty:
        return {
            "available": False,
            "verdict": "UNAVAILABLE",
            "fcf_yield": None,
            "fcf_margin": None,
        }
    y = float(series.dropna().iloc[-1])
    margin_series = cache.get("fcf_margin")
    margin = None
    if margin_series is not None and margin_series.notna().any():
        margin = float(margin_series.dropna().iloc[-1])
    if y > 0.05:
        verdict = "PASS - Strong"
    elif y > 0.02:
        verdict = "PASS - Healthy"
    elif y > 0.0:
        verdict = "WARNING - Weak"
    else:
        verdict = "FAIL - Burning Cash"
    return {
        "available": True,
        "verdict": verdict,
        "fcf_yield": y,
        "fcf_margin": margin,
    }


CASH_CONTRACT = Contract(
    name="compute_cash_is_king_filter",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, _expected(*args)),
    cases=_CASES,
)


def _matches(result: dict, exp: dict) -> bool:
    for k, v in exp.items():
        got = result.get(k)
        if isinstance(v, float) and isinstance(got, (int, float)):
            if abs(got - v) > 1e-12:
                return False
        elif got != v:
            return False
    return "interpretation" in result


def test_the_cash_filter_contract_holds():
    assert CASH_CONTRACT.check(compute_cash_is_king_filter) == len(_CASES)


def test_the_verdict_ladder():
    assert compute_cash_is_king_filter(_STRONG)["verdict"] == "PASS - Strong"
    assert compute_cash_is_king_filter(_HEALTHY)["verdict"] == "PASS - Healthy"
    assert compute_cash_is_king_filter(_WEAK)["verdict"] == "WARNING - Weak"
    assert compute_cash_is_king_filter(_BURNING)["verdict"] == "FAIL - Burning Cash"
    assert compute_cash_is_king_filter(_ZERO)["verdict"] == "FAIL - Burning Cash"


def test_the_boundaries_are_exclusive():
    assert compute_cash_is_king_filter(_B05)["verdict"] == "PASS - Healthy"
    assert compute_cash_is_king_filter(_B02)["verdict"] == "WARNING - Weak"


def test_the_last_value_semantics():
    r = compute_cash_is_king_filter(_STRONG)
    assert r["fcf_yield"] == 0.08
    r2 = compute_cash_is_king_filter(_WEAK)
    assert r2["fcf_yield"] == 0.005


def test_the_unavailable_and_margin():
    r = compute_cash_is_king_filter(_MISSING)
    assert r["available"] is False
    assert r["verdict"] == "UNAVAILABLE"
    assert r["fcf_yield"] is None and r["fcf_margin"] is None
    assert set(r) == {
        "available",
        "verdict",
        "fcf_yield",
        "fcf_margin",
        "interpretation",
    }
    rm = compute_cash_is_king_filter(_MARGIN)
    assert rm["fcf_margin"] == 0.012
    assert rm["verdict"] == "PASS - Strong"


def test_the_contract_refuses_the_inclusive_boundary_mutation():
    def inclusive(cache: pd.DataFrame) -> dict:
        """Bad: uses >= at the 0.05 boundary, so 0.05 becomes Strong."""
        series = cache.get("fcf_yield")
        if series is None or series.dropna().empty:
            return {
                "available": False,
                "verdict": "UNAVAILABLE",
                "fcf_yield": None,
                "fcf_margin": None,
            }
        y = float(series.dropna().iloc[-1])
        if y >= 0.05:
            verdict = "PASS - Strong"
        elif y > 0.02:
            verdict = "PASS - Healthy"
        elif y > 0.0:
            verdict = "WARNING - Weak"
        else:
            verdict = "FAIL - Burning Cash"
        return {
            "available": True,
            "verdict": verdict,
            "fcf_yield": y,
            "fcf_margin": None,
        }

    assert inclusive(_B05)["verdict"] != compute_cash_is_king_filter(_B05)["verdict"]
    try:
        CASH_CONTRACT.check(inclusive)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse an inclusive 0.05 boundary.
        pass
    else:
        raise AssertionError("the clause accepted an inclusive boundary")


def test_the_contract_refuses_the_mean_instead_of_last_mutation():
    def use_mean(cache: pd.DataFrame) -> dict:
        """Bad: averages the FCF yield over the window instead of the last value."""
        series = cache.get("fcf_yield")
        if series is None or series.dropna().empty:
            return {
                "available": False,
                "verdict": "UNAVAILABLE",
                "fcf_yield": None,
                "fcf_margin": None,
            }
        y = float(series.dropna().mean())
        if y > 0.05:
            verdict = "PASS - Strong"
        elif y > 0.02:
            verdict = "PASS - Healthy"
        elif y > 0.0:
            verdict = "WARNING - Weak"
        else:
            verdict = "FAIL - Burning Cash"
        return {
            "available": True,
            "verdict": verdict,
            "fcf_yield": y,
            "fcf_margin": None,
        }

    assert use_mean(_STRONG)["fcf_yield"] != compute_cash_is_king_filter(_STRONG)["fcf_yield"]
    try:
        CASH_CONTRACT.check(use_mean)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a mean over the window.
        pass
    else:
        raise AssertionError("the clause accepted a mean instead of the last value")
