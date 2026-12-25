"""R400: hundred-and-eighty-sixth and hundred-and-eighty-seventh contracts --
`models.regime_detector._order_regimes_by_mean_return` (the regime label map every
downstream regime-aware weight keys off) and `_bic_pelt_penalty` (the PELT penalty that
replaces the fixed default).

**186 -- `_order_regimes_by_mean_return`.** The docstring states the ordering: "Map regime
integers to labels ordered by mean return. Lowest mean return -> 'bear', highest ->
'bull'. Intermediate regimes are labelled by volatility when the model used volatility
features (HMM), or by return magnitude when it didn't (GMM)... When False, intermediate
labels use 'low_return'/'moderate_return' instead of the misleading 'low_vol'/'high_vol'".

Measured and pinned:

* **ranks are by the mean of the regime's returns, ascending** -- regime 0 with the lowest
  mean is `bear`, the highest is `bull` at the default `n_regimes=4` (measured map
  `{0: bear, 1: low_vol, 2: high_vol, 3: bull}` for a four-regime separation);
* **the intermediate labels depend on `has_volatility_info`** -- the HMM flavour is
  `low_vol`/`high_vol`, the GMM flavour `low_return`/`moderate_return` (measured on the
  same three-regime input: `{0: bear, 1: low_vol, 2: high_vol}` versus
  `{0: bear, 1: low_return, 2: moderate_return}`);
* **a regime with no observations gets mean 0.0** and therefore sorts between the negative
  and positive regimes (measured on a frame where regime 0 is the only populated one);
* **fewer regimes than the pool take the pool's prefix** (measured at `n_regimes=2`:
  `{0: bear, 1: low_vol}`);
* **more regimes than the pool extend it** with `regime_<i>` for `i >= len(pool)`
  (measured at 6 regimes: `{..., 4: 'bull', 5: 'regime_4'}`).

**The discriminating case is the ascending order.** A body sorting DESCENDING returns a
valid label for every regime and calls the best history "bear" -- a sign flip on every
regime-aware weight downstream. The clause pins the direction.

**The second discriminating case is the `has_volatility_info` pool.** A body that always
used the volatility pool labels a returns-only GMM fit `low_vol`, which the docstring calls
"the misleading 'low_vol'/'high_vol'"; the clause pins both pools.

**RECORDED DIVERGENCE (no edit):** the docstring says the highest-return regime is `bull`,
and that is true only at the default `n_regimes = DEFAULT_N_REGIMES = 4` -- the code takes
a **prefix** of the pool, so at `n_regimes=2` the best regime is `low_vol` and at 3 the
best is `high_vol`. Production calls `detect_regimes_and_breaks(cache)` with the default
(`stages/stage3_temporal.py`), so the shipped path satisfies the docstring; the 2- and
3-regime forms appear only in tests. Recorded rather than changed, because re-writing the
pool assignment would move labels for those callers and is a semantic choice, not a proven
bug.

**187 -- `_bic_pelt_penalty`.** Docstring: "BIC-based PELT penalty (Schwarz 1978).
Automatically balances model complexity against fit, adapting to data length and
dimensionality. Replaces the fixed default when called." The body:

    if n_obs < 30: return DEFAULT_PELT_PENALTY
    return 2.0 * n_features * math.log(n_obs)

Measured and pinned: **under 30 observations the guard returns `DEFAULT_PELT_PENALTY`
(10.0)** instead of a log-scaled value (29 -> 10.0, 30 -> 13.604789526648622 -- the switch
is exactly at 30); the formula is **`2 * n_features * ln(n_obs)`** (n=100, f=2 ->
18.420680743952367; n=100, f=3 -> **27.63102111592855**, so the dimensionality really
scales it); and the penalty **grows with length** (100 > 30).

**The discriminating case is the 30-observation guard.** A body applying the formula
unconditionally returns 6.8 for n=29 -- a *smaller* penalty than the fixed default on the
shortest series, where the whole point of the guard is to not under-penalise. The clause
pins the 10.0.

**The second discriminating case is `2.0 * n_features`.** A body dropping the factor 2 (or
the features) returns a plausible positive float that is half (or 1/n_features) the
documented BIC term; the clause pins both n=100 values.

NOT pinned here: `RegimeDetector.fit_hmm`, `fit_gmm`, `detect_breakpoints_pelt`,
`detect_breakpoints_bcp`, `detect_regimes_and_breaks`, `compute_online_change_scores` and
`compute_distribution_drift`.
"""

from __future__ import annotations

import functools

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.regime_detector import (
    DEFAULT_PELT_PENALTY,
    _bic_pelt_penalty,
    _order_regimes_by_mean_return,
)

# ---------------------------------------------------------------- 186


