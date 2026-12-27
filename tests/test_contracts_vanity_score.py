"""R452: two-hundred-and-forty-fourth contract -- `analysis.vanity.
compute_vanity_score`, the vanity score v2 entry point.

The body (with the default config):

1. first runs `compute_vanity_percentage` (the legacy columns, R451);
2. the five v2 components: `vanity_rnd_mismatch`, `vanity_sga_bloat_v2`
   (`_sga_bloat_v2` with the default factor 1.0), `vanity_capital_
   misallocation`, `vanity_competitive_decay`, `vanity_sentiment_gap`;
3. the **weighted composite** with default weights rnd_mismatch 0.15,
   sga_bloat 0.25, capital_misallocation 0.30, competitive_decay 0.15,
   sentiment_gap 0.15: `composite = sum(vals.fillna(0) * w) / sum(w for
   present components)` (re-normalised by the actual weight used), inf -> NaN,
   `_normalize_score`, and **NaN where no v2 component is present** (`any_v2`);
4. `vanity_score_21d` = the rolling mean of `vanity_score` (window 21,
   min_periods 10); `vanity_trend` via `_compute_trend`;
   `vanity_label` via `_assign_label` on the score (None -> "Unknown").

Measured and pinned (30 daily rows, constant inputs: exec 100 / net 1000 /
revenue 1000, rd 50, sga 200, op margin 0.15, survival flag 0):

* the v2 columns exist; `vanity_score` is **0.0** on every row (all present
  components are 0.0), `vanity_score_21d` 0.0, `vanity_trend` **"stable"**,
  `vanity_label` **"Disciplined"**;
* an empty frame -> 0 rows with the legacy columns present (the v2 columns are
  attached only when rows exist);
* a frame missing every input -> `vanity_score` all NaN and `vanity_label`
  **"Unknown"**.

**Discriminating cases:** the weighted composite denominator (a body that does
not re-normalise by the present weight differs when a component is missing), the
any-component NaN guard, the label ladder, and the trend.

NOT pinned here: the v2 component helpers (`_rnd_growth_mismatch`,
`_capital_misallocation`, `_competitive_decay`, `_sentiment_reality_gap`) and
the config-driven weights.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import compute_vanity_score
from operator1.contracts import Contract, ContractViolation

_N = 30
_IDX = pd.date_range("2024-01-01", periods=_N, freq="D")
_DF = pd.DataFrame(
    {
        "exec_compensation": np.full(_N, 100.0),
        "net_income": np.full(_N, 1000.0),
        "revenue": np.full(_N, 1000.0),
        "rd_expenses": np.full(_N, 50.0),
        "sga_expenses": np.full(_N, 200.0),
        "operating_margin": np.full(_N, 0.15),
        "company_survival_mode_flag": np.zeros(_N),
    },
    index=_IDX,
)
_MISSING = pd.DataFrame({"x": [1.0, 2.0]})
_EMPTY = pd.DataFrame()
# sga_bloat_v2 = 100 with the other components missing -> the composite is
# re-normalised by the present weight (0.25 + 0.15 -> 62.5 on row 0).
_SGA_ONLY = pd.DataFrame(
    {
        "rd_expenses": [10.0, 10.0, 10.0],
        "revenue": [100.0, 100.0, 100.0],
        "net_income": [50.0, 50.0, 50.0],
        "sga_expenses": [90.0, 90.0, 90.0],
        "operating_margin": [0.05, 0.05, 0.05],
        "industry_median_sga_ratio": [0.2, 0.2, 0.2],
    }
)

_V2_COLS = [
    "vanity_rnd_mismatch",
    "vanity_sga_bloat_v2",
    "vanity_capital_misallocation",
    "vanity_competitive_decay",
    "vanity_sentiment_gap",
    "vanity_score",
    "vanity_score_21d",
    "vanity_trend",
    "vanity_label",
]


def _matches(result: pd.DataFrame, key: str) -> bool:
    if key == "empty":
        return len(result) == 0 and "vanity_percentage" in result.columns
    if key == "sga_only":
        return result["vanity_score"].iloc[0] == 62.5
    if key == "missing":
        return result["vanity_score"].isna().all() and list(result["vanity_label"]) == [
            "Unknown",
            "Unknown",
        ]
    # the populated frame: score 0.0 everywhere, Disciplined, stable
    if not all(c in result.columns for c in _V2_COLS):
        return False
    score = result["vanity_score"]
    if score.isna().any() or not all(abs(float(x)) < 1e-9 for x in score):
        return False
    # the 21-day rolling mean has a 10-period warm-up: the first 9 rows are NaN,
    # the rest 0.0.
    s21 = result["vanity_score_21d"]
    if not s21.iloc[:9].isna().all():
        return False
    if not all(abs(float(x)) < 1e-9 for x in s21.iloc[9:]):
        return False
    if set(result["vanity_trend"]) != {"stable"}:
        return False
    return set(result["vanity_label"]) == {"Disciplined"}


_CASES = ((_DF,), (_MISSING,), (_EMPTY,), (_SGA_ONLY,))
_LABELS = {
    id(_DF): "populated",
    id(_MISSING): "missing",
    id(_EMPTY): "empty",
    id(_SGA_ONLY): "sga_only",
}

VANITY2_CONTRACT = Contract(
    name="compute_vanity_score",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, _LABELS[id(args[0])]),
    cases=_CASES,
)


def test_the_vanity_score_contract_holds():
    assert VANITY2_CONTRACT.check(compute_vanity_score) == len(_CASES)


def test_the_v2_columns_exist_and_score_zero():
    r = compute_vanity_score(_DF)
    assert all(c in r.columns for c in _V2_COLS)
    assert all(abs(float(x)) < 1e-9 for x in r["vanity_score"])
    s21 = r["vanity_score_21d"]
    assert s21.iloc[:9].isna().all()
    assert all(abs(float(x)) < 1e-9 for x in s21.iloc[9:])
    assert set(r["vanity_trend"]) == {"stable"}
    assert set(r["vanity_label"]) == {"Disciplined"}


def test_the_missing_inputs_are_unknown():
    r = compute_vanity_score(_MISSING)
    assert r["vanity_score"].isna().all()
    assert list(r["vanity_label"]) == ["Unknown", "Unknown"]


def test_the_empty_frame():
    r = compute_vanity_score(_EMPTY)
    assert len(r) == 0
    assert "vanity_percentage" in r.columns


def test_the_input_frame_is_not_mutated():
    before = list(_DF.columns)
    compute_vanity_score(_DF)
    assert list(_DF.columns) == before


def test_the_contract_refuses_the_no_renormalise_mutation():
    def no_renorm(df: pd.DataFrame, config=None):
        """Bad: divides by the FULL weight sum (1.0) instead of the weight of
        the present components -- a frame with a single 100-scoring component
        and the rest missing scores lower than it should."""
        from operator1.analysis.vanity import (
            _assign_label,
            _capital_misallocation,
            _competitive_decay,
            _compute_trend,
            _normalize_score,
            _rnd_growth_mismatch,
            _sentiment_reality_gap,
            _sga_bloat_v2,
        )

        result = df.copy()
        weights = {
            "rnd_mismatch": 0.15,
            "sga_bloat": 0.25,
            "capital_misallocation": 0.30,
            "competitive_decay": 0.15,
            "sentiment_gap": 0.15,
        }
        labels = [
            (20.0, "Disciplined"),
            (40.0, "Moderate"),
            (70.0, "Wasteful"),
            (100.0, "Reckless"),
        ]
        result["vanity_rnd_mismatch"] = _rnd_growth_mismatch(result)
        result["vanity_sga_bloat_v2"] = _sga_bloat_v2(result)
        result["vanity_capital_misallocation"] = _capital_misallocation(result)
        result["vanity_competitive_decay"] = _competitive_decay(result)
        result["vanity_sentiment_gap"] = _sentiment_reality_gap(result)
        v2 = {
            "vanity_rnd_mismatch": weights["rnd_mismatch"],
            "vanity_sga_bloat_v2": weights["sga_bloat"],
            "vanity_capital_misallocation": weights["capital_misallocation"],
            "vanity_competitive_decay": weights["competitive_decay"],
            "vanity_sentiment_gap": weights["sentiment_gap"],
        }
        composite = pd.Series(0.0, index=result.index)
        any_v2 = pd.Series(False, index=result.index)
        for col, w in v2.items():
            vals = result[col]
            any_v2 = any_v2 | vals.notna()
            composite = composite + (vals.fillna(0) * w)
        composite = composite / 1.0  # MUTATION: full weight sum, no re-normalisation
        composite = _normalize_score(composite)
        result["vanity_score"] = composite.where(any_v2, other=np.nan)
        result["vanity_score_21d"] = (
            result["vanity_score"].rolling(window=21, min_periods=10).mean()
        )
        result["vanity_trend"] = _compute_trend(result["vanity_score"], 21, 63)
        result["vanity_label"] = result["vanity_score"].apply(lambda s: _assign_label(s, labels))
        return result

    # The all-NaN frame is NaN under both bodies; the discriminating frame is one
    # where a single component is present and non-zero.
    frame = pd.DataFrame(
        {
            "rd_expenses": [10.0, 10.0, 10.0],
            "revenue": [100.0, 100.0, 100.0],
            "net_income": [50.0, 50.0, 50.0],
            "sga_expenses": [90.0, 90.0, 90.0],
            "operating_margin": [0.05, 0.05, 0.05],
            "industry_median_sga_ratio": [0.2, 0.2, 0.2],
        }
    )
    got = no_renorm(frame)
    real = compute_vanity_score(frame)
    # sga_bloat_v2 = 100 with the other components missing: the real body
    # re-normalises by the present weight (0.25+0.15 -> 62.5), the mutant
    # divides by the full 1.0 weight sum.
    assert real["vanity_score"].iloc[0] == 62.5
    assert not got["vanity_score"].equals(real["vanity_score"])
    try:
        VANITY2_CONTRACT.check(no_renorm)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that skips the re-normalisation.
        pass
    else:
        raise AssertionError("the clause accepted a body without re-normalisation")


def test_the_contract_refuses_the_wrong_label_mutation():
    def wrong_label(df: pd.DataFrame, config=None):
        """Bad: labels every scored row 'Reckless'."""
        r = compute_vanity_score(df)
        r["vanity_label"] = r["vanity_label"].apply(
            lambda s: "Reckless" if s != "Unknown" else "Unknown"
        )
        return r

    got = wrong_label(_DF)
    assert set(got["vanity_label"]) == {"Reckless"}
    try:
        VANITY2_CONTRACT.check(wrong_label)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong label ladder.
        pass
    else:
        raise AssertionError("the clause accepted a wrong label ladder")
