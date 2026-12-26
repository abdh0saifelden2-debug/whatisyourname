"""R357: hundred-and-twenty-second contract -- `model_diagnostics._extract_data_characteristics`,
the statistics the expected-path predictions are built from.

The docstring states what it computes: "Extract statistical characteristics from cache for
model expectations. Computes: skewness, kurtosis, bimodality coefficient, ACF at lag 1,
ARCH LM proxy, stationarity proxy, data density, filing frequency." The body states the
formula at its site: "Bimodality coefficient: BC = (skew^2 + 1) / kurtosis ... BC > 0.555
suggests bimodal distribution".

Measured and pinned:

* **`data_coverage` is the mean non-null fraction over the AVAILABLE key columns**, not
  over all five -- with only `close` (1.0) and `revenue` (0.5) present it is **0.75**
  (`(1.0 + 0.5) / 2`), and **0.0 with none present**;
* **`survival_days_pct`** is the mean of `company_survival_mode_flag` (**0.4** for
  2-of-5 ones) and **0.0 when the column is absent**;
* **`avg_filing_freshness`** is the mean of `filing_freshness` and **0.5 when absent**;
* the return-derived statistics need **more than 30 clean returns** (`n_observations`,
  `skewness`, `kurtosis`, `bimodality_coeff`, `acf_lag1`, `arch_proxy` are absent for a
  10-row series);
* **`vol_ratio`** is `max / min` of `volatility_21d` and is **1.0 whenever the guard
  fails** -- fewer than 43 valid values, a missing column, or a `min <= 1e-8`;
* the **bimodality coefficient** is `(skew**2 + 1) / (kurtosis + 3)` (excess kurtosis
  adjusted to raw).

**The discriminating case is the `data_coverage` denominator.** A body dividing by the
five known key columns still returns a float in [0, 1] and would report **0.3 instead of
0.75** for a company with only two of the five columns -- understating its data density
by more than half. The clause pins the available-column denominator.

NOT pinned here: the `_expected_*` predictions and the `_compare_*` verdicts (they
consume these characteristics).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.model_diagnostics import _extract_data_characteristics

_KEY_COLS = ["close", "revenue", "total_assets", "net_income", "operating_cash_flow"]
_INDEX = pd.date_range("2020-01-01", periods=200, freq="D")
_RNG = np.random.default_rng(0)
_RETURNS = _RNG.normal(0, 0.01, 200)


def _frame(**columns: list) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_characteristics(args, _kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, dict):
        return False
    # THE RULE: the coverage denominator is the AVAILABLE columns, not all five
    available = [c for c in _KEY_COLS if c in cache.columns]
    if available:
        expected = sum(float(cache[c].notna().mean()) for c in available) / len(available)
    else:
        expected = 0.0
    if abs(float(result.get("data_coverage", -1)) - expected) > 1e-9:
        return False
    # survival days: the flag mean, or 0.0 when the column is absent
    if "company_survival_mode_flag" in cache.columns:
        sf = cache["company_survival_mode_flag"].dropna()
        expected_surv = float(sf.mean()) if len(sf) else 0.0
    else:
        expected_surv = 0.0
    if abs(float(result.get("survival_days_pct", -1)) - expected_surv) > 1e-9:
        return False
    # filing freshness: the mean, or the 0.5 default
    if "filing_freshness" in cache.columns:
        fresh = cache["filing_freshness"].dropna()
        expected_fresh = float(fresh.mean()) if len(fresh) else 0.5
    else:
        expected_fresh = 0.5
    if abs(float(result.get("avg_filing_freshness", -1)) - expected_fresh) > 1e-9:
        return False
    # the return-derived block needs more than 30 clean returns
    returns = cache.get("return_1d")
    n_clean = len(returns.dropna()) if returns is not None else 0
    if n_clean <= 30:
        return "n_observations" not in result and "skewness" not in result
    # vol_ratio defaults to 1.0 whenever its guard fails
    vol = cache.get("volatility_21d")
    if vol is None:
        return float(result.get("vol_ratio", -1)) == 1.0
    vol_clean = vol.dropna()
    if len(vol_clean) <= 42:
        return float(result.get("vol_ratio", -1)) == 1.0
    vmin = float(vol_clean.min())
    if vmin <= 1e-8:
        return float(result.get("vol_ratio", -1)) == 1.0
    return abs(float(result.get("vol_ratio", -1)) - float(vol_clean.max()) / vmin) < 1e-9


_CASES = (
    (
        _frame(
            return_1d=list(_RETURNS),
            volatility_21d=list(np.linspace(0.01, 0.05, 200)),
            company_survival_mode_flag=[0] * 180 + [1] * 20,
            close=list(np.ones(200)),
            revenue=list(np.ones(200)),
            filing_freshness=list(np.full(200, 0.8)),
        ),
    ),
    (pd.DataFrame(index=_INDEX),),
    (pd.DataFrame({"return_1d": [0.01] * 10}, index=_INDEX[:10]),),
    (
        _frame(
            close=list(np.ones(200)),
            revenue=list(np.r_[np.ones(100), np.full(100, np.nan)]),
            return_1d=list(_RETURNS),
        ),
    ),
    (_frame(company_survival_mode_flag=[1, 1, 0, 0, 0] * 40),),
    (
        _frame(
            return_1d=list(_RETURNS),
            volatility_21d=list(np.r_[np.full(20, 0.02), np.full(180, np.nan)]),
        ),
    ),
    (
        _frame(
            return_1d=list(_RETURNS),
            volatility_21d=list(np.r_[np.zeros(10), np.full(190, 0.02)]),
        ),
    ),
)

CHARACTERISTICS_CONTRACT = Contract(
    name="_extract_data_characteristics",
    requires=None,
    ensures=_ensures_characteristics,
    cases=_CASES,
)


def test_the_characteristics_contract_holds():
    assert CHARACTERISTICS_CONTRACT.check(_extract_data_characteristics) == len(_CASES)


def test_the_coverage_denominator_is_the_available_columns_not_five():
    """The discriminating rule: 2 of 5 columns -> (1.0 + 0.5) / 2 = 0.75, not 0.3."""
    cache = _frame(
        close=list(np.ones(200)),
        revenue=list(np.r_[np.ones(100), np.full(100, np.nan)]),
        return_1d=list(_RETURNS),
    )
    got = _extract_data_characteristics(cache)
    assert abs(got["data_coverage"] - 0.75) < 1e-9, got["data_coverage"]
    assert abs(got["data_coverage"] - 0.3) > 0.1, "the five-column denominator leaked in"


def test_the_defaults_when_the_columns_are_absent():
    got = _extract_data_characteristics(pd.DataFrame(index=_INDEX))
    assert got["data_coverage"] == 0.0
    assert got["survival_days_pct"] == 0.0
    assert got["avg_filing_freshness"] == 0.5
    assert "n_observations" not in got


def test_survival_days_and_freshness_are_the_column_means():
    got = _extract_data_characteristics(_frame(company_survival_mode_flag=[1, 1, 0, 0, 0] * 40))
    assert abs(got["survival_days_pct"] - 0.4) < 1e-9
    today = _extract_data_characteristics(_frame(filing_freshness=list(np.full(200, 0.8))))
    assert abs(today["avg_filing_freshness"] - 0.8) < 1e-9


def test_the_return_statistics_need_more_than_thirty_returns():
    short = _extract_data_characteristics(
        pd.DataFrame({"return_1d": [0.01] * 10}, index=_INDEX[:10])
    )
    assert "n_observations" not in short and "skewness" not in short
    full = _extract_data_characteristics(_frame(return_1d=list(_RETURNS)))
    assert full["n_observations"] == 200
    assert (
        abs(full["bimodality_coeff"] - (full["skewness"] ** 2 + 1) / (full["kurtosis"] + 3)) < 1e-9
    )


def test_the_vol_ratio_defaults_to_one_whenever_its_guard_fails():
    too_few = _extract_data_characteristics(
        _frame(
            return_1d=list(_RETURNS),
            volatility_21d=list(np.r_[np.full(20, 0.02), np.full(180, np.nan)]),
        )
    )
    assert too_few["vol_ratio"] == 1.0
    zero_min = _extract_data_characteristics(
        _frame(
            return_1d=list(_RETURNS),
            volatility_21d=list(np.r_[np.zeros(10), np.full(190, 0.02)]),
        )
    )
    assert zero_min["vol_ratio"] == 1.0
    missing = _extract_data_characteristics(_frame(return_1d=list(_RETURNS)))
    assert missing["vol_ratio"] == 1.0


def test_the_contract_refuses_a_body_that_divides_coverage_by_five():
    def five_column_denominator(cache: pd.DataFrame) -> dict:
        """The pre-contract shortcut: always divide the coverage sum by 5."""
        base = _extract_data_characteristics(cache)
        available = [c for c in _KEY_COLS if c in cache.columns]
        if available:
            total = sum(float(cache[c].notna().mean()) for c in available)
            base = dict(base)
            base["data_coverage"] = total / 5.0
        return base

    cache = _frame(
        close=list(np.ones(200)),
        revenue=list(np.r_[np.ones(100), np.full(100, np.nan)]),
        return_1d=list(_RETURNS),
    )
    try:
        CHARACTERISTICS_CONTRACT.check(five_column_denominator)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the five-column denominator.
        pass
    else:
        raise AssertionError("the clause accepted a five-column coverage denominator")
    assert not _ensures_characteristics((cache,), {}, five_column_denominator(cache)), (
        "the clause accepted 0.3 where the available-column mean is 0.75"
    )
