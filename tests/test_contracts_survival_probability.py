"""R320: eighty-fifth contract -- `compute_survival_probability`, and the zero-flag
floor that made a healthy company read as distressed.

The docstring states the intent and a numeric anchor: "Unlike the binary
``compute_company_survival_flag()`` which produces sharp 0/1 transitions at threshold
crossings, this produces a smooth probability using sigmoid transforms of the distance
from each threshold. A company with current_ratio = 1.01 gets probability ~0.48
(nearly distressed) while one with 0.99 gets ~0.52 ... weights shift proportionally
rather than snapping between regimes." Measured: `1.01 -> 0.4975`, `0.99 -> 0.5025`,
exactly on the threshold `1.0 -> 0.5`.

**The defect this contract was written to catch.** `distress_signals` included the
`country_conflict_flag` / `sanctions_flag` columns on a **presence** test and
contributed `value * 3.0` — so a column of ZEROS added a signal of exactly 0.0, and the
`max()` aggregation then pinned the probability at `sigmoid(0) = 0.5`. Those columns
exist in production: `conflict_risk.inject_conflict_risk_into_cache` writes them for
every country (0 when there is no active conflict) and `main.py:1504` injects them
*before* survival mode, with the comment "Must run BEFORE survival mode (Step 5)
because country_conflict_flag and sanctions_flag are survival triggers". Measured on a
healthy company (current_ratio 3.0, D/E 0.2, fcf_yield 0.10, drawdown -2%): **0.2822**
with the four ratios alone, **0.5000** the moment a `sanctions_flag` or
`country_conflict_flag` column of zeros exists. The probability feeds
`prediction_aggregator`'s interval widening (`risk_factor = 1.0 + (1 - surv_prob) *
survival_risk_multiplier`, default multiplier 2.0), so the floor **narrowed every
interval for a healthy company by ~18%**. Fixed by the indicator rule the binary flag
already applies (`cf == 1`): a conflict/sanctions column contributes only when it is
actually 1.

Pinned here: the probability is in [0, 1] and named `survival_probability`; **no
signals at all returns 0.0** (not 0.5); an all-NaN column is skipped; **an on-threshold
company scores 0.5**; a healthy company is **unchanged by a zero flag column**; a set
flag still fires (0.9526); and a **mixed flag (0 then 1) is 0.2822 for the 0 row and
0.9526 for the 1 row** -- per ROW, not column-wide. A first version of the fix tested the
whole column (`gt(0).any()`), which still floored the 0 rows of a mixed column at 0.5;
the clause's mixed case failed and forced the per-row rule.

NOT pinned here: the geometric-mean blend, whose exact value is a modelling choice
(`0.7311` for the docstring's "multiple near-breaches" example).
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_mode import compute_survival_probability
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=2, freq="D")

_HEALTHY = {
    "current_ratio": [3.0, 3.0],
    "debt_to_equity_abs": [0.2, 0.2],
    "fcf_yield": [0.10, 0.10],
    "drawdown_252d": [-0.02, -0.02],
}


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_probability(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if result.name != "survival_probability":
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    if not bool(result.between(0.0, 1.0).all()):
        return False
    # THE RULE: a boolean trigger column of zeros carries no distress evidence, so it
    # cannot lift the probability above what the ratio terms alone produce.
    flags = [c for c in ("country_conflict_flag", "sanctions_flag") if c in df.columns]
    ratios = [c for c in df.columns if c not in flags]
    if flags and ratios and all(bool(df[c].fillna(0).eq(0).all()) for c in flags):
        bare = compute_survival_probability(df[ratios])
        if not bool((result.reset_index(drop=True) == bare.reset_index(drop=True)).all()):
            return False
    return True


_CASES = (
    (_frame(x=[1.0, 2.0]),),
    (_frame(current_ratio=[1.01, 0.99]),),
    (_frame(current_ratio=[1.0, 1.0]),),
    (_frame(current_ratio=[float("nan"), float("nan")]),),
    (_frame(**_HEALTHY),),
    (_frame(**_HEALTHY, sanctions_flag=[0, 0]),),
    (_frame(**_HEALTHY, country_conflict_flag=[0, 0]),),
    (_frame(**_HEALTHY, sanctions_flag=[1, 1]),),
    (_frame(**_HEALTHY, sanctions_flag=[0, 1]),),
    (_frame(sanctions_flag=[0, 0]),),
)

PROBABILITY_CONTRACT = Contract(
    name="compute_survival_probability",
    requires=None,
    ensures=_ensures_probability,
    cases=_CASES,
)


def test_the_probability_contract_holds():
    assert PROBABILITY_CONTRACT.check(compute_survival_probability) == len(_CASES)


def test_the_docstring_numbers_hold():
    got = compute_survival_probability(_frame(current_ratio=[1.01, 0.99]))
    assert abs(float(got.iloc[0]) - 0.4975) < 1e-4
    assert abs(float(got.iloc[1]) - 0.5025) < 1e-4


def test_a_company_exactly_on_the_threshold_scores_one_half():
    got = compute_survival_probability(_frame(current_ratio=[1.0, 1.0]))
    assert [float(v) for v in got] == [0.5, 0.5]


def test_no_usable_signal_returns_zero_not_one_half():
    got = compute_survival_probability(_frame(x=[1.0, 2.0]))
    assert list(got) == [0.0, 0.0]
    all_nan = compute_survival_probability(_frame(current_ratio=[float("nan")] * 2))
    assert list(all_nan) == [0.0, 0.0], "an all-NaN column contributed to the probability"


def test_a_healthy_company_is_not_lifted_by_a_column_of_zeros():
    """R320: the defect. A zero flag column used to pin the probability at 0.5."""
    bare = compute_survival_probability(_frame(**_HEALTHY))
    for column in ("sanctions_flag", "country_conflict_flag"):
        with_zero = compute_survival_probability(_frame(**_HEALTHY, **{column: [0, 0]}))
        assert list(with_zero) == list(bare), (
            f"a {column} column of zeros changed the probability: {list(bare)} -> {list(with_zero)}"
        )
    assert abs(float(bare.iloc[0]) - 0.2822) < 1e-3


def test_a_set_flag_still_fires_and_is_per_row():
    fired = compute_survival_probability(_frame(**_HEALTHY, sanctions_flag=[1, 1]))
    assert abs(float(fired.iloc[0]) - 0.9526) < 1e-3
    mixed = compute_survival_probability(_frame(**_HEALTHY, sanctions_flag=[0, 1]))
    assert abs(float(mixed.iloc[0]) - 0.2822) < 1e-3
    assert abs(float(mixed.iloc[1]) - 0.9526) < 1e-3


def test_only_zero_flags_returns_zero():
    """No ratio column at all: a zero flag column must not manufacture a 0.5 baseline."""
    got = compute_survival_probability(_frame(sanctions_flag=[0, 0]))
    assert list(got) == [0.0, 0.0]


def test_the_contract_refuses_a_body_that_scores_a_zero_flag_column():
    def scores_every_flag_column(df: pd.DataFrame, thresholds=None):
        """The pre-R320 body: contributes `value * 3.0` for any present flag column."""
        out = compute_survival_probability(df, thresholds)
        if any(c in df.columns for c in ("sanctions_flag", "country_conflict_flag")):
            out = out.clip(lower=0.5)
        return out

    frame = _frame(**_HEALTHY, sanctions_flag=[0, 0])
    try:
        PROBABILITY_CONTRACT.check(scores_every_flag_column)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the zero-flag body.
        pass
    else:
        raise AssertionError("the clause accepted a body that scored a zero flag column")
    # the rule stated directly
    assert not _ensures_probability((frame,), {}, scores_every_flag_column(frame)), (
        "the clause accepted a 0.5 floor from a column of zeros"
    )
