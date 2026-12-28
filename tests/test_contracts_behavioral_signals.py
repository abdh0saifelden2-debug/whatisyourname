"""R488: two-hundred-and-eightieth contract -- `operator1.features.
behavioral_signals.compute_behavioral_signals`.

**DEFECT FOUND AND FIXED (R488): three configured knobs were defined and never
read.**

The module loads three constants from `config/scoring_weights.yml` at import
(lines 26-28):

* `_ATTENTION_SPIKE_THRESHOLD` -- `behavioral_signals.attention_spike_threshold`
  (2.0)
* `_DISPOSITION_WINDOW` -- `behavioral_signals.disposition_window` (63)
* `_LOTTERY_LOW_PRICE` -- `behavioral_signals.lottery_low_price_threshold` (5.0)

and then **never references any of them**: the body hardcoded `2.0` for the
attention z-threshold, `63` for the disposition rolling window, and used a
relative 20th-percentile for `low_price` with no dollar threshold at all. So a
user override did nothing. Measured: patching all three constants to
`(99.0, 5, 0.5)` left every output column **bit-identical**.

Wiring them exposed a second defect: `min_periods=30` was hardcoded alongside
the hardcoded 63, so a configured `disposition_window` below 30 raised
`ValueError: min_periods 30 must be <= window 21`. `min_periods` is now
`min(30, window)`.

Measured and pinned after the fix (200-row synthetic cache):

* the defaults are unchanged -- patching nothing gives the same columns, the
  attention flag sums to **10**, and the restored run is **identical** to the
  default;
* `_ATTENTION_SPIKE_THRESHOLD = 0.5` -> attention sum **41** (was 10);
* `_DISPOSITION_WINDOW = 21` -> the disposition column changes and no longer
  raises;
* `_LOTTERY_LOW_PRICE = 200.0` -> the lottery column changes (the dollar
  threshold now participates via `(close < p20) | (close < threshold)`);
* optional inputs: without `volume_avg_21d` no `attention_spike` column is
  produced; a close-only frame yields just the two anchoring columns.

**Discriminating cases:** each of the three knobs must change its column
(pre-fix: none did), and the window-21 case must not raise.

NOT pinned here: the exact anchoring values and the config values themselves.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import operator1.features.behavioral_signals as bs
from operator1.contracts import Contract, ContractViolation
from operator1.features.behavioral_signals import compute_behavioral_signals


def _cache(n: int = 200) -> pd.DataFrame:
    idx = pd.date_range("2020-01-02", periods=n, freq="B")
    rng = np.random.default_rng(1)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    vol = rng.lognormal(10, 1, n)
    return pd.DataFrame(
        {
            "close": close,
            "volume": vol,
            "volume_avg_21d": pd.Series(vol).rolling(21, min_periods=5).mean().values,
            "return_1d": pd.Series(close).pct_change().values,
            "inst_flow_momentum": rng.normal(0, 0.1, n),
        },
        index=idx,
    )


_FULL = _cache()
_CLOSE_ONLY = pd.DataFrame(
    {"close": 100 + np.cumsum(np.random.default_rng(2).normal(0, 1, 200))},
    index=pd.date_range("2020-01-02", periods=200, freq="B"),
)

_BS_CONTRACT = Contract(
    name="compute_behavioral_signals",
    requires=None,
    ensures=lambda args, _kwargs, result: _bs_ok(result, args[0]),
    cases=((_FULL,), (_CLOSE_ONLY,)),
)


def _bs_ok(result: pd.DataFrame, cache: pd.DataFrame) -> bool:
    if cache is _FULL:
        return {"attention_spike", "disposition_effect_proxy", "lottery_characteristics"} <= set(
            result.columns
        )
    # the close-only frame yields only the anchoring columns
    return "anchoring_52w_high" in result.columns and "attention_spike" not in result.columns


def _reset_knobs() -> None:
    bs._ATTENTION_SPIKE_THRESHOLD = 2.0
    bs._DISPOSITION_WINDOW = 63
    bs._LOTTERY_LOW_PRICE = 5.0


def test_the_contract_holds():
    assert _BS_CONTRACT.check(compute_behavioral_signals) == 2


def test_the_attention_threshold_is_read():
    _reset_knobs()
    base = int(compute_behavioral_signals(_FULL)["attention_spike"].sum())
    bs._ATTENTION_SPIKE_THRESHOLD = 0.5
    try:
        wide = int(compute_behavioral_signals(_FULL)["attention_spike"].sum())
    finally:
        _reset_knobs()
    assert base == 10
    assert wide == 41
    assert wide != base


def test_the_disposition_window_is_read_and_does_not_raise():
    _reset_knobs()
    base = compute_behavioral_signals(_FULL)["disposition_effect_proxy"]
    bs._DISPOSITION_WINDOW = 21
    try:
        # pre-fix this raised ValueError: min_periods 30 must be <= window 21
        changed = compute_behavioral_signals(_FULL)["disposition_effect_proxy"]
    finally:
        _reset_knobs()
    assert not base.equals(changed)


def test_the_lottery_price_threshold_is_read():
    _reset_knobs()
    base = compute_behavioral_signals(_FULL)["lottery_characteristics"]
    bs._LOTTERY_LOW_PRICE = 200.0
    try:
        changed = compute_behavioral_signals(_FULL)["lottery_characteristics"]
    finally:
        _reset_knobs()
    assert not base.equals(changed)


def test_the_defaults_are_unchanged():
    _reset_knobs()
    a = compute_behavioral_signals(_FULL)
    b = compute_behavioral_signals(_FULL)
    assert a.equals(b)
    assert int(a["attention_spike"].sum()) == 10


def test_the_optional_inputs_guard():
    out = compute_behavioral_signals(_CLOSE_ONLY)
    assert "anchoring_52w_high" in out.columns
    assert "attention_spike" not in out.columns


def test_the_contract_refuses_the_dead_knob_mutation():
    """The pre-fix body: three constants defined and never referenced."""

    def dead_knobs(cache: pd.DataFrame) -> pd.DataFrame:
        out = cache.copy()
        ret = out.get("return_1d")
        inst = out.get("inst_flow_momentum")
        if ret is not None and inst is not None:
            out["disposition_effect_proxy"] = ret.rolling(63, min_periods=30).corr(inst)
        vol = out.get("volume")
        avg = out.get("volume_avg_21d")
        if vol is not None and avg is not None:
            z = (vol - avg) / vol.rolling(21, min_periods=5).std().clip(lower=1e-12)
            out["attention_spike"] = (z > 2.0).astype(int)
        return out

    _reset_knobs()
    got = dead_knobs(_FULL)
    # the mutant ignores the patched knob
    bs._ATTENTION_SPIKE_THRESHOLD = 0.5
    try:
        mutant_wide = int(dead_knobs(_FULL)["attention_spike"].sum())
    finally:
        _reset_knobs()
    assert mutant_wide == int(got["attention_spike"].sum())
    # the mutant also lacks the lottery column entirely, so it cannot satisfy
    # the ensures either
    assert "lottery_characteristics" not in got.columns
    try:
        _BS_CONTRACT.check(dead_knobs)
    except ContractViolation:
        # INTENTIONAL: the clause requires the three behavioral columns.
        pass
    else:
        raise AssertionError("the clause accepted a body missing a behavioral column")
