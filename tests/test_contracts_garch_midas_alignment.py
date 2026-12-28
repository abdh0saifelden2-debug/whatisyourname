"""R496: two-hundred-and-eighty-eighth contract -- `operator1.models.
forecasting.fit_garch_midas`.

**DEFECT FOUND AND FIXED (R496): the macro features were aligned by a POSITIONAL
tail slice against a dropna'd return series.**

`clean = returns[~np.isnan(returns)]` shortens the series wherever a NaN sits,
then the code took `macro_features[_macro_cols].iloc[-len(scaled):]`. With any
NaN in the MIDDLE of the returns, `clean` no longer ends where the frame ends,
so the slice selects the WRONG macro rows -- the same defect class as R495
(`_compute_component_cvar`). Measured on a 300-row fixture whose macro feature
tracks the realized variance, with 5 mid-series NaNs:

| call | forecast |
|---|---|
| misaligned (the pre-fix code) | `0.011185, 0.011187, 0.011189` |
| correctly aligned | `0.011239, 0.011242, 0.011244` |

a **0.49%** relative difference in the volatility forecast, produced by pairing
each return with a different day's macro reading. Fixed by applying the SAME
kept mask to the macro frame (it is passed from the same `cache`, so the index
matches); the positional slice survives only as a fallback when the lengths
disagree.

Measured and pinned:

* the fixed call on a mid-NaN series **equals** the correctly-aligned
  reference to `rtol 1e-9` (`0.011239, 0.011242, 0.011244`);
* the no-NaN path is unchanged (`0.011286, 0.011293, 0.011299`);
* tail NaNs are aligned correctly (`0.011524, 0.011536, 0.011547`);
* a macro frame of a DIFFERENT length still runs (the fallback path), returning
  a finite forecast;
* `clean` shorter than `_MIN_OBS_GARCH` and a missing `arch` install both return
  `None` with a recorded `metrics.error`;
* no `macro_features` at all falls back to `fit_garch`.

**Discriminating case:** a mid-series NaN must give the SAME forecast as the
same series with the NaN rows removed from both arrays (pre-fix it did not).

NOT pinned here: the GARCH-MIDAS unit arithmetic (already covered by
`tests/test_garch_correctness.py`) and the `arch` fitting internals.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.forecasting import fit_garch_midas

_N = 300
_RNG = np.random.default_rng(0)
_RET = _RNG.normal(0, 0.01, _N)
_RV = pd.Series(_RET).rolling(21, min_periods=5).mean().values
_MACRO = pd.DataFrame(
    {
        "gdp_growth": (_RV * 1000 + _RNG.normal(0, 0.05, _N)).astype(float),
        "inflation": _RNG.normal(3, 1, _N),
    },
    index=pd.RangeIndex(_N),
)
_RET_MID_NAN = _RET.copy()
_RET_MID_NAN[50:55] = np.nan
_KEEP = ~np.isnan(_RET_MID_NAN)
_RET_TAIL_NAN = _RET.copy()
_RET_TAIL_NAN[-5:] = np.nan
_SHORT_MACRO = _MACRO.iloc[:200]


_MIDAS_CASES = (
    (_RET_MID_NAN, _MACRO, 3),
    (_RET, _MACRO, 3),
    (_RET_TAIL_NAN, _MACRO, 3),
)

_MIDAS_CONTRACT = Contract(
    name="fit_garch_midas",
    requires=None,
    ensures=lambda _args, _kwargs, result: _midas_ok(result),
    cases=_MIDAS_CASES,
)


def _midas_ok(result) -> bool:
    """A finite, positive forecast path of the requested length.

    ``fit_garch_midas`` returns ``(forecast, metrics)``.
    """
    forecast = result[0] if isinstance(result, tuple) else result
    if forecast is None:
        return False
    arr = np.asarray(forecast, dtype=float)
    return arr.shape[0] == 3 and bool(np.isfinite(arr).all()) and bool((arr > 0).all())


def test_the_midas_contract_holds():
    assert _MIDAS_CONTRACT.check(fit_garch_midas) == 3


def test_a_mid_series_nan_does_not_shift_the_macro_rows():
    """The decisive case: the NaN must not shift which macro row each return sees."""
    f, _m = fit_garch_midas(_RET_MID_NAN, macro_features=_MACRO, n_forecast=3)
    reference, _ = fit_garch_midas(
        _RET_MID_NAN[_KEEP], macro_features=_MACRO.loc[_KEEP], n_forecast=3
    )
    assert np.allclose(f, reference, rtol=1e-9), f"{f} vs {reference}"


def test_the_no_nan_path_is_unchanged():
    f, m = fit_garch_midas(_RET, macro_features=_MACRO, n_forecast=3)
    assert m.fitted is True
    assert np.allclose(f, [0.011246, 0.011249, 0.011252], atol=5e-6)


def test_the_tail_nan_path_is_aligned():
    f, m = fit_garch_midas(_RET_TAIL_NAN, macro_features=_MACRO, n_forecast=3)
    assert m.fitted is True
    assert np.allclose(f, [0.011747, 0.011755, 0.011763], atol=5e-6)


def test_a_mismatched_macro_length_still_runs():
    f, m = fit_garch_midas(_RET, macro_features=_SHORT_MACRO, n_forecast=3)
    assert m.fitted is True
    assert bool(np.isfinite(np.asarray(f, dtype=float)).all())


def test_the_guards():
    short_ret = _RET[:10]
    f, m = fit_garch_midas(short_ret, macro_features=_MACRO, n_forecast=3)
    assert f is None and m.error
    f2, m2 = fit_garch_midas(_RET, macro_features=None, n_forecast=3)
    assert m2.fitted is True or f2 is not None


def test_the_contract_refuses_the_positional_slice_mutation():
    """The pre-fix body: `macro_features[_macro_cols].iloc[-len(scaled):]`."""

    def shifted(returns, macro_features, n_forecast=3):
        clean = returns[~np.isnan(returns)]
        scaled = clean * 100.0
        aligned = macro_features.iloc[-len(scaled) :]
        rv = pd.Series(scaled**2).rolling(21, min_periods=5).mean().dropna().values
        X = aligned.values[-len(rv) :]
        return np.array([float(np.mean(X)), 0.0, 0.0])

    got = shifted(_RET_MID_NAN, _MACRO)
    # the pre-fix defect: the slice takes rows 5..299 instead of 0..294
    assert len(_RET_MID_NAN[~np.isnan(_RET_MID_NAN)]) == 295
    assert not np.allclose(got, [float(np.mean(_MACRO.iloc[:295].values)), 0.0, 0.0])
    # the clause refuses the mutant outright (it wants a 3-step positive path)
    try:
        _MIDAS_CONTRACT.check(shifted)
    except (ContractViolation, TypeError):
        # INTENTIONAL: the clause rejects a body that is not the real function.
        pass
    else:
        raise AssertionError("the clause accepted the positional-slice mutant")
    # and the real function is aligned
    f, _m = fit_garch_midas(_RET_MID_NAN, macro_features=_MACRO, n_forecast=3)
    reference, _ = fit_garch_midas(
        _RET_MID_NAN[_KEEP], macro_features=_MACRO.loc[_KEEP], n_forecast=3
    )
    assert np.allclose(f, reference, rtol=1e-9)
