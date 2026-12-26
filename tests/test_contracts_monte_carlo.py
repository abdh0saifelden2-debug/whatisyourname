"""R369: hundred-and-thirty-fourth contract -- `monte_carlo`'s market-cap survival floor,
the a-priori path count and the regime-std floor.

The three docstrings state their rules:

    get_mcap_survival_floor: "Return minimum credible survival probability based on
    market cap quintile. Based on Fama-French size quintile analysis: mega-caps almost
    never experience >40% drawdowns that trigger survival mode."

    adaptive_n_paths_for_error: "Paths needed for a Bernoulli standard error of
    *target_standard_error*. The standard error of a proportion is ``sqrt(p(1-p)/N)`` and
    ``p(1-p) <= 1/4`` for any ``p`` in [0, 1], so a *worst-case* path count that
    guarantees the target is ``N >= 1 / (4 * target^2)``."

    floor_regime_std: "Return *std* clamped up to a return-scale floor. ... The floor is
    ``max(1% of it, _REGIME_STD_FLOOR_ABS)`` ... the absolute backstop is used, which is
    still four orders of magnitude above the old ``1e-6`` -- the old value is what let a
    jump overflow the importance weights."

Measured and pinned:

* the **five market-cap bands, inclusive at each lower bound**: >=200e9 -> **0.92**,
  >=10e9 -> **0.82**, >=2e9 -> **0.70**, >=300e6 -> **0.55**, else **0.40** (measured:
  200e9 is 0.92, 199.9e9 is 0.82, 299e6 is 0.40, and 0 or negative is 0.40);
* **`adaptive_n_paths_for_error` is `ceil(1 / (4 * se^2))`** (0.01 -> **2500**, 0.005 ->
  10000, 0.1 -> 25, 0.02 -> 625) and **a non-positive target raises `ValueError`** with the
  message "target_standard_error must be positive";
* **`floor_regime_std`** returns `max(std, floor)` where the floor is
  `max(0.01 * reference_std, 1e-5)` -- measured: `(0.0)` -> **1e-5**,
  `(0.5)` -> 0.5 (above the floor), `(0.0, reference 1.0)` -> **0.01**.

**The discriminating case is the market-cap band edge.** A body using strict `>` still
returns one of the five floats and would put a **$200B** company in the large-cap band
(0.82) instead of mega-cap (0.92) -- a ten-point survival floor difference at a boundary
that a real market cap lands on. The clause pins the inclusive boundaries.

NOT pinned here: the simulation itself (`run_simulation`, `simulate_return_paths`), the
regime estimators and `anchor_mc_survival`'s in-place mutation.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.monte_carlo import (
    _REGIME_STD_FLOOR_ABS,
    _REGIME_STD_FLOOR_FRACTION,
    adaptive_n_paths_for_error,
    floor_regime_std,
    get_mcap_survival_floor,
)


def _ensures_mcap_floor(args, _kwargs, result) -> bool:
    market_cap = args[0]
    if not isinstance(result, float):
        return False
    # THE RULE: the five bands with INCLUSIVE lower bounds
    if market_cap >= 200e9:
        expected = 0.92
    elif market_cap >= 10e9:
        expected = 0.82
    elif market_cap >= 2e9:
        expected = 0.70
    elif market_cap >= 300e6:
        expected = 0.55
    else:
        expected = 0.40
    return result == expected


def _ensures_n_paths(args, _kwargs, result) -> bool:
    target = args[0]
    if target <= 0:
        # the rule raises rather than returning a count
        return False
    if not isinstance(result, int):
        return False
    # THE RULE: the worst-case Bernoulli bound ceil(1 / (4 * target^2))
    return result == int(np.ceil(1.0 / (4.0 * target**2)))


def _ensures_regime_std(args, kwargs, result) -> bool:
    std = args[0]
    reference = args[1] if len(args) > 1 else kwargs.get("reference_std")
    if not isinstance(result, float):
        return False
    # THE RULE: max(1% of the reference, the absolute backstop), then at least std
    if reference is not None and np.isfinite(reference) and reference > 0:
        floor = max(_REGIME_STD_FLOOR_FRACTION * float(reference), _REGIME_STD_FLOOR_ABS)
    else:
        floor = _REGIME_STD_FLOOR_ABS
    return abs(result - max(std, floor)) < 1e-15


_MCAP_CASES = tuple(
    (value,) for value in (300e9, 200e9, 199.9e9, 10e9, 2e9, 300e6, 299e6, 0.0, -1.0)
)
_PATHS_CASES = ((0.01,), (0.005,), (0.1,), (0.02,), (0.001,))
_REGIME_STD_CASES = ((0.0,), (0.5,), (0.0, 1.0), (0.0, None), (0.2, 1e-9))

MCAP_CONTRACT = Contract(
    name="get_mcap_survival_floor", requires=None, ensures=_ensures_mcap_floor, cases=_MCAP_CASES
)
PATHS_CONTRACT = Contract(
    name="adaptive_n_paths_for_error", requires=None, ensures=_ensures_n_paths, cases=_PATHS_CASES
)
REGIME_STD_CONTRACT = Contract(
    name="floor_regime_std", requires=None, ensures=_ensures_regime_std, cases=_REGIME_STD_CASES
)


def test_the_three_contracts_hold():
    assert MCAP_CONTRACT.check(get_mcap_survival_floor) == len(_MCAP_CASES)
    assert PATHS_CONTRACT.check(adaptive_n_paths_for_error) == len(_PATHS_CASES)
    assert REGIME_STD_CONTRACT.check(floor_regime_std) == len(_REGIME_STD_CASES)


def test_the_market_cap_bands_are_inclusive_at_their_lower_bounds():
    """The discriminating rule: exactly $200B is a mega-cap."""
    assert get_mcap_survival_floor(200e9) == 0.92
    assert get_mcap_survival_floor(199.9e9) == 0.82
    assert get_mcap_survival_floor(10e9) == 0.82
    assert get_mcap_survival_floor(2e9) == 0.70
    assert get_mcap_survival_floor(300e6) == 0.55
    assert get_mcap_survival_floor(299e6) == 0.40
    assert get_mcap_survival_floor(0.0) == 0.40
    assert get_mcap_survival_floor(-1.0) == 0.40


def test_the_path_count_is_the_worst_case_bernoulli_bound():
    assert adaptive_n_paths_for_error(0.01) == 2500
    assert adaptive_n_paths_for_error(0.005) == 10000
    assert adaptive_n_paths_for_error(0.1) == 25
    assert adaptive_n_paths_for_error(0.02) == 625


def test_a_non_positive_standard_error_raises():
    for bad in (0.0, -0.01):
        try:
            adaptive_n_paths_for_error(bad)
        except ValueError as exc:
            assert "target_standard_error must be positive" in str(exc), exc
        else:
            raise AssertionError(f"no ValueError for target {bad}")


def test_the_regime_std_floor_is_one_percent_of_the_reference_or_the_backstop():
    assert floor_regime_std(0.0) == _REGIME_STD_FLOOR_ABS
    assert floor_regime_std(0.5) == 0.5
    assert floor_regime_std(0.0, 1.0) == _REGIME_STD_FLOOR_FRACTION
    assert floor_regime_std(0.0, 1e-9) == _REGIME_STD_FLOOR_ABS
    assert _REGIME_STD_FLOOR_FRACTION == 0.01 and _REGIME_STD_FLOOR_ABS == 1e-5


def test_the_contract_refuses_a_body_with_strict_band_edges():
    def strict_bands(market_cap: float) -> float:
        """The pre-contract shortcut: `>` at every edge."""
        if market_cap > 200e9:
            return 0.92
        if market_cap > 10e9:
            return 0.82
        if market_cap > 2e9:
            return 0.70
        if market_cap > 300e6:
            return 0.55
        return 0.40

    try:
        MCAP_CONTRACT.check(strict_bands)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the strict-edge body.
        pass
    else:
        raise AssertionError("the clause accepted strict market-cap band edges")
    assert strict_bands(200e9) == 0.82
    assert get_mcap_survival_floor(200e9) == 0.92
    assert not _ensures_mcap_floor((200e9,), {}, strict_bands(200e9)), (
        "the clause accepted 0.82 for a $200B market cap"
    )
