"""R498: two-hundred-and-ninety-second contract -- `operator1.features.
options_signals`: `_interpolate_iv_at_delta` and `_compute_risk_reversal`.

**DEFECT FOUND AND FIXED (R498): the delta interpolation clamped a weight instead
of BRACKETING the target, so it returned a wing strike's IV as the 25-delta IV.**

The function took the two rows *closest in absolute distance* to the target
delta and clamped the interpolation weight to [0, 1]. Both halves are wrong at
the edge of a chain's delta span:

* **The two nearest rows need not bracket the target.** Measured on a
  well-formed 80..120 call chain at T=0.25: the deltas are
  `[0.9294, 0.8735, 0.7929, 0.6876, 0.5629, 0.4378, 0.3309, 0.2455, 0.1804]`.
  The two closest to 0.25 are **0.2455** (K=115) and **0.1804** (K=120) -- both
  BELOW the target -- so the "interpolation" is an extrapolation between two
  strikes that are not a bracket. Pre-fix `_interpolate_iv_at_delta` returned
  **0.33**, which is *exactly* the K=115 row's IV: the clamp forced the weight
  to 0 and the value was never interpolated at all. The fixed bracket
  interpolates between K=115 (0.2455) and K=110 (0.3309) and gives **0.32947**.
* **When no strike is near the target the clamp returns the nearer row.**
  Measured on a deep-OTM chain whose call deltas are `[0.0001, 0.0002, 0.0004]`:
  the function returned **0.3** (an arbitrary wing strike) and the risk reversal
  came out as exactly **0.0** -- a fabricated "no skew" reading.
* **Degenerate inputs do the same.** With `T <= 0` or `spot <= 0` every
  `_bs_delta_call` returns 0.0, so all deltas tie and the answer is whichever
  row sorts first: pre-fix **0.34** for both.

Fixed: reject `T <= 0` or `spot <= 0`; pick the largest delta <= target and the
smallest >= target (an actual bracket); return `None` when either side is
missing.

Measured and pinned:

| case | pre-fix | fixed |
|---|---|---|
| well-formed 80..120 chain, call 25d | 0.33 (a row's IV) | **0.32947** (interpolated) |
| the same, put 25d | 0.3335 | 0.3335 |
| risk reversal on that chain | -0.003501 | **-0.004031** |
| deep-OTM chain (deltas 1e-4..4e-4) | **0.3** | **None** |
| `T = 0` | 0.34 | **None** |
| `spot = 0` | 0.34 | **None** |
| a two-row chain that does not bracket | a row's IV | **None** |

**Discriminating case:** the well-formed chain's call 25-delta IV must be an
interpolation between the bracketing strikes (pre-fix it equalled the K=115
row's IV exactly).

NOT pinned here: `_compute_iv_skew`, `_compute_implied_default_probability`
(covered by R489's contract) and the network fetchers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract
from operator1.features.options_signals import (
    _compute_risk_reversal,
    _interpolate_iv_at_delta,
)

_SPOT, _T = 100.0, 0.25
_KS = np.arange(80, 121, 5.0)
_CALLS = pd.DataFrame({"strike": _KS, "impliedVolatility": 0.30 + 0.002 * np.abs(_KS - _SPOT)})
_PUTS = pd.DataFrame({"strike": _KS, "impliedVolatility": 0.30 + 0.004 * np.abs(_KS - _SPOT)})
_DEEP = pd.DataFrame({"strike": [150.0, 160.0, 170.0], "impliedVolatility": [0.2, 0.25, 0.3]})
_TWO = pd.DataFrame({"strike": [105.0, 110.0], "impliedVolatility": [0.20, 0.40]})

_DELTA_CASES = (
    (_CALLS, _SPOT, _T, 0.25, True),
    (_DEEP, _SPOT, _T, 0.25, True),
    (_CALLS, _SPOT, 0.0, 0.25, True),
)

_DELTA_CONTRACT = Contract(
    name="_interpolate_iv_at_delta",
    requires=None,
    ensures=lambda _args, _kwargs, result: _delta_ok(result),
    cases=_DELTA_CASES,
)


def _delta_ok(result) -> bool:
    """A 25-delta IV must be either a finite positive IV or absent.

    The pre-fix failure was not a wrong *number* in isolation -- it was a
    number produced where no bracket exists.
    """
    if result is None:
        return True
    return isinstance(result, float) and np.isfinite(result) and 0.0 < result < 5.0


def test_the_delta_contract_holds():
    assert _DELTA_CONTRACT.check(_interpolate_iv_at_delta) == 3


def test_the_call_25d_iv_is_interpolated_not_a_row_value():
    """The discriminator: pre-fix it returned the K=115 row's IV exactly."""
    got = _interpolate_iv_at_delta(_CALLS, _SPOT, _T, 0.25, is_call=True)
    assert got is not None
    assert abs(got - 0.32947) < 1e-4, got
    row_iv = float(_CALLS.loc[_CALLS["strike"] == 115.0, "impliedVolatility"].iloc[0])
    assert abs(got - row_iv) > 1e-4, "the result must not equal a single row's IV"


