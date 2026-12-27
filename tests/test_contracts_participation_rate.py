"""R431: two-hundred-and-twenty-third contract -- `analysis.adaptive_model_params.
compute_adaptive_participation_rate`, the Amihud-illiquidity participation rate.

The docstring says:

    Highly liquid stocks: rate -> 0.50 (can trade 50% of daily volume).
    Illiquid stocks: rate -> 0.05 (limited to 5% of volume).
    Returns float in [0.05, 0.50].

The body: missing `return_1d` or `volume` column -> **the `default` argument
(0.25)**; fewer than 20 valid returns or volumes -> default; builds the aligned
abs-return / dollar-volume frame (close defaults to a constant 1.0 when absent),
drops NaN rows, and again returns default when fewer than 20 aligned rows or
every dollar-volume is below 1e-6; then

    amihud = mean(|return| / dollar_vol.clip(lower=1e-6))
    rate   = 1 / (1 + 10 * amihud * 1e6)
    rate   = clamp(rate, 0.05, 0.50), rounded to 4 dp.

Measured and pinned (100-row frames, constant returns):

* liquid (amihud 1.57e-10) -> **0.5**; illiquid (amihud 5e-3) -> **0.05**;
* **the docstring examples were wrong by an order of magnitude and are now
  corrected in the source** (this is the R431 production change): amihud 1.5e-7
  -> **0.4** (docstring used to claim 1e-6 -> ~0.40, measured 0.0909);
  amihud 9e-7 -> **0.1** (used to claim 1e-3 -> ~0.10, measured 0.05 clamped);
  the raw rate hits the 0.05 floor at amihud 1.9e-6 (measured exactly 0.05) and
  amihud 1e-3 gives 0.0476 -> **0.05** (clamped);
* the structural fallbacks: a frame missing `return_1d` -> the custom default
  **0.4** when passed; missing `volume` -> 0.25; a 10-row frame -> 0.25;
  all-dollar-volumes-tiny -> 0.25; 25 rows with 6 NaN returns (19 valid after
  dropna) -> 0.25 (the <20 guard fires on the dropped length); the `return`
  column is not needed, only `return_1d`;
* **no close column**: dollar_vol = volume * constant 1.0 => amihud 5e-9 ->
  **0.5**;

**Discriminating cases:** the default fallbacks, the clamp at 0.05/0.50, the
logistic shape at the corrected 1.5e-7/9e-7 anchors, and the NaN-drop-then-<20
guard.

NOT pinned here: `compute_regime_risk_multiplier` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import compute_adaptive_participation_rate
from operator1.contracts import Contract, ContractViolation

_N = 100
_IDX = pd.RangeIndex(_N)


def _frame(returns, volume, close=None):
    d = {"return_1d": returns, "volume": volume}
    if close is not None:
        d["close"] = close
    return pd.DataFrame(d, index=_IDX)


_LIQUID = _frame(np.full(_N, 0.005), np.full(_N, 1e6), np.full(_N, 100.0))
_ILLIQUID = _frame(np.full(_N, 0.05), np.full(_N, 10.0), np.full(_N, 1.0))
_MID40 = _frame(np.full(_N, 0.005), np.full(_N, 0.005 / 1.5e-7), np.full(_N, 1.0))
_MID10 = _frame(np.full(_N, 0.005), np.full(_N, 0.005 / 9e-7), np.full(_N, 1.0))
_FLOOR_BOUNDARY = _frame(np.full(_N, 0.005), np.full(_N, 0.005 / 1.9e-6), np.full(_N, 1.0))
_ABOVE_FLOOR = _frame(np.full(_N, 0.005), np.full(_N, 0.005 / 2e-6), np.full(_N, 1.0))
_NO_RETURN_COL = pd.DataFrame({"volume": np.full(_N, 1e6), "close": np.full(_N, 100.0)}, index=_IDX)
_NO_VOLUME_COL = pd.DataFrame({"return_1d": np.zeros(_N), "close": np.full(_N, 100.0)}, index=_IDX)
_SHORT = pd.DataFrame(
    {"return_1d": np.zeros(10), "volume": np.full(10, 1e6), "close": np.full(10, 100.0)},
    index=pd.RangeIndex(10),
)
_TINY_VOL = _frame(np.full(_N, 0.05), np.full(_N, 1e-7), np.full(_N, 1.0))
_NAN_DROPPED = pd.DataFrame(
    {
        "return_1d": np.concatenate([np.full(19, 0.005), np.full(6, np.nan)]),
        "volume": np.full(25, 1e6),
        "close": np.full(25, 100.0),
    },
    index=pd.RangeIndex(25),
)
_NO_CLOSE = _frame(np.full(_N, 0.005), np.full(_N, 1e6))


def _expected(cache: pd.DataFrame, default: float = 0.25) -> float:
    if "return_1d" not in cache.columns or "volume" not in cache.columns:
        return default
    returns = cache["return_1d"].dropna()
    volume = cache["volume"].dropna()
    if len(returns) < 20 or len(volume) < 20:
        return default
    aligned = pd.DataFrame(
        {
            "abs_ret": returns.abs(),
            "dollar_vol": volume * cache.get("close", pd.Series(1.0, index=cache.index)),
        }
    ).dropna()
    if len(aligned) < 20 or (aligned["dollar_vol"] < 1e-6).all():
        return default
    amihud = float((aligned["abs_ret"] / aligned["dollar_vol"].clip(lower=1e-6)).mean())
    rate = 1.0 / (1.0 + 10.0 * amihud * 1e6)
    rate = max(0.05, min(0.50, rate))
    return round(rate, 4)


_CASES = (
    (_LIQUID,),
    (_ILLIQUID,),
    (_MID40,),
    (_MID10,),
    (_FLOOR_BOUNDARY,),
    (_ABOVE_FLOOR,),
    (_NO_RETURN_COL,),
    (_NO_VOLUME_COL,),
    (_SHORT,),
    (_TINY_VOL,),
    (_NAN_DROPPED,),
    (_NO_CLOSE,),
    (_NO_RETURN_COL, 0.4),
)

PARTICIPATION_CONTRACT = Contract(
    name="compute_adaptive_participation_rate",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_participation_rate_contract_holds():
    assert PARTICIPATION_CONTRACT.check(compute_adaptive_participation_rate) == len(_CASES)


def test_the_liquid_and_illiquid_anchors():
    assert compute_adaptive_participation_rate(_LIQUID) == 0.5
    assert compute_adaptive_participation_rate(_ILLIQUID) == 0.05


def test_the_corrected_docstring_anchors():
    """The R431 source fix: 1.5e-7 -> 0.40 and 9e-7 -> 0.10 (NOT the old 1e-6/1e-3)."""
    assert compute_adaptive_participation_rate(_MID40) == 0.4
    assert compute_adaptive_participation_rate(_MID10) == 0.1
    # raw rate 1/(1+10*1e-6*1e6) = 1/11 = 0.0909, NOT 0.40
    assert abs((1.0 / (1.0 + 10.0 * 1e-6 * 1e6)) - 0.0909090909090909) < 1e-9
    # 1e-3 gives 0.0476 -> clamped 0.05, NOT 0.10
    assert max(0.05, min(0.50, 1.0 / (1.0 + 10.0 * 1e-3 * 1e6))) == 0.05


def test_the_floor_and_ceiling_clamp():
    assert compute_adaptive_participation_rate(_FLOOR_BOUNDARY) == 0.05
    assert compute_adaptive_participation_rate(_ABOVE_FLOOR) == 0.05


def test_the_structural_fallbacks_use_the_default():
    assert compute_adaptive_participation_rate(_NO_RETURN_COL) == 0.25
    assert compute_adaptive_participation_rate(_NO_VOLUME_COL) == 0.25
    assert compute_adaptive_participation_rate(_SHORT) == 0.25
    assert compute_adaptive_participation_rate(_TINY_VOL) == 0.25
    assert compute_adaptive_participation_rate(_NAN_DROPPED) == 0.25
    assert compute_adaptive_participation_rate(_NO_RETURN_COL, 0.4) == 0.4


def test_no_close_column_defaults_to_constant_one():
    assert compute_adaptive_participation_rate(_NO_CLOSE) == 0.5


def test_the_contract_refuses_the_missing_default_mutation():
    def wrong_default(cache: pd.DataFrame, default: float = 0.25):
        """Bad: the structural fallback is hard-coded to 0.0, ignoring the default."""
        if "return_1d" not in cache.columns or "volume" not in cache.columns:
            return 0.0
        returns = cache["return_1d"].dropna()
        volume = cache["volume"].dropna()
        if len(returns) < 20 or len(volume) < 20:
            return 0.0
        aligned = pd.DataFrame(
            {
                "abs_ret": returns.abs(),
                "dollar_vol": volume * cache.get("close", pd.Series(1.0, index=cache.index)),
            }
        ).dropna()
        if len(aligned) < 20 or (aligned["dollar_vol"] < 1e-6).all():
            return 0.0
        amihud = float((aligned["abs_ret"] / aligned["dollar_vol"].clip(lower=1e-6)).mean())
        rate = 1.0 / (1.0 + 10.0 * amihud * 1e6)
        rate = max(0.05, min(0.50, rate))
        return round(rate, 4)

    assert wrong_default(_NO_RETURN_COL) != compute_adaptive_participation_rate(_NO_RETURN_COL)
    try:
        PARTICIPATION_CONTRACT.check(wrong_default)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that ignores the default argument.
        pass
    else:
        raise AssertionError("the clause accepted a default-ignoring body")


def test_the_contract_refuses_the_unclamped_mutation():
    def unclamped(cache: pd.DataFrame, default: float = 0.25):
        """Bad: no [0.05, 0.50] clamp, returns the raw logistic rate."""
        if "return_1d" not in cache.columns or "volume" not in cache.columns:
            return default
        returns = cache["return_1d"].dropna()
        volume = cache["volume"].dropna()
        if len(returns) < 20 or len(volume) < 20:
            return default
        aligned = pd.DataFrame(
            {
                "abs_ret": returns.abs(),
                "dollar_vol": volume * cache.get("close", pd.Series(1.0, index=cache.index)),
            }
        ).dropna()
        if len(aligned) < 20 or (aligned["dollar_vol"] < 1e-6).all():
            return default
        amihud = float((aligned["abs_ret"] / aligned["dollar_vol"].clip(lower=1e-6)).mean())
        return round(1.0 / (1.0 + 10.0 * amihud * 1e6), 4)

    assert unclamped(_LIQUID) != compute_adaptive_participation_rate(_LIQUID)
    try:
        PARTICIPATION_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse an unclamped body.
        pass
    else:
        raise AssertionError("the clause accepted an unclamped rate")


def test_the_contract_refuses_the_wrong_logistic_scale_mutation():
    def wrong_scale(cache: pd.DataFrame, default: float = 0.25):
        """Bad: omits the 1e6 scale -- 1/(1+10*amihud) instead of 1/(1+10*amihud*1e6)."""
        if "return_1d" not in cache.columns or "volume" not in cache.columns:
            return default
        returns = cache["return_1d"].dropna()
        volume = cache["volume"].dropna()
        if len(returns) < 20 or len(volume) < 20:
            return default
        aligned = pd.DataFrame(
            {
                "abs_ret": returns.abs(),
                "dollar_vol": volume * cache.get("close", pd.Series(1.0, index=cache.index)),
            }
        ).dropna()
        if len(aligned) < 20 or (aligned["dollar_vol"] < 1e-6).all():
            return default
        amihud = float((aligned["abs_ret"] / aligned["dollar_vol"].clip(lower=1e-6)).mean())
        rate = 1.0 / (1.0 + 10.0 * amihud)
        rate = max(0.05, min(0.50, rate))
        return round(rate, 4)

    assert wrong_scale(_MID40) != compute_adaptive_participation_rate(_MID40)
    try:
        PARTICIPATION_CONTRACT.check(wrong_scale)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong logistic scale.
        pass
    else:
        raise AssertionError("the clause accepted the wrong logistic scale")
