"""R322: eighty-seventh contract -- `_simulate_paths`' no-data sentinel and the three
scenario orderings that depend on it.

The module docstring states the three scenarios ("1. Orderly Resolution -- management
executes restructuring; 2. Muddle Through -- status quo continues; 3. Catastrophic --
fire sale conditions") and what each produces ("cash runway in days, probability of
surviving 90 days, probability of surviving 252 days, and terminal equity value"). The
three MC distributions are documented at their call sites: orderly "(25th-75th
percentile of returns, shifted down 10%)", muddle "full historical distribution
(as-is)", catastrophic "1st-10th percentile of returns (tail)".

**The defect this contract pins.** `_simulate_paths`' short-history guard returned
`np.zeros((n_paths, horizon))` -- but the array it returns is a set of **cumulative
return multipliers** (the callers feed it to `_survival_probability` and compute
`median(paths[:, -1]) - 1.0`). A path of zeros is a path that lost 100% of its value, so
a run with no usable return history reported, measured through `run_scenario_engine` on
a 25-row cache with 22 infinite returns, **`survival_prob_90d=1.0` next to
`median_return=-1.0` and `max_drawdown_median=0.0`** for all three scenarios -- and
`report_generator.py:2523` renders that as
`| **Orderly Resolution** | 9999d | 100.0% | 100.0% | -100.0% | 0.0% |`. A **100% survival
probability in the same row as a -100% median return** is self-contradictory. Fixed to
`np.ones(...)`: the identity multiplier means no simulated change, so survival stays 1.0
and the return is 0.0.

Pinned here: the short-history guard returns ones (cumulative identity) and the empty
array still returns 0.0; `_survival_probability` is the fraction of paths that never
breach the threshold (`1.0` for a flat path, `0.0` for a -50% one, and `up_to_day`
restricts the window); `_max_drawdown_paths` returns the per-path minimum drawdown; and
through `run_scenario_engine` the three scenarios are ordered as designed --
**median return orderly > muddle > catastrophic** and **90d survival orderly >=
muddle >= catastrophic** on a real 30-row return series.

NOT pinned here: the exact shift/percentile parameters (they are documented at the call
sites and are model choices, rules 6-8) and `_compute_cash_runway`'s `inf` for a
non-negative burn, which `run_scenario_engine` clips to 9999.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.scenario_engine import (
    _max_drawdown_paths,
    _simulate_paths,
    _survival_probability,
    run_scenario_engine,
)
from operator1.contracts import Contract, ContractViolation

_GOOD_RETURNS = np.array([0.01, -0.02, 0.015, 0.005, -0.001] * 6)
_SHORT_RETURNS = np.array([0.01, 0.02, -0.01])


def _cache(returns: np.ndarray) -> pd.DataFrame:
    n = len(returns)
    return pd.DataFrame(
        {
            "return_1d": returns,
            "cash_and_equivalents": [1e9] * n,
            "operating_cash_flow": [-1e8] * n,
        },
        index=pd.date_range("2024-01-01", periods=n, freq="D"),
    )


def _ensures_simulate(args, _kwargs, result) -> bool:
    n_paths = args[1]
    horizon = args[2]
    if not isinstance(result, np.ndarray):
        return False
    if result.shape != (n_paths, horizon):
        return False
    if not bool(np.isfinite(result).all()):
        return False
    # THE RULE: these are cumulative multipliers, so the no-data sentinel is the identity
    # (1.0), never 0.0 -- a zero multiplier is a -100% path.
    returns = args[0]
    if len(returns[np.isfinite(returns)]) < 5:
        return bool((result == 1.0).all())
    return bool((result > 0).all())


SIMULATE_CONTRACT = Contract(
    name="_simulate_paths",
    requires=None,
    ensures=_ensures_simulate,
    cases=(
        (_SHORT_RETURNS, 4, 10),
        (_GOOD_RETURNS, 8, 20),
        (np.array([0.01, np.inf, -0.02, np.nan, 0.03]), 3, 5),
    ),
)


def test_the_simulate_contract_holds():
    assert SIMULATE_CONTRACT.check(_simulate_paths) == len(SIMULATE_CONTRACT.cases)


def test_the_no_data_sentinel_is_the_identity_not_zero():
    """R322: zeros made the report print 100% survival beside a -100% median return."""
    got = _simulate_paths(_SHORT_RETURNS, 4, 10)
    assert got.shape == (4, 10)
    assert bool((got == 1.0).all()), f"the sentinel is not the identity: {got[0][:3]}"
    assert _survival_probability(got) == 1.0
    assert bool((_max_drawdown_paths(got) == 0.0).all())


def test_the_survival_probability_is_the_fraction_that_never_breaches():
    flat = np.ones((5, 8))
    assert _survival_probability(flat) == 1.0
    fallen = np.array([[1.0, 0.9, 0.5, 0.6, 0.55]])
    assert _survival_probability(fallen) == 0.0
    assert _survival_probability(fallen, up_to_day=2) == 1.0
    assert _survival_probability(np.array([]).reshape(0, 0)) == 0.0


def test_the_max_drawdown_is_the_minimum_of_the_drawdown_series():
    fallen = np.array([[1.0, 0.9, 0.5, 0.6, 0.55]])
    assert abs(float(_max_drawdown_paths(fallen)[0]) - (-0.5)) < 1e-9
    assert float(_max_drawdown_paths(np.array([]))[0]) == 0.0


def test_a_cache_without_usable_returns_reports_a_consistent_scenario():
    """The end-to-end shape: no 100%-survival-beside--100%-return contradiction."""
    cache = _cache(np.array([0.01, -0.02, 0.015] + [np.inf] * 22))
    result = run_scenario_engine(cache, n_paths=200, horizon_days=30)
    assert result.available is True
    for name, scenario in (
        ("orderly", result.orderly),
        ("muddle", result.muddle_through),
        ("catastrophic", result.catastrophic),
    ):
        assert scenario.survival_prob_90d == 1.0, name
        assert scenario.median_return == 0.0, (name, scenario.median_return)
        assert scenario.p5_return == 0.0, name
        assert scenario.p95_return == 0.0, name


def test_the_three_scenarios_are_ordered_as_designed():
    """Orderly > muddle > catastrophic on the median, and survival in the same order."""
    cache = _cache(_GOOD_RETURNS)
    result = run_scenario_engine(cache, n_paths=500, horizon_days=60)
    assert result.available is True
    assert result.orderly.median_return > result.muddle_through.median_return
    assert result.muddle_through.median_return > result.catastrophic.median_return
    assert result.orderly.survival_prob_90d >= result.muddle_through.survival_prob_90d
    assert result.muddle_through.survival_prob_90d >= result.catastrophic.survival_prob_90d


def test_the_engine_reports_the_two_documented_errors():
    no_returns = pd.DataFrame({"close": [1.0, 2.0]})
    got = run_scenario_engine(no_returns, n_paths=10, horizon_days=5)
    assert got.available is False
    assert got.error == "No returns column available"
    too_short = _cache(np.array([0.01] * 10))
    got2 = run_scenario_engine(too_short, n_paths=10, horizon_days=5)
    assert got2.available is False
    assert "Insufficient return data" in got2.error


def test_the_contract_refuses_a_body_that_returns_zeros_for_a_short_history():
    def zero_sentinel(returns, n_paths, horizon, shift=0.0, percentile_range=(0.0, 1.0), rng=None):
        """The pre-R322 body: a zero multiplier for the no-data case."""
        out = _simulate_paths(returns, n_paths, horizon, shift, percentile_range, rng)
        if len(returns[np.isfinite(returns)]) < 5:
            return np.zeros((n_paths, horizon))
        return out

    try:
        SIMULATE_CONTRACT.check(zero_sentinel)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the zero-multiplier body.
        pass
    else:
        raise AssertionError("the clause accepted a zero cumulative multiplier")
    assert not _ensures_simulate(
        (_SHORT_RETURNS, 4, 10), {}, zero_sentinel(_SHORT_RETURNS, 4, 10)
    ), "the clause accepted the zero sentinel"
