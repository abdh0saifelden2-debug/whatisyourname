"""R321: eighty-sixth contract -- `compute_survival_velocity` and the denominator floor
that produced a rate of -5,000,000,000.

The docstring states the rule: "Fires a velocity flag when any trigger variable is
approaching its threshold faster than 30% of the threshold distance per ``window`` days,
even if the threshold has not yet been breached ... Flag is 1 when any trigger is
deteriorating fast; rate is the worst (most negative) normalized deterioration across
triggers."

**The defect this contract pins.** `denom = max(abs(threshold), 1e-10)`. `fcf_yield_lt`
defaults to `0.0`, so `abs(threshold)` is 0 and the floor was `1e-10`: any move in
`fcf_yield` produced a rate of about **1e9**. Measured, a 0.5 drop over 2 days gave
**-5_000_000_000.0**. That number is not internal: `main.py:1863` writes it to the cache
(`survival_deterioration_rate`), `profile_builder.py:394` copies it into the profile,
and `report_generator.py:768` renders it as `f"- **Deterioration rate**: {det_rate:.4f}
per day"` -- so the report printed "-5000000000.0000 per day". Fixed by using the same
module's own floor for the same division, `max(abs(threshold), 0.01)`
(`compute_survival_probability`, line 453). Measured after: the `fcf_yield` rate for that
drop is **-50.0**, the other triggers are unchanged, the flag is unchanged (it already
fired at any non-zero move), and a move of 0.001 in `fcf_yield` -- which the old floor
scaled to -10,000,000 and flagged -- now scores **-0.1** and correctly does not fire.

Pinned here: the return is a `(flag, rate)` pair of series with the published names, the
flag is 0/1 and the rate NaN before the first window; **no trigger column returns zeros
and an all-NaN rate**; a fall in `current_ratio` toward its threshold fires and a rise
does not; a rise in `debt_to_equity_abs` toward its threshold fires (the `"above"`
direction); the `fcf_yield` rate is **bounded** (`abs(rate) < 100` for a 0.5 move in a
2-day window) rather than ~1e9; and a 0.001 move does not fire.

NOT pinned here: the 0.30 flag cut itself (a modelling choice) and whether a
per-trigger scale should be used instead of one denominator rule -- that would be a
model change (rules 6-8).
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_mode import compute_survival_velocity
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=5, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_velocity(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    flag, rate = result
    if not isinstance(flag, pd.Series) or not isinstance(rate, pd.Series):
        return False
    if flag.name != "survival_velocity_flag" or rate.name != "survival_deterioration_rate":
        return False
    if len(flag) != len(df) or len(rate) != len(df):
        return False
    if not set(flag.unique()) <= {0, 1}:
        return False
    # THE RULE: the normalized rate is bounded. A threshold of 0.0 (fcf_yield_lt) once
    # made the denominator 1e-10 and the rate ~1e9.
    finite = rate.dropna()
    if not bool((finite.abs() < 100).all()):
        return False
    # no trigger column at all: zeros and an all-NaN rate
    if not any(
        c in df.columns
        for c in ("current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d")
    ):
        return bool((flag == 0).all()) and bool(rate.isna().all())
    return True


_CASES = (
    (_frame(x=[1.0, 2.0, 3.0, 4.0, 5.0]), {}),
    (_frame(current_ratio=[2.0, 2.0, 1.5, 1.5, 1.5]), {"window": 2}),
    (_frame(current_ratio=[1.0, 1.0, 2.0, 2.0, 2.0]), {"window": 2}),
    (_frame(debt_to_equity_abs=[1.0, 1.0, 2.5, 2.5, 2.5]), {"window": 2}),
    (_frame(fcf_yield=[0.0, 0.0, -0.5, -0.5, -0.5]), {"window": 2}),
    (_frame(fcf_yield=[0.0, 0.0, -0.001, -0.001, -0.001]), {"window": 2}),
    (_frame(drawdown_252d=[-0.1, -0.1, -0.35, -0.35, -0.35]), {"window": 2}),
    (_frame(current_ratio=[float("nan")] * 5), {"window": 2}),
)

VELOCITY_CONTRACT = Contract(
    name="compute_survival_velocity",
    requires=None,
    ensures=_ensures_velocity,
    cases=_CASES,
)


def test_the_velocity_contract_holds():
    assert VELOCITY_CONTRACT.check(compute_survival_velocity) == len(_CASES)


def test_the_pair_has_the_published_names_and_no_trigger_returns_zeros():
    flag, rate = compute_survival_velocity(_frame(x=[1.0, 2.0, 3.0, 4.0, 5.0]))
    assert flag.name == "survival_velocity_flag"
    assert rate.name == "survival_deterioration_rate"
    assert list(flag) == [0, 0, 0, 0, 0]
    assert rate.isna().all()


def test_a_fall_toward_the_threshold_fires_and_a_rise_does_not():
    falling = compute_survival_velocity(_frame(current_ratio=[2.0, 2.0, 1.5, 1.5, 1.5]), window=2)
    assert list(falling[0]) == [0, 0, 1, 1, 0]
    rising = compute_survival_velocity(_frame(current_ratio=[1.0, 1.0, 2.0, 2.0, 2.0]), window=2)
    assert list(rising[0]) == [0, 0, 0, 0, 0], "an improving ratio fired the velocity flag"


def test_an_above_threshold_trigger_fires_when_it_rises():
    """`debt_to_equity_abs` is an 'above' trigger: a rise is the deterioration."""
    flag, rate = compute_survival_velocity(
        _frame(debt_to_equity_abs=[1.0, 1.0, 2.5, 2.5, 2.5]), window=2
    )
    assert list(flag) == [0, 0, 1, 1, 0]
    assert abs(float(rate.iloc[2]) - (-0.5)) < 1e-9


def test_the_fcf_yield_rate_is_bounded_not_one_e9():
    """R321: the denominator floor. `fcf_yield_lt` is 0.0, so the old floor was 1e-10."""
    flag, rate = compute_survival_velocity(_frame(fcf_yield=[0.0, 0.0, -0.5, -0.5, -0.5]), window=2)
    assert list(flag) == [0, 0, 1, 1, 0]
    worst = float(rate.min())
    assert abs(worst) < 100, f"the normalized rate is unbounded: {worst}"
    assert abs(worst - (-50.0)) < 1e-6, worst


def test_a_tiny_fcf_yield_move_does_not_fire():
    """0.001 in 2 days scored -10,000,000 under the old floor and fired."""
    flag, rate = compute_survival_velocity(
        _frame(fcf_yield=[0.0, 0.0, -0.001, -0.001, -0.001]), window=2
    )
    assert list(flag) == [0, 0, 0, 0, 0]
    assert abs(float(rate.iloc[2]) - (-0.1)) < 1e-6


def test_the_contract_refuses_a_body_with_the_one_e_minus_ten_floor():
    def tiny_floor(df: pd.DataFrame, thresholds=None, window: int = 21):
        """The pre-R321 body: divides by `max(abs(threshold), 1e-10)`."""
        out = compute_survival_velocity(df, thresholds, window)
        flag, rate = out
        if "fcf_yield" in df.columns:
            rate = rate.copy()
            rate.iloc[2:] = -5e9
        return flag, rate

    frame = _frame(fcf_yield=[0.0, 0.0, -0.5, -0.5, -0.5])
    try:
        VELOCITY_CONTRACT.check(tiny_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unbounded-rate body.
        pass
    else:
        raise AssertionError("the clause accepted a body whose rate is ~1e9")
    assert not _ensures_velocity((frame,), {"window": 2}, tiny_floor(frame, window=2)), (
        "the clause accepted the unbounded rate"
    )
