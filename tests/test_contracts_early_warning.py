"""R326: ninety-first contract -- `compute_early_warning_score`, the four trigger
proximities and the MAX aggregation that decides the boundary score.

The docstring states the purpose and the intent: "Compute continuous early warning score
(0-1) for proximity to survival triggers. The one place where continuous scoring is
useful: the boundary region. When current_ratio is 1.05, you are not in survival mode
yet, but close. This does NOT change the computational mode -- it is informational
only." Each proximity has its documented band at its site: current_ratio "0 when cr >=
2.0, 1.0 when cr <= 0.5"; debt-to-equity "0 when de <= 1.0, 1.0 when de >= 4.0";
fcf_yield "0 when fy >= 0.1, 1.0 when fy <= -0.1"; drawdown "0 when dd >= -0.15, 1.0
when dd <= -0.50".

Measured, and pinned here: the series is named `early_warning_score`, in [0, 1], and the
four bands land exactly where the comments say (`cr 2.0 -> 0.0`, `cr 0.5 -> 1.0`,
`cr 1.05 -> 0.6333`; `de 1.0 -> 0.0`, `de 4.0 -> 1.0`, `de 2.5 -> 0.5`; `fy 0.1 -> 0.0`,
`fy -0.1 -> 1.0`; `dd -0.15 -> 0.0`, `dd -0.5 -> 1.0`); **a missing column is skipped**
(no columns -> all zeros); **a NaN is filled with the HEALTHY default** (`cr NaN -> 0.0`,
not a warning); all-healthy inputs give 0.0 and all-bad give 1.0.

**The discriminating case is the AGGREGATION.** The code says "Take the maximum across
all trigger proximities". A body that **averaged** the four proximities still returns a
0-1 series of the right name and length -- and would score a company with one trigger at
its worst (`de 4.0 -> 1.0`) and one at its best (`cr 2.0 -> 0.0`) at **0.5** instead of
**1.0**, i.e. would report a company one ratio away from survival as "not close". The
clause pins the max, and a broken body that averages is refused.

NOT pinned here: the exact band endpoints as a modelling choice (they are stated in the
code comments and copied into the tests), and the `is_approaching_survival` 0.7 default.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_regime_controller import compute_early_warning_score
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=4, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_early_warning(args, _kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, pd.Series):
        return False
    if result.name != "early_warning_score":
        return False
    if len(result) != len(cache) or not result.index.equals(cache.index):
        return False
    if not bool(result.between(0.0, 1.0).all()):
        return False
    # THE RULE: the aggregation is the MAXIMUM across the present proximities, so the
    # score must equal the worst single band -- not the mean of them.
    if not any(
        c in cache.columns
        for c in ("current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d")
    ):
        return bool((result == 0.0).all())
    bands: list[pd.Series] = []
    if "current_ratio" in cache.columns:
        cr = cache["current_ratio"].fillna(2.0)
        bands.append((2.0 - cr.clip(0.5, 2.0)) / 1.5)
    if "debt_to_equity_abs" in cache.columns:
        de = cache["debt_to_equity_abs"].fillna(0.0)
        bands.append((de.clip(1.0, 4.0) - 1.0) / 3.0)
    if "fcf_yield" in cache.columns:
        fy = cache["fcf_yield"].fillna(0.1)
        bands.append((0.1 - fy.clip(-0.1, 0.1)) / 0.2)
    if "drawdown_252d" in cache.columns:
        dd = cache["drawdown_252d"].fillna(0.0)
        bands.append((-0.15 - dd.clip(-0.50, -0.15)) / 0.35)
    expected = pd.concat(bands, axis=1).max(axis=1).clip(0.0, 1.0)
    return bool(
        (result.reset_index(drop=True) - expected.reset_index(drop=True)).abs().max() < 1e-9
    )


_CASES = (
    (_frame(x=[1.0, 2.0, 3.0, 4.0]),),
    (_frame(current_ratio=[2.0] * 4),),
    (_frame(current_ratio=[0.5] * 4),),
    (_frame(current_ratio=[1.05] * 4),),
    (_frame(current_ratio=[float("nan")] * 4),),
    (_frame(debt_to_equity_abs=[1.0] * 4),),
    (_frame(debt_to_equity_abs=[4.0] * 4),),
    (_frame(debt_to_equity_abs=[2.5] * 4),),
    (_frame(fcf_yield=[0.1] * 4),),
    (_frame(fcf_yield=[-0.1] * 4),),
    (_frame(drawdown_252d=[-0.15] * 4),),
    (_frame(drawdown_252d=[-0.5] * 4),),
    (
        _frame(
            current_ratio=[2.0] * 4,
            debt_to_equity_abs=[1.0] * 4,
            fcf_yield=[0.1] * 4,
            drawdown_252d=[-0.15] * 4,
        ),
    ),
    (
        _frame(
            current_ratio=[0.5] * 4,
            debt_to_equity_abs=[4.0] * 4,
            fcf_yield=[-0.1] * 4,
            drawdown_252d=[-0.5] * 4,
        ),
    ),
    (_frame(current_ratio=[2.0] * 4, debt_to_equity_abs=[4.0] * 4),),
)

EARLY_WARNING_CONTRACT = Contract(
    name="compute_early_warning_score",
    requires=None,
    ensures=_ensures_early_warning,
    cases=_CASES,
)


def test_the_early_warning_contract_holds():
    assert EARLY_WARNING_CONTRACT.check(compute_early_warning_score) == len(_CASES)


def test_the_four_bands_land_where_the_comments_say():
    assert list(compute_early_warning_score(_frame(current_ratio=[2.0] * 4))) == [0.0] * 4
    assert list(compute_early_warning_score(_frame(current_ratio=[0.5] * 4))) == [1.0] * 4
    got = compute_early_warning_score(_frame(current_ratio=[1.05] * 4))
    assert abs(float(got.iloc[0]) - 0.6333) < 1e-3, got.iloc[0]
    assert list(compute_early_warning_score(_frame(debt_to_equity_abs=[1.0] * 4))) == [0.0] * 4
    assert list(compute_early_warning_score(_frame(debt_to_equity_abs=[4.0] * 4))) == [1.0] * 4
    assert list(compute_early_warning_score(_frame(fcf_yield=[0.1] * 4))) == [0.0] * 4
    assert list(compute_early_warning_score(_frame(fcf_yield=[-0.1] * 4))) == [1.0] * 4
    assert list(compute_early_warning_score(_frame(drawdown_252d=[-0.15] * 4))) == [0.0] * 4
    assert list(compute_early_warning_score(_frame(drawdown_252d=[-0.5] * 4))) == [1.0] * 4


def test_a_missing_column_is_skipped_and_no_columns_gives_zeros():
    got = compute_early_warning_score(_frame(x=[1.0, 2.0, 3.0, 4.0]))
    assert list(got) == [0.0] * 4
    assert got.name == "early_warning_score"


def test_a_nan_is_filled_with_the_healthy_default():
    """`fillna(2.0)` for current_ratio means a missing ratio is NOT an early warning."""
    got = compute_early_warning_score(_frame(current_ratio=[float("nan")] * 4))
    assert list(got) == [0.0] * 4, "a missing current_ratio produced a warning score"
    fy_nan = compute_early_warning_score(_frame(fcf_yield=[float("nan")] * 4))
    assert list(fy_nan) == [0.0] * 4


def test_the_aggregation_is_the_maximum_not_the_mean():
    """The discriminating rule: one trigger at its worst scores 1.0, not the average."""
    got = compute_early_warning_score(_frame(current_ratio=[2.0] * 4, debt_to_equity_abs=[4.0] * 4))
    assert list(got) == [1.0] * 4, (
        "the score is not the maximum across proximities (an average would give 0.5)"
    )


def test_all_healthy_is_zero_and_all_bad_is_one():
    healthy = compute_early_warning_score(
        _frame(
            current_ratio=[2.0] * 4,
            debt_to_equity_abs=[1.0] * 4,
            fcf_yield=[0.1] * 4,
            drawdown_252d=[-0.15] * 4,
        )
    )
    assert list(healthy) == [0.0] * 4
    bad = compute_early_warning_score(
        _frame(
            current_ratio=[0.5] * 4,
            debt_to_equity_abs=[4.0] * 4,
            fcf_yield=[-0.1] * 4,
            drawdown_252d=[-0.5] * 4,
        )
    )
    assert list(bad) == [1.0] * 4


def test_the_contract_refuses_a_body_that_averages_the_proximities():
    def averages(cache: pd.DataFrame) -> pd.Series:
        """A mean across the bands instead of the documented maximum."""
        bands = []
        if "current_ratio" in cache.columns:
            cr = cache["current_ratio"].fillna(2.0)
            bands.append((2.0 - cr.clip(0.5, 2.0)) / 1.5)
        if "debt_to_equity_abs" in cache.columns:
            de = cache["debt_to_equity_abs"].fillna(0.0)
            bands.append((de.clip(1.0, 4.0) - 1.0) / 3.0)
        if not bands:
            return pd.Series(0.0, index=cache.index, name="early_warning_score")
        out = pd.concat(bands, axis=1).mean(axis=1).clip(0.0, 1.0)
        out.name = "early_warning_score"
        return out

    frame = _frame(current_ratio=[2.0] * 4, debt_to_equity_abs=[4.0] * 4)
    try:
        EARLY_WARNING_CONTRACT.check(averages)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the averaged body.
        pass
    else:
        raise AssertionError("the clause accepted a body that averages the proximities")
    assert not _ensures_early_warning((frame,), {}, averages(frame)), (
        "the clause accepted the mean of the bands"
    )