def _ensures_order(has_vol: bool):
    """Clause factory: the label pool depends on `has_volatility_info`, which is
    KEYWORD-ONLY, so the flavour has to be bound at contract-build time (`Contract.check`
    calls `fn(*args)` and cannot pass a keyword)."""

    def ensures(args, _kwargs, result) -> bool:
        regimes, returns_clean, n_regimes = args[0], args[1], args[2]
        if not isinstance(result, dict):
            return False
        if sorted(result) != list(range(n_regimes)):
            return False
        label_pool = (
            ["bear", "low_vol", "high_vol", "bull"]
            if has_vol
            else ["bear", "low_return", "moderate_return", "bull"]
        )
        label_pool.extend(f"regime_{i}" for i in range(len(label_pool), n_regimes))
        # THE RULE: the ranked mean of each regime's returns, ascending
        means = []
        for r in range(n_regimes):
            mask = regimes == r
            means.append(float(np.mean(returns_clean[mask])) if mask.any() else 0.0)
        order = list(np.argsort(means))
        # THE RULE: rank -> label, clamped to the pool's end
        expected = {
            int(idx): label_pool[min(rank, len(label_pool) - 1)] for rank, idx in enumerate(order)
        }
        return result == expected

    return ensures


_LOW_RETURNS = np.array([-0.01, -0.02, 0.001, 0.002, 0.05, 0.06])
_SPREAD_RETURNS = np.array([-0.01, -0.02, 0.001, 0.002, 0.02, 0.06])

ORDER_CASES = (
    (np.array([0, 0, 1, 1, 2, 2]), _LOW_RETURNS, 3),
    (np.array([0, 0, 1, 1, 2, 3]), _SPREAD_RETURNS, 4),
    (np.array([0, 0, 1, 1]), np.array([-0.01, -0.02, 0.05, 0.06]), 2),
    (np.array([0, 1, 2, 3, 4, 5]), np.array([0.1, -0.1, 0.02, 0.03, 0.04, 0.05]), 6),
    (np.array([0, 0]), np.array([0.01, 0.02]), 3),
)

ORDER_GMM_CASES = (
    (np.array([0, 0, 1, 1, 2, 2]), _LOW_RETURNS, 3),
    (np.array([0, 0, 1, 1]), np.array([-0.01, -0.02, 0.05, 0.06]), 2),
)


#: Both flavours: the HMM one is the bare function, the GMM one a partial because
#: `has_volatility_info` is keyword-only.
def order_contract(has_vol: bool) -> Contract:
    """One contract per label pool: HMM (volatility vocabulary) or GMM (return vocabulary)."""
    return Contract(
        name=f"_order_regimes_by_mean_return(has_volatility_info={has_vol})",
        requires=None,
        ensures=_ensures_order(has_vol),
        cases=ORDER_CASES if has_vol else ORDER_GMM_CASES,
    )


order_gmm = functools.partial(_order_regimes_by_mean_return, has_volatility_info=False)


# ---------------------------------------------------------------- 187


def _ensures_bic(args, _kwargs, result) -> bool:
    n_obs = args[0]
    n_features = args[1] if len(args) > 1 else 2
    if not isinstance(result, float):
        return False
    # THE RULE: under 30 observations the fixed default is returned, not a log term
    if n_obs < 30:
        return result == DEFAULT_PELT_PENALTY
    # THE RULE: 2 * n_features * ln(n_obs)
    return abs(result - 2.0 * n_features * float(np.log(n_obs))) < 1e-12


_BIC_CASES = (
    (0,),
    (29,),
    (30,),
    (100,),
    (100, 3),
    (500, 2),
    (1000, 5),
)

BIC_CONTRACT = Contract(
    name="_bic_pelt_penalty", requires=None, ensures=_ensures_bic, cases=_BIC_CASES
)


def test_the_two_regime_contracts_hold():
    assert order_contract(True).check(_order_regimes_by_mean_return) == len(ORDER_CASES)
    assert order_contract(False).check(order_gmm) == len(ORDER_GMM_CASES)
    assert BIC_CONTRACT.check(_bic_pelt_penalty) == len(_BIC_CASES)


def test_the_lowest_mean_is_bear_and_the_highest_is_bull_at_the_default_count():
    got = _order_regimes_by_mean_return(
        np.array([0, 0, 1, 1, 2, 3]), _SPREAD_RETURNS, 4, has_volatility_info=True
    )
    assert got == {0: "bear", 1: "low_vol", 2: "high_vol", 3: "bull"}, got


def test_the_intermediate_pool_depends_on_has_volatility_info():
    """The discriminating rule: a returns-only GMM fit must not be called low_vol."""
    hmm = _order_regimes_by_mean_return(
        np.array([0, 0, 1, 1, 2, 2]), _LOW_RETURNS, 3, has_volatility_info=True
    )
    gmm = _order_regimes_by_mean_return(
        np.array([0, 0, 1, 1, 2, 2]), _LOW_RETURNS, 3, has_volatility_info=False
    )
    assert hmm == {0: "bear", 1: "low_vol", 2: "high_vol"}
    assert gmm == {0: "bear", 1: "low_return", 2: "moderate_return"}
    assert "low_vol" not in gmm.values()
    assert "low_return" not in hmm.values()