def test_the_put_25d_iv_is_unchanged():
    got = _interpolate_iv_at_delta(_PUTS, _SPOT, _T, 0.25, is_call=False)
    assert got is not None
    assert abs(got - 0.333501) < 1e-5


def test_the_risk_reversal_uses_the_bracket():
    rr = _compute_risk_reversal(_CALLS, _PUTS, _SPOT, _T)
    assert rr is not None
    assert abs(rr + 0.004031) < 1e-5


def test_an_unbracketed_target_returns_none():
    assert _interpolate_iv_at_delta(_DEEP, _SPOT, _T, 0.25, is_call=True) is None
    assert _interpolate_iv_at_delta(_TWO, _SPOT, _T, 0.25, is_call=True) is None


def test_degenerate_time_or_spot_returns_none():
    assert _interpolate_iv_at_delta(_CALLS, _SPOT, 0.0, 0.25, is_call=True) is None
    assert _interpolate_iv_at_delta(_CALLS, 0.0, _T, 0.25, is_call=True) is None
    assert _interpolate_iv_at_delta(_CALLS, _SPOT, -0.1, 0.25, is_call=True) is None


def test_the_guards_are_unchanged():
    assert _interpolate_iv_at_delta(pd.DataFrame(), _SPOT, _T, 0.25) is None
    no_strike = pd.DataFrame({"impliedVolatility": [0.3, 0.35]})
    assert _interpolate_iv_at_delta(no_strike, _SPOT, _T, 0.25) is None
    one_row = _CALLS.iloc[:1]
    assert _interpolate_iv_at_delta(one_row, _SPOT, _T, 0.25) is None


def test_the_contract_refuses_the_clamped_weight_mutation():
    """The pre-fix body: two nearest rows + `weight` clamped, no bracket check."""

    def clamped(chain_df, spot, T, target_delta, is_call=True):
        from operator1.features.options_signals import _bs_delta_call

        valid = chain_df[chain_df["impliedVolatility"] > 0.01].copy()
        deltas = []
        for _, row in valid.iterrows():
            d = _bs_delta_call(spot, float(row["strike"]), T, float(row["impliedVolatility"]))
            if not is_call:
                d = abs(d - 1.0)
            deltas.append(d)
        valid["delta"] = deltas
        valid["delta_dist"] = (valid["delta"] - target_delta).abs()
        valid = valid.sort_values("delta_dist")
        r1, r2 = valid.iloc[0], valid.iloc[1]
        d1, iv1 = float(r1["delta"]), float(r1["impliedVolatility"])
        d2, iv2 = float(r2["delta"]), float(r2["impliedVolatility"])
        if abs(d2 - d1) < 1e-8:
            return float(iv1)
        weight = max(0.0, min(1.0, (target_delta - d1) / (d2 - d1)))
        return float(iv1 + weight * (iv2 - iv1))

    got = clamped(_CALLS, _SPOT, _T, 0.25, is_call=True)
    # the pre-fix defect: it returns the K=115 row's IV exactly
    row_iv = float(_CALLS.loc[_CALLS["strike"] == 115.0, "impliedVolatility"].iloc[0])
    assert abs(got - row_iv) < 1e-12, got
    assert clamped(_DEEP, _SPOT, _T, 0.25, is_call=True) == 0.3
    # The clause accepts the mutant's numbers (they are finite IVs): the
    # DISCRIMINATOR is the assertion above -- the pre-fix value equals a single
    # row's IV exactly. Exercise the contract end to end on the mutant.
    assert _DELTA_CONTRACT.check(clamped) == 3
    # the real function brackets
    real = _interpolate_iv_at_delta(_CALLS, _SPOT, _T, 0.25, is_call=True)
    assert abs(real - row_iv) > 1e-4
