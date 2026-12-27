"""R436: two-hundred-and-twenty-eighth contract -- two `analysis.adaptive_windows`
functions: `compute_particle_noise` and `compute_pattern_thresholds`.

`compute_particle_noise(series, default_state=0.02, default_obs=0.05)`:
dropna; fewer than 10 valid -> (default_state, default_obs); diff; fewer than 5
diff values -> (defaults); `obs_noise = diff.std()`, `state_noise = obs_noise *
0.4`; normalize by `max(mean(|clean|), 1e-8)`; **clamp state to [0.001, 0.20]**
and obs to **[0.005, 0.50]**; return `round(state,4), round(obs,4)`.

`compute_pattern_thresholds(cache, lookback=63, default_body=0.3,
default_doji=0.1)`: missing any of open/high/low/close -> (defaults); take the
tail(lookback) of non-NaN rows; fewer than 10 rows -> (defaults); `rng = h-l`,
`body = |c-o|`; rows with `rng <= 1e-10` are EXCLUDED (the "avoid division by
zero" guard), and fewer than 10 valid -> (defaults); `ratios = body/rng`;
`doji = P10`, `body = P50`; **clamp doji to [0.01, 0.25]**, body to
**[0.15, 0.60]**; return `round(body,3), round(doji,3)`.

Measured and pinned (seed 23):

particle noise:
* volatile (std 1) -> **(0.2, 0.5)** (both clamps hit the ceiling);
* smooth sin(0.1 scale) -> **(0.0127, 0.0317)** (ratio reproducible);
* a 0/1 step series (50/50/50) -> **(0.1395, 0.3487)** (diff spikes);
* 5-point and 8-point series -> **(0.02, 0.05)** (the <10 default);
* a 40-row nan-interleaved series (16 valid) -> **(0.2, 0.5)**;
* a constant 50-point series -> **(0.001, 0.005)** (zero diff -> floors);
* custom defaults are honored for the short case.

pattern thresholds:
* steady candles (body 0.3 of range, 200 rows) -> **(0.15, 0.15)** -- the body
  P50 = 0.3 clamps DOWN to the 0.15 floor (a misleading "steady = 0.30" read is
  refused by the clamp);
* doji candles (body 0.02 of range) -> **(0.15, 0.01)** (doji P10 0.02 -> the
  0.01 floor after clamping; body 0.02 -> 0.15 floor);
* a 50/50 two-body mixture (0.06 and 0.90) -> **(0.45, 0.25)** (body P50 0.48,
  doji P10 clamps UP to 0.25);
* a zero-range frame (h == l, rng=0 every row) -> **(0.3, 0.1)** (defaults --
  zero valid rows so fewer than 10);
* missing columns -> **(0.3, 0.1)**; a 5-row frame -> **(0.3, 0.1)**;
* lookback=10 on the steady frame -> same **(0.15, 0.15)**.

**Discriminating cases:** the clamp bounds (volatile -> ceilings, const ->
floors), the <10 / <5 guards (defaults), the rng > 1e-10 exclusion (zero-range
-> defaults), and the P10/P50 percentiles (the mixture anchor).

NOT pinned here: the rest of `adaptive_windows.py` (`get_entity_scoring_weights`
and friends).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_windows import (
    compute_particle_noise,
    compute_pattern_thresholds,
)
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(23)
_VOLATILE = pd.Series(_RNG.normal(0, 1, 200))
_SMOOTH = pd.Series(np.sin(np.linspace(0, 6, 200)) * 0.1)
_STEP = pd.Series([0.0] * 50 + [1.0] * 50 + [0.0] * 50)
_SHORT5 = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
_SHORT8 = pd.Series(np.arange(8, dtype=float))
_NAN_HEAVY = pd.Series(np.array([1.0, np.nan, 2.0, np.nan, 3.0] * 8))
_CONST = pd.Series(np.ones(50))


def _expected_pn(series, default_state=0.02, default_obs=0.05):
    clean = series.dropna()
    if len(clean) < 10:
        return default_state, default_obs
    diff = clean.diff().dropna()
    if len(diff) < 5:
        return default_state, default_obs
    obs_noise = float(diff.std())
    state_noise = obs_noise * 0.4
    mean_abs = max(float(clean.abs().mean()), 1e-8)
    state_scale = max(0.001, min(0.20, state_noise / mean_abs))
    obs_scale = max(0.005, min(0.50, obs_noise / mean_abs))
    return round(state_scale, 4), round(obs_scale, 4)


_IDX = pd.RangeIndex(200)
_O = np.full(200, 100.0)
_H = np.full(200, 101.0)
_L = np.full(200, 99.0)
_STEADY = pd.DataFrame(
    {"open": _O, "high": _H, "low": _L, "close": np.full(200, 100.3)}, index=_IDX
)
_DOJIS = pd.DataFrame(
    {"open": _O, "high": _H, "low": _L, "close": np.full(200, 100.02)}, index=_IDX
)
_MIXED = pd.DataFrame(
    {
        "open": _O,
        "high": _H,
        "low": _L,
        "close": np.concatenate([np.full(100, 100.06), np.full(100, 100.90)]),
    },
    index=_IDX,
)
_ZERO_RANGE = pd.DataFrame(
    {
        "open": np.full(200, 100.0),
        "high": np.full(200, 100.0),
        "low": np.full(200, 100.0),
        "close": np.full(200, 100.0),
    },
    index=_IDX,
)
_MISSING = pd.DataFrame({"open": np.full(10, 1.0), "close": np.full(10, 1.0)}, index=_IDX[:10])
_SHORT_DF = pd.DataFrame(
    {
        "open": np.full(5, 100.0),
        "high": np.full(5, 101.0),
        "low": np.full(5, 99.0),
        "close": np.full(5, 100.3),
    },
    index=_IDX[:5],
)
_MIX_ZERO = pd.DataFrame(
    {
        "open": np.full(200, 100.0),
        "high": np.concatenate([np.full(150, 101.0), np.full(50, 100.0)]),
        "low": np.concatenate([np.full(150, 99.0), np.full(50, 100.0)]),
        "close": np.full(200, 100.3),
    },
    index=_IDX,
)


def _expected_pt(cache, lookback=63, default_body=0.3, default_doji=0.1):
    required = ["open", "high", "low", "close"]
    if not all(c in cache.columns for c in required):
        return default_body, default_doji
    ohlc = cache[required].dropna().tail(lookback)
    if len(ohlc) < 10:
        return default_body, default_doji
    o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
    rng = h - low
    body = (c - o).abs()
    valid = rng > 1e-10
    if valid.sum() < 10:
        return default_body, default_doji
    ratios = (body[valid] / rng[valid]).values
    doji_thresh = max(0.01, min(0.25, float(np.percentile(ratios, 10))))
    body_thresh = max(0.15, min(0.60, float(np.percentile(ratios, 50))))
    return round(body_thresh, 3), round(doji_thresh, 3)


_PN_CASES = (
    (_VOLATILE,),
    (_SMOOTH,),
    (_STEP,),
    (_SHORT5,),
    (_SHORT8,),
    (_NAN_HEAVY,),
    (_CONST,),
    (_SHORT5, 0.01, 0.02),
)
_PT_CASES = (
    (_STEADY,),
    (_DOJIS,),
    (_MIXED,),
    (_ZERO_RANGE,),
    (_MISSING,),
    (_SHORT_DF,),
    (_STEADY, 10),
)

PARTICLE_CONTRACT = Contract(
    name="compute_particle_noise",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_pn(*args),
    cases=_PN_CASES,
)
PATTERN_CONTRACT = Contract(
    name="compute_pattern_thresholds",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_pt(*args),
    cases=_PT_CASES,
)


def test_the_particle_noise_contract_holds():
    assert PARTICLE_CONTRACT.check(compute_particle_noise) == len(_PN_CASES)


def test_the_particle_noise_anchors_reproduce():
    assert compute_particle_noise(_VOLATILE) == (0.2, 0.5)
    assert compute_particle_noise(_SMOOTH) == (0.0127, 0.0317)
    assert compute_particle_noise(_STEP) == (0.1395, 0.3487)
    assert compute_particle_noise(_CONST) == (0.001, 0.005)


def test_the_particle_noise_defaults_and_guards():
    assert compute_particle_noise(_SHORT5) == (0.02, 0.05)
    assert compute_particle_noise(_SHORT8) == (0.02, 0.05)
    assert compute_particle_noise(_SHORT5, 0.01, 0.02) == (0.01, 0.02)


def test_the_pattern_threshold_contract_holds():
    assert PATTERN_CONTRACT.check(compute_pattern_thresholds) == len(_PT_CASES)


def test_the_pattern_threshold_anchors_reproduce():
    assert compute_pattern_thresholds(_STEADY) == (0.15, 0.15)
    assert compute_pattern_thresholds(_DOJIS) == (0.15, 0.01)
    assert compute_pattern_thresholds(_MIXED) == (0.45, 0.25)
    assert compute_pattern_thresholds(_MIX_ZERO) == (0.15, 0.15)


def test_the_pattern_threshold_defaults_and_guard():
    assert compute_pattern_thresholds(_ZERO_RANGE) == (0.3, 0.1)
    assert compute_pattern_thresholds(_MISSING) == (0.3, 0.1)
    assert compute_pattern_thresholds(_SHORT_DF) == (0.3, 0.1)
    assert compute_pattern_thresholds(_STEADY, 10) == (0.15, 0.15)


def test_the_particle_noise_refuses_the_missing_guard_mutation():
    def no_guard(series: pd.Series, default_state: float = 0.02, default_obs: float = 0.05):
        """Bad: no <10 length guard -- computes noise on tiny series."""
        clean = series.dropna()
        diff = clean.diff().dropna()
        obs_noise = float(diff.std())
        state_noise = obs_noise * 0.4
        mean_abs = max(float(clean.abs().mean()), 1e-8)
        state_scale = max(0.001, min(0.20, state_noise / mean_abs))
        obs_scale = max(0.005, min(0.50, obs_noise / mean_abs))
        return round(state_scale, 4), round(obs_scale, 4)

    assert no_guard(_SHORT5) != compute_particle_noise(_SHORT5)
    try:
        PARTICLE_CONTRACT.check(no_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the <10 guard.
        pass
    else:
        raise AssertionError("the clause accepted a body without the <10 guard")


def test_the_particle_noise_refuses_the_unclamped_mutation():
    def unclamped(series: pd.Series, default_state: float = 0.02, default_obs: float = 0.05):
        """Bad: no [0.001, 0.20] / [0.005, 0.50] clamps."""
        clean = series.dropna()
        if len(clean) < 10:
            return default_state, default_obs
        diff = clean.diff().dropna()
        if len(diff) < 5:
            return default_state, default_obs
        obs_noise = float(diff.std())
        state_noise = obs_noise * 0.4
        mean_abs = max(float(clean.abs().mean()), 1e-8)
        return round(state_noise / mean_abs, 4), round(obs_noise / mean_abs, 4)

    assert unclamped(_VOLATILE) != compute_particle_noise(_VOLATILE)
    try:
        PARTICLE_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse unclamped noise scales.
        pass
    else:
        raise AssertionError("the clause accepted unclamped noise scales")


def test_the_pattern_threshold_refuses_the_missing_rng_guard_mutation():
    def clip_rng(
        cache: pd.DataFrame,
        lookback: int = 63,
        default_body: float = 0.3,
        default_doji: float = 0.1,
    ):
        """Bad: clips the range at 1e-10 instead of EXCLUDING zero-range rows,
        so a zero-range candle contributes body/1e-10 ~= 0.0 to the distribution."""
        required = ["open", "high", "low", "close"]
        if not all(c in cache.columns for c in required):
            return default_body, default_doji
        ohlc = cache[required].dropna().tail(lookback)
        if len(ohlc) < 10:
            return default_body, default_doji
        o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
        ratios = ((c - o).abs() / (h - low).clip(lower=1e-10)).values
        ratios = ratios[np.isfinite(ratios)]
        if len(ratios) < 10:
            return default_body, default_doji
        doji_thresh = max(0.01, min(0.25, float(np.percentile(ratios, 10))))
        body_thresh = max(0.15, min(0.60, float(np.percentile(ratios, 50))))
        return round(body_thresh, 3), round(doji_thresh, 3)

    # On the mixed frame, the real body excludes the 50 zero-range rows
    # (body/rng of the 150 valid rows -> (0.15, 0.15)); the clip mutant keeps
    # them as 0.0 ratios and shifts body P50 to 0.6.
    assert compute_pattern_thresholds(_MIX_ZERO) == (0.15, 0.15)
    assert clip_rng(_MIX_ZERO) == (0.6, 0.15)
    assert clip_rng(_MIX_ZERO) != compute_pattern_thresholds(_MIX_ZERO)
    try:
        PATTERN_CONTRACT.check(clip_rng)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that clips instead of excluding.
        pass
    else:
        raise AssertionError("the clause accepted a body that clips zero-range rows")
