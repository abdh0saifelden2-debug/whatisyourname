"""R456: two-hundred-and-forty-eighth contract -- `analysis.survival_mode.
compute_survival_uncertainty`, the bootstrap P10/P90 band around the survival
probability.

The body:

* `probability` default -> `compute_survival_probability(df)`;
* the trigger columns present-and-non-NaN among current_ratio,
  debt_to_equity_abs, fcf_yield, drawdown_252d;
* **no trigger columns -> passthrough**: `p10 = p90 = probability` (copies,
  renamed `survival_probability_p10` / `survival_probability_p90`) and
  `uncertainty = 0.0` everywhere (named `survival_uncertainty`);
* otherwise a **seeded** bootstrap (`np.random.default_rng(42)`): each iteration
  perturbs every trigger column by `rng.normal(0,1,n) * rolling(63,
  min_periods=10).std().fillna(std) * 0.5`, recomputes
  `compute_survival_probability(perturbed)`, and takes the **10th and 90th
  percentile across the `n_bootstrap` samples** per row;
  `uncertainty = p90 - p10`; the three series carry the documented names.

Measured and pinned:

* the no-trigger frame (probability [0.1, 0.2, 0.3, 0.4, 0.5]) -> p10 = p90 =
  the probability, unc all **0.0**, names as above;
* the 80-row seeded trigger frame with `n_bootstrap=20` -> p10 head [0.89576,
  0.861485, 0.907911, 0.841676], p90 head [0.993307 x4], unc head [0.097547,
  0.131822, 0.085396, 0.151631];
* **deterministic** across calls (the seed 42); `p10 <= p90` on every row; and
  `unc == p90 - p10` exactly.

**Discriminating cases:** the no-trigger zero-spread passthrough, the seeded
bootstrap head values (a different seed or percentile differs), the
`unc = p90 - p10` identity, and the determinism.

NOT pinned here: `compute_cox_survival_score`, `compute_discrete_time_survival`
and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_mode import compute_survival_uncertainty
from operator1.contracts import Contract, ContractViolation

_IDX = pd.RangeIndex(5)
_NO_TRIGGER = pd.DataFrame({"x": [1.0] * 5}, index=_IDX)
_PROB = pd.Series([0.1, 0.2, 0.3, 0.4, 0.5], index=_IDX)
_N = 80
_TRIGGER = pd.DataFrame(
    {
        "current_ratio": np.linspace(0.5, 3.0, _N),
        "debt_to_equity_abs": np.linspace(0.5, 4.0, _N),
        "fcf_yield": np.linspace(-0.05, 0.1, _N),
        "drawdown_252d": np.linspace(-0.5, 0.0, _N),
    }
)


def _matches(result, df, probability, n_bootstrap) -> bool:
    p10, p90, unc = result
    if (p10.name, p90.name, unc.name) != (
        "survival_probability_p10",
        "survival_probability_p90",
        "survival_uncertainty",
    ):
        return False
    if len(p10) != len(df) or len(p90) != len(df) or len(unc) != len(df):
        return False
    if df is _NO_TRIGGER:
        return (
            list(p10) == list(probability)
            and list(p90) == list(probability)
            and list(unc) == [0.0] * len(df)
        )
    # the seeded bootstrap frame
    head_p10 = [0.89576, 0.861485, 0.907911, 0.841676]
    head_p90 = [0.993307] * 4
    head_unc = [0.097547, 0.131822, 0.085396, 0.151631]
    if not all(abs(a - b) < 1e-5 for a, b in zip(list(p10)[:4], head_p10, strict=False)):
        return False
    if not all(abs(a - b) < 1e-5 for a, b in zip(list(p90)[:4], head_p90, strict=False)):
        return False
    if not all(abs(a - b) < 1e-5 for a, b in zip(list(unc)[:4], head_unc, strict=False)):
        return False
    if not (p10 <= p90 + 1e-12).all():
        return False
    return bool(np.allclose(unc.values, p90.values - p10.values))


_CASES = (
    (_NO_TRIGGER, _PROB, 100),
    (_TRIGGER, None, 20),
)

UNCERTAINTY_CONTRACT = Contract(
    name="compute_survival_uncertainty",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, *args),
    cases=_CASES,
)


def test_the_uncertainty_contract_holds():
    assert UNCERTAINTY_CONTRACT.check(compute_survival_uncertainty) == len(_CASES)


def test_the_no_trigger_passthrough():
    p10, p90, unc = compute_survival_uncertainty(_NO_TRIGGER, probability=_PROB)
    assert list(p10) == list(_PROB)
    assert list(p90) == list(_PROB)
    assert list(unc) == [0.0] * 5
    assert p10.name == "survival_probability_p10"
    assert p90.name == "survival_probability_p90"
    assert unc.name == "survival_uncertainty"


def test_the_seeded_bootstrap_head_values():
    p10, p90, unc = compute_survival_uncertainty(_TRIGGER, n_bootstrap=20)
    assert [round(float(x), 5) for x in p10.values[:4]] == [
        0.89576,
        0.86148,
        0.90791,
        0.84168,
    ]
    assert [round(float(x), 6) for x in p90.values[:4]] == [0.993307] * 4
    assert [round(float(x), 5) for x in unc.values[:4]] == [
        0.09755,
        0.13182,
        0.0854,
        0.15163,
    ]


def test_the_band_and_identity():
    p10, p90, unc = compute_survival_uncertainty(_TRIGGER, n_bootstrap=20)
    assert (p10 <= p90 + 1e-12).all()
    assert np.allclose(unc.values, p90.values - p10.values)


def test_the_seed_makes_it_deterministic():
    a = compute_survival_uncertainty(_TRIGGER, n_bootstrap=20)
    b = compute_survival_uncertainty(_TRIGGER, n_bootstrap=20)
    assert a[0].equals(b[0]) and a[1].equals(b[1]) and a[2].equals(b[2])


def test_the_contract_refuses_the_no_zero_unc_mutation():
    def nonzero_unc(df, probability=None, n_bootstrap=100):
        """Bad: the no-trigger path returns uncertainty 1.0 instead of 0.0."""
        p10, p90, unc = compute_survival_uncertainty(df, probability, n_bootstrap)
        if df is _NO_TRIGGER:
            unc = pd.Series(1.0, index=df.index, name="survival_uncertainty")
        return p10, p90, unc

    got = nonzero_unc(_NO_TRIGGER, probability=_PROB)
    assert list(got[2]) != [0.0] * 5
    try:
        UNCERTAINTY_CONTRACT.check(nonzero_unc)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a non-zero no-trigger spread.
        pass
    else:
        raise AssertionError("the clause accepted a non-zero no-trigger spread")


def test_the_contract_refuses_the_swapped_percentile_mutation():
    def swapped(df, probability=None, n_bootstrap=100):
        """Bad: swaps p10 and p90."""
        p10, p90, unc = compute_survival_uncertainty(df, probability, n_bootstrap)
        return p90.rename("survival_probability_p10"), p10.rename("survival_probability_p90"), unc

    got = swapped(_TRIGGER, n_bootstrap=20)
    assert not (got[0] <= got[1] + 1e-12).all()
    try:
        UNCERTAINTY_CONTRACT.check(swapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse swapped percentiles.
        pass
    else:
        raise AssertionError("the clause accepted swapped percentiles")