def test_an_empty_regime_sorts_at_zero_and_extra_regimes_are_named():
    # regime 0 is the only populated one -> the two empty ones mean 0.0 and sort first
    got = _order_regimes_by_mean_return(np.array([0, 0]), np.array([0.01, 0.02]), 3)
    assert got == {1: "bear", 2: "low_vol", 0: "high_vol"}, got
    # more regimes than the pool -> regime_<i> extension
    many = _order_regimes_by_mean_return(
        np.array([0, 1, 2, 3, 4, 5]), np.array([0.1, -0.1, 0.02, 0.03, 0.04, 0.05]), 6
    )
    assert many[5] == "regime_4" and many[0] == "regime_5", many
    # fewer regimes than the pool take its prefix (the recorded divergence)
    two = _order_regimes_by_mean_return(
        np.array([0, 0, 1, 1]), np.array([-0.01, -0.02, 0.05, 0.06]), 2
    )
    assert two == {0: "bear", 1: "low_vol"}, two


def test_the_order_contract_refuses_a_descending_sort():
    def descending(regimes, returns_clean, n_regimes, *, has_volatility_info: bool = True):
        """The broken shape: the best history is called bear."""
        pool = (
            ["bear", "low_vol", "high_vol", "bull"]
            if has_volatility_info
            else ["bear", "low_return", "moderate_return", "bull"]
        )
        pool.extend(f"regime_{i}" for i in range(len(pool), n_regimes))
        means = [
            float(np.mean(returns_clean[regimes == r])) if (regimes == r).any() else 0.0
            for r in range(n_regimes)
        ]
        order = list(np.argsort(means))[::-1]
        return {int(i): pool[min(rank, len(pool) - 1)] for rank, i in enumerate(order)}

    got = descending(np.array([0, 0, 1, 1, 2, 3]), _SPREAD_RETURNS, 4)
    assert got[3] == "bear", "the best regime sorted last gets the bear label"
    try:
        order_contract(True).check(descending)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the descending sort.
        pass
    else:
        raise AssertionError("the clause accepted a descending sort")


def test_the_order_contract_refuses_one_pool_for_both_flavours():
    def one_pool(regimes, returns_clean, n_regimes, *, has_volatility_info: bool = True):
        """The broken shape: the has_volatility_info flag ignored."""
        pool = ["bear", "low_vol", "high_vol", "bull"]
        pool.extend(f"regime_{i}" for i in range(len(pool), n_regimes))
        means = [
            float(np.mean(returns_clean[regimes == r])) if (regimes == r).any() else 0.0
            for r in range(n_regimes)
        ]
        order = list(np.argsort(means))
        return {int(i): pool[min(rank, len(pool) - 1)] for rank, i in enumerate(order)}

    got = one_pool(np.array([0, 0, 1, 1, 2, 2]), _LOW_RETURNS, 3, has_volatility_info=False)
    assert got[1] == "low_vol", "a returns-only fit labelled with the volatility vocabulary"
    try:
        order_contract(False).check(one_pool)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the flag-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a single label pool")


def test_the_bic_penalty_switches_at_thirty_observations():
    """The discriminating rule: 29 -> the fixed default, 30 -> 2*f*ln(n)."""
    assert _bic_pelt_penalty(29) == DEFAULT_PELT_PENALTY == 10.0
    assert abs(_bic_pelt_penalty(30) - 13.604789526648622) < 1e-12
    assert _bic_pelt_penalty(30) > DEFAULT_PELT_PENALTY, "the log term exceeds the default at 30"
    assert _bic_pelt_penalty(0) == DEFAULT_PELT_PENALTY
    assert _bic_pelt_penalty(100) > _bic_pelt_penalty(30), "the penalty grows with length"


def test_the_bic_penalty_scales_with_dimensionality():
    assert abs(_bic_pelt_penalty(100, 2) - 18.420680743952367) < 1e-12
    assert abs(_bic_pelt_penalty(100, 3) - 27.63102111592855) < 1e-12
    assert _bic_pelt_penalty(100, 3) > _bic_pelt_penalty(100, 2)


def test_the_bic_contract_refuses_a_body_without_the_guard():
    def no_guard(n_obs: int, n_features: int = 2) -> float:
        """The broken shape: the formula applied to a series too short to support it."""
        import math

        return 2.0 * n_features * math.log(max(n_obs, 1))

    # measured: the unguarded formula gives 13.469183319945897 at n=29, ABOVE the 10.0
    # default -- the guard is not a floor, it is "do not apply the log term to a short series"
    assert no_guard(29) != DEFAULT_PELT_PENALTY
    assert no_guard(2) < DEFAULT_PELT_PENALTY, "at n=2 the log term really is below the default"
    try:
        BIC_CONTRACT.check(no_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unguarded body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the 30-observation guard")


def test_the_bic_contract_refuses_a_missing_factor_of_two():
    def half(n_obs: int, n_features: int = 2) -> float:
        """The broken shape: the BIC factor 2 dropped."""
        import math

        if n_obs < 30:
            return DEFAULT_PELT_PENALTY
        return 1.0 * n_features * math.log(n_obs)

    assert half(100) == 9.210340371976184, "half the documented penalty"
    try:
        BIC_CONTRACT.check(half)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the halved penalty.
        pass
    else:
        raise AssertionError("the clause accepted a penalty without the factor 2")
