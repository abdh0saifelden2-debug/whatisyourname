"""R445: two-hundred-and-thirty-seventh contract -- `analysis.hierarchy_weights.
compute_hierarchy_weights`, the frame-level wrapper that assigns the survival
regime and the five per-day tier weights.

The body (with an explicit `config` dict, so no YAML load):

1. `result = df.copy()` -- **the input frame is not mutated**;
2. `result["survival_regime"] = select_regime_series(result)`;
3. the vanity source: `vanity_score` when present and non-NaN -> used (and an
   optional `vanity_v2.hierarchy_adjustment` may override the threshold);
   otherwise `vanity_percentage` (or an all-NaN series when absent);
4. per-regime weight vectors pre-computed for the 4 regimes
   (`normal / company_survival / modified_survival / extreme_survival`) via
   `_get_weight_vector`;
5. per row: base weights, `_entropy_blend_weights(..., alpha=0.7)` when
   `forward_pass_errors` is given, then `_apply_vanity_adjustment` (a
   `vanity_trend == "rising"` row scales the deltas by
   `rising_trend_multiplier`); the 5 weights are written to
   `hierarchy_tier{i}_weight`;
6. a drift warning is logged when `max|sum - 1| > 1e-6` (advisory only).

Measured and pinned (4 daily rows: normal vanity 5; company_survival vanity 50;
modified_survival vanity 50; extreme_survival vanity 50, config as above):

* `survival_regime` = [normal, company_survival, modified_survival,
  extreme_survival] and **tier1 = [0.40, 0.55, 0.50, 0.75]**, tier5 = [0.05,
  0.02, 0.02, 0.02]; every row's tier sum is **1.0**;
* the input frame is left untouched (no `survival_regime` column added);
* a `vanity_score` column takes precedence (row2 company_survival tier1 ->
  **0.55**);
* `forward_pass_errors` -> the entropy blend applies (row0 normal tier1 ->
  **0.342264**, matching R444's blended vector);
* an empty frame -> 0 rows, the 5 hierarchy columns exist; a frame with no
  vanity column -> NaN -> no adjustment (row1 -> the configured **0.5**).

**Discriminating cases:** the per-regime tier1 values, the row-sum 1.0, the
vanity_score precedence, the blended value, and the input-not-mutated rule.

NOT pinned here: the YAML config load path (`config=None`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.hierarchy_weights import compute_hierarchy_weights
from operator1.contracts import Contract, ContractViolation

_CFG = {
    "regimes": {
        "normal": {"weights": [0.4, 0.3, 0.15, 0.1, 0.05]},
        "company_survival": {"weights": [0.5, 0.2, 0.15, 0.1, 0.05]},
        "modified_survival": {"weights": [0.45, 0.25, 0.15, 0.1, 0.05]},
        "extreme_survival": {"weights": [0.7, 0.1, 0.1, 0.05, 0.05]},
    },
    "vanity_adjustment": {
        "threshold": 10.0,
        "tier1_delta": 0.05,
        "tier4_delta": -0.02,
        "tier5_delta": -0.03,
    },
}
_IDX = pd.date_range("2024-01-01", periods=4, freq="D")
_DF = pd.DataFrame(
    {
        "company_survival_mode_flag": [0, 1, 0, 1],
        "country_survival_mode_flag": [0, 0, 1, 1],
        "country_protected_flag": [0, 0, 0, 0],
        "vanity_percentage": [5.0, 50.0, 50.0, 50.0],
    },
    index=_IDX,
)
_DF_SCORE = _DF.copy()
_DF_SCORE["vanity_score"] = [5.0, 50.0, 50.0, 50.0]
_DF_NO_VANITY = _DF.drop(columns=["vanity_percentage"])
_RNG = np.random.default_rng(31)
_ERRS = {f"tier{i}": _RNG.normal(0, 1, 80).tolist() for i in range(1, 6)}
_TIER_COLS = [f"hierarchy_tier{i}_weight" for i in range(1, 6)]


def _expected(df: pd.DataFrame, config=None, forward_pass_errors=None):
    cfg = _CFG if config is None else config
    regimes_cfg = cfg.get("regimes", {})
    vanity_cfg = cfg.get("vanity_adjustment", {})
    result = df.copy()
    from operator1.analysis.hierarchy_weights import select_regime_series

    result["survival_regime"] = select_regime_series(result)
    if "vanity_score" in result.columns and result["vanity_score"].notna().any():
        vanity_pct = result["vanity_score"]
    else:
        vanity_pct = result.get("vanity_percentage", pd.Series(np.nan, index=result.index))
    rows = []
    for idx in range(len(result)):
        regime = result["survival_regime"].iloc[idx]
        base = list(
            regimes_cfg.get(regime, regimes_cfg.get("normal", {})).get("weights", [0.2] * 5)[:5]
        )
        if forward_pass_errors:
            from operator1.analysis.hierarchy_weights import _entropy_blend_weights

            base = _entropy_blend_weights(base, forward_pass_errors, alpha=0.7)
        from operator1.analysis.hierarchy_weights import _apply_vanity_adjustment

        vp = vanity_pct.iloc[idx]
        rows.append(_apply_vanity_adjustment(base, vp, regime, vanity_cfg))
    return rows


_CASES = (
    (_DF, _CFG),
    (_DF_SCORE, _CFG),
    (_DF, _CFG, _ERRS),
    (_DF_NO_VANITY, _CFG),
    (pd.DataFrame(), _CFG),
)


def _expected_row_ok(got, exp_row, i) -> bool:
    got_row = [got[c].iloc[i] for c in _TIER_COLS]
    return all(abs(a - b) < 1e-9 for a, b in zip(got_row, exp_row, strict=False))


def _tier_columns_match(result, df, cfg, errs) -> bool:
    exp = _expected(df, cfg, errs)
    if len(result) != len(exp):
        return False
    return all(_expected_row_ok(result, row, i) for i, row in enumerate(exp))


def _check(fn):
    """Run `fn` on the case table and require the tier columns to match the
    reference on every row."""
    for case in _CASES:
        df, cfg = case[0], case[1]
        errs = case[2] if len(case) > 2 else None
        got = fn(df, config=cfg, forward_pass_errors=errs)
        if not _tier_columns_match(got, df, cfg, errs):
            raise ContractViolation(f"tier columns mismatch on len={len(df)} frame")
    return len(_CASES)


HIERARCHY_CONTRACT = Contract(
    name="compute_hierarchy_weights",
    requires=None,
    ensures=lambda args, kwargs, result: _tier_columns_match(
        result,
        args[0] if args else kwargs.get("df", pd.DataFrame()),
        kwargs.get("config"),
        kwargs.get("forward_pass_errors"),
    ),
    cases=_CASES,
)


def test_the_hierarchy_contract_holds():
    assert _check(compute_hierarchy_weights) == len(_CASES)


def test_the_hierarchy_tier1_values_reproduce():
    r = compute_hierarchy_weights(_DF, config=_CFG)
    assert list(r["survival_regime"]) == [
        "normal",
        "company_survival",
        "modified_survival",
        "extreme_survival",
    ]
    assert [round(x, 4) for x in r["hierarchy_tier1_weight"]] == [0.40, 0.55, 0.50, 0.75]
    assert [round(x, 4) for x in r["hierarchy_tier5_weight"]] == [0.05, 0.02, 0.02, 0.02]


def test_every_row_sums_to_one():
    r = compute_hierarchy_weights(_DF, config=_CFG)
    sums = r[_TIER_COLS].sum(axis=1)
    assert all(abs(s - 1.0) < 1e-9 for s in sums)


def test_the_input_frame_is_not_mutated():
    before = list(_DF.columns)
    compute_hierarchy_weights(_DF, config=_CFG)
    assert list(_DF.columns) == before
    assert "survival_regime" not in _DF.columns


def test_the_vanity_score_precedence_and_blend():
    r = compute_hierarchy_weights(_DF_SCORE, config=_CFG)
    assert round(r["hierarchy_tier1_weight"].iloc[1], 6) == 0.55
    r3 = compute_hierarchy_weights(_DF, config=_CFG, forward_pass_errors=_ERRS)
    assert round(r3["hierarchy_tier1_weight"].iloc[0], 6) == 0.342264


def test_the_empty_and_no_vanity_cases():
    re = compute_hierarchy_weights(pd.DataFrame(), config=_CFG)
    assert len(re) == 0
    assert all(c in re.columns for c in _TIER_COLS)
    r4 = compute_hierarchy_weights(_DF_NO_VANITY, config=_CFG)
    assert round(r4["hierarchy_tier1_weight"].iloc[1], 6) == 0.5


def test_the_full_table_matches_the_reference():
    for case in _CASES:
        df, cfg = case[0], case[1]
        errs = case[2] if len(case) > 2 else None
        got = compute_hierarchy_weights(df, config=cfg, forward_pass_errors=errs)
        exp = _expected(df, cfg, errs)
        assert len(got) == len(exp)
        for i, exp_row in enumerate(exp):
            got_row = [got[c].iloc[i] for c in _TIER_COLS]
            assert all(abs(a - b) < 1e-9 for a, b in zip(got_row, exp_row, strict=False))


def test_the_contract_refuses_the_missing_vanity_mutation():
    def no_vanity(df: pd.DataFrame, config=None, forward_pass_errors=None):
        """Bad: applies the regime weights but never the vanity adjustment."""
        cfg = _CFG if config is None else config
        result = df.copy()
        from operator1.analysis.hierarchy_weights import (
            _entropy_blend_weights,
            _get_weight_vector,
            select_regime_series,
        )

        result["survival_regime"] = select_regime_series(result)
        regimes_cfg = cfg.get("regimes", {})
        cols: dict[str, list[float]] = {c: [] for c in _TIER_COLS}
        for i in range(len(result)):
            regime = result["survival_regime"].iloc[i]
            base = list(_get_weight_vector(regime, regimes_cfg))
            if forward_pass_errors:
                base = _entropy_blend_weights(base, forward_pass_errors, alpha=0.7)
            for tier_idx in range(5):
                cols[_TIER_COLS[tier_idx]].append(base[tier_idx])
        for c, vals in cols.items():
            result[c] = vals
        return result

    got = no_vanity(_DF, config=_CFG)
    real = compute_hierarchy_weights(_DF, config=_CFG)
    assert round(got["hierarchy_tier1_weight"].iloc[1], 6) != round(
        real["hierarchy_tier1_weight"].iloc[1], 6
    )
    try:
        _check(no_vanity)
    except ContractViolation:
        # INTENTIONAL: the reference table must refuse a body without vanity.
        pass
    else:
        raise AssertionError("the reference accepted a body without vanity")


def test_the_contract_refuses_the_ignored_forward_errors_mutation():
    def ignore_errors(df: pd.DataFrame, config=None, forward_pass_errors=None):
        """Bad: ignores forward_pass_errors (never entropy-blends)."""
        return compute_hierarchy_weights(df, config=config, forward_pass_errors=None)

    got = ignore_errors(_DF, config=_CFG, forward_pass_errors=_ERRS)
    real = compute_hierarchy_weights(_DF, config=_CFG, forward_pass_errors=_ERRS)
    assert round(got["hierarchy_tier1_weight"].iloc[0], 6) != round(
        real["hierarchy_tier1_weight"].iloc[0], 6
    )
    try:
        _check(lambda df, **kw: ignore_errors(df, **kw))
    except ContractViolation:
        # INTENTIONAL: the reference table must refuse a body that ignores the errors.
        pass
    else:
        raise AssertionError("the reference accepted a body ignoring forward errors")
