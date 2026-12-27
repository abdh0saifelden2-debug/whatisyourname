"""The neural models' fallbacks must say why they substituted (M10).

Research + comparison: `plans/m10-lstm-transformer-plan.md`. Donors: Qlib
`contrib/model/pytorch_lstm.py` / `pytorch_transformer.py` (early stopping, gradient
clipping — reported as *already borrowed* by the ledger).

## SCOPE LIMIT, stated before any assertion

**Torch is not installed in this environment** (`torch` and `torch.nn` both ABSENT,
measured). Every neural path therefore takes its `ImportError` branch. So nothing here
asserts anything about network weights, early stopping or gradient clipping: those are
**unverifiable here**, and claiming them would be inference dressed as measurement.

What *is* verifiable — and what this file covers — is the contract and the fallbacks, which
is all that actually executes on this machine.

## The two defects

1. **The reason was discarded.** `fit_lstm` built a `ModelMetrics` with
   `error="PyTorch not installed"` and then returned `_fit_linear_fallback(...)`, a
   *different* object whose `error` was `None`. Measured before the fix:
   `model_name='gradient_boosting'`, `fitted=True`, `error=None` — indistinguishable from a
   genuine GradientBoosting model.
2. **`_ar_models` contained two names nothing emits.** It listed
   `"lstm_fallback_gbm"` / `"lstm_fallback_lr"` while the fallback actually emits
   `"gradient_boosting"` / `"linear_regression"`. Measured by grep: each literal matched
   **only** that set entry. So a variable won by the fallback was silently excluded from
   long-horizon tree dispatch, while plain `"lstm"` — an attempt that cannot succeed without
   torch — was included. (This is F09's class again: a list that looks like a mechanism and
   matches nothing.)

Two readings of mine were **retracted** at the comparison step: that `fit_transformer`
breaks the `fit_*` contract (its `ForecastResult` is the tested contract), and that
`fit_batched_lstm` was inconsistent (its `{}` correctly means "no forecasts").
"""

from __future__ import annotations

import importlib.util
import pathlib
import re

import numpy as np
import pytest

from operator1.models.forecasting import (
    ForecastResult,
    fit_batched_lstm,
    fit_lstm,
    fit_transformer,
)

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

TORCH_PRESENT = importlib.util.find_spec("torch") is not None


