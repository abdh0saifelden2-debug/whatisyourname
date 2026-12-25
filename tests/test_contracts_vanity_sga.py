"""R341: hundred-and-sixth contract -- `vanity._sga_bloat_v2`, the peer-relative SGA
component, its `sga_bloat_factor` parameter and the margin-decline amplifier.

The docstring states the score logic: "Compute company SGA-to-revenue ratio. Compare
against industry median (if available) or use absolute thresholds. Penalize further if
operating margin is declining while SGA is elevated. Returns 0-100 score; NaN where
inputs missing." The inline comment states what the `sga_bloat_factor` parameter means
(ledger R112): "the 'multiplier above the industry median' ... factor 1.0 == today's
behaviour, 1.2 requires the company to be 20% above the median before any bloat is
scored."

Measured and pinned:

* **with no industry median the absolute threshold is 30%** -- SGA at 20% scores **0.0**,
  at 40% scores **10.0** (`(0.40 - 0.30) * 100`);
* **with an industry median the ratio is relative**: SGA 40% against a 20% median scores
  **100.0** (`0.40/0.20 - 1 = 1.0`, clipped to 100);
* **`sga_bloat_factor` raises the bar**: the same 40%-vs-20% case scores **66.67** at
  factor 1.2 (`0.40/(0.20*1.2) - 1 = 0.667`);
* the **margin-decline amplifier** adds `(-delta) * 200` where delta is the 21-day change:
  a 0.30 -> 0.10 decline adds **40** points (10 -> 50), a flat or improving margin adds
  nothing (10);
* **missing inputs are NaN, not 0** (no columns, zero revenue) and the score is bounded
  in [0, 100].

**The discriminating case is the `sga_bloat_factor`.** A body that ignored the parameter
still returns a 0-100 series and would score **100.0 instead of 66.67** at factor 1.2 --
the R112 defect: a documented multiplier that never reached the score. The clause pins
the factor's effect.

NOT pinned here: the other three v2 components and the legacy three, and the composite
weights (pinned by the vanity contract).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _sga_bloat_v2
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=60, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_sga(args, _kwargs, result) -> bool:
    df = args[0]
    factor = args[1] if len(args) > 1 else 1.0
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    finite = result.dropna()
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    sga = df.get("sga_expenses")
    revenue = df.get("revenue")
    if sga is None or revenue is None:
        return bool(result.isna().all())
    inputs_ok = sga.notna() & revenue.notna() & (revenue.abs() > 1e-9)
    if bool((result[~inputs_ok].notna()).any()):
        return False
    # THE RULE: with an industry median the benchmark is SCALED by the factor
    industry = df.get("industry_median_sga_ratio")
    if industry is not None and industry.notna().any():
        ratio = (sga / revenue).replace([np.inf, -np.inf], np.nan)
        excess = (ratio / (industry * max(factor, 1e-12)).clip(lower=1e-12) - 1.0).clip(lower=0)
        if not bool(excess.notna().any()):
            return True
        base = excess * 100.0
        # the margin-decline amplifier: `(-delta) * 200`, NaN treated as 0
        if "operating_margin" in df.columns:
            margin = df["operating_margin"]
            delta = margin - margin.shift(21)
            penalty = ((-delta).clip(lower=0) * 200.0).fillna(0)
        else:
            penalty = 0.0
        clipped = (base + penalty).clip(0.0, 100.0)
        both = clipped.notna() & inputs_ok
        if not bool(both.any()):
            return True
        return bool((result[both] - clipped[both]).abs().max() < 1e-9)
    return True


_SGA_CASES = (
    (_frame(sga_expenses=[20.0] * 60, revenue=[100.0] * 60, operating_margin=[0.2] * 60),),
    (_frame(sga_expenses=[40.0] * 60, revenue=[100.0] * 60, operating_margin=[0.2] * 60),),
    (
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.2] * 60,
            industry_median_sga_ratio=[0.20] * 60,
        ),
    ),
    (
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.2] * 60,
            industry_median_sga_ratio=[0.20] * 60,
        ),
        1.2,
    ),
    (
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.30] * 39 + [0.10] * 21,
        ),
    ),
    (_frame(x=[1.0] * 60),),
    (_frame(sga_expenses=[1.0] * 60, revenue=[0.0] * 60),),
)

SGA_CONTRACT = Contract(name="_sga_bloat_v2", requires=None, ensures=_ensures_sga, cases=_SGA_CASES)


def test_the_sga_contract_holds():
    assert SGA_CONTRACT.check(_sga_bloat_v2) == len(_SGA_CASES)


def test_the_absolute_threshold_applies_without_an_industry_median():
    low = _sga_bloat_v2(_frame(sga_expenses=[20.0] * 60, revenue=[100.0] * 60))
    assert float(low.iloc[-1]) == 0.0, "SGA below the 30% absolute threshold scored"
    high = _sga_bloat_v2(_frame(sga_expenses=[40.0] * 60, revenue=[100.0] * 60))
    assert abs(float(high.iloc[-1]) - 10.0) < 1e-9, high.iloc[-1]


def test_the_industry_median_makes_the_score_relative():
    frame = _frame(
        sga_expenses=[40.0] * 60,
        revenue=[100.0] * 60,
        operating_margin=[0.2] * 60,
        industry_median_sga_ratio=[0.20] * 60,
    )
    got = _sga_bloat_v2(frame)
    assert abs(float(got.iloc[-1]) - 100.0) < 1e-9, got.iloc[-1]


def test_the_bloat_factor_scales_the_benchmark():
    """R112: the documented multiplier must reach the score."""
    frame = _frame(
        sga_expenses=[40.0] * 60,
        revenue=[100.0] * 60,
        operating_margin=[0.2] * 60,
        industry_median_sga_ratio=[0.20] * 60,
    )
    at_one = _sga_bloat_v2(frame, sga_bloat_factor=1.0)
    at_one_two = _sga_bloat_v2(frame, sga_bloat_factor=1.2)
    assert abs(float(at_one.iloc[-1]) - 100.0) < 1e-9
    assert abs(float(at_one_two.iloc[-1]) - 66.67) < 0.01, at_one_two.iloc[-1]
    assert float(at_one_two.iloc[-1]) < float(at_one.iloc[-1])


def test_the_margin_decline_amplifier_adds_forty_points():
    declining = _sga_bloat_v2(
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.30] * 39 + [0.10] * 21,
        )
    )
    assert abs(float(declining.iloc[-1]) - 50.0) < 1e-9, declining.iloc[-1]
    flat = _sga_bloat_v2(
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.10] * 60,
        )
    )
    assert abs(float(flat.iloc[-1]) - 10.0) < 1e-9
    improving = _sga_bloat_v2(
        _frame(
            sga_expenses=[40.0] * 60,
            revenue=[100.0] * 60,
            operating_margin=[0.10] * 39 + [0.30] * 21,
        )
    )
    assert abs(float(improving.iloc[-1]) - 10.0) < 1e-9


def test_missing_inputs_are_nan():
    assert _sga_bloat_v2(_frame(x=[1.0] * 60)).isna().all()
    assert _sga_bloat_v2(_frame(sga_expenses=[1.0] * 60, revenue=[0.0] * 60)).isna().all()


def test_the_contract_refuses_a_body_that_ignores_the_bloat_factor():
    def ignores_factor(df: pd.DataFrame, sga_bloat_factor: float = 1.0) -> pd.Series:
        """The pre-R112 body: the factor is accepted and never used."""
        return _sga_bloat_v2(df, sga_bloat_factor=1.0)

    frame = _frame(
        sga_expenses=[40.0] * 60,
        revenue=[100.0] * 60,
        operating_margin=[0.2] * 60,
        industry_median_sga_ratio=[0.20] * 60,
    )
    try:
        SGA_CONTRACT.check(ignores_factor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the factor-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores sga_bloat_factor")
    assert not _ensures_sga((frame, 1.2), {}, ignores_factor(frame, 1.2)), (
        "the clause accepted an unscaled benchmark at factor 1.2"
    )
