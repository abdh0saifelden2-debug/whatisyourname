"""R98: the Dynamic Factor Model must be reachable from the forward pass.

`fit_dynamic_factor` (132 LOC) is a working multi-variable DFM -- measured `fitted=True`,
RMSE 15.77, real forecasts -- but it was called by nothing, because the forward pass
consumes `BaseModelWrapper` objects that answer `predict(state_t)` one step at a time
while `fit_dynamic_factor` does a BATCH fit and returns a whole horizon.

`DFMWrapper` is the adapter. Without it the DFM could not participate no matter how
correct it was, which is why "wire the result through" was not a one-line change.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.models.forecasting import DFMWrapper, _init_model_wrappers


def _frame(n: int = 300, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    f1 = np.cumsum(rng.normal(0, 1, n))  # one latent factor driving all three series
    return pd.DataFrame(
        {
            "close": 100 + f1 * 2 + rng.normal(0, 0.5, n),
            "volume": 5e6 + f1 * 1e5 + rng.normal(0, 1e4, n),
            "return_1d": f1 * 0.001 + rng.normal(0, 0.002, n),
        }
    )


def test_the_wrapper_fits_on_a_multivariate_frame() -> None:
    w = DFMWrapper(_frame(), "close", n_factors=2)
    assert w._fitted, "DFMWrapper did not fit a 3-variable frame it should handle"


def test_predict_returns_one_finite_step() -> None:
    """The forward pass contract is ONE step; a whole-horizon array would break it."""
    w = DFMWrapper(_frame(), "close")
    out = w.predict(np.zeros(3))
    assert out.shape == (1,), f"predict must return a single value, got shape {out.shape}"
    assert np.isfinite(out[0]), f"non-finite DFM prediction: {out[0]}"


def test_the_forecast_is_close_to_the_last_observation() -> None:
    """A DFM on a random walk must not diverge: a wild value means the adapter is wrong."""
    df = _frame()
    w = DFMWrapper(df, "close")
    pred = float(w.predict(np.zeros(3))[0])
    last = float(df["close"].iloc[-1])
    scale = float(df["close"].std()) or 1.0
    assert abs(pred - last) < 3 * scale, (
        f"DFM predicted {pred:.2f} against a last close of {last:.2f} "
        f"(series sd {scale:.2f}); that is not a plausible one-step forecast"
    )


def test_update_appends_and_does_not_fail() -> None:
    w = DFMWrapper(_frame(), "close")
    before = len(w._buffer)
    w.update(np.zeros(3), np.array([105.0, 5.1e6, 0.002]), {})
    assert len(w._buffer) == before + 1
    assert not w.failed_update, f"update failed: {w._update_error}"


def test_a_single_column_frame_is_not_offered() -> None:
    """A one-series DFM is unidentified; the wiring guard must skip it."""
    df = _frame()[["close"]]
    ws = _init_model_wrappers(df, "close", "tier1")
    assert "dfm" not in [w.name for w in ws], (
        "a single-column frame cannot support latent factors, yet a dfm wrapper appeared"
    )


def test_the_wrapper_reaches_the_model_bank() -> None:
    """Pre-fix this was the whole defect: nothing constructed it, so it never ran."""
    ws = _init_model_wrappers(_frame(), "close", "tier1")
    assert "dfm" in [w.name for w in ws], (
        f"dfm is absent from the model bank ({[w.name for w in ws]}); the DFM is still "
        f"unreachable from the forward pass"
    )


def test_predict_uses_the_batch_forecast_not_the_fallback() -> None:
    """A silent fallback would report the last close and look like a flat model.

    This is the defect the first delegating version had: `predict` still tested the old
    `self._result is None` attribute, which is always None after delegating to
    `fit_dynamic_factor`, so EVERY prediction took the last-observation fallback. The
    wrapper appeared to work while producing no model output at all.
    """
    df = _frame()
    w = DFMWrapper(df, "close")
    assert w._fitted, "precondition: the wrapper fitted"
    batch0 = float(w._last_batch_forecast[0])
    pred = float(w.predict(df.iloc[-1].values)[0])
    last = float(df["close"].iloc[-1])
    assert pred == batch0, (
        f"predict returned {pred} but the batch forecast's first step is {batch0}; "
        f"the wrapper fell back to the last observation ({last})"
    )