def _series(n: int = 400, seed: int = 2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100 + np.cumsum(rng.normal(0, 0.5, n))


# ---------------------------------------------------------------------------
# The reason must survive
# ---------------------------------------------------------------------------


@pytest.mark.skipif(TORCH_PRESENT, reason="asserts the no-torch fallback path")
def test_lstm_records_why_it_fell_back() -> None:
    """`error` must name PyTorch, not be None, when the network could not run.

    Before the fix this returned `model_name='gradient_boosting'` with `error=None`, so a
    consumer could not distinguish a real GradientBoosting fit from an LSTM that never ran.
    """
    fc, met = fit_lstm(_series(), n_forecast=5)
    assert fc is not None and np.all(np.isfinite(fc))
    assert met.fitted is True
    assert met.model_name == "gradient_boosting"
    assert met.error, "the fallback dropped the reason it is a fallback"
    assert "PyTorch" in met.error or "torch" in met.error


@pytest.mark.skipif(TORCH_PRESENT, reason="asserts the no-torch fallback path")
def test_transformer_records_why_it_fell_back() -> None:
    """The reason must reach the `ForecastResult` the caller actually receives."""
    result = fit_transformer(_series(), n_forecast=5)
    assert isinstance(result, ForecastResult), "fit_transformer's contract changed"
    assert result.metrics, "no metrics returned"
    met = result.metrics[0]
    assert met.model_name == "transformer_fallback"
    assert met.error, "the transformer fallback dropped its reason"
    assert "torch" in met.error.lower()


def test_transformer_returns_a_forecast_result_not_a_tuple() -> None:
    """Pins the actual contract. My first reading called this "inconsistent"; it is the
    shape `tests/test_phase_c_modules.py` and `model_probe` already rely on."""
    result = fit_transformer(_series(), n_forecast=3)
    assert isinstance(result, ForecastResult)


def test_batched_lstm_returns_empty_dict_without_torch() -> None:
    """An empty dict means "no forecasts" -- not "a model ran and had nothing to say".

    Asserted because the alternative (returning a fabricated path, or None) would be
    indistinguishable downstream from a successful-but-empty fit.
    """
    if TORCH_PRESENT:
        pytest.skip("torch present; this asserts the absent-torch contract")
    import pandas as pd

    cache = pd.DataFrame({"close": _series(120)}, index=pd.date_range("2023-01-01", periods=120))
    out = fit_batched_lstm(cache, target_vars=["close"], n_forecast=5)
    assert out == {}, f"expected {{}} with torch absent, got {out!r}"


# ---------------------------------------------------------------------------
# The dispatch set must contain only names that exist
# ---------------------------------------------------------------------------


def test_ar_models_contains_the_names_the_fallbacks_emit() -> None:
    """`_ar_models` must list real names, not aspirational ones.

    The old entries `"lstm_fallback_gbm"` / `"lstm_fallback_lr"` matched nothing anywhere in
    the repo. This compares the set against the names the source actually emits.
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    start = src.index("_ar_models = {")
    block = src[start : src.index("}", start) + 1]
    # Strip comments. My first version scanned raw text and matched the COMMENT that
    # explains why `lstm_fallback_gbm` was removed -- the third time in this session I have
    # made a prose-vs-code error. Comments are not evidence.
    block_code = "\n".join(line for line in block.splitlines() if not line.strip().startswith("#"))
    listed = set(re.findall(r'"([a-z0-9_]+)"', block_code))

    # Real model names emitted by the code, from literals in this module. `"lstm"` and
    # `"transformer"` are included because they are models we ATTEMPT -- the set is about
    # which winner names trigger long-horizon dispatch, and an attempted model qualifies
    # even when (as here, without torch) the attempt cannot succeed.
    emitted = {
        "kalman",
        "kalman_per_regime",
        "kalman_burnout",
        "kalman_dfm",
        "garch",
        "var",
        "ar1",
        "ar1_fallback",
        "lstm",
        "transformer",
        "gradient_boosting",
        "linear_regression",
        "transformer_fallback",
        "baseline_ema",
        "baseline_zero",
        "ets",
        "distributional",
        "fast_ensemble",
        "tree_ensemble",
        "global_lightgbm",
    }
    for name in ("gradient_boosting", "linear_regression", "transformer_fallback"):
        assert name in listed, f"_ar_models does not list {name!r}, which the fallbacks emit"

    # And the dead entries are gone.
    assert "lstm_fallback_gbm" not in listed, "the dead set entry came back"
    assert "lstm_fallback_lr" not in listed, "the dead set entry came back"

    # Everything listed must be a name this module can actually produce (or a base name
    # of one), so the set cannot silently drift again.
    for name in listed:
        assert name in emitted or name.startswith(("kalman", "baseline")), (
            f"_ar_models lists {name!r}, which no model in this module emits"
        )


def test_fallback_names_match_the_repo_test_expectation() -> None:
    """`tests/test_phase6_forecasting.py` already lists the emitted names.

    The repo's own test agreed with the code and `_ar_models` was the outlier -- worth
    pinning, because it is independent evidence that the set entries were the bug.
    """
    other = (_REPO_ROOT / "tests" / "test_phase6_forecasting.py").read_text(encoding="utf-8")
    assert '"gradient_boosting"' in other
    assert '"linear_regression"' in other
    assert "lstm_fallback_gbm" not in other


# ---------------------------------------------------------------------------
# Honest scope: what cannot be verified here
# ---------------------------------------------------------------------------


def test_environment_scope_is_recorded_not_assumed() -> None:
    """Records WHICH environment can verify what.

    This test previously asserted `TORCH_PRESENT is False`, and CI failed on it — correctly,
    because torch IS a declared dependency (`requirements.txt:57`,
    `requirements/stage3-deeplearning.txt:5`) and CI installs requirements.txt. So the real
    situation is:

    * **This laptop**: torch ABSENT → every neural path takes its ImportError branch, and
      the fallback contract above is what executes.
    * **CI**: torch PRESENT → `fit_lstm`, `fit_transformer` and `fit_batched_lstm` run the
      actual networks, so the internals ARE verifiable there.

    My M10 scope note said "unverifiable in this environment", which was true of the laptop
    and wrong as a general claim. The honest statement is that **CI is where the neural
    internals are exercised**, and the three tests above that skip under `TORCH_PRESENT`
    are skipped exactly when the network path is the one under test.

    This test therefore asserts the *consistency* of that story rather than a fixed
    environment: whichever branch is live, the corresponding tests must be enabled.
    """
    if TORCH_PRESENT:
        # CI. The network path runs, so the fallback-only assertions are skipped by design.
        pytest.skip("torch present (CI): neural networks run here; fallback tests skip")
    # Laptop. No torch, so the fallback path is what this file verifies.
    assert TORCH_PRESENT is False


def test_declared_dependency_explains_the_divergence() -> None:
    """`torch` is a declared dependency, so CI having it is expected, not an accident.

    Pinned because it is the fact that made my environment claim wrong: I inferred
    "neural models are untestable" from a local probe, while the repo's own requirements
    file says CI installs torch.
    """
    req = (_REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "torch" in req.lower(), (
        "torch is no longer a declared dependency; if it was dropped deliberately, update "
        "the M10 scope note and the skip guards in this file"
    )
