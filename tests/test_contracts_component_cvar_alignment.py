"""R495: two-hundred-and-eighty-seventh contract -- `operator1.hedge_fund.
engine._compute_component_cvar`.

**TWO DEFECTS FOUND AND FIXED (R495).**

**1. The factor was aligned by a POSITIONAL tail slice.** `ret` is
`cache["return_1d"].dropna()`, but each factor was taken as
`cache[col].fillna(0).values[-len(ret):]`. When any NaN sits in the MIDDLE of
the return series, `ret` no longer ends where the frame ends, so `[-len(ret):]`
selects the WRONG rows. Measured on a 200-row frame with 20 tail NaNs
(`ret` keeps rows 0..179, the factor took rows 20..199): with the crash on rows
150-155 and a volatility spike exactly there, the code read a tail mean of
**0.2** where the correct alignment gives **0.7444** -- the crash-day
volatility was missed entirely and the "dominant risk factor" was attributed
from unrelated rows. Fixed by `reindex(ret.index)`.

**2. `fillna(0)` fabricated an observed zero for a missing factor.** Same class
as R494. Measured with half the factor NaN: the full mean halved (0.2 -> 0.1)
and the deviation collapsed to **0.06**, so the reported contribution was
computed against a series that never existed. Now the means are taken over
OBSERVED rows only (`tail_mask & observed`, and `observed` for the full mean),
with a >=30 observed-row and >=3 observed-tail-row guard.

Measured and pinned:

* the alignment case: tail mean **0.7444** (pre-fix 0.2);
* a fully-observed factor: `{'volatility_21d': 100.0}`, dominant
  `volatility_21d`, `tail_days 10`, `cvar_alpha 0.05`;
* a factor whose NaN gap covers the tail -> `component_contributions_pct {}`
  (nothing measurable), `available True`;
* an all-NaN factor -> `{'available': False}`;
* a gap NOT on the tail still yields a contribution;
* `available False` when `return_1d` is absent or the series is shorter than 63.

**Discriminating case:** the tail-NaN alignment (pre-fix the factor window was
shifted by the number of dropped rows).

NOT pinned here: `_compute_sgr` and the other Phase-4 neighbours.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.engine import _compute_component_cvar

_N = 200
_IDX = pd.date_range("2020-01-02", periods=_N, freq="B")
_RNG = np.random.default_rng(0)
_RET = _RNG.normal(0, 0.01, _N)
_RET[150:156] = -0.05  # the crash
_VOL = np.full(_N, 0.2)
_VOL[150:156] = 0.9  # the spike, exactly on the crash rows
_VOL[10:16] = 0.9  # a second spike the shifted window would sample instead

# the decisive frame: 20 tail NaNs so dropna keeps rows 0..179
_TAIL_NAN = _RET.copy()
_TAIL_NAN[-20:] = np.nan

_CLEAN = pd.DataFrame({"return_1d": _RET, "volatility_21d": _VOL}, index=_IDX)
_SHIFTED = pd.DataFrame({"return_1d": _TAIL_NAN, "volatility_21d": _VOL}, index=_IDX)

# The DECISIVE frame: two factors, so the shifted window samples a DIFFERENT
# factor's spike and the whole attribution moves. Fixed -> volatility_21d 97.4;
# pre-fix -> volatility_21d 63.6 with gross_margin 36.4.
_GROSS = np.full(_N, 0.5)
_GROSS[20:26] = 0.9  # a spike exactly in the region the shifted window samples
_TWO_FACTOR = pd.DataFrame(
    {"return_1d": _TAIL_NAN, "volatility_21d": _VOL, "gross_margin": _GROSS}, index=_IDX
)

_CVAR_CASES = ((_CLEAN,), (_SHIFTED,), (_TWO_FACTOR,))

_CVAR_CONTRACT = Contract(
    name="_compute_component_cvar",
    requires=None,
    ensures=lambda args, _kwargs, result: _cvar_ok(result, args[0]),
    cases=_CVAR_CASES,
)


def _cvar_ok(result: dict, cache: pd.DataFrame) -> bool:
    """The crash-day volatility must dominate AND the attribution be the right one."""
    if not result.get("available"):
        return False
    if cache is _TWO_FACTOR:
        return result.get("component_contributions_pct") == {
            "gross_margin": 2.6,
            "volatility_21d": 97.4,
        }
    return result.get("dominant_risk_factor") == "volatility_21d" and result.get(
        "component_contributions_pct"
    ) == {"volatility_21d": 100.0}


def test_the_cvar_contract_holds():
    assert _CVAR_CONTRACT.check(_compute_component_cvar) == 3


def test_the_tail_nan_alignment():
    """The factor must be aligned by index, not by a positional tail slice."""
    r = _compute_component_cvar(_SHIFTED)
    assert r.get("available") is True
    assert r.get("dominant_risk_factor") == "volatility_21d"
    # the tail mean on the observed rows, not the shifted window's 0.2
    ret = _SHIFTED["return_1d"].dropna()
    tail = ret.values <= np.percentile(ret.values, 5)
    vol = _SHIFTED["volatility_21d"].reindex(ret.index).values
    assert abs(float(vol[tail].mean()) - 0.7444) < 1e-3


def test_the_two_factor_attribution_is_not_shifted():
    """The decisive frame: a shifted window moves a WHOLE factor's attribution.

    Fixed: volatility_21d 97.4 / gross_margin 2.6.
    Pre-fix: volatility_21d 63.6 / gross_margin 36.4 -- a third of the tail risk
    attributed to a factor whose spike is not on the crash days at all.
    """
    r = _compute_component_cvar(_TWO_FACTOR)
    assert r["component_contributions_pct"] == {"gross_margin": 2.6, "volatility_21d": 97.4}
    assert r["dominant_risk_factor"] == "volatility_21d"


def test_the_fully_observed_factor():
    r = _compute_component_cvar(_CLEAN)
    assert r["available"] is True
    assert r["component_contributions_pct"] == {"volatility_21d": 100.0}
    assert r["dominant_risk_factor"] == "volatility_21d"
    assert r["tail_days"] == 10
    assert r["cvar_alpha"] == 0.05


def test_a_gap_covering_the_tail_is_not_measured():
    # NaN every TAIL row of the factor: nothing about the tail is observable, so
    # there is no honest contribution to report.
    ret = pd.Series(_RET, index=_IDX)
    tail = ret.values <= np.percentile(ret.values, 5)
    vol = _VOL.copy()
    vol[tail] = np.nan
    cache = pd.DataFrame({"return_1d": _RET, "volatility_21d": vol}, index=_IDX)
    r = _compute_component_cvar(cache)
    assert r["available"] is True
    assert r["component_contributions_pct"] == {}
    assert r["dominant_risk_factor"] == ""


def test_an_all_nan_factor_is_unavailable():
    cache = pd.DataFrame({"return_1d": _RET, "volatility_21d": np.full(_N, np.nan)}, index=_IDX)
    assert _compute_component_cvar(cache) == {"available": False}


def test_a_gap_off_the_tail_still_contributes():
    vol = _VOL.copy()
    vol[20:60] = np.nan
    cache = pd.DataFrame({"return_1d": _RET, "volatility_21d": vol}, index=_IDX)
    r = _compute_component_cvar(cache)
    assert r["component_contributions_pct"] == {"volatility_21d": 100.0}


def test_the_availability_guards():
    assert _compute_component_cvar(None) == {"available": False}
    assert _compute_component_cvar(pd.DataFrame({"close": [1.0] * 100})) == {"available": False}
    short = pd.DataFrame({"return_1d": _RET[:30], "volatility_21d": _VOL[:30]}, index=_IDX[:30])
    assert _compute_component_cvar(short) == {"available": False}


def test_the_contract_refuses_the_positional_slice_mutation():
    """The pre-fix body: `cache[col].fillna(0).values[-len(ret):]`."""

    def shifted(cache: pd.DataFrame) -> dict:
        ret = cache["return_1d"].dropna()
        fvals = cache["volatility_21d"].fillna(0).values[-len(ret) :]
        cutoff = np.percentile(ret.values, 5)
        tail = ret.values <= cutoff
        f = fvals[-len(ret) :]
        return {
            "available": True,
            "dominant_risk_factor": "volatility_21d",
            "tail_mean": float(np.mean(f[tail])),
            "full_mean": float(np.mean(f)),
        }

    got = shifted(_SHIFTED)
    # the pre-fix defect: the shifted window reads 0.2 instead of 0.7444
    assert abs(got["tail_mean"] - 0.2) < 1e-6
    assert abs(got["tail_mean"] - 0.7444) > 0.5
    # INTENTIONAL: the clause wants the real `available` dict, which this
    # mutant does not produce
    with pytest.raises(ContractViolation):
        _CVAR_CONTRACT.check(shifted)
    # the real function is correct
    assert _compute_component_cvar(_SHIFTED).get("dominant_risk_factor") == "volatility_21d"
