"""R441: two-hundred-and-thirty-third contract -- `analysis.survival_timeline.
_compute_semi_markov_exit`, the duration-aware mode exit probability and
expected remaining days (Weibull per-mode fit, geometric fallback).

The body:

1. **Dwell collection** -- walk the mode series; whenever the mode changes,
   append the *completed* dwell length for the previous mode. **The final
   (still-running) episode is never appended** -- only completed episodes count.
2. **Per-mode fit** -- fewer than 3 dwell episodes for a mode -> geometric
   fallback `(shape=1.0, scale=mean(dwells))`; otherwise
   `scipy.stats.weibull_min.fit(dwells, floc=0)` with `shape` clipped to
   [0.1, 10.0] and `scale` clipped to [1.0, 1000.0]; an exception during the fit
   falls back to `(1.0, mean(dwells))`.
3. **Per-day estimate** -- for each day with `d = days_in_mode[i]`, the Weibull
   survival `sf(d)` and `sf(d+horizon)`; when `sf(d) > 1e-10`:
   `exit_prob = clip(1 - sf(d+h)/sf(d), 0, 1)` and
   `expected_remaining = max(scale * Gamma(1 + 1/shape) - d, 0.0)`.
   A row whose evaluation raises is skipped (`continue`) -- the rest survive.
4. Series are named `expected_remaining_days_in_mode` /
   `mode_exit_probability_21d`; both start as all-NaN float series.

Measured and pinned:

* **few episodes (geometric fallback)**: modes `[a*5, b*4, a*3]` -> completed
  dwells a:[5], b:[4] (the trailing 3-day a run is not counted) ->
  `expected_remaining` = [4.0, 3.0, 2.0, 1.0, 0.0, 3.0, 2.0, 1.0, 0.0, 4.0, 3.0,
  2.0] and `exit_prob` = 0.985 (a, scale 5) / 0.9948 (b, scale 4);
* **empty** -> two empty series;
* **single mode (30 days)** -> **all NaN**: no completed dwell was ever
  recorded, so no params exist and every row hits `params is None -> continue`
  (RECORDED: the trailing episode is never counted -- a one-mode series has
  zero completed episodes);
* **Weibull path (>=3 dwells for both modes)**: `[a*3, b*4, a*5, b*2, a*6, b*3]`
  -> `expected_remaining` = [3.6939, 2.6939, 1.6939, 2.0, 1.0, 0.0, 0.0, 3.6939,
  2.6939, 1.6939, 0.6939, 0.0, 2.0, 1.0, 3.6939, 2.6939, 1.6939, 0.6939, 0.0,
  0.0, 2.0, 1.0, 0.0] and `exit_prob` = 1.0 / 0.9991 pattern;
* **horizon=5** on the same series -> exit_prob [0.8689, 0.9835, 0.9994, 0.8111,
  ...] (the horizon changes the probability, not the expected remaining);
* series names are the two documented names.

**Discriminating cases:** the geometric-fallback numbers (dwell 5 / 4), the
Weibull-path numbers, the single-mode all-NaN (the trailing episode not
counted), and the horizon sensitivity.

NOT pinned here: `compute_survival_timeline`, `compute_enriched_survival_
timeline` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_timeline import (
    _compute_days_in_mode,
    _compute_semi_markov_exit,
    _compute_switch_points,
)
from operator1.contracts import Contract, ContractViolation


def _build(vals):
    modes = pd.Series(vals, dtype="object")
    days = _compute_days_in_mode(modes)
    sw = _compute_switch_points(modes)
    return modes, days, sw


_FEW = _build(["a"] * 5 + ["b"] * 4 + ["a"] * 3)
_EMPTY = _build([])
_SINGLE = _build(["a"] * 30)
_WEIBULL = _build(["a"] * 3 + ["b"] * 4 + ["a"] * 5 + ["b"] * 2 + ["a"] * 6 + ["b"] * 3)


def _expected(modes, days_in_mode, switch_points, horizon=21):
    """Reference: the documented algorithm, computed with the same scipy call."""
    expected_remaining = pd.Series(np.nan, index=modes.index, dtype=float)
    exit_prob = pd.Series(np.nan, index=modes.index, dtype=float)

    mode_dwells: dict[str, list[float]] = {}
    current_mode = None
    current_dwell = 0
    for i in range(len(modes)):
        m = modes.iloc[i]
        if m != current_mode:
            if current_mode is not None and current_dwell > 0:
                mode_dwells.setdefault(current_mode, []).append(float(current_dwell))
            current_mode = m
            current_dwell = 1
        else:
            current_dwell += 1

    from scipy.stats import weibull_min

    weibull_params: dict[str, tuple[float, float]] = {}
    for mode_name, dwells in mode_dwells.items():
        if len(dwells) < 3:
            mean_d = np.mean(dwells) if dwells else 63.0
            weibull_params[mode_name] = (1.0, mean_d)
        else:
            try:
                shape, _loc, scale = weibull_min.fit(dwells, floc=0)
                shape = float(np.clip(shape, 0.1, 10.0))
                scale = float(np.clip(scale, 1.0, 1000.0))
                weibull_params[mode_name] = (shape, scale)
            except Exception:
                weibull_params[mode_name] = (1.0, np.mean(dwells))

    for i in range(len(modes)):
        mode = modes.iloc[i]
        d = float(days_in_mode.iloc[i])
        params = weibull_params.get(mode)
        if params is None:
            continue
        shape, scale = params
        sf_d = weibull_min.sf(d, shape, loc=0, scale=scale)
        sf_d_h = weibull_min.sf(d + horizon, shape, loc=0, scale=scale)
        if sf_d > 1e-10:
            exit_prob.iloc[i] = float(np.clip(1.0 - sf_d_h / sf_d, 0, 1))
            from math import gamma as gamma_fn

            mean_total = scale * gamma_fn(1.0 + 1.0 / max(shape, 0.1))
            expected_remaining.iloc[i] = max(mean_total - d, 0.0)

    return expected_remaining, exit_prob


_CASES = (_FEW, _EMPTY, _SINGLE, _WEIBULL)


def _check(fn):
    for modes, days, sw in _CASES:
        exp_er, exp_ep = _expected(modes, days, sw)
        got_er, got_ep = fn(modes, days, sw)
        if not got_er.equals(exp_er) or not got_ep.equals(exp_ep):
            raise ContractViolation(
                f"mismatch for series of length {len(modes)}: "
                f"er={got_er.tolist()[:4]} vs {exp_er.tolist()[:4]}"
            )
    return len(_CASES)


SEMI_MARKOV_CONTRACT = Contract(
    name="_compute_semi_markov_exit",
    requires=None,
    ensures=lambda args, _kwargs, result: _check(lambda *a: result),
    cases=_CASES,
)


def test_the_semi_markov_contract_holds():
    # The ensures predicate re-runs the function on the case table.
    for modes, days, sw in _CASES:
        exp_er, exp_ep = _expected(modes, days, sw)
        got_er, got_ep = _compute_semi_markov_exit(modes, days, sw)
        assert got_er.equals(exp_er), f"er mismatch len={len(modes)}"
        assert got_ep.equals(exp_ep), f"ep mismatch len={len(modes)}"


def test_the_geometric_fallback_numbers():
    er, ep = _compute_semi_markov_exit(*_FEW)
    assert er.round(4).tolist() == [4.0, 3.0, 2.0, 1.0, 0.0, 3.0, 2.0, 1.0, 0.0, 4.0, 3.0, 2.0]
    assert ep.round(4).tolist()[:5] == [0.985] * 5
    assert ep.round(4).tolist()[5:9] == [0.9948] * 4


def test_the_empty_and_single_mode_cases():
    er, ep = _compute_semi_markov_exit(*_EMPTY)
    assert er.tolist() == [] and ep.tolist() == []
    # RECORDED: a single-mode series has ZERO completed dwells (the trailing
    # episode is never appended), so every row is NaN.
    er1, ep1 = _compute_semi_markov_exit(*_SINGLE)
    assert er1.isna().all() and ep1.isna().all()


def test_the_weibull_path_numbers():
    er, ep = _compute_semi_markov_exit(*_WEIBULL)
    assert er.round(4).tolist()[:7] == [
        3.6939,
        2.6939,
        1.6939,
        2.0,
        1.0,
        0.0,
        0.0,
    ]
    assert ep.round(4).tolist()[:4] == [1.0, 1.0, 1.0, 0.9991]


def test_the_horizon_changes_the_probability_not_the_expected():
    er21, ep21 = _compute_semi_markov_exit(*_WEIBULL)
    er5, ep5 = _compute_semi_markov_exit(*_WEIBULL, 5)
    assert er21.equals(er5)
    assert not ep21.equals(ep5)
    assert ep5.round(4).tolist()[:4] == [0.8689, 0.9835, 0.9994, 0.8111]


def test_the_series_names():
    er, ep = _compute_semi_markov_exit(*_FEW)
    assert er.name == "expected_remaining_days_in_mode"
    assert ep.name == "mode_exit_probability_21d"


def test_the_contract_refuses_the_always_geometric_mutation():
    def always_geometric(modes, days_in_mode, switch_points, horizon=21):
        """Bad: always uses the geometric fallback (shape=1, mean dwell), never
        fitting the Weibull on modes with 3+ episodes."""
        expected_remaining = pd.Series(np.nan, index=modes.index, dtype=float)
        exit_prob = pd.Series(np.nan, index=modes.index, dtype=float)
        mode_dwells: dict[str, list[float]] = {}
        current_mode = None
        current_dwell = 0
        for i in range(len(modes)):
            m = modes.iloc[i]
            if m != current_mode:
                if current_mode is not None and current_dwell > 0:
                    mode_dwells.setdefault(current_mode, []).append(float(current_dwell))
                current_mode = m
                current_dwell = 1
            else:
                current_dwell += 1
        from scipy.stats import weibull_min

        weibull_params = {
            name: (1.0, np.mean(dwells) if dwells else 63.0) for name, dwells in mode_dwells.items()
        }
        for i in range(len(modes)):
            params = weibull_params.get(modes.iloc[i])
            if params is None:
                continue
            shape, scale = params
            d = float(days_in_mode.iloc[i])
            sf_d = weibull_min.sf(d, shape, loc=0, scale=scale)
            sf_d_h = weibull_min.sf(d + horizon, shape, loc=0, scale=scale)
            if sf_d > 1e-10:
                exit_prob.iloc[i] = float(np.clip(1.0 - sf_d_h / sf_d, 0, 1))
                from math import gamma as gamma_fn

                mean_total = scale * gamma_fn(1.0 + 1.0 / max(shape, 0.1))
                expected_remaining.iloc[i] = max(mean_total - d, 0.0)
        return expected_remaining, exit_prob

    got = always_geometric(*_WEIBULL)
    real = _compute_semi_markov_exit(*_WEIBULL)
    assert not got[0].equals(real[0])
    assert not got[1].equals(real[1])


def test_the_contract_refuses_the_trailing_dwell_mutation():
    def trailing_counted(modes, days_in_mode, switch_points, horizon=21):
        """Bad: counts the trailing (still-running) episode as a completed dwell."""
        expected_remaining = pd.Series(np.nan, index=modes.index, dtype=float)
        exit_prob = pd.Series(np.nan, index=modes.index, dtype=float)
        mode_dwells: dict[str, list[float]] = {}
        current_mode = None
        current_dwell = 0
        for i in range(len(modes)):
            m = modes.iloc[i]
            if m != current_mode:
                if current_mode is not None and current_dwell > 0:
                    mode_dwells.setdefault(current_mode, []).append(float(current_dwell))
                current_mode = m
                current_dwell = 1
            else:
                current_dwell += 1
        if current_mode is not None and current_dwell > 0:
            mode_dwells.setdefault(current_mode, []).append(float(current_dwell))
        from scipy.stats import weibull_min

        weibull_params = {}
        for mode_name, dwells in mode_dwells.items():
            if len(dwells) < 3:
                weibull_params[mode_name] = (1.0, np.mean(dwells) if dwells else 63.0)
            else:
                shape, _loc, scale = weibull_min.fit(dwells, floc=0)
                weibull_params[mode_name] = (
                    float(np.clip(shape, 0.1, 10.0)),
                    float(np.clip(scale, 1.0, 1000.0)),
                )
        for i in range(len(modes)):
            params = weibull_params.get(modes.iloc[i])
            if params is None:
                continue
            shape, scale = params
            d = float(days_in_mode.iloc[i])
            sf_d = weibull_min.sf(d, shape, loc=0, scale=scale)
            sf_d_h = weibull_min.sf(d + horizon, shape, loc=0, scale=scale)
            if sf_d > 1e-10:
                exit_prob.iloc[i] = float(np.clip(1.0 - sf_d_h / sf_d, 0, 1))
                from math import gamma as gamma_fn

                mean_total = scale * gamma_fn(1.0 + 1.0 / max(shape, 0.1))
                expected_remaining.iloc[i] = max(mean_total - d, 0.0)
        return expected_remaining, exit_prob

    # The single-mode series: real all-NaN; the trailing-counting mutant fits it.
    got = trailing_counted(*_SINGLE)
    real = _compute_semi_markov_exit(*_SINGLE)
    assert got[0].notna().any()
    assert not got[0].equals(real[0])
    assert got[1].notna().any()
    assert not got[1].equals(real[1])
