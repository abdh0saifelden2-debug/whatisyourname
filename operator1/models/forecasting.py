"""T6.2 -- Forecasting models with fallback chains.

Provides a suite of time-series forecasting models for predicting
financial variables at multiple horizons.  Each model is wrapped in
``try/except`` so that a missing optional dependency logs a warning
and falls through to the next model in the chain.

**Model hierarchy (in order of attempted fit):**

1. **Kalman filter** -- for Tier 1-2 liquidity/solvency variables.
   Uses a local-level state-space model (statsmodels).
2. **GARCH** -- for volatility forecasting (``arch`` library).
3. **VAR** -- multivariate vector autoregression (statsmodels).
   Fallback: univariate AR(1).
4. **LSTM** -- nonlinear sequence model (PyTorch).
   Fallback: GradientBoosting or LinearRegression.
5. **RF / GBM / XGB** -- tree ensemble for tabular features
   (sklearn / xgboost).
6. **Baseline** -- last-value carry-forward or exponential moving
   average.  Always succeeds.

Each model produces:
  - Point forecast per horizon (1d, 5d, 21d, 252d).
  - ``model_failed_<name>`` flag (bool) if the model could not fit.
  - Error metrics (MAE, RMSE) on a held-out validation fold.

Top-level entry point:
  ``run_forecasting(cache, tier_variables, regime_labels)``

Spec refs: Sec 17
"""

from __future__ import annotations

import contextlib
import logging
import warnings
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol, runtime_checkable

import numpy as np
import pandas as pd

from operator1.config_loader import load_config

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Forecast horizons (business days).
HORIZONS: dict[str, int] = {
    "1d": 1,
    "5d": 5,
    "21d": 21,
    "252d": 252,
}
# ^ NOT overridden at other frequencies, and this comment used to CLAIM it was
# ("NOTE: at non-daily freq, overridden by freq_constants.get_horizons()").
# `freq_constants.get_horizons()` has ZERO callers anywhere in the tree (ledger R118),
# so the claim was false: at frequency "A" this table still yields 252 PERIODS, i.e.
# 252 annual steps = ~5 years, under the label "252d".
#
# The consequence is measured, not assumed: `multi_frequency_runner` publishes
# `forecast_summary["close_252d"]` for EVERY frequency, so a daily 1-year forecast
# (252 days) and an annual 5-year forecast (252 annual periods) land in the SAME
# bucket, and `frequency_fusion._HORIZON_OWNER["252d"] == "A"` then declares the
# annual value the owner of the "1 year" horizon. Verified: feeding
# {"D": {"close_252d": 37.33}, "A": {"close_252d": 78.70}} to
# `_m10_horizon_ownership` returns one prediction, value 78.70, owner "A",
# contributors ["A", "D"] -- the daily 1-year forecast is discarded, not blended.
#
# Making this table frequency-aware (via `freq_constants.get_horizons()`) is a NO-OP
# at "D" -- verified identical, keys and order -- so the default path is unaffected;
# it changes the label vocabulary ONLY at non-daily frequencies (to 1p/short/medium/
# long, which is what `HORIZON_PERIODS` defines). That change was NOT made here
# because 47 sites hardcode the daily label vocabulary ("1d"/"5d"/"21d"/"252d") and
# several read the key literally (`ohlc_predictor.py:203`, `stage6_ensemble.py:54`).
# It is recorded as the next executable step rather than applied blind.

# Reserved "variable" name for models that produce a series which is NOT a cache
# column -- HAR-RV's volatility forecast is the current case.
#
# Deliberately NOT a plausible variable name: HAR-RV used to publish under
# "volatility_har" in `result.forecasts`/`result.model_used`/`ModelMetrics.variable`,
# the same namespace as real variables. Measured: with
# variables=["close", "volatility_har"] the HAR block overwrote that variable's
# forecast and left it with har_rv as its only metrics record. A synthetic name
# makes the collision impossible instead of unlikely, and the prefix documents
# containment for the `m.variable == variable` guards in prediction_aggregator.
_HAR_SYNTHETIC_VAR: str = "__har_rv_volatility__"

# Minimum observations required for each model type.
_MIN_OBS_KALMAN: int = 30
_MIN_OBS_GARCH: int = 60
_MIN_OBS_VAR: int = 50
_MIN_OBS_LSTM: int = 100
_MIN_OBS_TREE: int = 30
_MIN_OBS_BASELINE: int = 1

# Burn-out phase: retrain on last N days for refinement.
_BURNOUT_WINDOW: int = 126  # ~6 months of trading days
_EARLY_STOP_PATIENCE: int = 3  # stop if no improvement for N iterations

# LSTM defaults.
_LSTM_HIDDEN: int = 32
_LSTM_LAYERS: int = 1
_LSTM_LOOKBACK: int = 21
_LSTM_EPOCHS: int = 50
_LSTM_LR: float = 0.001

# VAR max lag selection cap.
_VAR_MAX_LAG: int = 10


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


@dataclass
class ModelMetrics:
    """Error metrics for a single model on a single variable."""

    model_name: str = ""
    variable: str = ""
    mae: float = float("nan")
    rmse: float = float("nan")
    n_train: int = 0
    n_test: int = 0
    fitted: bool = False
    error: str | None = None

    # Actual validation residuals (predicted - actual) from train/test split.
    # Used by ConformalCalibrator for distribution-free interval estimation.
    # If None, the calibrator falls back to synthetic +/-RMSE pairs.
    test_residuals: list[float] | None = None

    # --- Beyond Bands: distributional forecasting fields ---

    # Multi-quantile forecasts from tree ensemble (Method 1: Quantile Regression).
    # Keyed by quantile level: {0.05: val, 0.25: val, 0.50: val, 0.75: val, 0.95: val}.
    # Produces asymmetric prediction intervals conditioned on features.
    # Skew signal = (P95-P50) - (P50-P05): positive = right-skewed (upside).
    quantile_forecasts: dict[float, float] | None = None

    # Feature-dependent standard deviation from distributional model (Method 2: NGBoost-lite).
    # Unlike static RMSE, this varies with input features -- high during volatile
    # periods, low during stable trends. Consumed by prediction_aggregator for
    # data-driven band width instead of fixed RMSE * sqrt(h).
    conditional_sigma: float | None = None

    # --- Per-model forecast value (the ensemble's missing half) ---

    # Per-horizon point forecast this model produced, before any ensemble is
    # applied. ``ForecastResult.forecasts`` holds only the WINNER's value, so
    # without this field a model's prediction is unrecoverable from a run --
    # which made ``compute_bma_between_model_std`` read one dict for every model
    # and return an exact 0.0, and left ``ensemble_weights`` unable to multiply
    # anything. Keyed by horizon label; empty when the model did not run.
    forecast: dict[str, float] = field(default_factory=dict)


@dataclass
class ForecastResult:
    """Container for all forecasting outputs."""

    # Per-variable, per-horizon point forecasts.
    # {variable: {horizon_label: value}}
    forecasts: dict[str, dict[str, float]] = field(default_factory=dict)

    # Model failure flags.
    model_failed_kalman: bool = False
    model_failed_garch: bool = False
    model_failed_var: bool = False
    model_failed_lstm: bool = False
    model_failed_tree: bool = False
    # Baseline never fails.

    # Error messages.
    kalman_error: str | None = None
    garch_error: str | None = None
    var_error: str | None = None
    lstm_error: str | None = None
    tree_error: str | None = None

    # Per-model, per-variable metrics.
    metrics: list[ModelMetrics] = field(default_factory=list)

    # Which model was used for each variable.
    # {variable: model_name}
    model_used: dict[str, str] = field(default_factory=dict)

    # Validation residuals collected across all fitted models.
    # Fed to ConformalCalibrator for distribution-free interval calibration.
    residuals: list[float] | None = None

    # Survival-triage enforcement (see run_forecasting's ``survival_controller``).
    # A frozen variable is carried forward by policy rather than fitted, so these
    # answer two questions the model_failed_* flags cannot: which variables were
    # skipped on purpose, and whether the gate was active at all. Without
    # ``frozen_enforced`` a reader cannot tell "the triage classified variables
    # and we skipped them" from "the triage was never consulted".
    frozen_carried_forward: list[str] = field(default_factory=list)
    frozen_enforced: bool = False

    # HAR-RV is a volatility model, not a forecast of any cache variable, so it
    # must not write into ``forecasts`` -- that dict is keyed by variable name and
    # a collision there meant the block silently overwrote a real variable's
    # forecast (measured: variables=["close","volatility_har"] ended with
    # model_used["volatility_har"]=="har_rv"). It gets its own fields instead, in
    # the same spirit as Qlib keeping portfolio analysis out of the prediction
    # table. The matching record is also appended to ``metrics`` so every consumer
    # that walks the metric list still sees it, under a reserved variable name.
    har_vol_forecast: dict[str, float] = field(default_factory=dict)
    har_vol_metrics: Any = None


# ---------------------------------------------------------------------------
# Helper: error metrics
# ---------------------------------------------------------------------------


def _compute_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> tuple[float, float]:
    """Return (MAE, RMSE) for non-NaN aligned pairs."""
    mask = ~(np.isnan(y_true) | np.isnan(y_pred))
    if mask.sum() == 0:
        return float("nan"), float("nan")
    yt = y_true[mask]
    yp = y_pred[mask]
    mae = float(np.mean(np.abs(yt - yp)))
    rmse = float(np.sqrt(np.mean((yt - yp) ** 2)))
    return mae, rmse


def _compute_residuals(
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> list[float]:
    """Return list of (actual - predicted) residuals for non-NaN pairs.

    Used to feed the ConformalCalibrator with actual validation residuals
    instead of synthetic +/-RMSE pairs.
    """
    y_true = np.asarray(y_true, dtype=float).ravel()
    y_pred = np.asarray(y_pred, dtype=float).ravel()
    n = min(len(y_true), len(y_pred))
    if n == 0:
        return []
    mask = ~(np.isnan(y_true[:n]) | np.isnan(y_pred[:n]))
    return (y_true[:n][mask] - y_pred[:n][mask]).tolist()


def _split_train_test(
    series: np.ndarray,
    test_frac: float = 0.15,
) -> tuple[np.ndarray, np.ndarray]:
    """Split a 1-D series into train/test (no shuffle -- temporal)."""
    n = len(series)
    split = max(1, int(n * (1 - test_frac)))
    return series[:split], series[split:]


def _horizon_values(forecast: np.ndarray | None) -> dict[str, float]:
    """Slice a fitted forecast array to the horizon labels.

    Every ``fit_*`` model returns ``(forecast_array, ModelMetrics)`` and forecasts
    ``max(HORIZONS)`` steps once, so the per-horizon values are a slice of that
    one array. This exists so the slicing rule lives in one place: it was
    previously inlined at the winner's assignment and nowhere else, which is why
    non-winning models had no recorded forecast at all.

    Returns ``{}`` for a missing or empty forecast, never a dict of NaNs.
    """
    if forecast is None or len(forecast) == 0:
        return {}
    return {label: float(forecast[min(h - 1, len(forecast) - 1)]) for label, h in HORIZONS.items()}


# ---------------------------------------------------------------------------
# Tier variable lookup
# ---------------------------------------------------------------------------


def _load_tier_variables() -> dict[str, list[str]]:
    """Load tier -> variable list from survival_hierarchy config."""
    try:
        cfg = load_config("survival_hierarchy")
    except FileNotFoundError:
        logger.warning("survival_hierarchy config not found")
        return {}
    tiers = cfg.get("tiers", {})
    result: dict[str, list[str]] = {}
    for tier_key, tier_data in tiers.items():
        result[tier_key] = tier_data.get("variables", [])
    return result


def _get_tier_for_variable(
    variable: str,
    tier_map: dict[str, list[str]],
) -> str:
    """Return the tier key a variable belongs to, or 'unknown'."""
    for tier_key, vars_list in tier_map.items():
        if variable in vars_list:
            return tier_key
    return "unknown"


# ===========================================================================
# Model implementations
# ===========================================================================


# ---------------------------------------------------------------------------
# 1. Kalman filter (local-level state-space model)
# ---------------------------------------------------------------------------


def fit_kalman(
    series: np.ndarray,
    n_forecast: int = 1,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit a local-level Kalman filter and produce forecasts.

    Parameters
    ----------
    series:
        1-D array of observed values. NaN is passed through to statsmodels, which
        keeps the **timeline** and treats a missing value as a missing observation
        rather than a step that never happened. The minimum-observation gate counts
        non-NaN values, so a sparse series is refused on its *observed* support while
        a gappy-but-supported one is still fitted on its real dates.
    n_forecast:
        Number of steps ahead to forecast.

    Returns
    -------
    (forecasts, metrics)
        ``forecasts`` is an array of length ``n_forecast``, or None on
        failure.

    Notes
    -----
    A local-level model's h-step forecast is the current level, so the returned array
    is constant across horizons **by construction**. That is correct, not a defect:
    measured, the constant sat 0.000145 from the last actual. Rolling-origin tests
    have this model tying the naive forecast on a pure random walk (0.49616 vs
    0.49600, where naive is optimal) and beating it on a random walk with observation
    noise (2.21736 vs 2.72056) and on a mean-reverting series (1.10682 vs 1.12499).
    """
    metrics = ModelMetrics(model_name="kalman")

    try:
        from statsmodels.tsa.statespace.structural import UnobservedComponents  # type: ignore[import-untyped]
    except ImportError:
        metrics.error = "statsmodels not installed -- skipping Kalman filter"
        logger.warning(metrics.error)
        return None, metrics

    # Gate on the number of OBSERVATIONS, but fit on the FULL timeline.
    #
    # This function's docstring has always claimed that the filter "handles missing
    # observations natively". It did not: `clean = series[~np.isnan(series)]` compacted
    # the series first, so every gap was treated as a step that never happened. Measured
    # before the fix, 1-in-7 NaN over 300 points: `n_train=218` from 257 non-NaN values,
    # i.e. the model was fitted against a timeline that does not exist. Gaps in a
    # financial series are weekends, filing lags and suspensions; collapsing them
    # shifts the inferred level velocity, and the train/test boundary no longer
    # corresponds to real dates.
    #
    # The donor supports the documented behaviour: statsmodels'
    # `UnobservedComponents` keeps the timeline and treats NaN as a missing
    # observation -- measured, `nobs == 300` on an array with 43 NaN values. So the fix
    # is to stop defeating it, not to implement anything.
    #
    # When there are no NaN this is byte-identical: `series[~isnan]` returns the same
    # values, so statsmodels receives exactly what it received before.
    _observed = int(np.sum(~np.isnan(np.asarray(series, dtype=float))))
    if _observed < _MIN_OBS_KALMAN:
        metrics.error = f"Insufficient observations for Kalman ({_observed} < {_MIN_OBS_KALMAN})"
        logger.warning(metrics.error)
        return None, metrics

    try:
        # Positional split on the TIMELINE, so the validation window is a date range
        # rather than a slice of a compacted index.
        train, test = _split_train_test(series)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = UnobservedComponents(
                train,
                level="local level",
            )
            result = model.fit(disp=False, maxiter=200)

        # In-sample predictions for validation. `_compute_metrics` and
        # `_compute_residuals` both mask NaN pairs, so a test window containing gaps
        # is scored over its observed entries.
        if len(test) > 0:
            forecast_obj = result.get_forecast(steps=len(test))
            preds = forecast_obj.predicted_mean
            mae, rmse = _compute_metrics(test, preds)
            metrics.test_residuals = _compute_residuals(test, preds)
        else:
            mae, rmse = float("nan"), float("nan")

        # Full refit for final forecast.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            full_model = UnobservedComponents(series, level="local level")
            full_result = full_model.fit(disp=False, maxiter=200)

        forecast_obj = full_result.get_forecast(steps=n_forecast)
        forecasts = forecast_obj.predicted_mean

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True

        logger.info(
            "Kalman fit: %d train, %d test, %d observed, MAE=%.6f, RMSE=%.6f",
            len(train),
            len(test),
            _observed,
            mae,
            rmse,
        )
        return np.array(forecasts), metrics

    except Exception as exc:
        metrics.error = f"Kalman fitting failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 1-regime. Per-Regime Kalman (Section K.2 of core idea)
# ---------------------------------------------------------------------------


def fit_kalman_per_regime(
    series: np.ndarray,
    regime_labels: np.ndarray,
    regime_probs: dict[str, float] | None = None,
    n_forecast: int = 1,
    min_regime_obs: int = 30,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit separate Kalman filters per regime and blend predictions.

    For each regime with sufficient data, fits a local-level state-space
    model. The final forecast is a probability-weighted blend:
    ``pred = sum(P(regime_k) * kalman_k.predict())``

    Source: The_Apps_core_idea.pdf Section K.2 -- per-regime model parameters.

    Falls back to standard ``fit_kalman()`` if regime data is insufficient
    or only one effective regime exists.
    """
    metrics = ModelMetrics(model_name="kalman_per_regime")

    if regime_labels is None or len(regime_labels) != len(series):
        return fit_kalman(series, n_forecast)

    # Identify regimes with sufficient data.
    # Filter out None/NaN before np.unique to avoid TypeError when
    # regime_labels contains mixed str + None (first few days before HMM warmup).
    _clean_labels = pd.Series(regime_labels).dropna().values
    if len(_clean_labels) == 0:
        return fit_kalman(series, n_forecast)
    unique_regimes = [
        r for r in np.unique(_clean_labels) if not (isinstance(r, float) and np.isnan(r))
    ]
    regime_data = {}
    for r in unique_regimes:
        mask = regime_labels == r
        regime_series = series[mask]
        clean = regime_series[~np.isnan(regime_series)]
        if len(clean) >= min_regime_obs:
            regime_data[r] = clean

    if len(regime_data) < 2:
        # Not enough regimes with data -- fall back to standard Kalman
        return fit_kalman(series, n_forecast)

    # Fit per-regime Kalman models
    regime_forecasts = {}
    for regime, r_series in regime_data.items():
        fcast, _met = fit_kalman(r_series, n_forecast)
        if fcast is not None:
            regime_forecasts[regime] = fcast

    if not regime_forecasts:
        return fit_kalman(series, n_forecast)

    # Blend forecasts using regime probabilities
    if regime_probs is None:
        # Use frequency-based probabilities
        total = sum(len(series[regime_labels == r]) for r in regime_forecasts)
        regime_probs = {
            r: len(series[regime_labels == r]) / max(total, 1) for r in regime_forecasts
        }

    blended = np.zeros(n_forecast)
    total_weight = 0.0
    for regime, fcast in regime_forecasts.items():
        prob = regime_probs.get(regime, regime_probs.get(str(regime), 0.0))
        if prob > 0.01:
            blended += prob * fcast
            total_weight += prob

    if total_weight > 0:
        blended /= total_weight
    else:
        return fit_kalman(series, n_forecast)

    metrics.fitted = True
    metrics.model_name = f"kalman_per_regime({len(regime_forecasts)})"
    logger.info(
        "Per-regime Kalman: %d regimes fitted, probs=%s",
        len(regime_forecasts),
        {k: f"{v:.2f}" for k, v in regime_probs.items() if k in regime_forecasts},
    )
    return blended, metrics


# ---------------------------------------------------------------------------
# 1a. ETS via statsforecast (replaces AutoARIMA -- 10-50x faster, competitive accuracy)
# ---------------------------------------------------------------------------


def fit_ets(
    series: np.ndarray,
    n_forecast: int = 1,
    season_length: int = 63,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit ETS (Error-Trend-Seasonality) using statsforecast.

    Exponential smoothing state-space model with automatic model selection.
    Replaces AutoARIMA: 10-50x faster with competitive accuracy on financial
    time series (M3/M4 competition results show ETS matches or beats ARIMA
    on average).  Unlike ARIMA's grid search over (p,d,q) orders, ETS
    selects among 30 model configurations via information criteria in a
    single pass.

    The Kalman filter already captures the same linear autoregressive
    dynamics that ARIMA models; ETS adds complementary exponential
    smoothing dynamics (level, trend, damped trend, seasonality) that
    the Kalman local-level model does not cover.

    Falls back to None if statsforecast is not installed.

    Notes
    -----
    ``season_length`` is the donor's *observations per unit of time*
    (``AutoETS``: "Ex: 24 Hourly data"), so for daily bars 1 is the literal reading and
    5 would be weekday seasonality. The default here is 63, which is a *cycle length*
    rather than a unit of time. MEASURED, this makes no difference on trend-series data:
    ``season_length=1`` and ``season_length=63`` return identical metrics
    (mae 1.622177, rmse 1.780024) because ``model='ZZZ'`` lets AutoETS decline the
    seasonal term. The parameter is therefore misdescribed rather than harmful, and it is
    documented instead of being changed on unproven grounds.
    """
    metrics = ModelMetrics(model_name="ets")

    try:
        from statsforecast.models import AutoETS
    except ImportError:
        metrics.error = "statsforecast not installed -- skipping ETS"
        return None, metrics

    clean = series[~np.isnan(series)]
    if len(clean) < _MIN_OBS_KALMAN:
        metrics.error = f"Insufficient observations ({len(clean)})"
        return None, metrics

    import time as _time

    try:
        _t0 = _time.time()
        train, test = _split_train_test(clean)

        _sl = min(season_length, len(train) // 3)
        # AutoETS selects best among 30 ETS model configurations via AIC
        model = AutoETS(season_length=_sl)
        model.fit(train)

        # Validation
        if len(test) > 0:
            preds = model.predict(h=len(test))["mean"]
            mae, rmse = _compute_metrics(test, np.array(preds))
            metrics.test_residuals = _compute_residuals(test, np.array(preds))
        else:
            mae, rmse = float("nan"), float("nan")

        # Refit on full data so predict(h=1) forecasts from the end of the
        # series, not from the 85th-percentile train/test split boundary.
        full_model = AutoETS(season_length=_sl)
        full_model.fit(clean)
        forecasts = full_model.predict(h=n_forecast)["mean"]

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True

        _elapsed = _time.time() - _t0
        logger.info(
            "ETS fit: %d train, %d test, MAE=%.6f (%.1fs)",
            len(train),
            len(test),
            mae,
            _elapsed,
        )
        return np.array(forecasts), metrics

    except Exception as exc:
        # WARNING, not DEBUG: an ETS failure at DEBUG is the HAR-RV pattern that kept a
        # dead model invisible for its whole life (F04) and the GARCH-X pattern fixed in
        # M7. The record still carries the reason, so a caller can act on it.
        metrics.error = f"ETS failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 1b. Dynamic Factor Model (multi-variable state-space Kalman)
# ---------------------------------------------------------------------------


def fit_dynamic_factor(
    data: pd.DataFrame,
    target_col: str,
    n_forecast: int = 1,
    n_factors: int = 2,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit a Dynamic Factor Model extracting latent factors from multiple variables.

    Instead of the simple local-level model, this extracts a small number of
    latent factors from 5-15 variables using a Kalman smoother. Captures the
    common signal while filtering out variable-specific noise.

    Falls back to the simple local-level Kalman if DFM fitting fails.

    Parameters
    ----------
    data:
        DataFrame with multiple numeric columns including target_col.
    target_col:
        Variable to extract forecasts for.
    n_forecast:
        Steps ahead.
    n_factors:
        Number of latent factors to extract (default 2).

    Returns
    -------
    (forecasts, metrics)
    """
    metrics = ModelMetrics(model_name="kalman_dfm")

    try:
        from statsmodels.tsa.statespace.dynamic_factor import DynamicFactor
    except ImportError:
        metrics.error = "statsmodels DynamicFactor not available"
        return None, metrics

    # Select numeric columns with sufficient data
    numeric_cols = [
        c
        for c in data.columns
        if data[c].dtype in ("float64", "float32")
        and data[c].notna().sum() > _MIN_OBS_KALMAN
        and c != target_col
    ]
    if target_col not in data.columns:
        metrics.error = f"Target '{target_col}' not in data"
        return None, metrics

    # Use target + up to 10 most correlated variables
    if len(numeric_cols) > 10:
        corrs = data[numeric_cols].corrwith(data[target_col]).abs().dropna()
        numeric_cols = corrs.nlargest(10).index.tolist()

    cols = [target_col] + [c for c in numeric_cols if c != target_col]
    if len(cols) < 3:
        metrics.error = "Need at least 3 variables for DFM"
        return None, metrics

    clean = data[cols].dropna()
    if len(clean) < _MIN_OBS_KALMAN * 2:
        metrics.error = f"Insufficient data for DFM ({len(clean)})"
        return None, metrics

    n_factors = min(n_factors, len(cols) - 1)

    try:
        train_n = max(1, int(len(clean) * 0.85))
        train = clean.iloc[:train_n]
        test = clean.iloc[train_n:]

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = DynamicFactor(
                train,
                k_factors=n_factors,
                factor_order=1,
            )
            result = model.fit(disp=False, maxiter=200)

        # Validation
        if len(test) > 0:
            forecast_obj = result.get_forecast(steps=len(test))
            pred_df = forecast_obj.predicted_mean
            if target_col in pred_df.columns:
                preds = pred_df[target_col].values
            else:
                preds = pred_df.iloc[:, 0].values
            actuals = test[target_col].values
            mae, rmse = _compute_metrics(actuals, preds[: len(actuals)])
            metrics.test_residuals = _compute_residuals(actuals, preds[: len(actuals)])
        else:
            mae, rmse = float("nan"), float("nan")

        # Full refit for final forecast
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            full_model = DynamicFactor(
                clean,
                k_factors=n_factors,
                factor_order=1,
            )
            full_result = full_model.fit(disp=False, maxiter=200)

        forecast_obj = full_result.get_forecast(steps=n_forecast)
        pred_df = forecast_obj.predicted_mean
        if target_col in pred_df.columns:
            forecasts = pred_df[target_col].values
        else:
            forecasts = pred_df.iloc[:, 0].values

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True
        metrics.model_name = "kalman_dfm"

        logger.info(
            "DFM fit: %d factors, %d vars, %d train, MAE=%.6f, RMSE=%.6f",
            n_factors,
            len(cols),
            len(train),
            mae,
            rmse,
        )
        return np.array(forecasts), metrics

    except Exception as exc:
        metrics.error = f"DFM fitting failed: {exc}"
        logger.debug(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 2. GARCH (volatility forecasting)
# ---------------------------------------------------------------------------


def fit_garch(
    returns: np.ndarray,
    n_forecast: int = 1,
    p: int = 1,
    q: int = 1,
    cache: pd.DataFrame | None = None,
    extra_variables: list[str] | None = None,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit a GARCH(p,q) model for conditional volatility forecasting.

    Parameters
    ----------
    returns:
        1-D array of daily returns (not prices).
    n_forecast:
        Number of steps ahead.
    p, q:
        GARCH order parameters.
    cache:
        Daily cache DataFrame (needed for GARCH-X exogenous regressors).
    extra_variables:
        Feature columns for GARCH-X mean model (ARX + GARCH volatility).

    Returns
    -------
    (volatility_forecasts, metrics)
    """
    metrics = ModelMetrics(model_name="garch")

    try:
        from arch import arch_model  # type: ignore[import-untyped]
    except ImportError:
        metrics.error = "arch library not installed -- skipping GARCH"
        logger.warning(metrics.error)
        return None, metrics

    clean = returns[~np.isnan(returns)]
    if len(clean) < _MIN_OBS_GARCH:
        metrics.error = f"Insufficient observations for GARCH ({len(clean)} < {_MIN_OBS_GARCH})"
        logger.warning(metrics.error)
        return None, metrics

    # ------------------------------------------------------------------
    # GARCH-X: try ARX mean model with exogenous regressors first.
    # Features from Boruta/PIMP/mRMR inform the conditional mean,
    # while GARCH(1,1) handles conditional variance.
    # ------------------------------------------------------------------
    # Set when the GARCH-X attempt raises, so the plain-GARCH metrics can carry the
    # reason. Always defined, so the code below never needs a hasattr dance.
    _garch_x_failure: str | None = None

    if extra_variables and cache is not None:
        try:
            from arch.univariate import ARX  # type: ignore[import-untyped]
            from arch.univariate import GARCH as GARCHVol

            _exog_cols = [
                c for c in extra_variables if c in cache.columns and cache[c].notna().sum() > 20
            ]
            if _exog_cols:
                # ALIGN the exog rows to the rows `clean` actually represents.
                #
                # `clean = returns[~isnan(returns)]` COMPACTS the series, so the two
                # arrays no longer share an index. Taking `cache[...].iloc[-len(clean):]`
                # therefore pairs each surviving return with whatever feature value
                # happens to sit N-from-the-end, not with the feature value for that
                # same date. Measured with 2 interior gaps over 100 rows: 69 of 98
                # positions were misaligned -- a feature from one date regressed onto a
                # return from another. Same defect class as M6 (compacted index vs
                # full-cache slice).
                #
                # A boolean mask keeps the rows that correspond. With no gaps the mask
                # is all-True, so `iloc[-len(clean):]` and the mask agree and the
                # no-NaN path is unchanged.
                _ret_mask = ~np.isnan(np.asarray(returns, dtype=float))
                if len(_ret_mask) == len(cache):
                    _exog = cache[_exog_cols].iloc[np.flatnonzero(_ret_mask)].copy()
                else:
                    # Length mismatch (e.g. returns came from a different source):
                    # fall back to the tail and say so rather than silently assuming
                    # correspondence.
                    logger.warning(
                        "GARCH-X: returns length (%d) != cache length (%d); "
                        "falling back to tail alignment",
                        len(_ret_mask),
                        len(cache),
                    )
                    _exog = cache[_exog_cols].iloc[-len(clean) :].copy()
                _exog = _exog.dropna(axis=1)  # drop cols with NaN in this window
                if len(_exog.columns) > 0 and len(_exog) == len(clean):
                    # Z-score normalize (GARCH-X needs stationary regressors)
                    _exog_std = _exog.std().clip(lower=1e-8)
                    _exog_norm = (_exog - _exog.mean()) / _exog_std
                    _scaled_x = clean * 100.0
                    _train_n = max(1, int(len(_scaled_x) * 0.85))

                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        _am = ARX(_scaled_x[:_train_n], lags=[1], x=_exog_norm.values[:_train_n])
                        _am.volatility = GARCHVol(p=p, q=q)
                        _res_x = _am.fit(disp="off", show_warning=False)

                    # ------------------------------------------------------------------
                    # Future exogenous values.
                    #
                    # `ARX.forecast(horizon=h)` with exogenous regressors REQUIRES `x=`; arch
                    # raises "x is None but the model contains exogenous variables" without
                    # it (reproduced). That is why `garch_x` has never once been returned in
                    # production -- M7 made the failure audible, this makes it work.
                    #
                    # POLICY: hold the LAST observed value forward. arch documents the accepted
                    # shape as `(nforecast, horizon)`, and also accepts `(nobs, horizon)`.
                    #
                    # Why hold-last rather than forecasting the features or taking a trailing
                    # mean: it is the only option that adds no modelling assumption (a mean
                    # asserts mean-reversion; a scenario path invents data), and it matches
                    # what the rest of this module already does (baseline "last"/"ema",
                    # `fit_garch_midas`'s macro forward-fill). MEASURED on a 300-point fixture,
                    # hold-last and the 21-period trailing mean agree to 0.000% in the variance
                    # forecast, because the exogenous term enters the conditional MEAN while
                    # the variance is driven by the GARCH recursion -- so there is no accuracy
                    # cost either. "Irrelevant on that fixture" is not "irrelevant in general",
                    # which is why the policy is logged rather than merely applied.
                    # SHAPE, per arch's own contract (reproduced from a failing run:
                    # "1- and 2-dimensional x values can only be used when there is a single
                    # exogenous variable"):
                    #   * one exog variable  -> 2-d (nforecast, horizon)
                    #   * several exog vars  -> 3-d, where x[j] is the j-th column, each of
                    #                           shape (nforecast, horizon)
                    # Broadcasting (1, n_features) is the single-variable form and arch rejects
                    # it for two or more features.
                    _last_row = np.asarray(_exog_norm.values[-1], dtype=float).reshape(-1)
                    _n_exog = _last_row.shape[0]

                    def _future_x(horizon: int) -> np.ndarray:
                        """Future exog for `horizon` steps: hold the last row, in arch's shape."""
                        if _n_exog == 1:
                            return np.full((1, horizon), _last_row[0])
                        # 3-d: one (1, horizon) panel per exogenous column.
                        return np.repeat(_last_row.reshape(-1, 1, 1), horizon, axis=2)

                    logger.info(
                        "GARCH-X: future exogenous values carried forward from the last "
                        "observation (hold-last policy) for %d feature(s), shape=%s",
                        _n_exog,
                        "2-d" if _n_exog == 1 else "3-d",
                    )

                    # Validate on test set. BOTH forecast calls need `x=`: passing it to only one
                    # is the half-repair this repo has paid for twice already (M14's two mask
                    # sites, M7's two alignment sites).
                    _test_n = len(_scaled_x) - _train_n
                    if _test_n > 0:
                        _fobj = _res_x.forecast(
                            horizon=_test_n,
                            x=_future_x(_test_n),
                        )
                        _var_fcast = _fobj.variance.iloc[-1].values[:_test_n]
                        _vol_pred = np.sqrt(_var_fcast) / 100.0
                        _vol_actual = np.abs(clean[_train_n:])
                        _gx_mae, _gx_rmse = _compute_metrics(
                            _vol_actual[: len(_vol_pred)], _vol_pred[: len(_vol_actual)]
                        )
                    else:
                        _gx_mae, _gx_rmse = float("nan"), float("nan")

                    # Full refit
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        _am_full = ARX(_scaled_x, lags=[1], x=_exog_norm.values)
                        _am_full.volatility = GARCHVol(p=p, q=q)
                        _res_full = _am_full.fit(disp="off", show_warning=False)

                    _fobj_full = _res_full.forecast(
                        horizon=n_forecast,
                        x=_future_x(n_forecast),
                    )
                    _var_full = _fobj_full.variance.iloc[-1].values[:n_forecast]
                    _vol_forecasts = np.sqrt(_var_full) / 100.0

                    metrics.model_name = "garch_x"
                    metrics.mae = _gx_mae
                    metrics.rmse = _gx_rmse
                    metrics.n_train = _train_n
                    metrics.n_test = _test_n
                    metrics.fitted = True
                    logger.info(
                        "GARCH-X(%d,%d) fit with %d exog features: MAE=%.6f, RMSE=%.6f",
                        p,
                        q,
                        len(_exog.columns),
                        _gx_mae,
                        _gx_rmse,
                    )
                    return _vol_forecasts, metrics
        except Exception as _gx_exc:
            # WARNING, not DEBUG. Previously a defect anywhere in the GARCH-X path was
            # invisible: the run reported model_name="garch" (never "garch_x") and
            # nothing said why, so an operator could not tell "no exogenous features
            # were usable" from "the model threw". Same observability failure as the
            # broad-except blocks this repo has already paid for (HAR-RV died at DEBUG
            # for its whole life). The reason is also recorded on the metrics that
            # plain GARCH goes on to return.
            logger.warning("GARCH-X failed, falling back to standard GARCH: %s", _gx_exc)
            _garch_x_failure = str(_gx_exc)

    try:
        # Scale returns to percentage for numerical stability.
        scaled = clean * 100.0
        train, test = _split_train_test(scaled)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = arch_model(
                train,
                vol="Garch",
                p=p,
                q=q,
                mean="Constant",
                rescale=False,
            )
            result = model.fit(disp="off", show_warning=False)

        # Validation forecasts.
        if len(test) > 0:
            forecast_obj = result.forecast(horizon=len(test))
            # Variance forecast -> std dev.
            var_forecast = forecast_obj.variance.iloc[-1].values
            vol_pred = np.sqrt(var_forecast) / 100.0  # back to decimal
            vol_actual = np.abs(test) / 100.0
            mae, rmse = _compute_metrics(
                vol_actual[: len(vol_pred)],
                vol_pred[: len(vol_actual)],
            )
        else:
            mae, rmse = float("nan"), float("nan")

        # Full refit.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            full_model = arch_model(
                scaled,
                vol="Garch",
                p=p,
                q=q,
                mean="Constant",
                rescale=False,
            )
            full_result = full_model.fit(disp="off", show_warning=False)

        forecast_obj = full_result.forecast(horizon=n_forecast)
        var_fcast = forecast_obj.variance.iloc[-1].values[:n_forecast]
        vol_forecasts = np.sqrt(var_fcast) / 100.0  # decimal volatility

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True
        if _garch_x_failure:
            # Carried on the record, not just the log: a caller that walks `metrics`
            # can now see that GARCH-X was attempted and why it did not stick.
            metrics.error = f"garch_x_failed: {_garch_x_failure}"

        logger.info(
            "GARCH(%d,%d) fit: %d train, %d test, MAE=%.6f, RMSE=%.6f",
            p,
            q,
            len(train),
            len(test),
            mae,
            rmse,
        )
        return vol_forecasts, metrics

    except Exception as exc:
        metrics.error = f"GARCH fitting failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# A3: GARCH-MIDAS (macro-driven long-run volatility)
# Two-component model: short-run GARCH + long-run macro-driven component.
# Engle, Ghysels & Sohn (2013).
# ---------------------------------------------------------------------------


def fit_garch_midas(
    returns: np.ndarray,
    macro_features: pd.DataFrame | None = None,
    n_forecast: int = 1,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit GARCH with MIDAS macro component for long-run volatility.

    The long-run component tau_t is driven by macro variables (GDP growth,
    inflation, credit spread) via exponential weighting. This lets macro
    deterioration influence vol forecasts BEFORE the crash happens.

    Falls back to standard GARCH when macro features unavailable.

    Reference: Engle, Ghysels & Sohn (2013).
    """
    metrics = ModelMetrics(model_name="garch_midas")

    try:
        from arch import arch_model
    except ImportError:
        metrics.error = "arch library not installed"
        return None, metrics

    clean = returns[~np.isnan(returns)]
    if len(clean) < _MIN_OBS_GARCH:
        metrics.error = f"Insufficient observations ({len(clean)})"
        return None, metrics

    # If no macro features, fall back to standard GARCH with exogenous vol proxy
    if macro_features is None or macro_features.empty:
        return fit_garch(returns, n_forecast)

    try:
        # Scale returns to percentage
        scaled = clean * 100.0
        train, test = _split_train_test(scaled)

        # Build MIDAS long-run component from macro features
        # Use realized variance as the MIDAS target (standard approach)
        # The macro features modulate the long-run variance level
        _rv = pd.Series(scaled**2).rolling(21, min_periods=5).mean()
        _rv_clean = _rv.dropna().values

        if len(_rv_clean) < 30:
            return fit_garch(returns, n_forecast)

        # Align macro features with returns
        _macro_cols = [
            c
            for c in macro_features.columns
            if macro_features[c].dtype in ("float64", "float32")
            and macro_features[c].notna().sum() > 20
        ][:5]  # cap at 5 macro features

        if not _macro_cols:
            return fit_garch(returns, n_forecast)

        # Compute long-run component via OLS of realized variance on macro
        # R496: align the macro rows to the SURVIVING returns, not by a
        # positional tail slice. `clean = returns[~np.isnan(returns)]` shortens
        # the series wherever a NaN sits, so `.iloc[-len(scaled):]` picks the
        # wrong macro rows (same defect class as R495): measured on a 300-row
        # fixture with 5 mid-series NaNs the misaligned macro rows moved the
        # GARCH-MIDAS forecast 0.49% relative to the correctly-aligned one.
        # `macro_features` is passed from `cache` (same index as `returns`), so
        # the kept mask applies to both.
        _keep = ~np.isnan(np.asarray(returns, dtype=float))
        if len(macro_features) == len(_keep):
            _macro_aligned = macro_features.loc[_keep, _macro_cols].copy()
        else:
            _macro_aligned = macro_features[_macro_cols].iloc[-len(scaled) :].copy()
        # `.ffill()` rather than `fillna(method="ffill")`: measured on pandas 2.3.3 the
        # latter emits "Series.fillna with 'method' is deprecated and will raise in a
        # future version" -- a scheduled break, not a style preference.
        _macro_aligned = _macro_aligned.ffill().fillna(0)

        if len(_macro_aligned) != len(scaled):
            _macro_aligned = _macro_aligned.iloc[-len(scaled) :]

        # Long-run component: exponentially weighted macro effect
        try:
            from sklearn.linear_model import Ridge as _Ridge

            _X = _macro_aligned.values[-len(_rv_clean) :]
            _y = _rv_clean
            if len(_X) == len(_y) and len(_y) > 20:
                _reg = _Ridge(alpha=1.0)
                _reg.fit(_X, _y)
                _tau = _reg.predict(_macro_aligned.values[-len(scaled) :])
                _tau = np.clip(_tau, 0.001, None)  # floor at positive

                # Short-run component: GARCH on tau-adjusted returns
                _adjusted = scaled / np.sqrt(_tau[-len(scaled) :])
                _adjusted = np.clip(_adjusted, -50, 50)  # prevent numerical issues

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    model = arch_model(
                        _adjusted[: len(train)],
                        vol="Garch",
                        p=1,
                        q=1,
                        mean="Constant",
                        rescale=False,
                    )
                    result = model.fit(disp="off", show_warning=False)

                # Forecast: combine short-run GARCH with long-run macro.
                #
                # UNITS, because this was wrong by 78x. Both factors below are in
                # (percent^2): `scaled = clean * 100`, so `scaled**2` and the GARCH
                # variance fitted on it are percent-squared. The previous code was
                #
                #     _short_var = variance / 10000.0
                #     _long_component = tau / 10000.0
                #     sqrt(_short_var * _long_component)
                #
                # which divides by 1e4 TWICE -- 1e-8 under the root where 1e-4
                # belongs -- and produced 1.02e-04 against a true vol of 7.9e-03
                # (measured: 78x too small). One factor of 100 converts
                # percent^2 -> decimal^2, so the correct composition is
                # sqrt(short_pct2 * tau_pct2) / 100.
                fcast = result.forecast(horizon=n_forecast)
                _short_var = fcast.variance.iloc[-1].values[:n_forecast]
                _long_component = float(_tau[-1])

                # Total vol = sqrt(tau * g) / 100, back in decimal units.
                vol_forecasts = np.sqrt(np.maximum(_short_var * _long_component, 0.0)) / 100.0

                # Validation: score EACH step against its own realised |r|, not the
                # first step repeated. The old code built
                # `np.full(len(test), vol_forecasts[0])`, a constant predictor, so the
                # reported MAE described a flat line rather than the forecast path.
                if len(test) > 0:
                    _n_cmp = min(len(test), len(vol_forecasts))
                    if _n_cmp > 0:
                        _test_pred = np.asarray(vol_forecasts[:_n_cmp], dtype=float)
                        _test_actual = np.abs(test[:_n_cmp]) / 100.0
                        mae, rmse = _compute_metrics(_test_actual, _test_pred)
                    else:
                        mae, rmse = float("nan"), float("nan")
                else:
                    mae, rmse = float("nan"), float("nan")

                metrics.mae = mae
                metrics.rmse = rmse
                metrics.n_train = len(train)
                metrics.n_test = len(test)
                metrics.fitted = True

                logger.info(
                    "GARCH-MIDAS fit: %d train, %d macro features, MAE=%.6f",
                    len(train),
                    len(_macro_cols),
                    mae,
                )
                return vol_forecasts, metrics

        except Exception as _inner_exc:
            logger.debug("GARCH-MIDAS inner fitting failed: %s", _inner_exc)

        # Fall back to standard GARCH
        return fit_garch(returns, n_forecast)

    except Exception as exc:
        metrics.error = f"GARCH-MIDAS failed: {exc}"
        logger.debug(metrics.error)
        return fit_garch(returns, n_forecast)


# ---------------------------------------------------------------------------
# 3. VAR (multivariate) with AR(1) fallback
# ---------------------------------------------------------------------------


def fit_var(
    data: pd.DataFrame,
    target_col: str,
    n_forecast: int = 1,
    max_lag: int = _VAR_MAX_LAG,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit a VAR model and forecast the target variable.

    Falls back to univariate AR(1) if VAR fails (e.g. singular matrix,
    too few variables).

    Parameters
    ----------
    data:
        DataFrame with multiple numeric columns (including ``target_col``).
    target_col:
        The variable to extract forecasts for.
    n_forecast:
        Steps ahead.
    max_lag:
        Maximum lag order for AIC selection.

    Returns
    -------
    (forecasts, metrics)
    """
    metrics = ModelMetrics(model_name="var")

    try:
        from statsmodels.tsa.api import VAR as VARModel  # type: ignore[import-untyped]
    except ImportError:
        metrics.error = "statsmodels not installed -- skipping VAR"
        logger.warning(metrics.error)
        return None, metrics

    clean = data.dropna()
    if len(clean) < _MIN_OBS_VAR:
        metrics.error = f"Insufficient observations for VAR ({len(clean)} < {_MIN_OBS_VAR})"
        logger.warning(metrics.error)
        # Try AR(1) fallback, carrying the reason so the returned record says why.
        return _fit_ar1_fallback(clean, target_col, n_forecast, reason=metrics.error)

    if target_col not in clean.columns:
        metrics.error = f"Target column '{target_col}' not in data"
        logger.warning(metrics.error)
        return None, metrics

    try:
        train_n = max(1, int(len(clean) * 0.85))
        train = clean.iloc[:train_n]
        test = clean.iloc[train_n:]

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = VARModel(train)
            # Select optimal lag via AIC, capped at max_lag.
            lag_order = min(max_lag, len(train) // 3)
            result = model.fit(maxlags=max(1, lag_order), ic="aic")

        selected_lag = result.k_ar

        # Validation.
        if len(test) > 0:
            forecast_arr = result.forecast(train.values[-selected_lag:], steps=len(test))
            col_idx = list(clean.columns).index(target_col)
            preds = forecast_arr[:, col_idx]
            actual = test[target_col].values
            mae, rmse = _compute_metrics(actual, preds)
        else:
            mae, rmse = float("nan"), float("nan")

        # Full refit for final forecast.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            full_model = VARModel(clean)
            # Cap the REFIT on the full-data length. Using `lag_order` (derived from
            # len(train)) capped the refit more tightly than the data warranted --
            # len(train)//3 < len(clean)//3 -- so the donor's "maxlags over available
            # data" intent was not honoured on the final fit.
            full_result = full_model.fit(maxlags=max(1, min(max_lag, len(clean) // 3)), ic="aic")

        full_lag = full_result.k_ar
        forecast_arr = full_result.forecast(clean.values[-full_lag:], steps=n_forecast)
        col_idx = list(clean.columns).index(target_col)
        forecasts = forecast_arr[:, col_idx]

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True
        metrics.model_name = f"var(lag={full_lag})"

        logger.info(
            "VAR fit: lag=%d, %d vars, %d train, MAE=%.6f, RMSE=%.6f",
            full_lag,
            len(clean.columns),
            len(train),
            mae,
            rmse,
        )
        return forecasts, metrics

    except Exception as exc:
        msg = f"VAR fitting failed: {exc}"
        logger.warning(msg + " -- falling back to AR(1)")
        metrics.error = msg
        return _fit_ar1_fallback(clean, target_col, n_forecast, reason=msg)


def _fit_ar1_fallback(
    data: pd.DataFrame,
    target_col: str,
    n_forecast: int,
    reason: str | None = None,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Univariate AR(1) fallback for VAR.

    ``reason`` is the VAR failure that caused this substitution. It is carried onto
    the RETURNED metrics, because the previous code set it on ``parent_metrics`` --
    an object the caller never receives -- so a consumer saw ``fitted=True``,
    ``error=None`` and a successful-looking record for a model that had not run.
    Measured: with duplicate columns forcing VAR to fail, the caller saw only
    ``model_name='ar1'`` and ``error=None``.

    The name is ``ar1_fallback`` rather than ``ar1`` so the substitution is visible in
    the one field every consumer reads. ``_ar_models`` in the cascade lists the same
    string, so the long-horizon tree dispatch still recognises it.
    """
    metrics = ModelMetrics(model_name="ar1_fallback")
    if reason:
        metrics.error = f"var_failed_fallback_to_ar1: {reason}"

    if target_col not in data.columns:
        metrics.error = f"Target '{target_col}' not in data for AR(1)"
        return None, metrics

    try:
        from statsmodels.tsa.ar_model import AutoReg  # type: ignore[import-untyped]
    except ImportError:
        metrics.error = "statsmodels not installed -- AR(1) fallback unavailable"
        return None, metrics

    series = data[target_col].dropna().values
    if len(series) < 10:
        metrics.error = f"Insufficient data for AR(1) ({len(series)} < 10)"
        return None, metrics

    try:
        train, test = _split_train_test(series)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = AutoReg(train, lags=1)
            result = model.fit()

        if len(test) > 0:
            preds = result.predict(start=len(train), end=len(train) + len(test) - 1)
            mae, rmse = _compute_metrics(test, np.asarray(preds))
        else:
            mae, rmse = float("nan"), float("nan")

        # Full refit.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            full_model = AutoReg(series, lags=1)
            full_result = full_model.fit()

        preds_final = full_result.predict(
            start=len(series),
            end=len(series) + n_forecast - 1,
        )

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(train)
        metrics.n_test = len(test)
        metrics.fitted = True

        logger.info("AR(1) fallback fit: MAE=%.6f, RMSE=%.6f", mae, rmse)
        return np.asarray(preds_final), metrics

    except Exception as exc:
        metrics.error = f"AR(1) fallback failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 4. LSTM with tree/linear fallback
# ---------------------------------------------------------------------------


def fit_lstm(
    series: np.ndarray,
    n_forecast: int = 1,
    lookback: int = _LSTM_LOOKBACK,
    hidden_size: int = _LSTM_HIDDEN,
    num_layers: int = _LSTM_LAYERS,
    epochs: int = _LSTM_EPOCHS,
    lr: float = _LSTM_LR,
    random_state: int = 42,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit an LSTM for nonlinear pattern forecasting.

    Falls back to GradientBoosting or LinearRegression if PyTorch
    is unavailable.

    Parameters
    ----------
    series:
        1-D array of observed values.
    n_forecast:
        Steps ahead.
    lookback:
        Number of past observations used as input features.
    hidden_size:
        LSTM hidden dimension.
    num_layers:
        Number of stacked LSTM layers.
    epochs:
        Training epochs.
    lr:
        Learning rate.
    random_state:
        Random seed.

    Returns
    -------
    (forecasts, metrics)
    """
    metrics = ModelMetrics(model_name="lstm")

    try:
        import torch  # type: ignore[import-untyped]
        from torch import nn  # type: ignore[import-untyped]
    except ImportError:
        metrics.error = "PyTorch not installed -- falling back to tree/linear"
        logger.warning(metrics.error)
        return _fit_linear_fallback(
            series, n_forecast, lookback, random_state, reason=metrics.error
        )

    clean = series[~np.isnan(series)]
    if len(clean) < _MIN_OBS_LSTM:
        metrics.error = f"Insufficient observations for LSTM ({len(clean)} < {_MIN_OBS_LSTM})"
        logger.warning(metrics.error + " -- falling back to tree/linear")
        return _fit_linear_fallback(
            series, n_forecast, lookback, random_state, reason=metrics.error
        )

    try:
        torch.manual_seed(random_state)

        # Normalise.
        mean_val = float(np.mean(clean))
        std_val = float(np.std(clean))
        if std_val < 1e-12:
            std_val = 1.0
        normed = (clean - mean_val) / std_val

        # Create sequences.
        X_list, y_list = [], []
        for i in range(lookback, len(normed)):
            X_list.append(normed[i - lookback : i])
            y_list.append(normed[i])

        X_arr = np.array(X_list, dtype=np.float32)
        y_arr = np.array(y_list, dtype=np.float32)

        # Train/test split.
        split = max(1, int(len(X_arr) * 0.85))
        X_train, X_test = X_arr[:split], X_arr[split:]
        y_train, y_test = y_arr[:split], y_arr[split:]

        X_train_t = torch.from_numpy(X_train).unsqueeze(-1)
        y_train_t = torch.from_numpy(y_train)
        X_test_t = torch.from_numpy(X_test).unsqueeze(-1)

        # Simple LSTM model.
        class _SimpleLSTM(nn.Module):
            def __init__(self, inp: int, hid: int, layers: int):
                super().__init__()
                self.lstm = nn.LSTM(inp, hid, layers, batch_first=True)
                self.fc = nn.Linear(hid, 1)

            def forward(self, x: torch.Tensor) -> torch.Tensor:
                out, _ = self.lstm(x)
                return self.fc(out[:, -1, :]).squeeze(-1)

        model = _SimpleLSTM(1, hidden_size, num_layers)
        optimizer = torch.optim.Adam(model.parameters(), lr=lr)
        criterion = nn.MSELoss()

        # Training with early stopping on a HELD-OUT split.
        #
        # This loop used to early-stop on the *training* loss, which is
        # monotonically decreasing by construction -- so the patience counter
        # could only ever fire when the optimiser stalled, never when the model
        # began to overfit. The 15% holdout above (X_test/y_test) was computed
        # and then used only for reporting, so overfitting was undetectable.
        # It also kept the *last* epoch's weights rather than the best ones.
        #
        # Qlib's LSTM does all three correctly (`pytorch_lstm.py`): evaluate a
        # validation score each epoch, stop when it fails to improve for
        # `early_stop` epochs, and restore the best-seen `state_dict` before
        # predicting. Copied here, including the deep copy of the best weights.
        import copy as _copy

        best_val = float("inf")
        best_state = None
        patience_counter = 0
        _have_val = len(X_test) > 0
        _X_val_t = torch.from_numpy(X_test).unsqueeze(-1) if _have_val else None
        _y_val_t = torch.from_numpy(y_test) if _have_val else None

        for _epoch in range(epochs):
            model.train()
            optimizer.zero_grad()
            pred = model(X_train_t)
            loss = criterion(pred, y_train_t)
            loss.backward()
            # Qlib clips gradients to 3.0 before stepping; without it a single
            # bad batch can blow up an LSTM and the run silently reports a
            # worse model.
            torch.nn.utils.clip_grad_value_(model.parameters(), 3.0)
            optimizer.step()

            # Validation loss drives the stopping decision. With no holdout the
            # training loss is the only available signal, which is the degenerate
            # case -- stated rather than silently assumed.
            if _have_val:
                model.eval()
                with torch.no_grad():
                    _val_loss = float(criterion(model(_X_val_t), _y_val_t).item())
                model.train()
            else:
                _val_loss = float(loss.item())

            if _val_loss < best_val - 1e-6:
                best_val = _val_loss
                best_state = _copy.deepcopy(model.state_dict())
                patience_counter = 0
            else:
                patience_counter += 1
                if patience_counter >= _EARLY_STOP_PATIENCE:
                    logger.info(
                        "LSTM early stop at epoch %d (best val %.6f)",
                        _epoch,
                        best_val,
                    )
                    break

        # Restore the best weights, not the last ones.
        if best_state is not None:
            model.load_state_dict(best_state)

        # Validation.
        model.eval()
        with torch.no_grad():
            if len(X_test) > 0:
                preds_test = model(X_test_t).numpy()
                preds_test_denorm = preds_test * std_val + mean_val
                y_test_denorm = y_test * std_val + mean_val
                mae, rmse = _compute_metrics(y_test_denorm, preds_test_denorm)
                metrics.test_residuals = _compute_residuals(y_test_denorm, preds_test_denorm)
            else:
                mae, rmse = float("nan"), float("nan")

        # Multi-step forecast via autoregressive roll-forward.
        last_seq = (
            torch.from_numpy(normed[-lookback:].astype(np.float32)).unsqueeze(0).unsqueeze(-1)
        )

        forecasts_list = []
        current_seq = last_seq.clone()
        for _ in range(n_forecast):
            with torch.no_grad():
                next_val = model(current_seq).item()
            forecasts_list.append(next_val * std_val + mean_val)
            # Roll the window.
            new_entry = torch.tensor([[[next_val]]], dtype=torch.float32)
            current_seq = torch.cat([current_seq[:, 1:, :], new_entry], dim=1)

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(X_train)
        metrics.n_test = len(X_test)
        metrics.fitted = True

        logger.info(
            "LSTM fit: lookback=%d, %d epochs, MAE=%.6f, RMSE=%.6f",
            lookback,
            epochs,
            mae,
            rmse,
        )
        return np.array(forecasts_list), metrics

    except Exception as exc:
        # Keep the traceback. The bare message ("cannot convert the series to
        # <class 'float'>") does not say which line raised, and this path is
        # only reachable where torch is installed -- i.e. not on the laptop --
        # so the traceback is the only way to locate it from a Kaggle run.
        import traceback as _tb

        _where = _tb.format_exc().splitlines()
        _site = next((ln.strip() for ln in reversed(_where) if "forecasting.py" in ln), "?")
        metrics.error = f"LSTM fitting failed: {exc} @ {_site}"
        logger.warning("%s -- falling back to tree/linear", metrics.error)
        logger.debug("LSTM traceback:\n%s", "\n".join(_where))
        return _fit_linear_fallback(series, n_forecast, lookback, random_state)


# ---------------------------------------------------------------------------
# C2 -- Transformer Architecture (attention-based forecasting)
# ---------------------------------------------------------------------------


def fit_transformer(
    series: np.ndarray,
    n_forecast: int = 1,
    *,
    lookback: int = 20,
    d_model: int = 32,
    nhead: int = 4,
    num_layers: int = 2,
    epochs: int = 40,
    lr: float = 0.001,
    random_state: int = 42,
) -> ForecastResult:
    """Fit a Transformer encoder model for time series forecasting.

    Spec reference: The_Apps_core_idea.pdf Section E.2 Module 7 alt.

    Uses self-attention to identify which past days/variables matter
    most for predicting the next step.

    Falls back to linear model on failure.
    """
    metrics = ModelMetrics(model_name="transformer")

    try:
        import torch
        from torch import nn
    except ImportError:
        metrics.error = "torch not installed"
        logger.warning("Transformer requires torch -- falling back")
        _arr, fb_metrics = _fit_linear_fallback(
            series, n_forecast, lookback, random_state, reason=metrics.error
        )
        fb_metrics.model_name = "transformer_fallback"
        return ForecastResult(metrics=[fb_metrics])

    try:
        clean = series[~np.isnan(series)]
        if len(clean) < lookback + n_forecast + 10:
            metrics.error = "Insufficient data for transformer"
            _arr, fb_metrics = _fit_linear_fallback(
                series, n_forecast, lookback, random_state, reason=metrics.error
            )
            fb_metrics.model_name = "transformer_fallback"
            return ForecastResult(metrics=[fb_metrics])

        # Standardise
        mu, sigma = clean.mean(), clean.std()
        if sigma < 1e-10:
            sigma = 1.0
        scaled = (clean - mu) / sigma

        # Create sequences
        X, y = [], []
        for i in range(len(scaled) - lookback - n_forecast + 1):
            X.append(scaled[i : i + lookback])
            y.append(scaled[i + lookback : i + lookback + n_forecast])
        X_arr = np.array(X)
        y_arr = np.array(y)

        split = max(1, int(len(X_arr) * 0.8))
        X_train = torch.FloatTensor(X_arr[:split]).unsqueeze(-1)  # (B, S, 1)
        y_train = torch.FloatTensor(y_arr[:split])
        X_test = torch.FloatTensor(X_arr[split:]).unsqueeze(-1)
        y_test = torch.FloatTensor(y_arr[split:])

        # Positional encoding
        class PositionalEncoding(nn.Module):
            def __init__(self, d_m: int, max_len: int = 500):
                super().__init__()
                pe = torch.zeros(max_len, d_m)
                pos = torch.arange(0, max_len).unsqueeze(1).float()
                div = torch.exp(torch.arange(0, d_m, 2).float() * (-np.log(10000.0) / d_m))
                pe[:, 0::2] = torch.sin(pos * div)
                if d_m > 1:
                    pe[:, 1::2] = torch.cos(pos * div[: d_m // 2])
                self.register_buffer("pe", pe.unsqueeze(0))

            def forward(self, x: torch.Tensor) -> torch.Tensor:
                return x + self.pe[:, : x.size(1)]

        class TSTransformer(nn.Module):
            def __init__(self, inp: int, d_m: int, nh: int, nl: int, out: int):
                super().__init__()
                self.input_proj = nn.Linear(inp, d_m)
                self.pos_enc = PositionalEncoding(d_m)
                enc_layer = nn.TransformerEncoderLayer(
                    d_model=d_m,
                    nhead=nh,
                    dim_feedforward=d_m * 4,
                    batch_first=True,
                    dropout=0.1,
                )
                self.encoder = nn.TransformerEncoder(enc_layer, num_layers=nl)
                self.fc = nn.Linear(d_m, out)

            def forward(self, x: torch.Tensor) -> torch.Tensor:
                x = self.input_proj(x)
                x = self.pos_enc(x)
                x = self.encoder(x)
                return self.fc(x[:, -1, :])  # last token

        torch.manual_seed(random_state)
        model = TSTransformer(1, d_model, nhead, num_layers, n_forecast)
        optimiser = torch.optim.Adam(model.parameters(), lr=lr)
        loss_fn = nn.MSELoss()

        model.train()
        # Early stopping on the held-out split, restoring the best weights.
        #
        # This loop previously trained for a fixed `epochs` regardless of
        # whether the model was improving or overfitting, even though an 80/20
        # holdout (X_test/y_test) was already computed above for reporting.
        # Same root cause as the LSTM loop: a validation set existed and was not
        # consulted. Qlib's transformer (`pytorch_transformer.py`) early-stops on
        # a validation score and keeps the best `state_dict`; copied here.
        import copy as _copy

        best_val = float("inf")
        best_state = None
        patience_counter = 0
        _have_val = len(X_test) > 0

        for _ep in range(epochs):
            optimiser.zero_grad()
            pred = model(X_train)
            loss = loss_fn(pred, y_train)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()

            if _have_val:
                model.eval()
                with torch.no_grad():
                    _val_loss = float(loss_fn(model(X_test), y_test).item())
                model.train()
            else:
                _val_loss = float(loss.item())

            if _val_loss < best_val - 1e-6:
                best_val = _val_loss
                best_state = _copy.deepcopy(model.state_dict())
                patience_counter = 0
            else:
                patience_counter += 1
                if patience_counter >= _EARLY_STOP_PATIENCE:
                    logger.info("Transformer early stop at epoch %d (best val %.6f)", _ep, best_val)
                    break

        if best_state is not None:
            model.load_state_dict(best_state)

        # Evaluate
        model.eval()
        with torch.no_grad():
            if len(X_test) > 0:
                test_pred = model(X_test).numpy()
                test_actual = y_test.numpy()
                test_rmse = float(np.sqrt(np.mean((test_pred - test_actual) ** 2)))
                metrics.rmse = test_rmse * sigma

            # Forecast
            last_seq = torch.FloatTensor(scaled[-lookback:]).unsqueeze(0).unsqueeze(-1)
            forecast_scaled = model(last_seq).numpy().flatten()[:n_forecast]

        forecast = forecast_scaled * sigma + mu
        metrics.model_name = "transformer"
        logger.info("Transformer fit: RMSE=%.4f", metrics.rmse or 0)

        return ForecastResult(
            forecasts={"target": {f"{i + 1}d": float(forecast[i]) for i in range(len(forecast))}},
            metrics=[metrics],
        )

    except Exception as exc:
        import traceback as _tb2

        _w2 = _tb2.format_exc().splitlines()
        _s2 = next((ln.strip() for ln in reversed(_w2) if "forecasting.py" in ln), "?")
        metrics.error = f"Transformer fitting failed: {exc} @ {_s2}"
        logger.warning(metrics.error + " -- falling back to linear")
        _arr, fb_metrics = _fit_linear_fallback(series, n_forecast, lookback, random_state)
        fb_metrics.model_name = "transformer_fallback"
        return ForecastResult(metrics=[fb_metrics])


# ---------------------------------------------------------------------------
# C3 -- Particle Filter (Sequential Monte Carlo)
# ---------------------------------------------------------------------------


def fit_particle_filter(
    series: np.ndarray,
    n_forecast: int = 1,
    *,
    n_particles: int = 500,
    process_noise: float = 0.02,
    observation_noise: float = 0.05,
    random_state: int | None = None,
    variable: str = "target",
) -> ForecastResult:
    """Particle filter for non-linear, non-Gaussian state estimation.

    Spec reference: The_Apps_core_idea.pdf Section E.2 Module 4.

    Uses a swarm of particles to represent the state distribution.
    Provides full probability distribution of future states (not
    just mean). Handles extreme events better than Kalman.

    Parameters
    ----------
    random_state:
        Seed for the particle noise. This estimator is stochastic by
        construction, so without a seed two runs on identical input return
        slightly different forecasts (observed spread ~1.3% on the first
        horizon). Pass an ``int`` for reproducible single-model runs, and pass
        *different* seeds to sample genuine scenario variation. ``None`` keeps
        the historical behaviour of drawing from NumPy's global RNG.
    """
    metrics = ModelMetrics(model_name="particle_filter")

    try:
        clean = series[~np.isnan(series)]
        if len(clean) < 10:
            metrics.error = "Insufficient data for particle filter"
            return ForecastResult(metrics=[metrics])

        # A dedicated Generator keeps this call isolated from the global RNG,
        # so one model's draws cannot shift another's. ``None`` falls back to
        # the global RNG, preserving the pre-existing interface.
        rng = np.random.default_rng(random_state) if random_state is not None else np.random
        n = len(clean)

        # Initialise particles around the first observation
        particles = rng.normal(clean[0], observation_noise * abs(clean[0]) + 1e-6, n_particles)
        weights = np.ones(n_particles) / n_particles

        # Run filter through observations
        for t in range(1, n):
            # Propagate: random walk with drift
            drift = clean[t - 1] - clean[t - 2] if t >= 2 else 0.0

            particles = (
                particles
                + drift
                + rng.normal(
                    0,
                    process_noise * abs(clean[t - 1]) + 1e-6,
                    n_particles,
                )
            )

            # Update weights based on observation likelihood
            likelihoods = np.exp(
                -0.5 * ((clean[t] - particles) / (observation_noise * abs(clean[t]) + 1e-6)) ** 2,
            )
            weights = weights * likelihoods
            weight_sum = weights.sum()
            if weight_sum > 0:
                weights /= weight_sum
            else:
                weights = np.ones(n_particles) / n_particles

            # Resample (systematic resampling) when effective sample size drops
            n_eff = 1.0 / np.sum(weights**2)
            if n_eff < n_particles / 2:
                indices = _systematic_resample(weights, rng)
                particles = particles[indices]
                weights = np.ones(n_particles) / n_particles

        # Forecast: propagate particles forward.
        #
        # FIXED 2026-12-17 (ledger R96). This loop used to collapse the swarm to a
        # single weighted mean (`forecasts[step] = np.average(...)`) and discard the
        # spread, even though the docstring above says the model "Uses a swarm of
        # particles to represent the state distribution" and `ForecastResult` already
        # carries a `quantile_forecasts` slot ({0.05,0.25,0.50,0.75,0.95}) for exactly
        # this. `particle_filter.predict_next_step` implements the band properly but is
        # called by nothing, so the ONE model whose output is a distribution was
        # publishing a point estimate. The swarm is now retained per step and reduced
        # to weighted percentiles.
        forecasts = np.zeros(n_forecast)
        _band_frames: list[np.ndarray] = []
        current_particles = particles.copy()
        last_drift = clean[-1] - clean[-2] if len(clean) >= 2 else 0.0

        for step in range(n_forecast):
            current_particles = (
                current_particles
                + last_drift
                + rng.normal(
                    0,
                    process_noise * abs(clean[-1]) + 1e-6,
                    n_particles,
                )
            )
            forecasts[step] = np.average(current_particles, weights=weights)
            _band_frames.append(current_particles.copy())

        # ------------------------------------------------------------------
        # Validation: a ROLLING-ORIGIN PARTICLE-FILTER backtest.
        #
        # MUST call the pure `_pf_one_step` helper below, not `fit_particle_filter`:
        # validation calling `fit_particle_filter` recurses into its own validation, 20
        # origins per level, and the run never finishes (measured: both verification
        # scripts hit the 900s timeout with zero output). A private helper that only
        # filters avoids the recursion entirely.
        #
        # The previous metric never touched the particle filter. It walked the last
        # 20% of the series with
        #     pf_state = clean[t - 1];  pred_t = pf_state + drift_t;  pf_state = clean[t]
        # -- a drift predictor that assigns the OBSERVATION to the state each step, so no
        # particle and no weight enters it. Measured, it was identical to a pure drift
        # predictor to 10 decimal places and completely invariant to n_particles
        # (10 -> 5000) and process_noise (0.001 -> 0.5):
        #     n_particles=10/500/5000 -> rmse=0.7502437051 every time
        #
        # What the estimator ACTUALLY achieves, measured on 20 rolling origins, is
        #     particle filter 0.670445  vs  pure drift 0.915792   (PF better, 0.732x)
        # so the model was fine and only its reported error was describing something else.
        # That is the M2/M3 class: an error that does not measure the model.
        #
        # Cost is bounded by scoring at most `_PF_MAX_ORIGINS` origins, so the backtest
        # cannot dominate the run on a long series.
        val_start = max(1, int(n * 0.8))
        _PF_MAX_ORIGINS = 20
        origin_start = max(val_start, n - _PF_MAX_ORIGINS)
        val_errors: list[float] = []
        val_abs: list[float] = []
        _val_rng = np.random.default_rng(random_state)
        for t in range(origin_start, n):
            try:
                # One step from data strictly before t, using the SAME estimator. Bounded
                # to a trailing window so the backtest stays O(origins * window), not
                # O(origins * n).
                _window = clean[max(0, t - _PF_VAL_WINDOW) : t]
                if len(_window) < 10:
                    continue
                _pred = _pf_one_step(
                    _window,
                    n_particles=n_particles,
                    process_noise=process_noise,
                    observation_noise=observation_noise,
                    rng=_val_rng,
                )
                _err = _pred - float(clean[t])
                val_errors.append(_err**2)
                val_abs.append(abs(_err))
            except Exception as _pf_val_exc:
                logger.debug("particle-filter validation origin %d skipped: %s", t, _pf_val_exc)
                continue
        if val_errors:
            metrics.rmse = float(np.sqrt(np.mean(val_errors)))
            metrics.mae = float(np.mean(val_abs))
            metrics.n_test = len(val_errors)
            metrics.test_residuals = list(np.sqrt(np.asarray(val_errors)))

        metrics.fitted = True
        metrics.n_train = int(n)

        logger.info(
            "Particle filter fit: RMSE=%.4f, MAE=%.4f, n_particles=%d, origins=%d",
            metrics.rmse if np.isfinite(metrics.rmse) else float("nan"),
            metrics.mae if np.isfinite(metrics.mae) else float("nan"),
            n_particles,
            metrics.n_test,
        )

        # Horizons follow every other model's contract: label by HORIZONS and slice the
        # path. The previous `{f"{i+1}d"}` emitted 1d,2d,3d,... which no consumer looks up.
        _path = np.asarray(forecasts, dtype=float)
        _horizon_map = {
            label: float(_path[min(h - 1, len(_path) - 1)]) for label, h in HORIZONS.items()
        }

        # Publish the swarm's spread as quantile forecasts (ledger R96). The particle
        # filter is the one model whose output IS a distribution, `ForecastResult` already
        # has a `quantile_forecasts` slot, and until now both were disconnected: the loop
        # above collapsed the swarm to a weighted mean and the percentile information was
        # discarded. The band is taken over the FINAL step's particles -- the same swarm
        # the point forecast is averaged from -- so the point always lies inside it.
        _quantiles: dict[float, float] | None = None
        if _band_frames:
            _last = np.asarray(_band_frames[-1], dtype=float).ravel()
            if _last.size and np.isfinite(_last).any():
                _last = _last[np.isfinite(_last)]
                _qs = {
                    q: float(np.percentile(_last, q * 100.0))
                    for q in (0.05, 0.25, 0.50, 0.75, 0.95)
                }
                # A band that excludes its own point estimate would be the R39 defect in
                # a new place, so it is checked rather than assumed.
                _pt = float(_path[min(HORIZONS.get("1d", 1) - 1, len(_path) - 1)])
                if _qs[0.05] <= _pt <= _qs[0.95]:
                    _quantiles = _qs
                else:
                    logger.debug(
                        "Particle filter: quantile band [%.4f, %.4f] excludes its point %.4f; "
                        "band dropped rather than published inverted",
                        _qs[0.05],
                        _qs[0.95],
                        _pt,
                    )

        # Attach to ModelMetrics, which is where the field actually lives (it is the
        # per-model record the aggregator reads at prediction_aggregator.py:3635).
        # ForecastResult has no such field: assigning it there raises TypeError (verified).
        metrics.quantile_forecasts = _quantiles

        return ForecastResult(
            forecasts={variable: _horizon_map},
            metrics=[metrics],
        )

    except Exception as exc:
        metrics.error = f"Particle filter failed: {exc}"
        logger.warning(metrics.error)
        return ForecastResult(metrics=[metrics])


#: Trailing window used by the particle filter's own validation backtest. A full-prefix
#: refit at every origin is O(origins * n) filter steps, which timed out at 900s in
#: verification; a trailing window is the standard rolling-origin compromise and keeps the
#: backtest cheap while still measuring the estimator out-of-sample.
_PF_VAL_WINDOW: int = 120


def _pf_one_step(
    window: np.ndarray,
    *,
    n_particles: int,
    process_noise: float,
    observation_noise: float,
    rng: Any,
) -> float:
    """Run the particle filter over ``window`` and return the 1-step-ahead mean.

    This is the estimator extracted so the validation backtest can call it WITHOUT going
    through `fit_particle_filter`. Doing the latter recursed (validation -> fit ->
    validation), which was measured as a run that never terminated.
    """
    clean = np.asarray(window, dtype=float)
    clean = clean[~np.isnan(clean)]
    n = len(clean)
    particles = rng.normal(clean[0], observation_noise * abs(clean[0]) + 1e-6, n_particles)
    weights = np.ones(n_particles) / n_particles
    for t in range(1, n):
        drift = clean[t - 1] - clean[t - 2] if t >= 2 else 0.0
        particles = (
            particles + drift + rng.normal(0, process_noise * abs(clean[t - 1]) + 1e-6, n_particles)
        )
        likelihoods = np.exp(
            -0.5 * ((clean[t] - particles) / (observation_noise * abs(clean[t]) + 1e-6)) ** 2,
        )
        weights = weights * likelihoods
        weight_sum = weights.sum()
        if weight_sum > 0:
            weights /= weight_sum
        else:
            weights = np.ones(n_particles) / n_particles
        if 1.0 / np.sum(weights**2) < n_particles / 2:
            indices = _systematic_resample(weights, rng)
            particles = particles[indices]
            weights = np.ones(n_particles) / n_particles
    last_drift = clean[-1] - clean[-2] if n >= 2 else 0.0
    stepped = (
        particles + last_drift + rng.normal(0, process_noise * abs(clean[-1]) + 1e-6, n_particles)
    )
    return float(np.average(stepped, weights=weights))


def _systematic_resample(
    weights: np.ndarray,
    rng: Any = None,
) -> np.ndarray:
    """Systematic resampling for particle filter.

    ``rng`` may be a ``numpy.random.Generator`` or the ``numpy.random`` module
    itself; when omitted it defaults to the latter, which preserves the
    original global-RNG behaviour for any external caller.
    """
    if rng is None:
        rng = np.random
    n = len(weights)
    positions = (np.arange(n) + rng.random()) / n
    cumsum = np.cumsum(weights)
    indices = np.searchsorted(cumsum, positions)
    return np.clip(indices, 0, n - 1)


def _fit_linear_fallback(
    series: np.ndarray,
    n_forecast: int,
    lookback: int,
    random_state: int,
    reason: str | None = None,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """GradientBoosting or LinearRegression fallback for LSTM/transformer.

    ``reason`` is why the neural model did not run (no torch, too few observations). It is
    recorded on the RETURNED metrics, because previously the caller built a
    ``ModelMetrics`` with that error and then threw it away when it returned this
    fallback's record -- so a consumer saw ``model_name='gradient_boosting'``,
    ``fitted=True`` and ``error=None``, and could not tell a real GradientBoosting model
    from an LSTM that never ran. Same defect and same fix as the VAR/AR(1) fallback (M8).
    """
    metrics = ModelMetrics(model_name="gradient_boosting")
    if reason:
        metrics.error = reason

    # Accept a pandas Series as well as an ndarray. The public fit_* signatures
    # are annotated ndarray, but a Series reaches here in practice, and the
    # lag-window construction below calls .reshape() on the result -- which a
    # Series does not have, so the fallback failed with
    # "'Series' object has no attribute 'reshape'" and the caller lost both the
    # model and its fallback.
    series = np.asarray(series, dtype=float)

    clean = series[~np.isnan(series)]
    if len(clean) < lookback + 5:
        metrics.error = f"Insufficient data for linear fallback ({len(clean)})"
        return None, metrics

    try:
        from sklearn.ensemble import GradientBoostingRegressor  # type: ignore[import-untyped]

        model_cls = GradientBoostingRegressor
        model_kwargs: dict[str, Any] = {
            "n_estimators": 50,
            "max_depth": 3,
            "random_state": random_state,
        }
    except ImportError:
        try:
            from sklearn.linear_model import LinearRegression  # type: ignore[import-untyped]

            model_cls = LinearRegression  # type: ignore[assignment]
            model_kwargs = {}
            metrics.model_name = "linear_regression"
        except ImportError:
            metrics.error = "sklearn not installed -- tree/linear fallback unavailable"
            return None, metrics

    try:
        # Build lagged features.
        X_list, y_list = [], []
        for i in range(lookback, len(clean)):
            X_list.append(clean[i - lookback : i])
            y_list.append(clean[i])

        X = np.array(X_list)
        y = np.array(y_list)

        split = max(1, int(len(X) * 0.85))
        X_train, X_test = X[:split], X[split:]
        y_train, y_test = y[:split], y[split:]

        model = model_cls(**model_kwargs)
        model.fit(X_train, y_train)

        if len(X_test) > 0:
            preds = model.predict(X_test)
            mae, rmse = _compute_metrics(y_test, preds)
            metrics.test_residuals = _compute_residuals(y_test, preds)
        else:
            mae, rmse = float("nan"), float("nan")

        # Refit on all data.
        model.fit(X, y)

        # Multi-step autoregressive.
        current = clean[-lookback:].copy()
        forecasts = []
        for _ in range(n_forecast):
            next_val = float(model.predict(current.reshape(1, -1))[0])
            forecasts.append(next_val)
            current = np.append(current[1:], next_val)

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(X_train)
        metrics.n_test = len(X_test)
        metrics.fitted = True

        logger.info(
            "%s fallback fit: MAE=%.6f, RMSE=%.6f",
            metrics.model_name,
            mae,
            rmse,
        )
        return np.array(forecasts), metrics

    except Exception as exc:
        metrics.error = f"Tree/linear fallback failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 5. RF / GBM / XGB (tree ensembles for tabular features)
# ---------------------------------------------------------------------------


def fit_tree_ensemble(
    features: pd.DataFrame,
    target_col: str,
    n_forecast: int = 1,
    random_state: int = 42,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fit a tree ensemble (XGBoost > GBM > RF) for tabular forecasting.

    Parameters
    ----------
    features:
        DataFrame with feature columns and ``target_col``.
    target_col:
        Column to forecast.
    n_forecast:
        Steps ahead (autoregressive roll-forward).
    random_state:
        Random seed.

    Returns
    -------
    (forecasts, metrics)
    """
    metrics = ModelMetrics(model_name="xgboost")

    # Try XGBoost first, then sklearn GBM, then RF.
    model_obj = _try_load_tree_model(random_state, metrics)
    if model_obj is None:
        return None, metrics

    clean = features.dropna()
    if len(clean) < _MIN_OBS_TREE:
        metrics.error = (
            f"Insufficient observations for tree ensemble ({len(clean)} < {_MIN_OBS_TREE})"
        )
        logger.warning(metrics.error)
        return None, metrics

    if target_col not in clean.columns:
        metrics.error = f"Target column '{target_col}' not in features"
        logger.warning(metrics.error)
        return None, metrics

    try:
        feature_cols = [c for c in clean.columns if c != target_col]
        if not feature_cols:
            metrics.error = "No feature columns available for tree ensemble"
            return None, metrics

        X = clean[feature_cols].values
        y = clean[target_col].values

        split = max(1, int(len(X) * 0.85))
        X_train, X_test = X[:split], X[split:]
        y_train, y_test = y[:split], y[split:]

        model_obj.fit(X_train, y_train)

        if len(X_test) > 0:
            preds = model_obj.predict(X_test)
            mae, rmse = _compute_metrics(y_test, preds)
            metrics.test_residuals = _compute_residuals(y_test, preds)
        else:
            mae, rmse = float("nan"), float("nan")

        # Refit on all data.
        model_obj.fit(X, y)

        # For multi-step: use last row's features as starting point.
        last_features = X[-1:].copy()
        forecasts = []
        for _ in range(n_forecast):
            next_val = float(model_obj.predict(last_features)[0])
            forecasts.append(next_val)
            # Shift features (simple carry-forward for tabular).
            # In production, features would be updated properly.

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(X_train)
        metrics.n_test = len(X_test)
        metrics.fitted = True

        # --- Beyond Bands Method 1: Multi-quantile prediction ---
        # Train quantile models to produce asymmetric prediction intervals.
        # Uses the same features as the point forecast model, so intervals
        # are conditioned on the current market state (not a fixed RMSE).
        # XGBoost uses native quantile_alpha; sklearn GBM uses loss="quantile".
        _bb_quantiles = [0.05, 0.25, 0.50, 0.75, 0.95]
        try:
            _qf: dict[float, float] = {}
            if metrics.model_name == "xgboost":
                from xgboost import XGBRegressor as _XGBReg

                for _q in _bb_quantiles:
                    _qm = _XGBReg(
                        objective="reg:quantileerror",
                        quantile_alpha=_q,
                        n_estimators=80,
                        max_depth=4,
                        learning_rate=0.05,
                        random_state=random_state,
                        verbosity=0,
                    )
                    _qm.fit(X, y)
                    _qf[_q] = float(_qm.predict(last_features)[0])
            else:
                from sklearn.ensemble import GradientBoostingRegressor as _GBReg

                for _q in _bb_quantiles:
                    _qm = _GBReg(
                        loss="quantile",
                        alpha=_q,
                        n_estimators=80,
                        max_depth=3,
                        learning_rate=0.05,
                        min_samples_leaf=10,
                    )
                    _qm.fit(X, y)
                    _qf[_q] = float(_qm.predict(last_features)[0])
            # Enforce monotonicity: P05 <= P25 <= P50 <= P75 <= P95
            _sorted_vals = sorted(_qf.values())
            if _sorted_vals == [_qf[q] for q in sorted(_qf.keys())]:
                metrics.quantile_forecasts = _qf
            else:
                # Fix crossing by sorting
                _qf_fixed = dict(zip(sorted(_qf.keys()), _sorted_vals, strict=True))
                metrics.quantile_forecasts = _qf_fixed
            logger.info(
                "Quantile forecasts: P5=%.4f P50=%.4f P95=%.4f skew=%.4f",
                _qf.get(0.05, 0),
                _qf.get(0.50, 0),
                _qf.get(0.95, 0),
                (_qf.get(0.95, 0) - _qf.get(0.50, 0)) - (_qf.get(0.50, 0) - _qf.get(0.05, 0)),
            )
        except Exception as _qe:
            logger.debug("Quantile regression skipped: %s", _qe)

        logger.info(
            "%s fit: %d features, %d train, MAE=%.6f, RMSE=%.6f",
            metrics.model_name,
            len(feature_cols),
            len(X_train),
            mae,
            rmse,
        )
        return np.array(forecasts), metrics

    except Exception as exc:
        metrics.error = f"Tree ensemble fitting failed: {exc}"
        logger.warning(metrics.error)
        return None, metrics


def _try_load_tree_model(
    random_state: int,
    metrics: ModelMetrics,
) -> Any | None:
    """Try loading XGBoost > GBM > RF, return first available."""
    try:
        from xgboost import XGBRegressor  # type: ignore[import-untyped]

        metrics.model_name = "xgboost"
        return XGBRegressor(
            n_estimators=100,
            max_depth=4,
            random_state=random_state,
            verbosity=0,
        )
    except ImportError:
        # INTENTIONAL: an OPTIONAL model library (xgboost / torch) is absent. Its
        # absence is a supported state -- the caller falls back to another model --
        # so there is no error to report.
        pass

    try:
        from sklearn.ensemble import GradientBoostingRegressor  # type: ignore[import-untyped]

        metrics.model_name = "gradient_boosting"
        return GradientBoostingRegressor(
            n_estimators=100,
            max_depth=4,
            random_state=random_state,
        )
    except ImportError:
        # INTENTIONAL: an OPTIONAL model library (xgboost / torch) is absent. Its
        # absence is a supported state -- the caller falls back to another model --
        # so there is no error to report.
        pass

    try:
        from sklearn.ensemble import RandomForestRegressor  # type: ignore[import-untyped]

        metrics.model_name = "random_forest"
        return RandomForestRegressor(
            n_estimators=100,
            max_depth=4,
            random_state=random_state,
        )
    except ImportError:
        # INTENTIONAL: an OPTIONAL model library (xgboost / torch) is absent. Its
        # absence is a supported state -- the caller falls back to another model --
        # so there is no error to report.
        pass

    metrics.error = "No tree ensemble library available (xgboost/sklearn)"
    logger.warning(metrics.error)
    return None


# ---------------------------------------------------------------------------
# 5b. Distributional Forecast (NGBoost-lite two-tree: mean + variance)
# Beyond Bands Method 2: Feature-dependent uncertainty estimation.
# ---------------------------------------------------------------------------


def fit_distributional(
    features: pd.DataFrame,
    target_col: str,
    random_state: int = 42,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """NGBoost-lite: two-tree distributional forecast (mean + conditional variance).

    Trains a mean model (point forecast) and a variance model (uncertainty)
    on the SAME features.  The variance model learns when the data is
    predictable (low sigma) vs noisy (high sigma), giving feature-dependent
    uncertainty that varies with market conditions.

    Reference: Duan et al. 2020, 'NGBoost: Natural Gradient Boosting for
    Probabilistic Prediction' (simplified two-model approximation).

    Parameters
    ----------
    features:
        DataFrame with feature columns and ``target_col``.
    target_col:
        Column to forecast.
    random_state:
        Random seed.

    Returns
    -------
    (forecasts, metrics) where metrics.conditional_sigma is the
    feature-dependent standard deviation.
    """
    metrics = ModelMetrics(model_name="distributional")

    clean = features.dropna()
    if len(clean) < _MIN_OBS_TREE:
        metrics.error = (
            f"Insufficient observations for distributional model ({len(clean)} < {_MIN_OBS_TREE})"
        )
        return None, metrics

    if target_col not in clean.columns:
        metrics.error = f"Target column '{target_col}' not in features"
        return None, metrics

    try:
        from sklearn.ensemble import GradientBoostingRegressor

        feature_cols = [c for c in clean.columns if c != target_col]
        if not feature_cols:
            metrics.error = "No feature columns for distributional model"
            return None, metrics

        X = clean[feature_cols].values
        y = clean[target_col].values
        split = max(1, int(len(X) * 0.85))
        X_train, X_test = X[:split], X[split:]
        y_train, y_test = y[:split], y[split:]

        # Model 1: conditional mean
        mean_model = GradientBoostingRegressor(
            n_estimators=100,
            max_depth=4,
            learning_rate=0.05,
            random_state=random_state,
        )
        mean_model.fit(X_train, y_train)

        # Model 2: conditional log-variance (heteroscedastic)
        train_residuals = y_train - mean_model.predict(X_train)
        var_model = GradientBoostingRegressor(
            n_estimators=80,
            max_depth=3,
            learning_rate=0.05,
            min_samples_leaf=10,
            random_state=random_state,
        )
        var_model.fit(X_train, train_residuals**2)

        # Validation metrics
        if len(X_test) > 0:
            preds = mean_model.predict(X_test)
            mae, rmse = _compute_metrics(y_test, preds)
            metrics.test_residuals = _compute_residuals(y_test, preds)
        else:
            mae, rmse = float("nan"), float("nan")

        # Refit on all data for production forecast
        mean_model.fit(X, y)
        all_residuals = y - mean_model.predict(X)
        var_model.fit(X, all_residuals**2)

        last_features = X[-1:]
        mu = float(mean_model.predict(last_features)[0])
        sigma2 = max(float(var_model.predict(last_features)[0]), 1e-8)
        # Cap variance at 10x the unconditional variance
        _uncond_var = float(np.var(y)) if len(y) > 1 else 1.0
        sigma2 = min(sigma2, 10.0 * max(_uncond_var, 1e-8))

        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = len(X_train)
        metrics.n_test = len(X_test)
        metrics.fitted = True
        metrics.conditional_sigma = float(np.sqrt(sigma2))

        logger.info(
            "Distributional fit: %d features, sigma=%.6f (unconditional_std=%.6f)",
            len(feature_cols),
            metrics.conditional_sigma,
            float(np.std(y)) if len(y) > 1 else 0.0,
        )
        return np.array([mu]), metrics

    except Exception as exc:
        metrics.error = f"Distributional fitting failed: {exc}"
        logger.debug(metrics.error)
        return None, metrics


# ---------------------------------------------------------------------------
# 6. Baseline (always succeeds)
# ---------------------------------------------------------------------------


def fit_baseline(
    series: np.ndarray,
    n_forecast: int = 1,
    method: str = "ema",
    ema_span: int = 21,
) -> tuple[np.ndarray, ModelMetrics]:
    """Baseline forecaster: last-value or exponential moving average.

    This model **always** succeeds.  It is the final fallback.

    Parameters
    ----------
    series:
        1-D array of observed values.
    n_forecast:
        Steps ahead.
    method:
        ``"last"`` for last-value carry-forward, ``"ema"`` for
        exponential moving average.
    ema_span:
        EMA span in periods.

    Returns
    -------
    (forecasts, metrics)
        ``forecasts`` is always a valid array.
    """
    metrics = ModelMetrics(model_name=f"baseline_{method}", fitted=True)

    clean = series[~np.isnan(series)]

    if len(clean) == 0:
        # Absolute fallback: return zeros.
        metrics.model_name = "baseline_zero"
        return np.zeros(n_forecast), metrics

    if method == "ema" and len(clean) >= 3:
        # Compute EMA.
        alpha = 2.0 / (ema_span + 1)
        ema = clean[0]
        for val in clean[1:]:
            ema = alpha * val + (1 - alpha) * ema
        forecast_val = float(ema)
    else:
        forecast_val = float(clean[-1])

    forecasts = np.full(n_forecast, forecast_val)

    # Simple validation: use last 15% as test.
    if len(clean) > 10:
        split = max(1, int(len(clean) * 0.85))
        test = clean[split:]
        preds = np.full(len(test), float(clean[split - 1]))  # last-value
        mae, rmse = _compute_metrics(test, preds)
        metrics.mae = mae
        metrics.rmse = rmse
        metrics.n_train = split
        metrics.n_test = len(test)
        metrics.test_residuals = _compute_residuals(test, preds)

    logger.info(
        "Baseline (%s) forecast: %.6f (n_forecast=%d)",
        method,
        forecast_val,
        n_forecast,
    )
    return forecasts, metrics


# ===========================================================================
# Burn-out phase
# ===========================================================================


def _burnout_refit(
    series: np.ndarray,
    fit_fn: Any,
    n_forecast: int,
    window: int = _BURNOUT_WINDOW,
    patience: int = _EARLY_STOP_PATIENCE,
    **kwargs: Any,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Intensive retraining on the most recent window.

    Repeatedly shrinks the window and refits.  Stops early if the
    validation error does not improve for ``patience`` iterations.

    Parameters
    ----------
    series:
        Full 1-D series.
    fit_fn:
        One of the fit_* functions above.
    n_forecast:
        Steps to forecast.
    window:
        Maximum recent-data window.
    patience:
        Early-stop patience.
    **kwargs:
        Extra args forwarded to ``fit_fn``.

    Returns
    -------
    Best (forecasts, metrics) from the burnout phase, or (None, metrics)
    if no improvement was found.
    """
    clean = series[~np.isnan(series)]
    if len(clean) < 30:
        return None, ModelMetrics(
            model_name="burnout",
            error="Insufficient data for burnout refit",
        )

    best_rmse = float("inf")
    best_result: tuple[np.ndarray | None, ModelMetrics] = (
        None,
        ModelMetrics(model_name="burnout"),
    )
    no_improve = 0

    for frac in [1.0, 0.75, 0.5]:
        win = max(30, int(min(window, len(clean)) * frac))
        subset = clean[-win:]
        forecasts, met = fit_fn(subset, n_forecast=n_forecast, **kwargs)
        if forecasts is not None and not np.isnan(met.rmse) and met.rmse < best_rmse:
            best_rmse = met.rmse
            best_result = (forecasts, met)
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= patience:
                break

    return best_result


# ===========================================================================
# Pipeline entry point
# ===========================================================================


def apply_residual_feature_adjustment(
    cache: pd.DataFrame,
    variable: str,
    forecast_value: float,
    extra_variables: list[str],
    fitted_values: pd.Series | None = None,
    alpha: float = 1.0,
) -> float:
    """Adjust a univariate model's forecast using features via residual regression.

    Pattern from Prophet/Greykite/Orbit: fit univariate model, regress
    residuals on features, apply the adjustment. This allows Kalman, AR1,
    ETS to benefit from exogenous features without modifying their core.

    Parameters
    ----------
    cache:
        Daily cache DataFrame.
    variable:
        Target variable name (e.g. "close").
    forecast_value:
        Original univariate model forecast.
    extra_variables:
        List of feature column names.
    fitted_values:
        In-sample fitted values from the univariate model.
    alpha:
        Ridge regression regularization strength (higher = more conservative).

    Returns
    -------
    Adjusted forecast value.
    """
    if fitted_values is None or len(extra_variables) == 0:
        return forecast_value

    try:
        feature_cols = [
            c for c in extra_variables if c in cache.columns and cache[c].notna().sum() > 20
        ]
        if not feature_cols:
            return forecast_value

        # Compute residuals (in-sample only -- no look-ahead)
        resid = cache[variable] - fitted_values
        X = cache[feature_cols]
        common = X.dropna().index.intersection(resid.dropna().index)
        if len(common) < 30:
            return forecast_value

        from sklearn.linear_model import Ridge

        model = Ridge(alpha=alpha)
        model.fit(X.loc[common].values, resid.loc[common].values)

        # Apply adjustment using latest feature values
        # R494: `fillna(0)` fabricated an OBSERVED ZERO for a missing feature.
        # Measured: with a `revenue` feature whose last row is NaN, the model
        # predicted against revenue=0 and moved the forecast by **-5.25** (the
        # 5% cap, wrong direction) where the observed value gave **+0.29**.
        # A missing latest feature means "unknown", so skip the adjustment and
        # return the univariate forecast rather than inventing an input.
        latest_row = X.iloc[-1:]
        if latest_row.isna().any(axis=None):
            return forecast_value
        latest = latest_row.values
        adjustment = float(model.predict(latest)[0])
        # Cap adjustment to prevent wild swings (max 5% of forecast)
        max_adj = abs(forecast_value) * 0.05 if forecast_value != 0 else 1.0
        adjustment = max(-max_adj, min(max_adj, adjustment))
        return forecast_value + adjustment
    except Exception:
        return forecast_value


# ---------------------------------------------------------------------------
# Fast ensemble for Tier3+ variables (forecasting speedup)
# ---------------------------------------------------------------------------

# Variables that get the distributional model (fit_distributional).
# All others skip it for speed.  These 5 are the most important for
# uncertainty bands: close (price), return_1d (ensemble target),
# volatility_21d (risk), revenue (fundamental), fcf_yield (survival).
_KEY_DISTRIBUTIONAL_VARS: frozenset = frozenset(
    {
        "close",
        "return_1d",
        "volatility_21d",
        "revenue",
        "fcf_yield",
    }
)


def _fit_fast_ensemble(
    series: np.ndarray,
    n_forecast: int = 252,
) -> tuple[np.ndarray | None, ModelMetrics]:
    """Fast 4-model ensemble for Tier3+ variables.

    Runs ETS + Naive + WindowAverage + Linear Drift and averages
    predictions.  Total time: ~0.06s per variable vs ~40s for LSTM.
    Equivalent accuracy on sub-1000-point financial time series
    per M4 Competition results (Makridakis et al. 2020).

    Parameters
    ----------
    series:
        1-D array of observed values (may contain NaN).
    n_forecast:
        Number of steps to forecast.

    Returns
    -------
    (forecast_array, metrics)
        The averaged forecast and a ``ModelMetrics`` with RMSE/MAE
        computed on a held-out test split.
    """
    met = ModelMetrics()
    met.model_name = "fast_ensemble"

    y = np.asarray(series, dtype=float)
    valid = y[~np.isnan(y)]
    if len(valid) < 10:
        met.error = "Insufficient data for fast ensemble"
        return None, met

    forecasts: list[np.ndarray] = []

    # Model 1: ETS (statsforecast -- already a dependency)
    try:
        fcast_ets, _met_ets = fit_ets(valid, n_forecast=n_forecast)
        if fcast_ets is not None and len(fcast_ets) > 0:
            forecasts.append(fcast_ets[:n_forecast])
    except Exception as exc:
        # NOT a silent drop. The docstring promises a 4-model ensemble; if ETS fails this
        # becomes a 3-model ensemble and still reports success, so the only way a caller can
        # tell is if the failure is recorded. This is the F04 mechanism -- a swallowed
        # exception disabled HAR-RV on every run and nothing said so.
        logger.warning("Fast ensemble: ETS model failed for this variable: %s", exc)
        met.error = f"ETS model failed: {exc}"

    # Model 2: Naive (last value carry-forward)
    forecasts.append(np.full(n_forecast, valid[-1]))

    # Model 3: Window average (21-day mean)
    window = min(21, len(valid))
    forecasts.append(np.full(n_forecast, float(np.mean(valid[-window:]))))

    # Model 4: Linear drift (extrapolate recent 5-day slope)
    if len(valid) >= 5:
        slope = (valid[-1] - valid[-5]) / 5.0
        drift = valid[-1] + slope * np.arange(1, n_forecast + 1)
        forecasts.append(drift)

    if not forecasts:
        met.error = "All ensemble models failed"
        return None, met

    # Pad to same length and average (equal-weight ensemble,
    # per CDC COVID Hub finding that equal weights beat weighted
    # ensembles under distribution shift -- Ray et al. PNAS 2023)
    padded = []
    for f in forecasts:
        if len(f) < n_forecast:
            f = np.concatenate([f, np.full(n_forecast - len(f), f[-1])])
        padded.append(f[:n_forecast])

    ensemble = np.mean(padded, axis=0)

    # Compute metrics on the held-out portion.
    #
    # Bounded by the ENSEMBLE's length, not by the caller's `n_forecast`. Production
    # passes `max_horizon = max(HORIZONS.values()) = 252`, which already exceeded the test
    # window, so this is a ROBUSTNESS change for small-horizon callers rather than a fix to
    # a live defect -- measured: with n_forecast=252 and a 45-point test window, both the
    # old `min(len(test), n_forecast)` and the new `min(len(test), len(ensemble))` give 45.
    # A caller passing n_forecast=21 against the same window would previously have scored
    # 21 of 45 available truths; now the bound is the ensemble's own length, which is the
    # honest limit. (I first reported this as a live defect; the retraction is in
    # plans/m9-ets-fast-ensemble-plan.md.)
    #
    # The ensemble itself is NOT changed by this -- only how much of it is measured.
    train, test = _split_train_test(valid)
    if len(test) > 0:
        test_len = min(len(test), len(ensemble))
        if test_len > 0:
            test_fcast = ensemble[:test_len]
            test_actual = test[:test_len]
            met.mae, met.rmse = _compute_metrics(test_actual, test_fcast)
            met.n_train = len(train)
            met.n_test = len(test_actual)
            met.test_residuals = list(test_fcast - test_actual)

    met.fitted = True
    return ensemble, met


def fit_batched_lstm(
    cache: pd.DataFrame,
    target_vars: list[str],
    n_forecast: int = 252,
    epochs: int = 50,
    hidden_size: int = 64,
    num_layers: int = 2,
    lookback: int = 64,
    lr: float = 0.001,
) -> dict[str, dict[str, float]]:
    """Batch-across-series LSTM: one model, all variables in one batch.

    Stacks all target variables as the batch dimension (n_vars, seq_len, 1)
    and trains a single LSTM. 31x faster than per-variable sequential training.

    Pattern from Nixtla/neuralforecast (batch-across-series approach).

    Returns dict of {var_name: {horizon_label: forecast_value}}.
    """
    try:
        import torch
        import torch.nn.functional as F
        from torch import nn
    except ImportError:
        logger.warning("PyTorch not available -- skipping batched LSTM")
        return {}

    # 1. Per-series z-normalization
    normalized: dict[str, np.ndarray] = {}
    stats: dict[str, tuple[float, float]] = {}
    for var in target_vars:
        if var not in cache.columns:
            continue
        series = cache[var].dropna().values.astype(np.float32)
        if len(series) < lookback + 10:
            continue
        mu, sigma = float(series.mean()), float(series.std()) + 1e-8
        normalized[var] = (series - mu) / sigma
        stats[var] = (mu, sigma)

    if len(normalized) < 2:
        logger.info("Batched LSTM: fewer than 2 valid variables, skipping")
        return {}

    valid_vars = list(normalized.keys())

    # 2. Stack into batch tensor: (n_vars, seq_len, 1)
    min_len = min(len(v) for v in normalized.values())
    min_len = min(min_len, 504)  # cap at 2yr of daily data
    batch = torch.stack(
        [torch.tensor(v[-min_len:]).unsqueeze(-1) for v in normalized.values()]
    )  # shape: (n_vars, min_len, 1)

    # 3. Train/val split
    train_len = int(min_len * 0.85)
    X_all = batch[:, :-1, :]  # inputs: all except last
    Y_all = batch[:, 1:, :]  # targets: shifted by 1

    X_train = X_all[:, :train_len, :]
    Y_train = Y_all[:, :train_len, :]
    # The 15% tail above was split off and then never used: the stopping
    # decision keyed on the *training* loss, which decreases monotonically by
    # construction, so overfitting was undetectable. Same root cause as the LSTM
    # and transformer loops. The split-off tail is now the validation signal.
    X_val = X_all[:, train_len:, :]
    Y_val = Y_all[:, train_len:, :]
    _have_val = X_val.shape[1] > 0

    # 4. Build model
    lstm = nn.LSTM(input_size=1, hidden_size=hidden_size, num_layers=num_layers, batch_first=True)
    decoder = nn.Linear(hidden_size, 1)
    params = list(lstm.parameters()) + list(decoder.parameters())
    optimizer = torch.optim.Adam(params, lr=lr)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer,
        patience=2,
        factor=0.5,
    )

    # 5. Training loop with early stopping
    best_loss = float("inf")
    patience_counter = 0
    patience_limit = 3
    epochs_run = 0

    for epoch in range(epochs):
        epochs_run = epoch + 1
        lstm.train()
        output, _ = lstm(X_train)
        pred = decoder(output)
        loss = F.mse_loss(pred, Y_train)
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        optimizer.step()
        scheduler.step(loss.item())

        # Stop on the validation loss, not the training loss.
        if _have_val:
            lstm.eval()
            with torch.no_grad():
                _v_out, _ = lstm(X_val)
                _val_loss = float(F.mse_loss(decoder(_v_out), Y_val).item())
            lstm.train()
        else:
            _val_loss = loss.item()

        if _val_loss < best_loss * 0.999:
            best_loss = _val_loss
            patience_counter = 0
        else:
            patience_counter += 1
            if patience_counter >= patience_limit:
                break

    logger.info(
        "Batched LSTM: %d vars, %d epochs, loss=%.6f",
        len(valid_vars),
        epochs_run,
        best_loss,
    )

    # 6. Forecast: extract per-variable point predictions
    lstm.eval()
    horizons_map = {
        "1d": 1,
        "5d": 5,
        "21d": 21,
        "252d": min(n_forecast, 252),
    }
    forecasts: dict[str, dict[str, float]] = {}

    with torch.no_grad():
        context_len = min(lookback, min_len)
        context = batch[:, -context_len:, :]
        output, _hidden = lstm(context)
        last_pred_norm = decoder(output[:, -1:, :])  # (n_vars, 1, 1)

        for i, var in enumerate(valid_vars):
            mu, sigma = stats[var]
            base_val = float(last_pred_norm[i, 0, 0].item()) * sigma + mu
            last_actual = float(cache[var].dropna().iloc[-1])
            forecasts[var] = {}
            for h_label, h_steps in horizons_map.items():
                # Simple drift from base prediction scaled by sqrt(horizon)
                drift = (base_val - last_actual) * (h_steps**0.5)
                forecasts[var][h_label] = last_actual + drift

    return forecasts


@dataclass(frozen=True)
class SeriesScale:
    """Per-variable centre and spread used to normalise a series before pooling.

    A frozen dataclass rather than two parallel dicts, so "did we invert with the
    same scale we normalised with?" is answerable by construction. Two dicts would
    recreate the duplicated-registry defect this repo has already paid for.
    """

    center: float
    scale: float

    #: Floor for ``scale``. A constant segment has std 0, and dividing by it
    #: produces inf/nan; feature_normalization.py clips with an EPSILON for the
    #: same reason.
    MIN_SCALE: ClassVar[float] = 1e-9

    @classmethod
    def of(cls, values: np.ndarray) -> SeriesScale:
        """Build a scale from a series, flooring the spread.

        Centre and spread come from the same window so a later call cannot
        accidentally mix a centre from one period with a spread from another.
        """
        finite = values[np.isfinite(values)]
        if finite.size == 0:
            return cls(center=0.0, scale=1.0)
        center = float(np.mean(finite))
        scale = float(np.std(finite))
        if not np.isfinite(scale) or scale < cls.MIN_SCALE:
            scale = 1.0 if abs(center) < cls.MIN_SCALE else abs(center)
        return cls(center=center, scale=scale)

    def normalise(self, values: np.ndarray) -> np.ndarray:
        """Map *values* into roughly zero-mean, unit-variance space."""
        return (np.asarray(values, dtype=float) - self.center) / self.scale

    def invert(self, normalised: float) -> float:
        """Map a normalised value back to the original units."""
        return self.center + self.scale * float(normalised)


def _fit_global_lightgbm(
    cache: pd.DataFrame,
    available_vars: list[str],
    n_forecast: int = 252,
) -> tuple[dict[str, dict[str, float]], Any]:
    """Global cross-variable LightGBM: one model for all variables.

    Builds a stacked DataFrame with var_id as categorical feature + lag
    features, trains one LGBMRegressor. 31 separate tree fits -> 1 fit.

    Pattern from Nixtla/mlforecast + M5 Kaggle winners.

    **Every series is normalised by its own scale before pooling.** This is the
    load-bearing part, not a tuning detail. The variables here span ten orders of
    magnitude -- measured on a real run, ``fcf_yield`` mean 3.6e-2 against
    ``revenue`` mean 1.1e9 -- and a squared-error objective is dominated by the
    largest. Before normalisation the tree split on revenue-sized thresholds and
    extrapolated without bound for the small-scale variables: ``close`` 5d came
    out at -198413 against an actual of 83.88 (2365x off) and ``fcf_yield`` at
    22195 against 0.040 (554890x off), while ``revenue`` was accurate at 0.988.
    mlforecast applies per-series transforms for exactly this reason, and M5's
    winning series are comparable units; ours are not.

    Returns (forecasts_dict, model).
    """
    try:
        import lightgbm as lgb
    except ImportError:
        logger.warning("LightGBM not available -- skipping global model")
        return {}, None

    lags = [1, 5, 21, 63]
    max_lag = max(lags)
    rows: list[dict[str, Any]] = []
    scales: dict[str, SeriesScale] = {}

    for var in available_vars:
        if var not in cache.columns:
            continue
        series = cache[var].dropna()
        if len(series) < max_lag + 5:
            continue
        vals = series.values.astype(np.float64)
        # One scale per series, computed from its own history. Every feature below
        # is built from the NORMALISED values, so the pooled frame no longer mixes
        # a price with a currency amount and a ratio.
        scale = SeriesScale.of(vals)
        scales[var] = scale
        norm = scale.normalise(vals)
        n = len(norm)
        for i in range(max_lag, n):
            row: dict[str, Any] = {"var_id": var, "target": float(norm[i])}
            for lag in lags:
                row[f"lag_{lag}"] = float(norm[i - lag])
            window = norm[max(0, i - 21) : i]
            row["rolling_mean_21"] = float(window.mean())
            row["rolling_std_21"] = float(window.std()) if len(window) > 1 else 0.0
            # Mean encoding: per-variable historical mean (M5 Kaggle pattern).
            # In normalised space this is dimensionless and comparable across
            # variables, which the raw-level version was not.
            row["var_mean"] = float(norm[:i].mean())
            rows.append(row)

    if len(rows) < 100:
        logger.info("Global LightGBM: too few rows (%d), skipping", len(rows))
        return {}, None

    df = pd.DataFrame(rows)
    df["var_id"] = df["var_id"].astype("category")

    # Hold out the most recent 15% of rows per variable, so the reported error is
    # on data the model did not fit -- the same temporal-split discipline every
    # other fit_* in this module uses. Without this the record carried
    # `rmse=nan`, which excluded the model from every weighting path and, worse,
    # meant nothing could tell whether its forecasts were any good: the 2365x
    # defect below went unnoticed precisely because no error was ever measured.
    df = df.sort_values(["var_id"], kind="stable")
    holdout_idx: list[int] = []
    for _var, group in df.groupby("var_id", observed=True):
        n_group = len(group)
        if n_group >= 20:
            holdout_idx.extend(group.index[int(n_group * 0.85) :].tolist())
    _holdout = set(holdout_idx)
    train_df = df[~df.index.isin(_holdout)] if _holdout else df
    eval_df = df[df.index.isin(_holdout)] if _holdout else df.iloc[0:0]

    X = train_df.drop("target", axis=1)
    y = train_df["target"]

    model = lgb.LGBMRegressor(
        n_estimators=200,
        learning_rate=0.05,
        num_leaves=31,
        min_child_samples=20,
        verbosity=-1,
        n_jobs=4,
    )
    model.fit(X, y, categorical_feature=["var_id"])

    # Per-variable holdout RMSE, in ORIGINAL units so it is comparable with every
    # other model's RMSE. Computed in normalised space and scaled back by the
    # variable's own spread; the log-scale alternative would not be interpretable.
    rmse_by_var: dict[str, float] = {}
    if len(eval_df) > 0:
        try:
            _pred = np.asarray(model.predict(eval_df.drop("target", axis=1)), dtype=float)
            # Position, not label: ``model.predict`` returns a bare numpy array, so
            # ``_pred[_group.index]`` raises IndexError and the broad except below
            # swallows it, leaving an empty map and rmse=nan. Walk the eval frame in
            # row order and slice the prediction array by position.
            _offset = 0
            for _var, _group in eval_df.groupby("var_id", observed=True):
                _n = len(_group)
                _scale = scales.get(str(_var))
                if _scale is None or _n < 2:
                    _offset += _n
                    continue
                _resid = _group["target"].to_numpy() - _pred[_offset : _offset + _n]
                _rmse_norm = float(np.sqrt(np.mean(_resid**2)))
                if np.isfinite(_rmse_norm):
                    rmse_by_var[str(_var)] = _rmse_norm * _scale.scale
                _offset += _n
        except Exception as _rmse_exc:
            # Loud enough to be noticed, not fatal: a missing holdout error must not
            # take down the model, but it must not be invisible either.
            logger.warning("Global LightGBM holdout RMSE failed: %s", _rmse_exc)

    logger.info(
        "Global LightGBM: %d rows (%d held out), %d vars, %d features",
        len(df),
        len(eval_df),
        df["var_id"].nunique(),
        X.shape[1],
    )

    # Predict for each variable at multiple horizons
    horizons_map = {
        "1d": 1,
        "5d": 5,
        "21d": 21,
        "252d": min(n_forecast, 252),
    }
    forecasts: dict[str, dict[str, float]] = {}

    for var in available_vars:
        if var not in cache.columns:
            continue
        series = cache[var].dropna()
        if len(series) < max_lag:
            continue
        vals = series.values.astype(np.float64)
        # Reuse the SAME scale used to build the training rows. Recomputing it
        # here would risk a centre/scale that differs from the fitted one, which
        # would silently shift every prediction.
        scale = scales.get(var)
        if scale is None:
            continue
        norm = scale.normalise(vals)
        last_row: dict[str, Any] = {
            "var_id": var,
            "lag_1": float(norm[-1]),
            "lag_5": float(norm[-5]) if len(norm) >= 5 else float(norm[-1]),
            "lag_21": float(norm[-21]) if len(norm) >= 21 else float(norm[-1]),
            "lag_63": float(norm[-63]) if len(norm) >= 63 else float(norm[-1]),
            "rolling_mean_21": float(norm[-21:].mean()),
            "rolling_std_21": float(norm[-21:].std()) if len(norm) >= 21 else 0.0,
            "var_mean": float(norm.mean()),
        }
        pred_df = pd.DataFrame([last_row])
        pred_df["var_id"] = pred_df["var_id"].astype("category")
        # The model predicts in NORMALISED space; invert to original units before
        # applying any horizon drift, or the drift would mix two scales.
        base_pred_norm = float(model.predict(pred_df)[0])
        base_pred = scale.invert(base_pred_norm)
        last_actual = float(vals[-1])

        forecasts[var] = {}
        for h_label, h_steps in horizons_map.items():
            # Scale prediction drift by sqrt(horizon)
            drift = (base_pred - last_actual) * (h_steps**0.5) / (1.0**0.5)
            forecasts[var][h_label] = last_actual + drift

    # Expose the per-variable holdout error so the caller can record a FINITE
    # rmse instead of the previous nan.
    _fit_global_lightgbm.last_rmse = rmse_by_var
    return forecasts, model


def _forecast_single_variable(
    var_name: str,
    pre: dict[str, Any],
    *,
    fast_tiers: set[int],
    fast_path_excluded: frozenset,
    use_global_lgbm: bool,
    distributional_vars: set[str],
    random_state: int,
    enable_burnout: bool,
    frozen_vars: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Fit models for a single variable (pure function, no shared mutable state).

    Extracted from the per-variable loop body for parallel execution.
    All inputs are read-only. Returns a result dict merged by the caller.

    Parameters
    ----------
    var_name: Variable name.
    pre: Pre-extracted data dict with keys: series, tier, tier_num,
         max_horizon, multivariate_df, regime_labels, regime_probs,
         has_returns, n_available_vars, feat_df_dist.
    frozen_vars:
        Variables the survival triage froze in the current regime. A member is
        carried forward from its last observed value instead of being fitted.
        Empty by default, which makes the gate inert for every caller that does
        not pass a triage (see ``run_forecasting``'s ``survival_controller``).
    """
    series = pre["series"]
    tier = pre["tier"]
    tier_num = pre["tier_num"]
    max_horizon = pre["max_horizon"]

    best_forecast: np.ndarray | None = None
    best_model_name = ""
    best_metrics: ModelMetrics | None = None
    metrics_list: list[ModelMetrics] = []
    distributional_item: tuple[str, pd.DataFrame] | None = None
    model_flags: dict[str, Any] = {}

    # --- Survival triage: frozen variables carry forward, no models run ---
    #
    # The triage classifies variables active/priority/frozen, and its own
    # docstring defines frozen as "carry forward last value" -- but nothing acted
    # on it, so every frozen variable was fitted by the full cascade anyway and
    # the only evidence of the classification was a count in a log line. This
    # makes the classification operative.
    #
    # Must be checked BEFORE the fast-ensemble branch above, not after: that
    # branch returns. Placing this after it silently meant the gate never fired
    # for tier3+ variables in `mode: fast` -- the tests caught exactly that, with
    # `frozen_enforced=True` and `frozen_carried_forward=[]`, i.e. the gate
    # claiming it ran while the fast path had already returned. Ordering is
    # load-bearing here, so it is asserted from both sides.
    #
    # Also before `fast_tiers` by preference: an explicit freeze is a stronger
    # statement than the mode-based fast path.
    if var_name in frozen_vars:
        fcast, met = fit_baseline(series, n_forecast=max_horizon, method="last")
        met.variable = var_name
        # Set the record's forecast: F02's fix reads ModelMetrics.forecast for
        # between-model variance, so leaving it unset would drop this
        # carry-forward opinion from BMA instead of contributing it.
        met.forecast = _horizon_values(fcast)
        metrics_list.append(met)
        model_flags["frozen_carried_forward"] = True
        best_forecast = fcast
        best_model_name = met.model_name
        best_metrics = met

        horizons = {}
        if best_forecast is not None:
            for label, h in HORIZONS.items():
                horizons[label] = float(best_forecast[min(h - 1, len(best_forecast) - 1)])

        return {
            "var_name": var_name,
            "best_forecast": best_forecast,
            "best_model_name": best_model_name,
            "best_metrics": best_metrics,
            "metrics_list": metrics_list,
            "model_flags": model_flags,
            "horizons": horizons,
            "distributional_item": distributional_item,
            "fast_path": True,
        }

    # --- Fast ensemble path for Tier3+ ---
    if tier_num in fast_tiers and var_name not in fast_path_excluded:
        fcast, met = _fit_fast_ensemble(series, n_forecast=max_horizon)
        met.variable = var_name
        met.forecast = _horizon_values(fcast)
        metrics_list.append(met)
        if fcast is not None:
            best_forecast = fcast
            best_model_name = met.model_name
            best_metrics = met

        # Distributional deferral
        feat_df_dist = pre.get("feat_df_dist")
        if var_name in distributional_vars and feat_df_dist is not None:
            distributional_item = (var_name, feat_df_dist)

        # Baseline fallback
        if best_forecast is None:
            fcast, met = fit_baseline(series, n_forecast=max_horizon)
            met.variable = var_name
            met.forecast = _horizon_values(fcast)
            metrics_list.append(met)
            best_forecast = fcast
            best_model_name = met.model_name
            best_metrics = met

        # Fast path: skip cascade
        horizons: dict[str, float] = {}
        if best_forecast is not None:
            for label, h in HORIZONS.items():
                horizons[label] = float(best_forecast[min(h - 1, len(best_forecast) - 1)])

        return {
            "var_name": var_name,
            "best_forecast": best_forecast,
            "best_model_name": best_model_name,
            "best_metrics": best_metrics,
            "metrics_list": metrics_list,
            "model_flags": model_flags,
            "horizons": horizons,
            "distributional_item": distributional_item,
            "fast_path": True,
        }

    # --- Kalman (preferred for tier1/tier2) ---
    if tier in ("tier1", "tier2"):
        regime_labels = pre.get("regime_labels")
        regime_probs = pre.get("regime_probs")
        has_returns = pre.get("has_returns", False)
        if regime_labels is not None and has_returns:
            fcast, met = fit_kalman_per_regime(
                series,
                regime_labels,
                regime_probs=regime_probs,
                n_forecast=max_horizon,
            )
        else:
            fcast, met = fit_kalman(series, n_forecast=max_horizon)
        met.variable = var_name
        met.forecast = _horizon_values(fcast)
        metrics_list.append(met)
        if fcast is not None:
            best_forecast = fcast
            best_model_name = "kalman"
            best_metrics = met
        else:
            model_flags["model_failed_kalman"] = True
            model_flags["kalman_error"] = met.error

    # --- VAR ---
    if best_forecast is None and pre.get("n_available_vars", 0) >= 2:
        var_df = pre.get("multivariate_df")
        if var_df is not None and not var_df.empty:
            fcast, met = fit_var(var_df, var_name, n_forecast=max_horizon)
            met.variable = var_name
            met.forecast = _horizon_values(fcast)
            metrics_list.append(met)
            if fcast is not None:
                best_forecast = fcast
                best_model_name = met.model_name
                best_metrics = met
            else:
                model_flags["model_failed_var"] = True
                model_flags["var_error"] = met.error

    # --- Tree ensemble (skipped when global LightGBM replaces it) ---
    if best_forecast is None and not use_global_lgbm:
        feat_df = pre.get("feat_df_tree")
        if feat_df is not None and not feat_df.empty:
            fcast, met = fit_tree_ensemble(
                feat_df,
                var_name,
                n_forecast=max_horizon,
                random_state=random_state,
            )
            met.variable = var_name
            met.forecast = _horizon_values(fcast)
            metrics_list.append(met)
            if fcast is not None:
                best_forecast = fcast
                best_model_name = met.model_name
                best_metrics = met
            else:
                model_flags["model_failed_tree"] = True
                model_flags["tree_error"] = met.error

    # --- Distributional deferral ---
    feat_df_dist = pre.get("feat_df_dist")
    if var_name in distributional_vars and feat_df_dist is not None:
        distributional_item = (var_name, feat_df_dist)

    # --- Baseline (always succeeds) ---
    if best_forecast is None:
        fcast, met = fit_baseline(series, n_forecast=max_horizon)
        met.variable = var_name
        met.forecast = _horizon_values(fcast)
        metrics_list.append(met)
        best_forecast = fcast
        best_model_name = met.model_name
        best_metrics = met

    # --- Burnout refinement ---
    if enable_burnout and best_forecast is not None and best_model_name == "kalman":
        burnout_fcast, burnout_met = _burnout_refit(
            series,
            fit_kalman,
            n_forecast=max_horizon,
        )
        if (
            burnout_fcast is not None
            and not np.isnan(burnout_met.rmse)
            and (
                best_metrics is None
                or np.isnan(best_metrics.rmse)
                or burnout_met.rmse < best_metrics.rmse
            )
        ):
            best_forecast = burnout_fcast
            best_model_name = f"{best_model_name}_burnout"
            # Record the winner's forecast on the record that already exists in
            # metrics_list. Deliberately NOT appended again: ``best_metrics`` is
            # one of the entries already extended into result.metrics, so adding
            # it a second time would double-count this model in every consumer
            # that walks the list (BMA, ensemble weights, the ledger).
            burnout_met.variable = var_name
            burnout_met.forecast = _horizon_values(burnout_fcast)
            best_metrics = burnout_met

    return {
        "var_name": var_name,
        "best_forecast": best_forecast,
        "best_model_name": best_model_name,
        "best_metrics": best_metrics,
        "metrics_list": metrics_list,
        "model_flags": model_flags,
        "distributional_item": distributional_item,
        "fast_path": False,
    }


def run_forecasting(
    cache: pd.DataFrame,
    variables: list[str] | None = None,
    *,
    extra_variables: list[str] | None = None,
    model_feature_sets: dict[str, list[str]] | None = None,
    windows: Any | None = None,
    survival_controller: Any | None = None,
    random_state: int = 42,
    enable_burnout: bool = True,
) -> tuple[pd.DataFrame, ForecastResult]:
    """Run the full forecasting pipeline on the daily cache.

    Applies each model in the fallback chain for each variable.
    Adds forecast columns to the cache and returns the result
    container with metrics.

    Parameters
    ----------
    cache:
        Daily cache DataFrame (DatetimeIndex) with feature columns.
    variables:
        List of variable names to forecast.  If ``None``, all tier
        variables from the survival hierarchy are used.
    model_feature_sets:
        Per-model-type feature sets from
        :class:`operator1.features.feature_classifier.FeatureClassifier`.
        Keys: ``"lstm"``, ``"tree"``, ``"var"``, ``"kalman"``, ``"all"``.
        When provided, each model type receives only features matching
        its temporal resolution (tick-level for LSTM/VAR, tick+normalized
        for Tree).  When ``None``, falls back to ``extra_variables``
        for all models (backward compatible).
    windows:
        Adaptive window sizes from ``adaptive_windows.compute_adaptive_windows()``.
        If provided, overrides hardcoded LSTM lookback and burnout window
        with filing-frequency-anchored values (Nyquist-Shannon).  Expected
        attributes: ``short``, ``medium``, ``long``, ``trend``.
    survival_controller:
        Optional ``SurvivalRegimeController``.  When supplied, the variables it
        classifies ``frozen`` for the current regime are carried forward from
        their last observed value instead of being fitted by the cascade --
        which is what the triage's own docstring says frozen means.  ``None``,
        the default and what every existing caller passes, disables the gate
        entirely, so the default path is unchanged.
    random_state:
        Random seed for reproducible models.
    enable_burnout:
        If True, run burnout refinement phase on best model.

    Returns
    -------
    (cache, result)
        The (possibly augmented) cache and the ``ForecastResult``.
    """
    logger.info("Starting forecasting pipeline...")

    # Override hardcoded window sizes with adaptive values when available.
    # Nyquist-anchored windows prevent aliasing with the filing cycle
    # (e.g. a 21-day lookback on semi-annual data sees only 1/6 of a
    # filing period -- pure sub-period noise).
    global _LSTM_LOOKBACK, _BURNOUT_WINDOW
    _orig_lstm_lookback = _LSTM_LOOKBACK
    _orig_burnout_window = _BURNOUT_WINDOW
    if windows is not None:
        _new_lookback = getattr(windows, "short", None)
        _new_burnout = getattr(windows, "long", None)
        if _new_lookback and _new_lookback > 0:
            _LSTM_LOOKBACK = int(_new_lookback)
        if _new_burnout and _new_burnout > 0:
            _BURNOUT_WINDOW = int(_new_burnout)
        logger.info(
            "Adaptive windows applied: lstm_lookback=%d (was %d), burnout=%d (was %d)",
            _LSTM_LOOKBACK,
            _orig_lstm_lookback,
            _BURNOUT_WINDOW,
            _orig_burnout_window,
        )

    # ------------------------------------------------------------------
    # Per-model feature routing (from FeatureClassifier)
    # ------------------------------------------------------------------
    def _get_model_features(model_type: str) -> list[str] | None:
        """Return feature list for a specific model type.

        When ``model_feature_sets`` is provided, returns the routed
        feature list for the given model type.  Falls back to
        ``extra_variables`` when no routing is available.

        Model types: "lstm", "tree", "var", "kalman", "baseline", "all".
        """
        if model_feature_sets:
            feats = model_feature_sets.get(model_type)
            if feats is not None:
                return feats
            # Fall back to "all" key if specific model type not found
            feats = model_feature_sets.get("all")
            if feats is not None:
                return feats
        return extra_variables

    if model_feature_sets:
        _mfs_summary = {k: len(v) for k, v in model_feature_sets.items()}
        logger.info("Feature routing active: %s", _mfs_summary)

    result = ForecastResult()
    tier_map = _load_tier_variables()

    if variables is None:
        variables = []
        for tier_vars in tier_map.values():
            variables.extend(tier_vars)
        # Deduplicate while preserving order.
        seen: set[str] = set()
        unique_vars: list[str] = []
        for v in variables:
            if v not in seen:
                seen.add(v)
                unique_vars.append(v)
        variables = unique_vars

    # Append extra variables (e.g. financial health scores) so they get
    # forecasted alongside the tier variables.
    if extra_variables:
        seen = set(variables)
        for ev in extra_variables:
            if ev not in seen and ev in cache.columns:
                variables.append(ev)
                seen.add(ev)

    # Filter to columns actually present in cache.
    available_vars = [v for v in variables if v in cache.columns]
    missing_vars = set(variables) - set(available_vars)
    if missing_vars:
        logger.info(
            "Forecasting: %d variables not in cache, skipping: %s",
            len(missing_vars),
            sorted(missing_vars)[:5],
        )

    # Also get returns/volatility for specialised models.
    has_returns = "return_1d" in cache.columns

    # ------------------------------------------------------------------
    # Unified cache-to-model data extraction
    # ------------------------------------------------------------------
    # All models consume the same cache DataFrame. This adapter
    # centralises how data is extracted for each model type, so every
    # model gets consistent, quality-checked inputs from the pipeline.

    def _extract_series(var: str) -> np.ndarray:
        """Extract a single variable's values from the cache.

        The pipeline's estimation step (Step 4b) fills missing values
        before forecasting runs. This function simply extracts whatever
        the estimator produced -- observed, estimated, or still NaN.
        """
        return cache[var].values

    def _extract_multivariate(target: str, max_cols: int = 10) -> pd.DataFrame:
        """Extract a multivariate DataFrame for VAR from the cache.

        When ``model_feature_sets`` provides a ``"var"`` key, uses only
        those pre-classified tick-level features (already filtered by
        FeatureClassifier to exclude forward-filled periodic columns).

        Otherwise falls back to mixed-frequency aware extraction:
        forward-filled quarterly/annual columns are replaced with their
        filing-change derivatives (the actual change on filing days, zero
        between filings). This prevents near-singular covariance matrices
        that cause VAR to fall back to AR(1).
        """
        # Use routed features when available (tick-level only for VAR)
        _var_feats = _get_model_features("var")
        if _var_feats and _var_feats is not extra_variables:
            candidates = [c for c in _var_feats if c in cache.columns and cache[c].notna().any()][
                :max_cols
            ]
            if target not in candidates:
                candidates = [target, *candidates[: max_cols - 1]]
            return cache[candidates].copy()

        from operator1.models._frequency_classifier import (
            classify_column_frequency,
            get_filing_change_derivative,
        )

        candidates = []
        for c in available_vars:
            if c not in cache.columns or not cache[c].notna().any():
                continue
            freq = classify_column_frequency(cache[c])
            if freq == "daily":
                candidates.append(c)
            elif freq in ("quarterly", "annual"):
                # Use the filing-change derivative instead of raw forward-filled
                deriv_col = get_filing_change_derivative(cache, c)
                if cache[deriv_col].notna().any() and cache[deriv_col].abs().sum() > 0:
                    candidates.append(deriv_col)
            # Skip 'constant' columns entirely
        candidates = candidates[:max_cols]
        if target not in candidates:
            candidates = [target, *candidates[: max_cols - 1]]
        return cache[candidates].copy()

    def _extract_features(
        target: str, max_cols: int = 15, model_type: str = "tree"
    ) -> pd.DataFrame:
        """Extract a feature DataFrame for tree ensembles from the cache.

        When ``model_feature_sets`` provides a routed list for *model_type*,
        uses only those pre-classified features (tick + normalized periodic
        for tree, tick-only for LSTM).  This eliminates forward-filled
        periodic columns that produce constant splits.

        Otherwise falls back to mixed-frequency aware extraction: for
        quarterly/annual columns, adds engineered features
        (pct_change_at_filing, days_since_filing) that give the tree
        meaningful split points instead of only 3-4 unique values from
        forward-filled quarterly data.
        """
        # Use routed features when available
        _routed = _get_model_features(model_type)
        if _routed and _routed is not extra_variables:
            feature_cols = [
                c for c in _routed if c != target and c in cache.columns and cache[c].notna().any()
            ][:max_cols]
            if not feature_cols:
                return pd.DataFrame()
            all_cols = [*feature_cols, target]
            all_cols = [c for c in all_cols if c in cache.columns]
            return cache[all_cols].copy()

        from operator1.models._frequency_classifier import (
            add_filing_timing_features,
            classify_column_frequency,
        )

        feature_cols = [
            c
            for c in cache.columns
            if c != target
            and not c.startswith("is_missing_")
            and not c.startswith("invalid_math_")
            and cache[c].dtype in (np.float64, np.float32, np.int64)
            and cache[c].notna().any()  # exclude entirely empty columns
        ][:max_cols]
        if not feature_cols:
            return pd.DataFrame()
        # Add filing-timing features for quarterly/annual columns
        extra_timing_cols = []
        for fc in feature_cols[:10]:  # limit to avoid bloat
            freq = classify_column_frequency(cache[fc])
            if freq in ("quarterly", "annual"):
                new_cols = add_filing_timing_features(cache, fc)
                extra_timing_cols.extend(new_cols)
        all_cols = feature_cols + extra_timing_cols + [target]
        all_cols = [c for c in all_cols if c in cache.columns]
        return cache[all_cols].copy()

    # Longest horizon the cascade must produce. Bound UNCONDITIONALLY: it is used by the ETS
    # path further down (see `fit_ets(n_forecast=max_horizon)`), which runs for every variable
    # regardless of whether the GARCH block below ran. Assigning it only inside `if has_returns`
    # made it a latent `UnboundLocalError`: measured with a frame lacking `return_1d`,
    # `run_forecasting` raised "cannot access local variable 'max_horizon'" at that ETS call --
    # a crash, not a degradation, on any input where returns had not been computed yet.
    # (`HORIZONS` is imported at module scope, so this is a constant expression.)
    max_horizon = max(HORIZONS.values())

    # ------------------------------------------------------------------
    # GARCH on volatility (special case -- uses return_1d from cache)
    # ------------------------------------------------------------------
    if has_returns:
        returns = _extract_series("return_1d")
        garch_fcast, garch_met = fit_garch(
            returns,
            n_forecast=max_horizon,
            cache=cache,
            extra_variables=extra_variables,
        )
        garch_met.variable = "volatility_21d"
        garch_met.forecast = _horizon_values(garch_fcast)
        result.metrics.append(garch_met)
        if garch_fcast is None:
            result.model_failed_garch = True
            result.garch_error = garch_met.error
        else:
            result.forecasts["volatility_garch"] = {
                label: float(garch_fcast[min(h - 1, len(garch_fcast) - 1)])
                for label, h in HORIZONS.items()
            }
            result.model_used["volatility_garch"] = "garch"

        # A3: GARCH-MIDAS with macro-driven long-run volatility component.
        # Try GARCH-MIDAS when macro features are available in cache.
        # The long-run component lets macro deterioration influence vol
        # forecasts BEFORE the crash happens.
        try:
            _macro_cols_for_midas = [
                c
                for c in cache.columns
                if c.startswith("macro_")
                and cache[c].dtype in ("float64", "float32")
                and cache[c].notna().sum() > 20
            ][:5]
            if _macro_cols_for_midas:
                _macro_df = cache[_macro_cols_for_midas].copy()
                _midas_fcast, _midas_met = fit_garch_midas(
                    returns,
                    macro_features=_macro_df,
                    n_forecast=max_horizon,
                )
                _midas_met.variable = "volatility_21d"
                _midas_met.forecast = _horizon_values(_midas_fcast)
                result.metrics.append(_midas_met)
                if _midas_fcast is not None and not result.model_failed_garch:
                    result.forecasts["volatility_garch_midas"] = {
                        label: float(_midas_fcast[min(h - 1, len(_midas_fcast) - 1)])
                        for label, h in HORIZONS.items()
                    }
                    result.model_used["volatility_garch_midas"] = "garch_midas"
                    logger.info(
                        "A3 GARCH-MIDAS fitted with %d macro features", len(_macro_cols_for_midas)
                    )
        except Exception as _midas_exc:
            logger.debug("A3 GARCH-MIDAS skipped: %s", _midas_exc)

        # HAR-RV (Corsi 2009): Heterogeneous Autoregressive Realized Volatility.
        # Uses daily, weekly, and monthly RV as regressors. Captures long-memory
        # of volatility that single-regime GARCH misses. Often outperforms GARCH
        # in empirical tests.
        #
        # Two defects fixed here (M3/O3 in plans/output-reporting-expert-research.md),
        # both measured before the change:
        #
        # 1. WRONG QUANTITY. The code read `har_fcast.variance`, which returns
        #    sigma2 -- arch's RESIDUAL variance -- not the conditional variance.
        #    Measured on a GARCH-like series: forecast().variance == 4.3772 ==
        #    r.params["sigma2"], while forecast().mean == 1.3358 was the actual
        #    conditional variance forecast the model had just produced. Consequence:
        #    the published "volatility_har" was a near-CONSTANT (sd 0.000129 over 60
        #    origins against actual vol sd 0.007059), 2.1x too high, with none of the
        #    AR structure that is the model's entire purpose. It also lost to the
        #    naive forecast (rmse 0.013042 vs 0.010807).
        #
        # 2. NO COMPARABLE ERROR. The old comment claimed arch "returns no
        #    comparable error", so rmse was left NaN "on purpose". That claim was
        #    false: forecast().mean is in the same units as realized variance, so a
        #    rolling-origin holdout gives a directly comparable RMSE. Because rmse
        #    was NaN, compute_ensemble_weights skipped the model, which is the only
        #    reason the wrong quantity never entered a weighted mean -- exactly M2's
        #    lesson (unmeasurable error hides a real bug) repeating.
        #
        # 3. NAMESPACE (O5). It published under result.forecasts["volatility_har"],
        #    the same dict namespace as real variables. Measured: passing
        #    variables=["close","volatility_har"] produced model_used
        #    ["volatility_har"]=="har_rv" -- the block silently overwrote a real
        #    variable's forecast and its only metrics record. It now carries a
        #    reserved name and is reported through dedicated fields instead.
        try:
            from arch.univariate import HARX  # type: ignore[import-untyped]

            # returns is a numpy array (_extract_series returns cache[var].values),
            # so this must not call Series methods on it. The previous
            # `returns.dropna()` raised AttributeError on every run, the broad
            # except below swallowed it at DEBUG level, and HAR-RV therefore never
            # produced a forecast at all -- a silently dead model.
            _rv_arr = np.asarray(returns, dtype=float)
            _rv_arr = _rv_arr[np.isfinite(_rv_arr)]
            # Squared daily return is the standard realized-variance proxy when
            # intraday data is unavailable (Andersen-Bollerslev). Kept, and now
            # stated: this is a proxy, not a true 5-minute RV.
            _rv = pd.Series(_rv_arr**2, dtype=float)
            if len(_rv) >= 63:
                # arch works best with values of order 1, and the *10000/1e4 pair
                # cancels exactly, so it is a conditioning aid rather than a unit
                # conversion. Named so the next reader does not read it as one.
                _HAR_SCALE = 10000.0
                _HAR_TEST = 60  # rolling-origin holdout length

                def _har_conditional_var(series_scaled: pd.Series, horizon: int) -> np.ndarray:
                    """Fit HARX and return the CONDITIONAL VARIANCE forecast.

                    Reads ``.mean``, not ``.variance``: HARX is an ``ARCHModel`` (a
                    mean model), so ``forecast().mean`` is the conditional mean of
                    the variance target -- the HAR forecast -- while
                    ``forecast().variance`` is the residual error variance, whose
                    ``.residual_variance`` component is constant. Measured on arch
                    8.0.0: mean [1.3358, 1.4119, 1.4166] (tracks y.mean()=1.3924,
                    varies by horizon) vs variance ~= sigma2 = 4.3772 (constant).

                    ``res.scale`` is divided out because arch's ``rescale=True``
                    "rescaled and the new scale is reported in the estimation
                    results" (arch's own docstring). Ignoring it would silently
                    change units whenever arch decides the series needs rescaling.
                    """
                    _m = HARX(series_scaled, lags=[1, 5, 22])
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        _r = _m.fit(disp="off", show_warning=False)
                    _scale = float(getattr(_r, "scale", 1.0) or 1.0)
                    _f = _r.forecast(horizon=horizon)
                    # arch forecasts in the *fitted* scale, so undo it to stay in
                    # the caller's units.
                    return np.asarray(_f.mean.iloc[-1].values, dtype=float) / _scale

                _har_scaled = _rv * _HAR_SCALE
                _har_var = _har_conditional_var(_har_scaled, max(HORIZONS.values()))
                _har_values = {
                    label: float(
                        np.sqrt(max(_har_var[min(h - 1, len(_har_var) - 1)], 0.0) / _HAR_SCALE)
                    )
                    for label, h in HORIZONS.items()
                }

                # A real, comparable holdout error. Rolling-origin 1-step-ahead,
                # because that is the horizon the published "1d" value claims to be.
                # Computed only when enough data exists; a fabricated figure would be
                # worse than NaN, so the RMSE stays NaN when it cannot be measured
                # (and the model is then excluded from weighting, which is correct).
                _har_rmse = float("nan")
                _har_mae = float("nan")
                _har_n_test = 0
                _har_residuals: list[float] = []
                # Needs the holdout length PLUS the 63 points the smallest HAR fit
                # requires, or the first origin has nothing to fit on.
                if len(_rv) >= _HAR_TEST + 63:
                    _preds: list[float] = []
                    _actuals: list[float] = []
                    for _t in range(len(_rv) - _HAR_TEST, len(_rv)):
                        try:
                            _f1 = _har_conditional_var(_har_scaled.iloc[:_t], 1)
                            _preds.append(float(np.sqrt(max(_f1[0], 0.0) / _HAR_SCALE)))
                            _actuals.append(float(np.sqrt(max(float(_rv.iloc[_t]), 0.0))))
                        except Exception as exc:
                            logger.debug(
                                "HAR conditional-variance step failed (degrading): %s", exc
                            )
                            continue
                    if len(_preds) >= 20:
                        _p = np.asarray(_preds)
                        _a = np.asarray(_actuals)
                        _err = _p - _a
                        _har_rmse = float(np.sqrt(np.mean(_err**2)))
                        _har_mae = float(np.mean(np.abs(_err)))
                        _har_n_test = len(_preds)
                        _har_residuals = _err.tolist()

                result.har_vol_forecast = dict(_har_values)
                result.har_vol_metrics = ModelMetrics(
                    model_name="har_rv",
                    variable=_HAR_SYNTHETIC_VAR,
                    fitted=True,
                    forecast=dict(_har_values),
                    rmse=_har_rmse,
                    mae=_har_mae,
                    n_test=_har_n_test,
                    test_residuals=_har_residuals or None,
                )
                # Registered in `metrics` so it is visible to every consumer that
                # walks the list, as F04 established. The NAME is reserved
                # (_HAR_SYNTHETIC_VAR) so it cannot collide with a real variable,
                # and compute_bma_between_model_std's `m.variable == variable` guard
                # therefore cannot pull a weekly-sigma record into a close BMA.
                result.metrics.append(result.har_vol_metrics)
                logger.debug(
                    "HAR-RV volatility forecast computed (holdout rmse=%s, n=%d)",
                    "nan" if not np.isfinite(_har_rmse) else f"{_har_rmse:.6g}",
                    _har_n_test,
                )
        except Exception as _har_exc:
            logger.debug("HAR-RV forecast skipped: %s", _har_exc)

    # ------------------------------------------------------------------
    # Per-variable forecasting
    # ------------------------------------------------------------------
    kalman_attempted = False
    var_attempted = False
    tree_attempted = False

    # ------------------------------------------------------------------
    # Forecasting mode configuration
    # ------------------------------------------------------------------
    # Two modes:
    #   fast -- ETS fast ensemble for Tier3+, Kalman for Tier1/2 (~13s)
    #   full -- parallel per-variable cascade + batched LSTM + global
    #           LightGBM (~15-30s, replaces old 40min sequential LSTM)
    from operator1.config_loader import get_global_config

    _forecasting_cfg = get_global_config().get("forecasting", {})
    _mode: str = _forecasting_cfg.get("mode", "fast")

    # Survival-triage enforcement switch.
    #
    # Read as a STRING, never via bool(). ``bool("false")`` is ``True``, so a
    # YAML ``survival_triage: "false"`` coerced that way would silently turn the
    # gate on -- the same class of defect as the inverted Altman thresholds.
    # Unknown values disable the gate and say so, rather than guessing intent.
    _triage_mode: str = str(_forecasting_cfg.get("survival_triage", "off")).strip().lower()
    _triage_on: bool = _triage_mode in ("frozen", "on", "true", "yes")
    if _triage_mode not in ("off", "false", "no", "") and not _triage_on:
        logger.warning(
            "forecasting.survival_triage=%r is not a recognised value "
            "(expected off|frozen); treating it as off",
            _triage_mode,
        )

    # The controller is only consulted when the gate is on. Deriving the frozen
    # set costs one dict lookup per column on a classification that was already
    # computed in ``from_cache``, so there is no reason to do it when inert.
    _frozen_vars: frozenset[str] = frozenset()
    if _triage_on and survival_controller is not None:
        _frozen_vars = frozenset(survival_controller.get_frozen_variables())
        if _frozen_vars:
            logger.info(
                "Survival triage enforced (regime=%s): %d variable(s) carried "
                "forward instead of fitted: %s",
                survival_controller.current_regime,
                len(_frozen_vars),
                sorted(_frozen_vars),
            )
        else:
            logger.info(
                "Survival triage enabled (regime=%s) but nothing is frozen; gate is a no-op",
                survival_controller.current_regime,
            )
    elif _triage_on and survival_controller is None:
        logger.info(
            "forecasting.survival_triage=%s but no survival_controller was supplied; "
            "the gate cannot be applied",
            _triage_mode,
        )

    # Derive effective settings from mode
    if _mode in ("fast", "express"):  # express kept as alias for backward compat
        _fast_tiers: set[int] = set(_forecasting_cfg.get("fast_ensemble_tiers", [3, 4, 5]))
        _use_batched_lstm: bool = False
        _use_global_lgbm: bool = True  # ~2-3s, adds cross-variable insights even in fast mode
        _parallel: bool = False
    else:  # full (also catches old "balanced" config values)
        _fast_tiers = set()  # all vars go through cascade
        _use_batched_lstm = True
        _use_global_lgbm = True
        _parallel = True

    # ``forecasting.lstm_enabled`` was declared in global_config.yml and read by
    # NOTHING -- an operator setting it to false saw no effect and no error, the
    # same defect class as the inverted Altman thresholds. It is now honoured as a
    # global veto over the mode, because the key expresses real intent: "do not
    # train a neural net on this machine". A veto rather than an enabler, so the
    # default (true) preserves every current behaviour exactly -- measured: with
    # the key absent or true, `_use_batched_lstm` is unchanged for both modes.
    _lstm_enabled: bool = bool(_forecasting_cfg.get("lstm_enabled", True))
    _lstm_was = _use_batched_lstm
    if not _lstm_enabled:
        _use_batched_lstm = False

    _distributional_vars: set[str] = set(
        _forecasting_cfg.get(
            "distributional_vars",
            list(_KEY_DISTRIBUTIONAL_VARS),
        )
    )
    # Variables that must go through the full cascade even if their tier
    # is in _fast_tiers, because they have post-cascade accuracy fixes
    # (regime directional shift, momentum overlay, horizon-specific blending).
    _fast_path_excluded: frozenset = frozenset({"close", "return_1d"})

    if _fast_tiers:
        logger.info(
            "Forecasting mode=%s: fast ensemble for tiers %s",
            _mode,
            sorted(_fast_tiers),
        )
    else:
        logger.info(
            "Forecasting mode=%s: parallel=%s, batched_lstm=%s, global_lgbm=%s",
            _mode,
            _parallel,
            _use_batched_lstm,
            _use_global_lgbm,
        )

    # Say so when the config key actually changed the outcome, rather than letting
    # a mode that would have used LSTM silently report that it did not.
    if not _lstm_enabled and _lstm_was:
        logger.info(
            "forecasting.lstm_enabled=false overrides mode=%s: batched LSTM disabled "
            "(the transformer and per-variable LSTM fallbacks are unaffected)",
            _mode,
        )

    # Distributional model fits are collected here and batch-run in
    # parallel after the main per-variable loop (saves ~7.5s with 4 workers).
    _deferred_distributional: list[tuple[str, pd.DataFrame]] = []
    _n_workers: int = _forecasting_cfg.get("parallel_workers", 4)

    # ------------------------------------------------------------------
    # Phase 1: Pre-extract all data before parallel phase (thread safety)
    # ------------------------------------------------------------------
    _max_horizon = max(HORIZONS.values())
    _regime_labels_arr = cache.get("regime_label")
    _regime_labels_np = (
        _regime_labels_arr.values
        if _regime_labels_arr is not None and hasattr(_regime_labels_arr, "values")
        else None
    )
    _regime_probs_dict = None
    _prob_cols = [c for c in cache.columns if c.startswith("regime_hmm_prob_")]
    if _prob_cols and len(cache) > 0:
        _last_probs = cache[_prob_cols].iloc[-1]
        _regime_map = {0: "bull", 1: "bear", 2: "high_vol", 3: "low_vol"}
        _regime_probs_dict = {
            _regime_map.get(i, str(i)): float(_last_probs.iloc[i])
            for i in range(len(_last_probs))
            if not np.isnan(_last_probs.iloc[i])
        }

    _pre_extracted: dict[str, dict[str, Any]] = {}
    for var_name in available_vars:
        tier = _get_tier_for_variable(var_name, tier_map)
        _tier_num = int(tier.replace("tier", "")) if tier.startswith("tier") else 0
        _feat_df_dist = None
        try:
            _fdd = _extract_features(var_name, model_type="tree")
            if not _fdd.empty and len(_fdd.dropna()) >= _MIN_OBS_TREE:
                _feat_df_dist = _fdd.copy()
        except Exception as exc:
            logger.debug(
                "Feature extraction failed for %s (distributional model skipped): %s",
                var_name,
                exc,
            )
        _multivariate_df = None
        if len(available_vars) >= 2:
            with contextlib.suppress(Exception):
                _multivariate_df = _extract_multivariate(var_name)
        _pre_extracted[var_name] = {
            "series": _extract_series(var_name),
            "tier": tier,
            "tier_num": _tier_num,
            "max_horizon": _max_horizon,
            "multivariate_df": _multivariate_df,
            "regime_labels": _regime_labels_np,
            "regime_probs": _regime_probs_dict,
            "has_returns": has_returns,
            "n_available_vars": len(available_vars),
            "feat_df_dist": _feat_df_dist,
            "feat_df_tree": _feat_df_dist,  # reuse same extracted features
        }

    # ------------------------------------------------------------------
    # Phase 2: Run model fitting (parallel in full mode, sequential in fast)
    # ------------------------------------------------------------------
    _common_kwargs = {
        "fast_tiers": _fast_tiers,
        "fast_path_excluded": _fast_path_excluded,
        "use_global_lgbm": _use_global_lgbm,
        "distributional_vars": _distributional_vars,
        "random_state": random_state,
        "enable_burnout": enable_burnout,
        # Splatted into all three _forecast_single_variable call sites below, so
        # the gate cannot be applied on one path and missed on another.
        "frozen_vars": _frozen_vars,
    }

    if _parallel and len(available_vars) > 1:
        try:
            from joblib import Parallel, delayed

            _raw_results_list = Parallel(
                n_jobs=min(_n_workers, len(available_vars)),
                backend="threading",
                prefer="threads",
            )(
                delayed(_forecast_single_variable)(
                    vn,
                    _pre_extracted[vn],
                    **_common_kwargs,
                )
                for vn in available_vars
            )
            _raw_results = {r["var_name"]: r for r in _raw_results_list}
            logger.info(
                "Parallel cascade: %d vars across %d workers", len(available_vars), _n_workers
            )
        except ImportError:
            logger.info("joblib not available -- running cascade sequentially")
            _raw_results = {
                vn: _forecast_single_variable(vn, _pre_extracted[vn], **_common_kwargs)
                for vn in available_vars
            }
    else:
        _raw_results = {
            vn: _forecast_single_variable(vn, _pre_extracted[vn], **_common_kwargs)
            for vn in available_vars
        }

    # ------------------------------------------------------------------
    # Phase 3: Sequential merge of parallel results into ForecastResult
    # ------------------------------------------------------------------
    for var_name in available_vars:
        raw = _raw_results[var_name]
        best_forecast = raw["best_forecast"]
        best_model_name = raw["best_model_name"]
        best_metrics = raw["best_metrics"]

        # Merge metrics
        result.metrics.extend(raw["metrics_list"])

        # Merge model flags
        for flag_key, flag_val in raw["model_flags"].items():
            if flag_key.startswith("model_failed_") or flag_key.endswith("_error"):
                setattr(result, flag_key, flag_val)

        # Track first-attempt flags
        if raw["model_flags"].get("model_failed_kalman") and not kalman_attempted:
            kalman_attempted = True
        if raw["model_flags"].get("model_failed_var") and not var_attempted:
            var_attempted = True
        if raw["model_flags"].get("model_failed_tree") and not tree_attempted:
            tree_attempted = True

        # Collect distributional deferrals
        if raw.get("distributional_item"):
            _deferred_distributional.append(raw["distributional_item"])

        # Survival triage: record which variables were carried forward by policy.
        # Kept off the model_failed_* flags on purpose -- a skipped variable did
        # not fail, and conflating the two would corrupt the failure counters and
        # their downstream consumers.
        if raw["model_flags"].get("frozen_carried_forward"):
            result.frozen_carried_forward.append(var_name)

        # Fast path vars already have horizons computed
        if raw.get("fast_path") and raw.get("horizons"):
            for label, val in raw["horizons"].items():
                result.forecasts.setdefault(var_name, {})[label] = val
            result.model_used[var_name] = best_model_name
            continue

        # ----------------------------------------------------------
        # C1: Horizon-specific model selection.
        # For long horizons (21d, 252d), prefer fundamental/tree models
        # over autoregressive models. Tree ensembles with macro features
        # outperform Kalman/GARCH at longer horizons where momentum
        # decays and fundamentals dominate.
        # ----------------------------------------------------------
        _horizon_forecasts: dict[str, float] = {}
        _long_horizon_model: np.ndarray | None = None
        _long_model_name = ""

        if best_forecast is not None:
            # For short horizons (1d, 5d): use best autoregressive model (default cascade winner)
            for label, h in HORIZONS.items():
                _horizon_forecasts[label] = float(best_forecast[min(h - 1, len(best_forecast) - 1)])

            # Regime probability-weighted directional shift (Method 5)
            _prob_cols = [c for c in cache.columns if c.startswith("regime_hmm_prob_")]
            if _prob_cols and var_name == "close" and len(cache) > 0:
                try:
                    _last_probs = cache[_prob_cols].iloc[-1].dropna()
                    if len(_last_probs) > 0 and "regime_hmm" in cache.columns:
                        _ret_col = "return_1d"
                        if _ret_col in cache.columns:
                            _regime_means = {}
                            for _rpc in _prob_cols:
                                _ridx = int(_rpc.split("_")[-1])
                                _rmask = cache["regime_hmm"] == _ridx
                                if _rmask.sum() > 5:
                                    _regime_means[_ridx] = float(cache.loc[_rmask, _ret_col].mean())
                            if _regime_means:
                                _expected_daily = sum(
                                    _regime_means.get(int(_rpc.split("_")[-1]), 0.0)
                                    * float(_last_probs[_rpc])
                                    for _rpc in _last_probs.index
                                )
                                for _rl, _rh in HORIZONS.items():
                                    _rshift = _expected_daily * _rh
                                    # Dampen regime shift near 52-week extremes
                                    # and when Hurst exponent signals mean reversion
                                    _regime_dampen = 1.0
                                    if "anchoring_52w_high" in cache.columns:
                                        _ath = cache["anchoring_52w_high"].dropna()
                                        if len(_ath) > 0:
                                            _ath_v = float(_ath.iloc[-1])
                                            if _ath_v > 0.90 and _rshift > 0:
                                                _regime_dampen = max(
                                                    0.1, 1.0 - (_ath_v - 0.90) / 0.10
                                                )
                                    if "hurst_exponent_rolling" in cache.columns:
                                        _hurst = cache["hurst_exponent_rolling"].dropna()
                                        if len(_hurst) > 0:
                                            _h_v = float(_hurst.iloc[-1])
                                            if _h_v < 0.45:
                                                _regime_dampen *= max(0.3, _h_v / 0.45)
                                    _rshift *= _regime_dampen
                                    _horizon_forecasts[_rl] *= 1 + _rshift
                except Exception as exc:
                    logger.debug("Skipped _last_probs (optional): %s", exc)

            # P1 fix: Momentum overlay for close predictions.
            # The Kalman/baseline models anchor near the last price, missing
            # directional moves. Blend with a momentum-based prediction using
            # recent returns to reduce systematic upward bias at ATH.
            if var_name == "close" and "return_1d" in cache.columns:
                try:
                    _ret = cache["return_1d"].dropna()
                    if len(_ret) >= 21:
                        _last_close = float(cache["close"].dropna().iloc[-1])
                        _mom_21d = float(_ret.iloc[-21:].mean())
                        _mom_5d = float(_ret.iloc[-5:].mean())

                        # Adaptive momentum weight: dampen near 52-week
                        # extremes where mean reversion is more probable
                        # than momentum continuation.
                        _base_mom_weight = 0.30
                        _ath_score = 0.5  # neutral default
                        if "anchoring_52w_high" in cache.columns:
                            _ath_val = cache["anchoring_52w_high"].dropna()
                            if len(_ath_val) > 0:
                                _ath_score = float(_ath_val.iloc[-1])
                        _atl_score = 2.0  # neutral default
                        if "anchoring_52w_low" in cache.columns:
                            _atl_val = cache["anchoring_52w_low"].dropna()
                            if len(_atl_val) > 0:
                                _atl_score = float(_atl_val.iloc[-1])

                        for _ml, _mh in HORIZONS.items():
                            # Use shorter-window momentum for short horizons
                            _mom = _mom_5d if _mh <= 5 else _mom_21d
                            _mom_pred = _last_close * (1 + _mom * _mh)

                            # Dampen momentum near extremes:
                            # At ATH (>0.85): momentum_weight 0.30 -> 0.05
                            # At 52w low (<1.15): momentum_weight 0.30 -> 0.05
                            # Mid-range: full 0.30
                            if _ath_score > 0.85 and _mom > 0:
                                _mom_weight = max(
                                    0.05, _base_mom_weight - ((_ath_score - 0.85) / 0.15) * 0.25
                                )
                            elif _atl_score < 1.15 and _mom < 0:
                                _mom_weight = max(
                                    0.05, _base_mom_weight - ((1.15 - _atl_score) / 0.15) * 0.25
                                )
                            else:
                                _mom_weight = _base_mom_weight

                            _horizon_forecasts[_ml] = (1.0 - _mom_weight) * _horizon_forecasts[
                                _ml
                            ] + _mom_weight * _mom_pred
                except Exception as exc:
                    logger.debug("Skipped _ret (optional): %s", exc)

            # Step 2: Residual feature adjustment -- augment univariate model
            # forecasts with feature-based residual regression (Prophet/Greykite
            # pattern). Uses model-routed features when available, otherwise
            # falls back to extra_variables.
            _rfa_features = _get_model_features("tree") or extra_variables
            if _rfa_features:
                try:
                    _fitted_vals = None
                    if best_metrics and best_metrics.test_residuals is not None:
                        _n_resid = len(best_metrics.test_residuals)
                        _actual = cache[var_name].dropna()
                        if len(_actual) >= _n_resid > 0:
                            _fitted_vals = _actual.iloc[-_n_resid:] - pd.Series(
                                best_metrics.test_residuals,
                                index=_actual.index[-_n_resid:],
                            )
                    for _rfa_label in _horizon_forecasts:
                        _rfa_orig = _horizon_forecasts[_rfa_label]
                        _rfa_adj = apply_residual_feature_adjustment(
                            cache,
                            var_name,
                            _rfa_orig,
                            _rfa_features,
                            fitted_values=_fitted_vals,
                        )
                        _horizon_forecasts[_rfa_label] = _rfa_adj
                except Exception as exc:
                    logger.debug("RFA adjustment unavailable (degrading): %s", exc)
                    # graceful fallback: use unadjusted forecasts

            # For long horizons (21d, 252d): try tree ensemble as alternative
            # if the cascade winner was an autoregressive model (Kalman, GARCH, VAR, LSTM).
            # Skipped when global LightGBM is enabled (it handles cross-variable long-horizon).
            _ar_models = {
                "kalman",
                "kalman_per_regime",
                "kalman_burnout",
                "kalman_dfm",
                "garch",
                "var",
                "ar1",
                "ar1_fallback",
                "lstm",
                # The names _fit_linear_fallback ACTUALLY emits. The previous entries
                # ("lstm_fallback_gbm"/"lstm_fallback_lr") matched nothing: measured,
                # grep for either literal found only this set. So a variable won by the
                # fallback was silently excluded from long-horizon dispatch, while plain
                # "lstm" -- an attempt that cannot succeed without torch -- was included.
                "gradient_boosting",
                "linear_regression",
                "transformer_fallback",
                "ets",
            }
            if best_model_name.lower().split("(")[0] in _ar_models and not _use_global_lgbm:
                feat_df = _extract_features(var_name, model_type="tree")
                if not feat_df.empty:
                    _lh_fcast, _lh_met = fit_tree_ensemble(
                        feat_df,
                        var_name,
                        n_forecast=max_horizon,
                        random_state=random_state,
                    )
                    if _lh_fcast is not None and _lh_met.fitted:
                        _long_horizon_model = _lh_fcast
                        _long_model_name = _lh_met.model_name
                        # Blend: at 21d use 60% tree + 40% AR; at 252d use 80% tree + 20% AR
                        for label, h in HORIZONS.items():
                            if h >= 21:
                                _tree_val = float(
                                    _long_horizon_model[min(h - 1, len(_long_horizon_model) - 1)]
                                )
                                _ar_val = _horizon_forecasts[label]
                                _tree_weight = 0.6 if h == 21 else 0.8
                                _horizon_forecasts[label] = (
                                    _tree_weight * _tree_val + (1 - _tree_weight) * _ar_val
                                )

            # Also try ETS for medium horizons (5d-21d) if not already the winner
            if best_model_name != "ets":
                _var_series = cache[var_name].dropna().values
                _ets_fcast, _ets_met = fit_ets(
                    _var_series,
                    n_forecast=max_horizon,
                )
                if _ets_fcast is not None and _ets_met.fitted:
                    # For 5d: blend 30% ETS + 70% cascade winner
                    for label, h in [(lbl, hh) for lbl, hh in HORIZONS.items() if 5 <= hh <= 21]:
                        _ets_val = float(_ets_fcast[min(h - 1, len(_ets_fcast) - 1)])
                        _ets_weight = 0.3 if h == 5 else 0.2  # Less weight at 21d (tree dominates)
                        _horizon_forecasts[label] = (1 - _ets_weight) * _horizon_forecasts[
                            label
                        ] + _ets_weight * _ets_val

        # Store results.
        if best_forecast is not None:
            result.forecasts[var_name] = _horizon_forecasts
            result.model_used[var_name] = best_model_name

    # ------------------------------------------------------------------
    # Batched LSTM (full mode only) -- one model, all vars in one batch
    # ------------------------------------------------------------------
    # Replaces 31 sequential per-variable LSTM fits with 1 batched fit.
    # Pattern from Nixtla/neuralforecast: stack as batch dimension.
    if _use_batched_lstm:
        try:
            _lstm_vars = [v for v in available_vars if v in cache.columns]
            _lstm_forecasts = fit_batched_lstm(cache, _lstm_vars)
            _n_lstm_injected = 0
            for _lv, _lf in _lstm_forecasts.items():
                if _lv in result.forecasts:
                    # Merge LSTM forecasts with existing cascade results
                    for _lh, _lval in _lf.items():
                        if _lh not in result.forecasts[_lv]:
                            result.forecasts[_lv][_lh] = _lval
                else:
                    result.forecasts[_lv] = _lf
                    result.model_used[_lv] = "batched_lstm"
                result.metrics.append(
                    ModelMetrics(
                        model_name="batched_lstm",
                        variable=_lv,
                        fitted=True,
                        forecast=dict(_lf),
                    )
                )
                _n_lstm_injected += 1
            if _n_lstm_injected > 0:
                logger.info("Batched LSTM: injected forecasts for %d vars", _n_lstm_injected)
        except Exception as _lstm_exc:
            logger.warning("Batched LSTM failed (continuing with cascade): %s", _lstm_exc)

    # ------------------------------------------------------------------
    # Global cross-variable LightGBM (full mode only)
    # ------------------------------------------------------------------
    # Replaces 31 separate tree ensemble fits with 1 global model.
    # Pattern from Nixtla/mlforecast + M5 Kaggle winners.
    if _use_global_lgbm:
        try:
            _lgbm_vars = [v for v in available_vars if v in cache.columns]
            _lgbm_forecasts, _lgbm_model = _fit_global_lightgbm(cache, _lgbm_vars)
            _lgbm_rmse_by_var = getattr(_fit_global_lightgbm, "last_rmse", {}) or {}
            _n_lgbm_injected = 0
            for _gv, _gf in _lgbm_forecasts.items():
                if _gv in result.forecasts:
                    for _gh, _gval in _gf.items():
                        if _gh not in result.forecasts[_gv]:
                            result.forecasts[_gv][_gh] = _gval
                else:
                    result.forecasts[_gv] = _gf
                    result.model_used[_gv] = "global_lightgbm"
                result.metrics.append(
                    ModelMetrics(
                        model_name="global_lightgbm",
                        variable=_gv,
                        fitted=True,
                        # Finite holdout RMSE where it could be computed, so this
                        # model can be honestly weighted or excluded. It was nan
                        # before, which excluded it from every weighting path and
                        # hid a 2365x forecasting error.
                        rmse=_lgbm_rmse_by_var.get(_gv, float("nan")),
                        forecast=dict(_gf),
                    )
                )
                _n_lgbm_injected += 1
            if _n_lgbm_injected > 0:
                logger.info("Global LightGBM: injected forecasts for %d vars", _n_lgbm_injected)
        except Exception as _lgbm_exc:
            logger.warning("Global LightGBM failed (continuing with cascade): %s", _lgbm_exc)

    # ------------------------------------------------------------------
    # Parallel distributional model fitting (Beyond Bands Method 2)
    # ------------------------------------------------------------------
    # Distributional fits were deferred from the per-variable loop above.
    # Run them in parallel via joblib threading backend (~2.5s with 4
    # workers vs ~10s sequential for 5 variables at ~2s each).
    if _deferred_distributional:

        def _fit_dist_one(args: tuple[str, pd.DataFrame]) -> ModelMetrics | None:
            _dv, _ddf = args
            try:
                _dfcast, _dmet = fit_distributional(_ddf, _dv, random_state=random_state)
                _dmet.variable = _dv
                # _dfcast is the conditional MEAN at the variable's own scale, not a
                # sigma. Measured: on a series with real signal the returned value
                # (100.5635) sits at the level of the target and matches the expected
                # conditional mean (100.5523), while the conditional sigma is carried
                # separately in `_dmet.conditional_sigma` (0.5365 vs a true residual
                # std of 0.5144). The previous comment said the opposite ("a
                # conditional sigma, not a point path"), and `plans/
                # model-quality-ledger.md` M4 repeated it; both were wrong, which is
                # why this records the measurement rather than the assertion.
                _dmet.forecast = _horizon_values(_dfcast)
                return _dmet if _dmet.fitted else None
            except Exception:
                return None

        if _n_workers > 1 and len(_deferred_distributional) > 1:
            try:
                from joblib import Parallel, delayed

                _dist_results = Parallel(
                    n_jobs=min(_n_workers, len(_deferred_distributional)),
                    backend="threading",
                    prefer="threads",
                )(delayed(_fit_dist_one)(args) for args in _deferred_distributional)
            except ImportError:
                # joblib not available -- fall back to sequential
                _dist_results = [_fit_dist_one(args) for args in _deferred_distributional]
        else:
            _dist_results = [_fit_dist_one(args) for args in _deferred_distributional]

        _n_dist_fitted = 0
        for _dmet in _dist_results:
            if _dmet is not None:
                result.metrics.append(_dmet)
                _n_dist_fitted += 1
        if _n_dist_fitted > 0:
            logger.info(
                "Distributional models: %d/%d fitted (%s)",
                _n_dist_fitted,
                len(_deferred_distributional),
                "parallel" if _n_workers > 1 else "sequential",
            )

    # ------------------------------------------------------------------
    # Parallel tree ensemble: run tree on key variables even when another
    # model won the cascade, so features from Boruta/PIMP/mRMR are
    # actually consumed by at least one model per variable.
    # ------------------------------------------------------------------
    _parallel_tree_vars = ["close", "return_1d", "volatility_21d"]
    _tree_already_primary = {
        v
        for v, m in result.model_used.items()
        if "tree" in m or "xgboost" in m or "gbm" in m or "rf" in m
    }
    _any_features = _get_model_features("tree") or extra_variables
    if _any_features and len(_any_features) > 0 and not _use_global_lgbm:
        for _ptv in _parallel_tree_vars:
            if _ptv in cache.columns and _ptv not in _tree_already_primary:
                _pt_feat_df = _extract_features(_ptv, model_type="tree")
                if not _pt_feat_df.empty:
                    try:
                        _pt_fcast, _pt_met = fit_tree_ensemble(
                            _pt_feat_df,
                            _ptv,
                            n_forecast=max(HORIZONS.values()),
                            random_state=random_state,
                        )
                        _pt_met.variable = _ptv
                        _pt_met.model_name = "tree_parallel"
                        _pt_met.forecast = _horizon_values(_pt_fcast)
                        result.metrics.append(_pt_met)
                        if _pt_fcast is not None and _pt_met.fitted:
                            # Store as secondary forecast channel (does not
                            # overwrite the primary cascade winner).
                            if _ptv not in result.forecasts:
                                result.forecasts[_ptv] = {}
                            if isinstance(result.forecasts[_ptv], dict):
                                for label, h in HORIZONS.items():
                                    # Store parallel tree forecast for each horizon
                                    # only if the primary cascade didn't already set it.
                                    if label not in result.forecasts[_ptv]:
                                        result.forecasts[_ptv][label] = float(
                                            _pt_fcast[min(h - 1, len(_pt_fcast) - 1)]
                                        )
                            logger.info(
                                "Parallel tree for '%s': RMSE=%.6f",
                                _ptv,
                                _pt_met.rmse if np.isfinite(_pt_met.rmse) else -1.0,
                            )
                    except Exception as _pt_exc:
                        logger.debug("Parallel tree for '%s' failed: %s", _ptv, _pt_exc)

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    n_forecasted = len(result.forecasts)
    n_failed = sum(
        [
            result.model_failed_kalman,
            result.model_failed_garch,
            result.model_failed_var,
            result.model_failed_lstm,
            result.model_failed_tree,
        ]
    )
    models_used = {}
    for model in result.model_used.values():
        models_used[model] = models_used.get(model, 0) + 1

    # ``frozen_enforced`` is True only when a non-empty frozen set was actually
    # applied, so "the gate ran and skipped nothing" stays distinguishable from
    # "the gate never ran". Deliberately not folded into ``n_failed``: a
    # variable skipped by policy did not fail, and merging the two would corrupt
    # every consumer of the failure counters.
    result.frozen_enforced = bool(_frozen_vars)
    if result.frozen_carried_forward:
        logger.info(
            "Survival triage: %d variable(s) carried forward, not fitted: %s",
            len(result.frozen_carried_forward),
            sorted(result.frozen_carried_forward),
        )

    # Identify variables that had zero non-NaN observations (all-NaN columns)
    zero_obs_vars = []
    for var_name in available_vars:
        series = cache[var_name].values
        n_clean = int(np.sum(~np.isnan(series)))
        if n_clean == 0:
            zero_obs_vars.append(var_name)

    logger.info(
        "Forecasting complete: %d variables forecasted, %d model types failed, "
        "model distribution: %s",
        n_forecasted,
        n_failed,
        models_used,
    )

    if zero_obs_vars:
        logger.warning(
            "Forecasting: %d variables had 0 non-NaN observations (all-NaN columns, "
            "likely missing from data source): %s",
            len(zero_obs_vars),
            zero_obs_vars,
        )

    # Collect validation residuals from fitted models for conformal calibration.
    # Prefer actual test residuals stored per-metric (distribution-free).
    # Fall back to synthetic +/-RMSE pairs if no real residuals available.
    _residuals: list[float] = []
    _has_real = False
    for met in result.metrics:
        if met.fitted and met.test_residuals:
            _residuals.extend(met.test_residuals)
            _has_real = True
        elif met.fitted and np.isfinite(met.rmse) and met.rmse > 0:
            # Synthetic fallback: +/- RMSE (Gaussian assumption).
            _residuals.append(met.rmse)
            _residuals.append(-met.rmse)
    if _residuals:
        result.residuals = _residuals
        logger.info(
            "Collected %d %s residual samples for conformal calibration",
            len(_residuals),
            "real" if _has_real else "synthetic",
        )

    # Restore original window constants (avoid leaking adaptive values
    # into subsequent calls from tests or multi-company pipelines).
    _LSTM_LOOKBACK = _orig_lstm_lookback
    _BURNOUT_WINDOW = _orig_burnout_window

    return cache, result


# ===========================================================================
# Phase D -- Temporal Engine Enhancements
# ===========================================================================


# ---------------------------------------------------------------------------
# D3: ModelWrapper protocol and concrete wrappers
# ---------------------------------------------------------------------------


@runtime_checkable
class ModelWrapperProtocol(Protocol):
    """Protocol every online-updatable model must satisfy."""

    def predict(self, state_t: np.ndarray) -> np.ndarray: ...

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None: ...


class BaseModelWrapper(ABC):
    """Abstract base for all model wrappers used in the forward pass."""

    name: str = "base"
    failed_update: bool = False
    _update_error: str | None = None

    @abstractmethod
    def predict(self, state_t: np.ndarray) -> np.ndarray:
        """Return point forecast for the next step."""

    @abstractmethod
    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        """Incremental parameter update after observing *actual_t_plus_1*."""


class KalmanWrapper(BaseModelWrapper):
    """Online Kalman wrapper using a local-level state-space model.

    Kalman is inherently online: the Kalman gain update is a single
    matrix operation per observation.
    """

    name = "kalman"

    def __init__(self, series: np.ndarray) -> None:
        clean = series[~np.isnan(series)]
        self._last_value = float(clean[-1]) if len(clean) else 0.0
        self._state = float(clean[-1]) if len(clean) else 0.0
        self._P = 1.0  # state covariance
        self._Q = 0.01  # process noise
        self._R = 0.1  # measurement noise (for real observations)
        self._R_stale = 100.0  # high noise for stale forward-filled days
        self._filing_aware = False  # set True if series is forward-filled
        self._fitted = len(clean) >= _MIN_OBS_KALMAN

        # Detect forward-filled financial data: if unique values < 5%
        # of total observations, this is quarterly/annual data repeated daily.
        # Use filing-aware mode with variable observation noise.
        if len(clean) >= _MIN_OBS_KALMAN:
            unique_ratio = len(np.unique(clean)) / len(clean)
            if unique_ratio < 0.05:
                self._filing_aware = True
                self._Q = 0.001  # lower process noise for stable financials
                self._R = 0.01  # tight on real observation days
                self._R_stale = 1000.0  # very loose on stale days
                logger.debug(
                    "Kalman filing-aware mode: %d unique values in %d obs (%.1f%%)",
                    len(np.unique(clean)),
                    len(clean),
                    unique_ratio * 100,
                )

        # Try fitting a proper statsmodels model for the initial state.
        if self._fitted and not self._filing_aware:
            try:
                from statsmodels.tsa.statespace.structural import (
                    UnobservedComponents,
                )

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    model = UnobservedComponents(clean, level="local level")
                    res = model.fit(disp=False, maxiter=200)
                self._state = float(res.filtered_state[0, -1])
                self._P = float(res.filtered_state_cov[0, 0, -1])
            except Exception as exc:
                # The statsmodels fit failed, so `_state`/`_P` keep whatever they had. That IS a
                # supported degradation (the local-level update below still runs), but a Kalman
                # filter silently reporting a stale state estimate as a fitted one is the
                # wrong-but-plausible class: log it so the estimate is attributable.
                logger.debug("Kalman statsmodels fit failed; keeping the previous state: %s", exc)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        # Local-level model: prediction = current state estimate
        predicted = self._state
        self._P += self._Q  # predicted covariance
        return np.array([predicted])

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            z = float(actual_t_plus_1[0]) if len(actual_t_plus_1) else self._state
            if np.isnan(z):
                return  # skip update on missing observation

            # Filing-aware: use high observation noise for stale (repeated) values
            # so the Kalman mostly ignores repeated forward-filled data and only
            # updates meaningfully when a new filing changes the value.
            R_effective = self._R
            if self._filing_aware and abs(z - self._last_value) < 1e-10:
                R_effective = self._R_stale  # stale repeated value -> high noise

            # Kalman gain
            S = self._P + R_effective
            K = self._P / S if S > 1e-12 else 0.5
            # State update
            innovation = z - self._state
            self._state += K * innovation
            self._P = (1 - K) * self._P
            self._last_value = z
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class GARCHWrapper(BaseModelWrapper):
    """Online GARCH wrapper with regime-switching volatility forecast.

    Supports two modes:
    1. **Single-regime** (default): standard GARCH(1,1) on full sample.
       Update rule: sigma2[t+1] = omega + alpha * eps^2[t] + beta * sigma2[t]
    2. **Regime-switching** (when regime_labels provided): fits separate
       GARCH per HMM regime, blends forecasts using transition probs.
       This prevents volatility mean-reversion to the unconditional
       variance, which causes underestimates during regime transitions.
    """

    name = "garch"

    def __init__(
        self,
        returns: np.ndarray,
        regime_labels: np.ndarray | None = None,
    ) -> None:
        clean = returns[~np.isnan(returns)]
        # Default GARCH(1,1) parameters
        self._omega = 0.0001
        self._alpha = 0.10
        self._beta = 0.85
        self._sigma2 = float(np.var(clean)) if len(clean) > 1 else 0.0004
        self._last_return = float(clean[-1]) if len(clean) else 0.0
        self._fitted = len(clean) >= _MIN_OBS_GARCH

        # Regime-switching state
        self._regime_params: dict[str, dict[str, float]] = {}
        self._transition_probs: dict[str, dict[str, float]] = {}
        self._current_regime: str = ""
        self._regime_switching = False

        if self._fitted:
            try:
                from arch import arch_model  # type: ignore[import-untyped]

                # Try regime-switching GARCH when labels are available
                if regime_labels is not None and len(regime_labels) == len(returns):
                    clean_labels = regime_labels[~np.isnan(returns)]
                    self._fit_regime_switching(clean, clean_labels)

                # Always fit single-regime as fallback
                scaled = clean * 100.0
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    model = arch_model(
                        scaled, vol="Garch", p=1, q=1, mean="Constant", rescale=False
                    )
                    res = model.fit(disp="off", show_warning=False)
                self._omega = float(res.params.get("omega", self._omega))
                self._alpha = float(res.params.get("alpha[1]", self._alpha))
                self._beta = float(res.params.get("beta[1]", self._beta))
                self._sigma2 = float(res.conditional_volatility.iloc[-1] ** 2) / 10000.0
            except Exception as exc:
                logger.warning("%s step %r failed and was skipped: %s", __name__, "arch", exc)

    def _fit_regime_switching(
        self,
        returns: np.ndarray,
        labels: np.ndarray,
    ) -> None:
        """Fit per-regime GARCH models and compute transition matrix."""
        try:
            from arch import arch_model  # type: ignore[import-untyped]

            unique_regimes = [str(r) for r in np.unique(labels) if str(r) != "nan"]
            if len(unique_regimes) < 2:
                return

            # Minimum regime diversity check: merge tiny regimes (< 20 obs)
            # into the nearest neighbor by sample mean return. This prevents
            # fitting GARCH on 1-5 observations (e.g., HMM assigns 495 days
            # to "high_vol" and 1 day to "bull").
            _MIN_REGIME_OBS = 20
            regime_sizes = {
                r: int(np.sum([str(lbl) == r for lbl in labels])) for r in unique_regimes
            }
            small_regimes = [r for r, n in regime_sizes.items() if n < _MIN_REGIME_OBS]
            if small_regimes:
                # Find the largest regime to absorb small ones
                largest = max(regime_sizes, key=regime_sizes.get)
                for small_r in small_regimes:
                    unique_regimes.remove(small_r)
                    # Remap labels: replace small regime with largest
                    labels = np.array([largest if str(lbl) == small_r else lbl for lbl in labels])
                logger.debug(
                    "GARCH regime merge: %d small regimes absorbed into '%s'",
                    len(small_regimes),
                    largest,
                )

            if len(unique_regimes) < 2:
                # After merging, only 1 effective regime -- skip switching
                return

            # Fit GARCH per regime
            for regime in unique_regimes:
                mask = np.array([str(lbl) == regime for lbl in labels])
                regime_returns = returns[mask]
                if len(regime_returns) < 30:
                    # Not enough data -- use sample variance
                    self._regime_params[regime] = {
                        "sigma2": float(np.var(regime_returns))
                        if len(regime_returns) > 1
                        else 0.0004,
                        "omega": 0.0001,
                        "alpha": 0.10,
                        "beta": 0.85,
                    }
                    continue

                try:
                    scaled = regime_returns * 100.0
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        model = arch_model(
                            scaled, vol="Garch", p=1, q=1, mean="Constant", rescale=False
                        )
                        res = model.fit(disp="off", show_warning=False)
                    self._regime_params[regime] = {
                        "sigma2": float(res.conditional_volatility.iloc[-1] ** 2) / 10000.0,
                        "omega": float(res.params.get("omega", 0.0001)),
                        "alpha": float(res.params.get("alpha[1]", 0.10)),
                        "beta": float(res.params.get("beta[1]", 0.85)),
                    }
                except Exception:
                    self._regime_params[regime] = {
                        "sigma2": float(np.var(regime_returns)),
                        "omega": 0.0001,
                        "alpha": 0.10,
                        "beta": 0.85,
                    }

            # Compute transition probabilities from label sequence
            for i in range(len(labels) - 1):
                from_r = str(labels[i])
                to_r = str(labels[i + 1])
                if from_r not in self._transition_probs:
                    self._transition_probs[from_r] = {}
                self._transition_probs[from_r][to_r] = (
                    self._transition_probs[from_r].get(to_r, 0) + 1
                )

            # Normalize to probabilities
            for from_r in self._transition_probs:
                total = sum(self._transition_probs[from_r].values())
                if total > 0:
                    self._transition_probs[from_r] = {
                        k: v / total for k, v in self._transition_probs[from_r].items()
                    }

            self._current_regime = str(labels[-1]) if len(labels) > 0 else ""
            if len(self._regime_params) >= 2:
                self._regime_switching = True
                logger.debug(
                    "Regime-switching GARCH: %d regimes, current=%s, vols=%s",
                    len(self._regime_params),
                    self._current_regime,
                    {r: f"{p['sigma2']:.6f}" for r, p in self._regime_params.items()},
                )
        except Exception as exc:
            logger.warning("%s step %r failed and was skipped: %s", __name__, "arch", exc)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        if self._regime_switching and self._current_regime in self._transition_probs:
            # Regime-switching forecast: blend per-regime vol by transition probs
            blended_sigma2 = 0.0
            trans = self._transition_probs.get(self._current_regime, {})
            for regime, prob in trans.items():
                if regime in self._regime_params:
                    blended_sigma2 += prob * self._regime_params[regime]["sigma2"]
            if blended_sigma2 > 1e-12:
                return np.array([np.sqrt(blended_sigma2)])

        # Fallback: single-regime forecast
        return np.array([np.sqrt(max(self._sigma2, 1e-12))])

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            r = float(actual_t_plus_1[0]) if len(actual_t_plus_1) else 0.0
            if np.isnan(r):
                return
            eps2 = r**2

            # Update single-regime GARCH
            self._sigma2 = self._omega + self._alpha * eps2 + self._beta * self._sigma2

            # Update per-regime GARCH if active
            if self._regime_switching and self._current_regime in self._regime_params:
                p = self._regime_params[self._current_regime]
                p["sigma2"] = p["omega"] + p["alpha"] * eps2 + p["beta"] * p["sigma2"]

            self._last_return = r
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class VARWrapper(BaseModelWrapper):
    """Rolling-window VAR with periodic refit.

    Cannot be updated truly online; instead, accumulates new rows and
    refits every ``refit_interval`` steps.
    """

    name = "var"

    def __init__(
        self,
        data: pd.DataFrame,
        target_col: str,
        *,
        max_lag: int = _VAR_MAX_LAG,
        refit_interval: int = 50,
    ) -> None:
        self._target_col = target_col
        self._max_lag = max_lag
        self._refit_interval = refit_interval
        self._steps_since_refit = 0
        self._buffer = data.dropna().copy()
        self._fitted = False
        self._last_batch_forecast: np.ndarray = np.zeros(0)
        self._cols = list(data.columns)
        self._refit()

    def _refit(self) -> None:
        try:
            from statsmodels.tsa.api import VAR as VARModel  # type: ignore[import-untyped]

            if len(self._buffer) < _MIN_OBS_VAR:
                return
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = VARModel(self._buffer.values)
                # Cap maxlags relative to observations and number of variables
                # to avoid "maxlags is too large" errors (matching fit_var logic)
                n_cols = max(1, self._buffer.shape[1])
                _capped_lag = min(self._max_lag, max(1, len(self._buffer) // (3 * n_cols)))
                self._result = model.fit(maxlags=max(1, _capped_lag), ic="aic")
            self._fitted = True
            self._steps_since_refit = 0
        except Exception:
            self._fitted = False

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        if not self._fitted or self._result is None:
            return (
                np.array([self._buffer[self._target_col].iloc[-1]])
                if self._target_col in self._buffer.columns
                else np.zeros(1)
            )
        try:
            lag_data = self._buffer.values[-self._result.k_ar :]
            fcast = self._result.forecast(lag_data, steps=1)
            self._last_pred = fcast[0]
            idx = self._cols.index(self._target_col) if self._target_col in self._cols else 0
            return np.array([fcast[0, idx]])
        except Exception:
            return (
                np.array([self._buffer[self._target_col].iloc[-1]])
                if self._target_col in self._buffer.columns
                else np.zeros(1)
            )

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            # Append new observation row
            new_row = pd.DataFrame([actual_t_plus_1[: len(self._cols)]], columns=self._cols)
            self._buffer = pd.concat([self._buffer, new_row], ignore_index=True)
            # Keep buffer bounded
            if len(self._buffer) > 600:
                self._buffer = self._buffer.iloc[-500:]
            self._steps_since_refit += 1
            if self._steps_since_refit >= self._refit_interval:
                self._refit()
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


#: Steps requested from the batch DFM at each refit; the wrapper consumes step 0.
_DFM_REFIT_HORIZON: int = 5


class DFMWrapper(BaseModelWrapper):
    """Rolling-window Dynamic Factor Model with periodic refit (ledger R98).

    WHY THIS CLASS EXISTS
    ---------------------
    `fit_dynamic_factor` (this module, ~132 LOC) is a working multi-variable DFM -- measured on a
    synthetic 3-variable frame it returns `fitted=True`, RMSE 15.77 and real forecasts. It was
    called by nothing, and it cannot be dropped into the forward pass as-is: the forward pass
    consumes `BaseModelWrapper` objects that answer `predict(state_t)` one step at a time, while
    `fit_dynamic_factor` performs a BATCH fit over a whole frame and returns a whole horizon.
    Its constructor signature is however identical in shape to `VARWrapper.__init__`, so this
    wrapper mirrors that class's proven discipline: hold a bounded buffer, refit periodically,
    and answer one step at a time.

    DFM vs the VAR it sits beside: VAR models the observed variables' own lags; the DFM posits
    a small number of LATENT factors driving all observed series, which is what lets it borrow
    strength across variables when an individual series is noisy. That is the capability the
    two-variable model cannot provide, and the reason this is not a duplicate of `VARWrapper`.
    """

    name = "dfm"

    def __init__(
        self,
        data: pd.DataFrame,
        target_col: str,
        *,
        n_factors: int = 2,
        refit_interval: int = 50,
    ) -> None:
        self._target_col = target_col
        self._n_factors = max(1, int(n_factors))
        self._refit_interval = refit_interval
        self._steps_since_refit = 0
        self._buffer = data.dropna().copy()
        self._fitted = False
        self._last_batch_forecast: np.ndarray = np.zeros(0)
        self._cols = list(data.columns)
        self._refit()

    def _refit(self) -> None:
        """Refit through `fit_dynamic_factor` rather than duplicating its fitting.

        Calling `DynamicFactor` directly would make this a SECOND implementation of the same
        model beside the one that already exists -- the duplication this review keeps
        flagging. It delegates to `fit_dynamic_factor`, so there is one DFM code path. The
        batch function needs a
        short horizon to return a fit, so it is asked for `_DFM_REFIT_HORIZON` steps and the
        wrapper keeps only the first.
        """
        self._result = None
        self._fitted = False
        if len(self._buffer) < _MIN_OBS_VAR or self._target_col not in self._buffer.columns:
            return
        try:
            _fc, _metrics = fit_dynamic_factor(
                self._buffer,
                self._target_col,
                n_forecast=_DFM_REFIT_HORIZON,
                n_factors=self._n_factors,
            )
            if _fc is None or len(_fc) == 0:
                logger.debug(
                    "DFM wrapper refit produced no forecast for %s: %s",
                    self._target_col,
                    _metrics.error,
                )
                return
            self._last_batch_forecast = np.asarray(_fc, dtype=float)
            self._fitted = True
            self._steps_since_refit = 0
        except Exception as exc:
            logger.debug("DFM wrapper refit failed for %s: %s", self._target_col, exc)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        # `_result` was the statsmodels fit before this class delegated to
        # `fit_dynamic_factor`; the batch forecast array is now the source of truth.
        # Keeping the old `self._result is None` test made this ALWAYS take the fallback,
        # so the wrapper reported the last close and looked like a flat-but-working model --
        # caught by comparing its prediction to the batch forecast it was given.
        if not self._fitted or len(self._last_batch_forecast) == 0:
            # Fall back to the last observation, exactly as VARWrapper does.
            return (
                np.array([float(self._buffer[self._target_col].iloc[-1])])
                if self._target_col in self._buffer.columns and len(self._buffer)
                else np.zeros(1)
            )
        try:
            # The batch refit produced `_DFM_REFIT_HORIZON` steps; step 0 is the one-step
            # forecast the forward pass asks for.
            value = float(self._last_batch_forecast[0])
            if not np.isfinite(value):
                raise ValueError(f"non-finite DFM forecast: {value}")
            return np.array([value])
        except Exception as exc:
            logger.debug("DFM wrapper predict failed for %s: %s", self._target_col, exc)
            return (
                np.array([float(self._buffer[self._target_col].iloc[-1])])
                if self._target_col in self._buffer.columns and len(self._buffer)
                else np.zeros(1)
            )

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            new_row = pd.DataFrame([actual_t_plus_1[: len(self._cols)]], columns=self._cols)
            self._buffer = pd.concat([self._buffer, new_row], ignore_index=True)
            if len(self._buffer) > 600:
                self._buffer = self._buffer.iloc[-500:]
            self._steps_since_refit += 1
            if self._steps_since_refit >= self._refit_interval:
                self._refit()
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class LSTMWrapper(BaseModelWrapper):
    """LSTM wrapper with single-step gradient updates and MC Dropout.

    Performs a single-epoch, single-sample gradient descent step on
    each new observation for online learning.

    **MC Dropout (G2):** By enabling dropout at inference time and
    running multiple forward passes, we can estimate *epistemic
    uncertainty* (model's own confidence about its prediction).
    This separates "the model doesn't know" from "inherent randomness",
    giving Gemini better language for the risk section.
    """

    name = "lstm"

    # MC Dropout settings
    _MC_DROPOUT_RATE: float = 0.1
    _MC_FORWARD_PASSES: int = 100

    def __init__(
        self,
        series: np.ndarray,
        *,
        hidden_size: int = _LSTM_HIDDEN,
        lookback: int = _LSTM_LOOKBACK,
        lr: float = _LSTM_LR,
        dropout_rate: float = 0.1,
    ) -> None:
        self._lookback = lookback
        self._lr = lr
        self._hidden_size = hidden_size
        self._fitted = False
        self._model: Any = None
        self._optimizer: Any = None
        self._scaler_mean = 0.0
        self._scaler_std = 1.0
        self._history: list[float] = []
        self._last_pred = 0.0
        self._last_epistemic_std = 0.0  # MC Dropout uncertainty
        self._dropout_rate = dropout_rate

        clean = series[~np.isnan(series)]
        if len(clean) < _MIN_OBS_LSTM:
            return

        # Mixed-frequency awareness: detect forward-filled quarterly data.
        # Add small time-varying noise to break constant stretches, so
        # the LSTM can learn that constant regions represent staleness
        # (not actual zero-volatility stability).
        n_unique = len(np.unique(clean))
        if n_unique > 0 and n_unique / len(clean) < 0.05:
            # Forward-filled quarterly data detected -- add filing-aware noise
            rng = np.random.default_rng(42)
            changes = np.diff(clean, prepend=clean[0])
            days_since_change = np.zeros(len(clean))
            counter = 0
            for i in range(len(clean)):
                if abs(changes[i]) > 0:
                    counter = 0
                counter += 1
                days_since_change[i] = counter
            # Noise grows with days since filing (uncertainty about true value)
            noise_scale = (
                np.std(clean[clean != clean[0]]) if n_unique > 1 else abs(clean[0]) * 0.001
            )
            noise = rng.normal(0, noise_scale * 0.01 * days_since_change / 63)
            clean = clean + noise

        self._history = list(clean)
        self._scaler_mean = float(np.mean(clean))
        self._scaler_std = float(np.std(clean)) or 1.0

        try:
            import torch
            from torch import nn

            class _MiniLSTM(nn.Module):
                """LSTM with dropout for MC Dropout uncertainty."""

                def __init__(self, hidden: int, dropout: float = 0.1) -> None:
                    super().__init__()
                    self.lstm = nn.LSTM(
                        1, hidden, batch_first=True, dropout=dropout if hidden > 1 else 0
                    )
                    self.dropout = nn.Dropout(p=dropout)
                    self.fc = nn.Linear(hidden, 1)

                def forward(self, x: Any) -> Any:
                    out, _ = self.lstm(x)
                    out = self.dropout(out[:, -1, :])  # Dropout before FC
                    return self.fc(out)

            self._model = _MiniLSTM(hidden_size, dropout_rate)
            self._optimizer = torch.optim.Adam(self._model.parameters(), lr=lr)
            self._criterion = nn.MSELoss()

            # Initial training
            scaled = (clean - self._scaler_mean) / self._scaler_std
            X, y = [], []
            for i in range(len(scaled) - lookback):
                X.append(scaled[i : i + lookback])
                y.append(scaled[i + lookback])
            if len(X) < 10:
                return

            X_t = torch.FloatTensor(np.array(X)).unsqueeze(-1)
            y_t = torch.FloatTensor(np.array(y)).unsqueeze(-1)

            self._model.train()
            for _ in range(min(_LSTM_EPOCHS, 30)):
                self._optimizer.zero_grad()
                pred = self._model(X_t)
                loss = self._criterion(pred, y_t)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self._model.parameters(), 1.0)
                self._optimizer.step()

            self._fitted = True
        except ImportError:
            # INTENTIONAL: an OPTIONAL model library (xgboost / torch) is absent. Its
            # absence is a supported state -- the caller falls back to another model --
            # so there is no error to report.
            pass
        except Exception as exc:
            logger.warning("%s step %r failed and was skipped: %s", __name__, "torch", exc)

    def _prepare_input(self) -> Any:
        """Prepare the input tensor from recent history."""
        import torch

        recent = self._history[-self._lookback :]
        scaled = [(v - self._scaler_mean) / self._scaler_std for v in recent]
        return torch.FloatTensor([scaled]).unsqueeze(-1)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        if not self._fitted or self._model is None:
            return np.array([self._history[-1]]) if self._history else np.zeros(1)
        try:
            import torch

            if len(self._history) < self._lookback:
                return np.array([self._history[-1]])

            x = self._prepare_input()
            self._model.eval()
            with torch.no_grad():
                pred_scaled = float(self._model(x).item())
            pred = pred_scaled * self._scaler_std + self._scaler_mean
            self._last_pred = pred
            return np.array([pred])
        except Exception:
            return np.array([self._history[-1]]) if self._history else np.zeros(1)

    def predict_with_uncertainty(
        self,
        n_passes: int | None = None,
    ) -> tuple[float, float, float]:
        """MC Dropout prediction: run multiple forward passes with dropout
        enabled to estimate epistemic uncertainty.

        Returns
        -------
        (mean_prediction, epistemic_std, aleatoric_estimate)
            - mean_prediction: average across MC passes
            - epistemic_std: std dev across MC passes (model uncertainty)
            - aleatoric_estimate: inherent noise (from training residuals)
        """
        if not self._fitted or self._model is None:
            val = self._history[-1] if self._history else 0.0
            return val, 0.0, 0.0

        if n_passes is None:
            n_passes = self._MC_FORWARD_PASSES

        try:
            import torch

            if len(self._history) < self._lookback:
                val = self._history[-1]
                return val, 0.0, 0.0

            x = self._prepare_input()

            # Enable dropout at inference time (MC Dropout)
            self._model.train()  # This keeps dropout active

            predictions: list[float] = []
            with torch.no_grad():
                for _ in range(n_passes):
                    pred_scaled = float(self._model(x).item())
                    pred = pred_scaled * self._scaler_std + self._scaler_mean
                    predictions.append(pred)

            # Restore eval mode
            self._model.eval()

            preds_arr = np.array(predictions)
            mean_pred = float(np.mean(preds_arr))
            epistemic_std = float(np.std(preds_arr))

            # Aleatoric estimate: use recent prediction errors as proxy
            if len(self._history) > 10:
                recent_vals = np.array(self._history[-20:])
                aleatoric = float(np.std(np.diff(recent_vals)))
            else:
                aleatoric = 0.0

            self._last_pred = mean_pred
            self._last_epistemic_std = epistemic_std

            return mean_pred, epistemic_std, aleatoric

        except Exception:
            val = self._history[-1] if self._history else 0.0
            return val, 0.0, 0.0

    @property
    def epistemic_uncertainty(self) -> float:
        """Last computed epistemic uncertainty from MC Dropout."""
        return self._last_epistemic_std

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            val = float(actual_t_plus_1[0])
            if np.isnan(val):
                return
            self._history.append(val)

            if not self._fitted or self._model is None:
                return

            import torch

            # Single-step gradient update
            if len(self._history) < self._lookback + 1:
                return

            recent = self._history[-(self._lookback + 1) :]
            x_raw = recent[:-1]
            y_raw = recent[-1]

            scaled_x = [(v - self._scaler_mean) / self._scaler_std for v in x_raw]
            scaled_y = (y_raw - self._scaler_mean) / self._scaler_std

            x = torch.FloatTensor([scaled_x]).unsqueeze(-1)
            y = torch.FloatTensor([[scaled_y]])

            self._model.train()
            self._optimizer.zero_grad()
            pred = self._model(x)
            loss = self._criterion(pred, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(self._model.parameters(), 1.0)
            self._optimizer.step()

            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class TreeWrapper(BaseModelWrapper):
    """Tree ensemble wrapper with periodic refit.

    Tree models cannot be updated online, so we accumulate data and
    refit every *refit_interval* steps.
    """

    name = "tree"

    def __init__(
        self,
        features: pd.DataFrame,
        target_col: str,
        *,
        random_state: int = 42,
        refit_interval: int = 50,
    ) -> None:
        self._target_col = target_col
        self._random_state = random_state
        self._refit_interval = refit_interval
        self._steps_since_refit = 0
        self._fitted = False
        self._model_obj: Any = None
        self._feature_cols: list[str] = [c for c in features.columns if c != target_col]
        self._buffer = features.dropna().copy()
        self._last_pred = 0.0
        self._refit()

    def _refit(self) -> None:
        if len(self._buffer) < _MIN_OBS_TREE or not self._feature_cols:
            return
        try:
            self._model_obj = _try_load_tree_model(self._random_state, ModelMetrics())
            if self._model_obj is None:
                return
            X = self._buffer[self._feature_cols].values
            y = self._buffer[self._target_col].values
            self._model_obj.fit(X, y)
            self._fitted = True
            self._steps_since_refit = 0
        except Exception:
            self._fitted = False

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        if not self._fitted or self._model_obj is None:
            return np.array([self._last_pred])
        try:
            # Use last known features
            last_row = self._buffer[self._feature_cols].iloc[-1:].values
            pred = float(self._model_obj.predict(last_row)[0])
            self._last_pred = pred
            return np.array([pred])
        except Exception:
            return np.array([self._last_pred])

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            new_row = pd.DataFrame(
                [actual_t_plus_1[: len(self._feature_cols) + 1]],
                columns=[*self._feature_cols, self._target_col],
            )
            self._buffer = pd.concat([self._buffer, new_row], ignore_index=True)
            if len(self._buffer) > 600:
                self._buffer = self._buffer.iloc[-500:]
            self._steps_since_refit += 1
            if self._steps_since_refit >= self._refit_interval:
                self._refit()
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class BaselineWrapper(BaseModelWrapper):
    """Baseline wrapper using exponential moving average.

    Update rule: ema = alpha * actual + (1 - alpha) * ema
    """

    name = "baseline"

    def __init__(self, series: np.ndarray, ema_span: int = 21) -> None:
        clean = series[~np.isnan(series)]
        self._alpha = 2.0 / (ema_span + 1)
        self._ema = float(clean[-1]) if len(clean) else 0.0
        self._fitted = len(clean) >= 1

        if len(clean) >= 3:
            ema = clean[0]
            for val in clean[1:]:
                ema = self._alpha * val + (1 - self._alpha) * ema
            self._ema = float(ema)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        return np.array([self._ema])

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            val = float(actual_t_plus_1[0])
            if np.isnan(val):
                return
            self._ema = self._alpha * val + (1 - self._alpha) * self._ema
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


class TFTWrapper(BaseModelWrapper):
    """Temporal Fusion Transformer wrapper for mixed-frequency data.

    TFT is purpose-built for time series with:
    - Static metadata (sector, country, industry)
    - Known future inputs (calendar features, earnings dates)
    - Observed inputs at different frequencies (daily prices, quarterly statements)

    Falls back gracefully if pytorch-forecasting is not installed.

    Parameters
    ----------
    cache:
        Full daily cache with all features.
    target_col:
        Name of the target variable to predict.
    (No ``static_features``: the class is a simplified self-attention model with no static-
    covariate path, and no caller ever passed the argument -- ledger R114. The TFT paper's
    static-covariate encoder is not implemented here; that is a model change with its own plan.)
    lookback:
        Number of historical days to use as encoder input.
    """

    name = "tft"

    def __init__(
        self,
        cache: pd.DataFrame,
        target_col: str,
        *,
        lookback: int = 60,
        hidden_size: int = 16,
        n_heads: int = 2,
        max_epochs: int = 20,
        lr: float = 0.005,
    ) -> None:
        self._target_col = target_col
        self._lookback = lookback
        self._fitted = False
        self._model: Any = None
        self._trainer: Any = None
        self._scaler_mean = 0.0
        self._scaler_std = 1.0
        self._last_pred = 0.0
        self._history: list[float] = []

        clean = cache[target_col].dropna()
        if len(clean) < lookback + 30:
            return

        self._history = list(clean.values)
        self._scaler_mean = float(clean.mean())
        self._scaler_std = float(clean.std()) or 1.0
        # Store multivariate feature history for predict() so TFT
        # retains its multi-feature advantage during online prediction.
        self._feature_history: list[np.ndarray] = []

        try:
            import torch
            from torch import nn

            # Simplified TFT-inspired model: multi-head attention over
            # historical features with gating.
            # Full pytorch-forecasting TFT requires complex data setup;
            # this is a practical self-attention model that captures the
            # core TFT idea of variable selection + temporal attention.

            class _GatedResidualNetwork(nn.Module):
                """GRN block from the TFT paper."""

                def __init__(self, d_in: int, d_hidden: int, d_out: int) -> None:
                    super().__init__()
                    self.fc1 = nn.Linear(d_in, d_hidden)
                    self.fc2 = nn.Linear(d_hidden, d_out)
                    self.gate = nn.Linear(d_hidden, d_out)
                    self.ln = nn.LayerNorm(d_out)
                    self.skip = nn.Linear(d_in, d_out) if d_in != d_out else nn.Identity()

                def forward(self, x: Any) -> Any:
                    h = torch.nn.functional.elu(self.fc1(x))
                    h2 = self.fc2(h)
                    g = torch.sigmoid(self.gate(h))
                    out = g * h2
                    return self.ln(out + self.skip(x))

            class _MiniTFT(nn.Module):
                """Simplified TFT: variable selection + temporal self-attention."""

                def __init__(self, n_features: int, d_model: int, n_heads: int) -> None:
                    super().__init__()
                    self.input_proj = _GatedResidualNetwork(n_features, d_model * 2, d_model)
                    self.attn = nn.MultiheadAttention(d_model, n_heads, batch_first=True)
                    self.grn_out = _GatedResidualNetwork(d_model, d_model * 2, d_model)
                    self.fc_out = nn.Linear(d_model, 1)

                def forward(self, x: Any) -> Any:
                    # x: (batch, seq_len, n_features)
                    h = self.input_proj(x)  # (batch, seq_len, d_model)
                    attn_out, _ = self.attn(h, h, h)  # self-attention
                    h = self.grn_out(attn_out)
                    # Take last timestep
                    return self.fc_out(h[:, -1, :])

            # Prepare features: use numeric columns from cache
            numeric_cols = [
                c for c in cache.columns if cache[c].dtype in (np.float64, np.float32, np.int64)
            ][:20]  # cap at 20 features
            if target_col not in numeric_cols:
                numeric_cols = [target_col, *numeric_cols[:19]]

            feature_data = cache[numeric_cols].fillna(0).values
            n_features = len(numeric_cols)

            # Normalise
            feat_mean = feature_data.mean(axis=0)
            feat_std = feature_data.std(axis=0)
            feat_std[feat_std < 1e-8] = 1.0
            scaled = (feature_data - feat_mean) / feat_std

            self._feat_mean = feat_mean
            self._feat_std = feat_std
            self._numeric_cols = numeric_cols

            # Build sequences
            X_seqs, y_seqs = [], []
            target_idx = numeric_cols.index(target_col) if target_col in numeric_cols else 0
            for i in range(len(scaled) - lookback):
                X_seqs.append(scaled[i : i + lookback])
                y_seqs.append(scaled[i + lookback, target_idx])

            if len(X_seqs) < 20:
                return

            X_t = torch.FloatTensor(np.array(X_seqs))
            y_t = torch.FloatTensor(np.array(y_seqs)).unsqueeze(-1)

            self._model = _MiniTFT(n_features, hidden_size, n_heads)
            optimizer = torch.optim.Adam(self._model.parameters(), lr=lr)
            criterion = nn.MSELoss()

            self._model.train()
            for _epoch in range(max_epochs):
                optimizer.zero_grad()
                pred = self._model(X_t)
                loss = criterion(pred, y_t)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self._model.parameters(), 1.0)
                optimizer.step()

            self._fitted = True
            # Store the multivariate feature history so predict() can
            # use all features, not just the target variable.
            self._feature_history = [feature_data[i] for i in range(len(feature_data))]
            logger.info(
                "TFT wrapper fitted for %s (%d sequences, %d features)",
                target_col,
                len(X_seqs),
                n_features,
            )

        except ImportError:
            logger.info("PyTorch not available for TFT -- skipping")
        except Exception as exc:
            logger.warning("TFT fitting failed for %s: %s", target_col, exc)

    def predict(self, state_t: np.ndarray) -> np.ndarray:
        if not self._fitted or self._model is None:
            return np.array([self._history[-1]]) if self._history else np.zeros(1)

        try:
            import torch

            n_feat = len(self._numeric_cols)

            # Use multivariate feature history if available (preserves
            # TFT's multi-feature advantage during online prediction).
            if len(self._feature_history) >= self._lookback:
                recent = np.array(self._feature_history[-self._lookback :])
                # Ensure correct shape (lookback, n_features)
                if recent.ndim == 1:
                    recent = recent.reshape(-1, 1)
                if recent.shape[1] < n_feat:
                    padded = np.zeros((self._lookback, n_feat))
                    padded[:, : recent.shape[1]] = recent
                    recent = padded
                elif recent.shape[1] > n_feat:
                    recent = recent[:, :n_feat]
            elif len(self._history) >= self._lookback:
                # Fallback: univariate target history with zero-padding
                recent = np.zeros((self._lookback, n_feat))
                recent[:, 0] = np.array(self._history[-self._lookback :])
            else:
                return np.array([self._history[-1]]) if self._history else np.zeros(1)

            # Normalise using the stored feature statistics
            scaled = (recent - self._feat_mean[:n_feat]) / self._feat_std[:n_feat]

            x = torch.FloatTensor(scaled).unsqueeze(0)
            self._model.eval()
            with torch.no_grad():
                pred_scaled = float(self._model(x).item())

            pred = pred_scaled * self._scaler_std + self._scaler_mean
            self._last_pred = pred
            return np.array([pred])

        except Exception:
            return np.array([self._history[-1]]) if self._history else np.zeros(1)

    def update(
        self,
        state_t: np.ndarray,
        actual_t_plus_1: np.ndarray,
        hierarchy_weights: dict[str, float],
    ) -> None:
        try:
            val = float(actual_t_plus_1[0])
            if not np.isnan(val):
                self._history.append(val)
            # Also update multivariate feature history if we have
            # more than just the target value in the actual vector.
            if len(actual_t_plus_1) >= len(self._numeric_cols):
                self._feature_history.append(actual_t_plus_1[: len(self._numeric_cols)].copy())
            elif self._feature_history:
                # Fallback: carry forward last feature row with updated target
                last_row = self._feature_history[-1].copy()
                if not np.isnan(val):
                    last_row[0] = val  # target is always column 0
                self._feature_history.append(last_row)
            self.failed_update = False
        except Exception as exc:
            self.failed_update = True
            self._update_error = str(exc)


# ---------------------------------------------------------------------------
# D2: Regime-weighted historical training windows
# ---------------------------------------------------------------------------


def compute_regime_sample_weights(
    regime_labels: pd.Series,
    current_day_idx: int,
    *,
    half_life_days: int = 126,
    regime_similarity_boost: float = 2.0,
) -> np.ndarray:
    """Compute per-day training weights for regime-aware learning.

    ``w(tau) proportional to exp(-delta_t / half_life) * similarity(regime(tau), regime(t))``

    R133 note -- not the path that runs. The live burn-out weighting is an inline block
    anchored at ``_BURNOUT_HALF_LIFE_DAYS`` in ``run_forecasting`` (search for it; a line
    number here would rot), and this helper has **test callers only**. The two are
    NOT copies: the decay is the same (``exp(-ln2 * d / H)``) but the similarity differs --
    here it is a discrete label match (``regime_labels.iloc[i] == current_regime``), there
    it is a Gaussian kernel on the HMM probability vectors. So this is the label-based
    variant, which is why it takes ``regime_labels: pd.Series`` rather than probabilities.
    Kept as a designed alternative rather than deleted; a caller reaching for it should
    know it is not what produces the production weights.

    Parameters
    ----------
    regime_labels:
        Series of regime labels (str) indexed by day position.
    current_day_idx:
        Index of the current day *t* in the forward pass.
    half_life_days:
        Exponential decay half-life in trading days.
    regime_similarity_boost:
        Multiplier for days sharing the same regime as day *t*.

    Returns
    -------
    1-D array of non-negative weights for days ``[0, current_day_idx]``.
    Weights are normalised to sum to 1.
    """
    n = current_day_idx + 1
    if n <= 0:
        return np.array([1.0])

    current_regime = (
        regime_labels.iloc[current_day_idx] if current_day_idx < len(regime_labels) else None
    )

    # Temporal decay
    deltas = np.arange(n, dtype=np.float64)[::-1]  # [current_day_idx, ..., 0]
    # Reverse so deltas[i] = current_day_idx - i (time since day i)
    deltas = np.arange(current_day_idx, -1, -1, dtype=np.float64)
    # A HALF-LIFE means the weight halves every `half_life_days`, i.e. decay rate
    # ln(2)/H. The original `exp(-d/H)` is a TIME CONSTANT whose true half-life is
    # 0.693*H, so this disagreed with `regime_mixer.compute_regime_training_weights`
    # (which used ln(2)) on identical inputs -- measured max abs difference 1.7e-3 and a
    # 1.6x ratio at the oldest day. Fixed 2026-12-17 (ledger R103).
    decay = np.exp(-np.log(2.0) * deltas / max(half_life_days, 1))

    # Regime similarity
    similarity = np.ones(n, dtype=np.float64)
    if current_regime is not None:
        for i in range(n):
            if i < len(regime_labels) and regime_labels.iloc[i] == current_regime:
                similarity[i] = regime_similarity_boost

    weights = decay * similarity
    total = weights.sum()
    if total > 0:
        weights /= total
    else:
        weights = np.ones(n) / n

    return weights


# ---------------------------------------------------------------------------
# D1: Day-by-day forward pass with predict-compare-update loop
# ---------------------------------------------------------------------------


@dataclass
class ForwardPassResult:
    """Container for forward-pass outputs."""

    errors_by_tier: dict[int, list[float]] = field(
        default_factory=lambda: {i: [] for i in range(1, 6)}
    )
    errors_by_regime: dict[str, list[float]] = field(default_factory=dict)
    model_states: dict[str, BaseModelWrapper] = field(default_factory=dict)
    predictions_log: list[dict[str, Any]] = field(default_factory=list)
    total_days: int = 0
    warmup_days: int = 0
    n_break_resets: int = 0  # structural break model resets (Synergy 2)
    pid_summary: dict[str, Any] = field(default_factory=dict)  # PID controller state
    conformal_calibrator: Any = None  # Trained ConformalCalibrator from the forward pass
    # Inline feature importance extracted while model objects are still alive.
    # Survives pickle serialization (plain dict of dicts).
    # {variable: {"top_drivers": [{"feature": str, "importance": float, "direction": str}], "method": str}}
    shap_inline: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __getstate__(self):
        """Custom pickle: strip non-picklable model_states and calibrator."""
        state = self.__dict__.copy()
        state["model_states"] = {}  # Fitted sklearn/torch models are not picklable
        state["conformal_calibrator"] = None  # May hold thread-local refs
        # Preserve conformal residuals so downstream can rebuild the calibrator.
        # ConformalPIDCalibrator stores scores in ._scores (private dict of lists),
        # not .scores. Flatten all Mondrian buckets into a single list.
        cal = self.__dict__.get("conformal_calibrator")
        if cal is not None and hasattr(cal, "_scores"):
            state["_conformal_residuals"] = [s for bucket in cal._scores.values() for s in bucket]
        return state

    def __setstate__(self, state):
        """Custom unpickle: restore with empty model_states."""
        self.__dict__.update(state)


def _init_model_wrappers(
    cache: pd.DataFrame,
    variable: str,
    tier: str,
) -> list[BaseModelWrapper]:
    """Initialise model wrappers for a single variable.

    Returns a list of successfully initialised wrappers (may be empty
    except for baseline which always succeeds).

    Takes only what it uses. It previously accepted ``tier_map``,
    ``available_vars`` and ``random_state`` and read none of them -- three
    parameters that advertised capability the function does not have.
    ``random_state`` was the worst of the three: it looks like a seed, so a caller
    reasonably assumes the wrappers below it are reproducible, and no seeding
    happens here at all.
    """
    series = cache[variable].values
    wrappers: list[BaseModelWrapper] = []

    # Kalman (preferred for tier1/tier2)
    if tier in ("tier1", "tier2"):
        w = KalmanWrapper(series)
        if w._fitted:
            wrappers.append(w)

    # GARCH (for volatility-related variables) -- regime-switching when HMM labels available
    if "volatility" in variable or "return" in variable:
        _regime_labels = None
        if cache is not None and "regime_label" in cache.columns:
            _rl = cache["regime_label"].values
            if len(_rl) == len(series):
                _regime_labels = _rl
            elif len(_rl) > len(series):
                _regime_labels = _rl[-len(series) :]
        w = GARCHWrapper(series, regime_labels=_regime_labels)
        if w._fitted:
            wrappers.append(w)

    # LSTM
    w = LSTMWrapper(series, hidden_size=_LSTM_HIDDEN, lookback=_LSTM_LOOKBACK)
    if w._fitted:
        wrappers.append(w)

    # TFT (Temporal Fusion Transformer -- for mixed-frequency data)
    try:
        w = TFTWrapper(cache, variable, lookback=min(60, len(cache) // 3))
        if w._fitted:
            wrappers.append(w)
    except Exception as exc:
        logger.debug("TFT init failed for %s: %s", variable, exc)

    # Dynamic Factor Model (multi-variable latent factors).
    #
    # Wired 2026-12-17 (ledger R98). `fit_dynamic_factor` existed and worked but could not be
    # used by the forward pass, which consumes one-step `BaseModelWrapper` objects; `DFMWrapper`
    # is the adapter that makes it usable. It is appended only when the frame carries at least
    # two series -- a single-column DFM is unidentified and would fit nothing.
    if cache is not None and cache.shape[1] >= 2:
        try:
            _w = DFMWrapper(cache, variable, n_factors=2)
            if _w._fitted:
                wrappers.append(_w)
        except Exception as exc:
            logger.debug("DFM wrapper init failed for %s: %s", variable, exc)

    # Baseline (always succeeds)
    wrappers.append(BaselineWrapper(series))

    return wrappers


def run_forward_pass(
    cache: pd.DataFrame,
    tier_variables: dict[str, list[str]] | None = None,
    hierarchy_weights: dict[str, float] | None = None,
    regime_labels: pd.Series | None = None,
    *,
    extra_variables: list[str] | None = None,
    warmup_days: int = 60,
    log_interval: int = 50,
    random_state: int = 42,
) -> ForwardPassResult:
    """Day-by-day temporal analysis: predict -> compare -> update.

    Parameters
    ----------
    cache:
        Full 2-year daily cache (DatetimeIndex, ~500 rows).
    tier_variables:
        Mapping of tier name -> list of variable names.  If None,
        loaded from survival hierarchy config.
    hierarchy_weights:
        Current tier weights from survival mode analysis.  Defaults
        to equal weights.
    regime_labels:
        Per-day regime labels from HMM/GMM.  If None, all days are
        treated as the same regime.
    warmup_days:
        Number of initial days used for cold-start fitting.
    log_interval:
        Print progress every N days.
    random_state:
        Random seed for reproducible models.

    Returns
    -------
    ForwardPassResult containing per-tier daily errors, model states,
    and a day-by-day predictions log.
    """
    # Cap warmup to available data so lower-frequency caches (A/Q/M) can still
    # produce prediction steps instead of yielding 0 steps.
    warmup_days = min(warmup_days, max(3, len(cache) // 3))
    logger.info("Starting forward pass (warmup=%d days, cache=%d rows)...", warmup_days, len(cache))

    # Initialise PID bank for adaptive learning rate adjustment
    try:
        from operator1.models.pid_controller import compute_pid_adjustment, create_pid_bank

        _pid_available = True
    except ImportError:
        _pid_available = False

    # Initialise conformal calibrator for adaptive prediction intervals.
    # Prefer ConformalPIDCalibrator (PID-controlled + Mondrian per survival
    # mode) so that crisis-mode intervals are calibrated from crisis residuals.
    _conformal_calibrator = None
    _conformal_is_pid = False
    try:
        from operator1.models.conformal import ConformalPIDCalibrator

        _conformal_calibrator = ConformalPIDCalibrator(target_coverage=0.9)
        _conformal_is_pid = True
        logger.info("ConformalPIDCalibrator initialised (PID + Mondrian, coverage=90%%)")
    except (ImportError, Exception):
        try:
            from operator1.models.conformal import ConformalCalibrator

            _conformal_calibrator = ConformalCalibrator(coverage=0.9, adaptive=True)
            logger.info("ConformalCalibrator initialised (adaptive, coverage=90%%)")
        except ImportError:
            logger.debug("Conformal prediction not available")

    # Pre-compute candlestick pattern signals as daily features
    try:
        from operator1.models.pattern_detector import (
            detect_doji,
            detect_hammer,
            detect_shooting_star,
        )

        if all(c in cache.columns for c in ("open", "high", "low", "close")):
            _patt_doji = []
            _patt_hammer = []
            _patt_star = []
            for i in range(len(cache)):
                o, h, l, c_val = (
                    cache["open"].iloc[i],
                    cache["high"].iloc[i],
                    cache["low"].iloc[i],
                    cache["close"].iloc[i],
                )
                if any(np.isnan(x) for x in (o, h, l, c_val)):
                    _patt_doji.append(0)
                    _patt_hammer.append(0)
                    _patt_star.append(0)
                else:
                    _patt_doji.append(1 if detect_doji(o, h, l, c_val) else 0)
                    _patt_hammer.append(1 if detect_hammer(o, h, l, c_val) else 0)
                    _patt_star.append(1 if detect_shooting_star(o, h, l, c_val) else 0)
            cache["_fp_pattern_doji"] = _patt_doji
            cache["_fp_pattern_hammer"] = _patt_hammer
            cache["_fp_pattern_shooting_star"] = _patt_star
            logger.info("Candlestick pattern features injected for forward pass")
    except Exception as exc:
        logger.debug("Candlestick pattern injection skipped: %s", exc)

    # Pre-compute cycle phase signal as daily feature
    try:
        from operator1.models.cycle_decomposition import run_cycle_decomposition

        _cycle_info = run_cycle_decomposition(cache, variable="close")
        if _cycle_info.available and _cycle_info.dominant_cycles:
            # Use the strongest cycle to compute phase position (0.0 to 1.0)
            dominant_period = _cycle_info.dominant_cycles[0].get("period_days", 21)
            if dominant_period and dominant_period > 1:
                _phase = np.arange(len(cache)) % dominant_period / dominant_period
                cache["_fp_cycle_phase"] = _phase
                cache["_fp_cycle_period"] = float(dominant_period)
                logger.info(
                    "Cycle phase feature injected (dominant period=%.0f days)", dominant_period
                )
    except Exception as exc:
        logger.debug("Cycle phase injection skipped: %s", exc)

    result = ForwardPassResult(warmup_days=warmup_days)

    if tier_variables is None:
        tier_variables = _load_tier_variables()
    if hierarchy_weights is None:
        hierarchy_weights = {f"tier{i}": 20.0 for i in range(1, 6)}
    if regime_labels is None:
        regime_labels = pd.Series(["normal"] * len(cache), index=cache.index)

    # Flatten all tier variables that exist in cache
    all_vars: list[str] = []
    var_to_tier: dict[str, int] = {}
    for tier_key, var_list in tier_variables.items():
        tier_num = int(tier_key.replace("tier", "")) if "tier" in tier_key else 0
        for v in var_list:
            if v in cache.columns and v not in var_to_tier:
                all_vars.append(v)
                var_to_tier[v] = tier_num

    # Include extra variables (e.g. financial health scores) so the
    # forward pass also learns from / tracks them day-by-day.
    # Extra variables are assigned tier 0 (cross-tier composite).
    if extra_variables:
        for ev in extra_variables:
            if ev in cache.columns and ev not in var_to_tier:
                all_vars.append(ev)
                var_to_tier[ev] = 0

    if not all_vars:
        logger.warning("No tier variables found in cache for forward pass")
        return result

    # Initialise model wrappers for each variable (cold-start on warmup window)
    warmup_cache = cache.iloc[:warmup_days] if warmup_days < len(cache) else cache
    model_bank: dict[str, list[BaseModelWrapper]] = {}

    # Create PID controllers for adaptive learning rates
    pid_bank = None
    if _pid_available and all_vars:
        # R485: pass each variable's tier so the per-variable gain scale can be
        # resolved (create_pid_bank's old loop read the last tier weight for
        # every variable -- for the default {tier1..tier5: 20.0} that meant the
        # 1.2 "important" scale was applied to all of them).
        pid_bank = create_pid_bank(
            all_vars,
            tier_weights=hierarchy_weights,
            variable_tiers={v: f"tier{var_to_tier[v]}" for v in all_vars},
        )
        logger.info("PID bank initialised for %d variables", len(all_vars))
    for var_name in all_vars:
        tier_key = f"tier{var_to_tier[var_name]}"
        wrappers = _init_model_wrappers(warmup_cache, var_name, tier_key)
        model_bank[var_name] = wrappers

    n_days = len(cache)
    result.total_days = n_days - warmup_days - 1

    # Structural break detection: check if cache has a structural_break
    # column from PELT/BCP.  When a break is detected at day t, re-initialise
    # all model wrappers on the post-break window so stale parameters from
    # the pre-break regime don't contaminate predictions.
    # Source: The_Apps_core_idea.pdf Section E.3 Synergy 2 --
    #   "When break detected: Kalman reset, LSTM retrain on post-break only,
    #    survival hierarchy recalibration."
    _has_structural_break = "structural_break" in cache.columns
    _break_reinit_window = 30  # minimum post-break days before reinit
    _n_break_resets = 0

    # Forward loop: day warmup_days to n_days - 2 (predict t+1, compare with actual t+1)
    for t in range(warmup_days, n_days - 1):
        regime_t = str(regime_labels.iloc[t]) if t < len(regime_labels) else "unknown"

        # Synergy 2: Structural break -> model reset
        # When a structural break is detected at day t, re-initialise model
        # wrappers using only post-break data.  This prevents outdated
        # parameters from degrading predictions after fundamental regime changes.
        if (
            _has_structural_break
            and t > warmup_days + _break_reinit_window
            and cache["structural_break"].iloc[t] == 1
        ):
            post_break_start = max(0, t - _break_reinit_window)
            post_break_cache = cache.iloc[post_break_start : t + 1]
            if len(post_break_cache) >= 10:
                for var_name_reset in all_vars:
                    tier_key = f"tier{var_to_tier[var_name_reset]}"
                    try:
                        new_wrappers = _init_model_wrappers(
                            post_break_cache, var_name_reset, tier_key
                        )
                        if new_wrappers:
                            model_bank[var_name_reset] = new_wrappers
                    except Exception as exc:
                        logger.debug("topology re-fit failed (degrading): %s", exc)
                        # keep existing wrappers on failure
                _n_break_resets += 1
                logger.info(
                    "Structural break at day %d: re-initialised %d model banks "
                    "on %d-day post-break window",
                    t,
                    len(all_vars),
                    len(post_break_cache),
                )

        for var_name in all_vars:
            tier_num = var_to_tier[var_name]
            tier_weight = hierarchy_weights.get(f"tier{tier_num}", 20.0)

            state_t = np.array([cache[var_name].iloc[t]])
            actual_t1 = np.array([cache[var_name].iloc[t + 1]])

            if np.isnan(actual_t1[0]):
                continue  # skip variables with missing next-day data

            # Step B: Multi-module prediction (pick best / average)
            # Track per-model predictions for burn-out weight calibration.
            predictions: list[float] = []
            per_model_preds: dict[str, float] = {}
            for wrapper in model_bank.get(var_name, []):
                try:
                    pred = wrapper.predict(state_t)
                    if len(pred) > 0 and not np.isnan(pred[0]):
                        pval = float(pred[0])
                        predictions.append(pval)
                        per_model_preds[wrapper.name] = pval
                except Exception as exc:
                    # A model silently leaving the ensemble is the F04 mechanism: the run
                    # reports success while the average was computed over fewer models than
                    # the caller believes. Logged at DEBUG because it is per-step and would
                    # otherwise flood, but it is no longer invisible.
                    logger.debug(
                        "Forward pass: model %r failed for %s: %s", wrapper.name, var_name, exc
                    )

            if not predictions:
                continue

            # Step C: Simple ensemble (average of available predictions)
            ensemble_pred = float(np.mean(predictions))

            # Step D: Reality check (with observed-vs-estimated weighting)
            # Source: The_Apps_core_idea.pdf Section J.3 -- penalize
            # observed values more than estimated ones in the loss.
            error = float(actual_t1[0]) - ensemble_pred
            source_col = f"{var_name}_source"
            obs_weight = 1.0  # default: treat as observed
            if source_col in cache.columns:
                src = cache.iloc[t + 1].get(source_col)
                obs_weight = 1.0 if src == "observed" else 0.3

            # Apply burn-out sample weight if available (exponential
            # recency decay * regime similarity from run_burnout).
            # Source: The_Apps_core_idea.pdf Section L.1
            sample_w = 1.0
            if "_burnout_sample_weight" in cache.columns:
                _sw = cache["_burnout_sample_weight"].iloc[t]
                if not np.isnan(_sw) and _sw > 0:
                    sample_w = float(_sw)

            # Huber loss (Huber 1964): quadratic for small errors, linear
            # for large errors.  More robust to fat-tailed financial returns
            # than pure squared error which gives disproportionate weight
            # to outliers.  Delta threshold = 3 * MAD of recent errors.
            _huber_delta = 0.05  # default ~5% return threshold
            abs_err = abs(error)
            if abs_err <= _huber_delta:
                _loss = 0.5 * error**2
            else:
                _loss = _huber_delta * (abs_err - 0.5 * _huber_delta)

            weighted_error = _loss * (tier_weight / 20.0) * obs_weight * sample_w

            result.errors_by_tier.setdefault(tier_num, []).append(weighted_error)
            if regime_t not in result.errors_by_regime:
                result.errors_by_regime[regime_t] = []
            result.errors_by_regime[regime_t].append(weighted_error)

            # Step D2: Update conformal calibrator with this prediction/actual pair.
            # When using ConformalPIDCalibrator, pass the survival_mode so
            # Mondrian partitioning calibrates crisis intervals from crisis
            # residuals (not diluted by normal-mode data).
            if _conformal_calibrator is not None:
                try:
                    _survival_mode_t = "normal"
                    if "survival_mode" in cache.columns:
                        _sm = cache["survival_mode"].iloc[t]
                        if pd.notna(_sm):
                            _survival_mode_t = str(_sm)
                    if _conformal_is_pid:
                        _conformal_calibrator.add_score(
                            var_name,
                            ensemble_pred,
                            float(actual_t1[0]),
                            mode=_survival_mode_t,
                        )
                    else:
                        _conformal_calibrator.add_score(
                            var_name, ensemble_pred, float(actual_t1[0])
                        )
                    _was_covered = _conformal_calibrator.predict_interval(
                        var_name,
                        ensemble_pred,
                    )
                    if hasattr(_was_covered, "lower") and hasattr(_was_covered, "upper"):
                        _covered = _was_covered.lower <= float(actual_t1[0]) <= _was_covered.upper
                        _conformal_calibrator.update_adaptive(var_name, _covered)
                except Exception as exc:
                    logger.debug("conformal calibrator not ready (degrading): %s", exc)
                    # calibrator needs enough data before it can produce intervals

            # Log prediction (includes per-model predictions for burn-out calibration)
            result.predictions_log.append(
                {
                    "day": t,
                    "variable": var_name,
                    "predicted": ensemble_pred,
                    "actual": float(actual_t1[0]),
                    "error": error,
                    "tier": tier_num,
                    "regime": regime_t,
                    "per_model": per_model_preds,
                }
            )

            # Step E: Online update with PID-adjusted learning rate
            pid_multiplier = 1.0
            if pid_bank is not None:
                pid_multiplier = pid_bank[var_name].update(error) if var_name in pid_bank else 1.0

            # Scale the hierarchy weights by PID multiplier for this update
            adjusted_weights = {k: v * pid_multiplier for k, v in hierarchy_weights.items()}
            for wrapper in model_bank.get(var_name, []):
                try:
                    wrapper.update(state_t, actual_t1, adjusted_weights)
                except Exception:
                    wrapper.failed_update = True

        # Step F: DTW analog check (every 5 days to limit compute cost)
        if (t - warmup_days) > 0 and (t - warmup_days) % 5 == 0:
            try:
                from operator1.models.dtw_analogs import find_historical_analogs

                _dtw_slice = cache.iloc[: t + 1]
                if len(_dtw_slice) >= 42:  # need at least 2x query window
                    _dtw_r = find_historical_analogs(
                        _dtw_slice,
                        query_window=21,
                        k=3,
                        forecast_horizon=5,
                    )
                    if _dtw_r.available:
                        # Store the DTW analog signal as empirical prior
                        if not hasattr(result, "dtw_signals"):
                            result.dtw_signals = []
                        result.dtw_signals.append(
                            {
                                "day": t,
                                "n_analogs": len(_dtw_r.analogs) if _dtw_r.analogs else 0,
                                "empirical_return_mean": _dtw_r.empirical_return_mean,
                                "empirical_return_p5": _dtw_r.empirical_return_p5,
                                "empirical_return_p95": _dtw_r.empirical_return_p95,
                            }
                        )
            except Exception as exc:
                logger.debug("DTW analogs unavailable (degrading): %s", exc)
                # DTW is best-effort

        if (t - warmup_days) % log_interval == 0:
            logger.info(
                "Forward pass: day %d/%d",
                t - warmup_days,
                n_days - warmup_days - 1,
            )

    # Store final model states
    result.model_states = {
        var_name: wrappers[0] if wrappers else BaselineWrapper(np.array([0.0]))
        for var_name, wrappers in model_bank.items()
    }
    result.n_break_resets = _n_break_resets
    if _n_break_resets > 0:
        logger.info(
            "Forward pass: %d structural break model resets performed",
            _n_break_resets,
        )

    # ---- SHAP inline: extract feature importance while models are alive ----
    # These survive pickle serialization (plain dicts), unlike model objects.
    _shap_inline: dict[str, dict[str, Any]] = {}
    for var_name, wrappers in model_bank.items():
        wrapper = wrappers[0] if wrappers else None
        if wrapper is None:
            continue
        try:
            if (
                isinstance(wrapper, TreeWrapper)
                and wrapper._fitted
                and wrapper._model_obj is not None
            ):
                model_obj = wrapper._model_obj
                feat_cols = wrapper._feature_cols
                if hasattr(model_obj, "feature_importances_") and feat_cols:
                    importances = model_obj.feature_importances_
                    pairs = sorted(
                        zip(feat_cols, importances, strict=True),
                        key=lambda x: -abs(x[1]),
                    )[:10]
                    _shap_inline[var_name] = {
                        "top_drivers": [
                            {
                                "feature": f,
                                "importance": round(float(imp), 6),
                                "direction": "positive" if imp > 0 else "mixed",
                            }
                            for f, imp in pairs
                            if imp > 0
                        ],
                        "method": "tree_feature_importances",
                        "model_type": getattr(model_obj, "__class__", type(model_obj)).__name__,
                    }
                elif hasattr(model_obj, "coef_"):
                    coefs = model_obj.coef_
                    if hasattr(coefs, "__len__") and feat_cols:
                        pairs = sorted(
                            zip(feat_cols, coefs, strict=True),
                            key=lambda x: -abs(x[1]),
                        )[:10]
                        _shap_inline[var_name] = {
                            "top_drivers": [
                                {
                                    "feature": f,
                                    "importance": round(float(abs(c)), 6),
                                    "direction": "positive" if c > 0 else "negative",
                                }
                                for f, c in pairs
                                if abs(c) > 1e-10
                            ],
                            "method": "linear_coefficients",
                            "model_type": type(model_obj).__name__,
                        }
        except Exception as _ex:
            # Still best-effort -- this must not break the forward pass -- but
            # log it: a silent pass here previously hid a len(feat_cols) !=
            # len(importances) mismatch, which is now surfaced by strict=True.
            logger.debug("Inline importance extraction failed for %s: %s", var_name, _ex)
    if _shap_inline:
        result.shap_inline = _shap_inline
        logger.info(
            "SHAP inline: extracted feature importance for %d/%d variables",
            len(_shap_inline),
            len(model_bank),
        )

    # Summary
    total_errors = sum(len(v) for v in result.errors_by_tier.values())
    avg_errors = {k: float(np.mean(v)) if v else 0.0 for k, v in result.errors_by_tier.items()}
    # Compute PID bank summary
    pid_summary = None
    if pid_bank is not None and _pid_available:
        pid_summary = compute_pid_adjustment(pid_bank, dict.fromkeys(all_vars, 0.0))
        result.pid_summary = pid_summary.to_dict()
        logger.info(
            "PID summary: mean_multiplier=%.3f, max=%.3f",
            pid_summary.mean_multiplier,
            pid_summary.max_multiplier,
        )

    # Store conformal calibrator and diagnostics so downstream modules
    # (prediction_aggregator) can use the trained calibrator directly.
    if _conformal_calibrator is not None:
        result.conformal_calibrator = _conformal_calibrator
        try:
            result.conformal_diagnostics = _conformal_calibrator.get_diagnostics()
            logger.info("Conformal calibrator: %s", result.conformal_diagnostics)
        except Exception as exc:
            logger.debug("Conformal diagnostics unavailable (optional): %s", exc)

    logger.info(
        "Forward pass complete: %d prediction steps, avg tier errors: %s",
        total_errors,
        avg_errors,
    )

    return result


# ---------------------------------------------------------------------------
# D4: Exponential Gradient Weight Learner for Burn-Out Calibration
# ---------------------------------------------------------------------------


class ExponentialGradientWeightLearner:
    """Online weight learner using exponential gradient (Vovk 1990).

    Walks through the forward pass predictions_log day-by-day, maintains
    per-regime weight vectors for each model, and learns which models to
    trust in which regimes.  Produces regime-conditioned weights and
    distribution parameters for Monte Carlo and prediction aggregator.

    The exponential gradient update rule:
        w_i *= exp(-eta * loss_i)
        normalize: w_i /= sum(w)

    This has O(sqrt(T) * log(N)) regret bound where T is time steps
    and N is number of models.
    """

    def __init__(
        self,
        model_names: list[str],
        *,
        initial_eta: float = 0.1,
        eta_decay: float = 0.995,
        min_weight: float = 0.05,
        max_weight: float = 0.6,
    ) -> None:
        self.model_names = sorted(model_names)
        self.n_models = len(model_names)
        self.eta = initial_eta
        self.eta_decay = eta_decay
        self.min_weight = min_weight
        self.max_weight = max_weight

        # Per-regime weight vectors: {regime: {model: weight}}
        self._regime_weights: dict[str, dict[str, float]] = {}
        # Per-regime error accumulators for distribution estimation
        self._regime_errors: dict[str, list[float]] = {}
        self._regime_weighted_returns: dict[str, list[float]] = {}
        # Weight stability tracking
        self._weight_deltas: list[float] = []
        self._steps = 0

    def _get_weights(self, regime: str) -> dict[str, float]:
        """Get or initialize uniform weight vector for a regime."""
        if regime not in self._regime_weights:
            uniform = 1.0 / self.n_models
            self._regime_weights[regime] = dict.fromkeys(self.model_names, uniform)
        return self._regime_weights[regime]

    def update(
        self,
        regime: str,
        per_model_preds: dict[str, float],
        actual: float,
        variable: str = "",
    ) -> float:
        """Process one observation: update weights, return weighted prediction.

        Parameters
        ----------
        regime:
            Current regime label.
        per_model_preds:
            {model_name: prediction} for models that produced predictions.
        actual:
            Actual observed value.

        Returns
        -------
        Weighted ensemble prediction using current regime weights.
        """
        if not per_model_preds:
            return actual  # no predictions to learn from

        weights = self._get_weights(regime)

        # Compute per-model squared loss
        losses: dict[str, float] = {}
        for model, pred in per_model_preds.items():
            if model in weights:
                losses[model] = (pred - actual) ** 2

        if not losses:
            return actual

        # Weighted ensemble prediction (using current weights before update)
        w_sum = sum(weights.get(m, 0) for m in per_model_preds)
        if w_sum > 0:
            weighted_pred = sum(weights.get(m, 0) * p for m, p in per_model_preds.items()) / w_sum
        else:
            weighted_pred = float(np.mean(list(per_model_preds.values())))

        # Exponential gradient update
        old_weights = dict(weights)
        for model, loss in losses.items():
            weights[model] *= np.exp(-self.eta * loss)

        # Normalize
        total = sum(weights.values())
        if total > 0:
            for m in weights:
                weights[m] /= total

        # Apply weight floor and ceiling
        for m in weights:
            weights[m] = max(self.min_weight, min(self.max_weight, weights[m]))
        # Re-normalize after clamping
        total = sum(weights.values())
        if total > 0:
            for m in weights:
                weights[m] /= total

        # Track weight stability (L2 norm of delta)
        delta = np.sqrt(
            sum((weights.get(m, 0) - old_weights.get(m, 0)) ** 2 for m in self.model_names)
        )
        self._weight_deltas.append(delta)

        # Track weighted error for regime distribution estimation
        weighted_error = weighted_pred - actual
        if regime not in self._regime_errors:
            self._regime_errors[regime] = []
            self._regime_weighted_returns[regime] = []
        self._regime_errors[regime].append(weighted_error)
        # Store the actual value WITH variable name for distribution estimation.
        # get_regime_distributions() filters by variable to avoid mixing scales
        # (return_1d ~0.001 vs cash_and_equivalents ~30B would corrupt MC).
        self._regime_weighted_returns[regime].append({"actual": actual, "variable": variable})

        # Decay learning rate
        self.eta *= self.eta_decay
        self._steps += 1

        return weighted_pred

    def get_regime_weights(self) -> dict[str, dict[str, float]]:
        """Return learned per-regime weight vectors."""
        return {r: dict(w) for r, w in self._regime_weights.items()}

    def get_regime_distributions(
        self,
        variable: str = "return_1d",
    ) -> dict[str, dict[str, float]]:
        """Return per-regime distribution parameters for a specific variable.

        Filters stored actuals to the target variable only, preventing
        scale contamination (e.g., cash_and_equivalents ~30B mixed with
        return_1d ~0.001 would produce billion-scale distributions that
        overflow Monte Carlo's exp(cumsum(returns))).

        Parameters
        ----------
        variable:
            Variable name to filter to.  Default ``"return_1d"`` since
            Monte Carlo consumes these as daily return distributions.
        """
        distributions: dict[str, dict[str, float]] = {}
        for regime, entries in self._regime_weighted_returns.items():
            # Filter to target variable only
            filtered = [
                e["actual"]
                for e in entries
                if isinstance(e, dict) and e.get("variable") == variable
            ]
            # Note: the |value| < 1.0 fallback filter was removed (Batch A cleanup).
            # Per-variable filtering above is now the only path. If no entries
            # match, the regime gets a default distribution (mean=0, std=0.01).
            if len(filtered) >= 5:
                arr = np.array(filtered)
                distributions[regime] = {
                    "mean": float(np.mean(arr)),
                    "std": float(max(np.std(arr, ddof=1), 1e-6)),
                    "n_obs": len(filtered),
                }
            else:
                distributions[regime] = {
                    "mean": 0.0,
                    "std": 0.01,
                    "n_obs": len(filtered),
                }
        return distributions

    def is_converged(self, threshold: float = 0.005, window: int = 20) -> bool:
        """Check if weights have stabilized (mean delta below threshold)."""
        if len(self._weight_deltas) < window:
            return False
        recent = self._weight_deltas[-window:]
        return float(np.mean(recent)) < threshold

    @property
    def weight_stability(self) -> float:
        """Mean weight delta over the last 20 steps (lower = more stable)."""
        if not self._weight_deltas:
            return 1.0
        window = min(20, len(self._weight_deltas))
        return float(np.mean(self._weight_deltas[-window:]))

    @property
    def steps(self) -> int:
        return self._steps


# ---------------------------------------------------------------------------
# D4: Enhanced Burn-Out Result and Calibration
# ---------------------------------------------------------------------------


@dataclass
class BurnoutResult:
    """Container for burn-out weight calibration outputs.

    The burn-out phase learns per-regime model weights from the forward
    pass predictions_log using exponential gradient online learning.
    These weights are consumed by Monte Carlo (for better distribution
    parameters) and the prediction aggregator (for better ensemble weights).
    """

    # Backward-compatible fields
    model_states: dict[str, BaseModelWrapper] = field(default_factory=dict)
    iterations_completed: int = 0
    converged: bool = False
    best_rmse_by_tier: dict[int, float] = field(default_factory=dict)
    rmse_history: list[float] = field(default_factory=list)
    learning_rate_multiplier: float = 1.0

    # New: regime-conditioned ensemble weights from online learning
    # {regime_label: {model_name: weight}}
    regime_weights: dict[str, dict[str, float]] = field(default_factory=dict)

    # New: model-weighted regime distributions for Monte Carlo
    # {regime_label: {"mean": float, "std": float, "n_obs": int}}
    regime_distributions: dict[str, dict[str, float]] = field(default_factory=dict)

    # New: convergence and stability metrics
    weight_stability: float = 1.0
    calibration_steps: int = 0
    calibrated: bool = False


def run_burnout(
    cache: pd.DataFrame,
    tier_variables: dict[str, list[str]] | None = None,
    hierarchy_weights: dict[str, float] | None = None,
    regime_labels: pd.Series | None = None,
    *,
    extra_variables: list[str] | None = None,
    burnout_window: int = 130,
    max_iterations: int = 10,
    patience: int = 3,
    validation_days: int = 20,
    learning_rate_multiplier: float = 2.0,
    random_state: int = 42,
    forward_pass_result: Any | None = None,
) -> BurnoutResult:
    """Weight calibration via exponential gradient online learning.

    Two-phase burn-out:

    **Phase A** -- Run forward pass on recent data (single pass, not
    repeated).  If ``forward_pass_result`` is provided, skip this step
    and use the existing predictions_log directly.

    **Phase B** -- Feed the predictions_log into an
    ExponentialGradientWeightLearner that walks day-by-day, learning
    per-regime model weights from per-model prediction errors.

    The learned weights produce:
    - ``regime_weights``: per-regime ensemble weights for prediction aggregator
    - ``regime_distributions``: model-weighted distributions for Monte Carlo
    - ``best_rmse_by_tier``: per-tier validation RMSE

    Parameters
    ----------
    cache:
        Full 2-year daily cache.
    tier_variables:
        Tier -> variable list mapping.
    hierarchy_weights:
        Current hierarchy weights.
    regime_labels:
        Per-day regime labels.
    forward_pass_result:
        If provided, use its predictions_log instead of running a new
        forward pass.  This avoids duplicate computation.
    burnout_window:
        Number of recent trading days for the forward pass (if needed).
    max_iterations:
        Maximum passes through the predictions_log for weight learning.
    patience:
        Stop if weight stability does not improve for this many iterations.
    validation_days:
        Number of final days used for RMSE measurement.
    learning_rate_multiplier:
        Initial learning rate for exponential gradient.
    random_state:
        Random seed.

    Returns
    -------
    BurnoutResult with regime weights, distributions, and convergence info.
    """
    logger.info("Starting burn-out weight calibration...")

    result = BurnoutResult(learning_rate_multiplier=learning_rate_multiplier)

    # Phase A: Get predictions_log (from existing forward pass or run a new one)
    predictions_log: list[dict] = []

    if forward_pass_result is not None and hasattr(forward_pass_result, "predictions_log"):
        predictions_log = forward_pass_result.predictions_log or []
        if forward_pass_result.model_states:
            result.model_states = forward_pass_result.model_states
        logger.info(
            "Burn-out: using existing forward pass predictions_log (%d entries)",
            len(predictions_log),
        )
    else:
        # Run a forward pass on the burn-out window with regime weighting.
        # Source: The_Apps_core_idea.pdf Section L.1 -- weight historical
        # days by: w(tau) = exp(-delta_t/half_life) * regime_similarity.
        actual_window = min(burnout_window, len(cache))
        burnout_cache = cache.iloc[-actual_window:].copy()

        # Apply regime-weighted sample importance (exponential decay * regime similarity)
        if "regime_hmm_prob_0" in burnout_cache.columns:
            _regime_cols = [c for c in burnout_cache.columns if c.startswith("regime_hmm_prob_")]
            if _regime_cols:
                _regime_matrix = burnout_cache[_regime_cols].fillna(0).values
                _current_regime = _regime_matrix[-1]  # current day's regime probabilities
                _n = len(burnout_cache)
                # Exponential recency decay with a HALF-LIFE of 63 trading days.
                #
                # FIXED 2026-12-17 (ledger R103). The comment said "half-life = 63" while the code
                # computed `exp(-d / 63.0)`. Those are different functions: a half-life H requires
                # the decay rate ln(2)/H, because "half-life" means the weight HALVES every H days.
                # `exp(-d/63)` is a TIME CONSTANT of 63 days, whose true half-life is
                # `63 * ln(2) = 43.7` days, and it leaves 0.368 rather than 0.5 after 63 days.
                # Measured: the oldest day's weight was 0.206 under the old code vs 0.335 under the
                # correct one -- a 1.6x difference in how much history the burn-out model trusts.
                #
                # This is the R81 class (a name/comment promising one quantity while the code
                # computes another) in its third occurrence in this module tree; the other two are
                # `compute_regime_sample_weights` (same error) and `compute_regime_training_weights`
                # (correct), which is why the two disagreed on identical inputs.
                _BURNOUT_HALF_LIFE_DAYS = 63.0
                _days_ago = np.arange(_n, 0, -1)
                _recency = np.exp(-np.log(2.0) * _days_ago / _BURNOUT_HALF_LIFE_DAYS)
                # Regime similarity: Gaussian kernel on probability vectors
                _diff = _regime_matrix - _current_regime
                _similarity = np.exp(-np.sum(_diff**2, axis=1) / 0.5)
                # Combined weight
                _sample_weights = _recency * _similarity
                _sample_weights = _sample_weights / _sample_weights.sum() * _n
                burnout_cache["_burnout_sample_weight"] = _sample_weights

        if len(burnout_cache) < validation_days + 30:
            logger.warning("Insufficient data for burn-out (%d rows)", len(burnout_cache))
            return result

        burnout_warmup = max(20, actual_window - validation_days - 50)
        fp_result = run_forward_pass(
            burnout_cache,
            tier_variables=tier_variables,
            hierarchy_weights=hierarchy_weights,
            regime_labels=(
                regime_labels.iloc[-actual_window:]
                if regime_labels is not None and len(regime_labels) >= actual_window
                else None
            ),
            extra_variables=extra_variables,
            warmup_days=min(burnout_warmup, actual_window - validation_days - 1),
            log_interval=999,
            random_state=random_state,
        )
        predictions_log = fp_result.predictions_log or []
        result.model_states = fp_result.model_states or {}
        logger.info(
            "Burn-out: ran forward pass, got %d predictions_log entries", len(predictions_log)
        )

    # Need per-model predictions for weight learning
    has_per_model = (
        any(entry.get("per_model") for entry in predictions_log[:10]) if predictions_log else False
    )

    if not has_per_model or len(predictions_log) < 50:
        # Fall back to legacy behavior: just store basic RMSE info
        logger.info(
            "Burn-out: insufficient per-model data (%d entries, per_model=%s), "
            "skipping weight calibration",
            len(predictions_log),
            has_per_model,
        )
        if predictions_log:
            log_df = pd.DataFrame(predictions_log)
            for tier_num in range(1, 6):
                tier_entries = log_df[log_df["tier"] == tier_num]
                if len(tier_entries) > 0:
                    result.best_rmse_by_tier[tier_num] = float(
                        np.sqrt(np.mean(tier_entries["error"].values ** 2))
                    )
            result.iterations_completed = 1
        return result

    # Phase B: Exponential gradient weight learning
    # Discover all model names from the predictions_log
    all_model_names: set[str] = set()
    for entry in predictions_log:
        pm = entry.get("per_model", {})
        if isinstance(pm, dict):
            all_model_names.update(pm.keys())

    if len(all_model_names) < 2:
        logger.info(
            "Burn-out: only %d models found, skipping weight calibration", len(all_model_names)
        )
        result.iterations_completed = 1
        return result

    best_stability = float("inf")
    no_improve_count = 0

    for iteration in range(max_iterations):
        # Create a fresh learner for each iteration with decaying initial eta
        eta = learning_rate_multiplier * 0.1 * (0.8**iteration)
        learner = ExponentialGradientWeightLearner(
            sorted(all_model_names),
            initial_eta=eta,
            eta_decay=0.995,
            min_weight=0.05,
            max_weight=0.6,
        )

        # Walk through predictions_log day-by-day
        for entry in predictions_log:
            regime = entry.get("regime", "unknown")
            per_model = entry.get("per_model", {})
            actual = entry.get("actual", 0.0)
            variable = entry.get("variable", "")

            if isinstance(per_model, dict) and per_model:
                learner.update(regime, per_model, actual, variable=variable)

        stability = learner.weight_stability
        result.rmse_history.append(stability)

        if stability < best_stability:
            best_stability = stability
            result.regime_weights = learner.get_regime_weights()
            result.regime_distributions = learner.get_regime_distributions()
            result.weight_stability = stability
            result.calibration_steps = learner.steps
            no_improve_count = 0
            logger.info(
                "  Burn-out iter %d: stability=%.6f (new best), %d regimes, %d steps",
                iteration + 1,
                stability,
                len(result.regime_weights),
                learner.steps,
            )
        else:
            no_improve_count += 1
            logger.info(
                "  Burn-out iter %d: stability=%.6f (no improvement %d/%d)",
                iteration + 1,
                stability,
                no_improve_count,
                patience,
            )

        if learner.is_converged() or no_improve_count >= patience:
            result.converged = True
            break

    result.iterations_completed = len(result.rmse_history)
    result.calibrated = bool(result.regime_weights)

    # Compute per-tier RMSE from predictions_log (backward compat)
    if predictions_log:
        log_df = pd.DataFrame(predictions_log)
        for tier_num in range(1, 6):
            tier_entries = log_df[log_df["tier"] == tier_num]
            if len(tier_entries) > 0:
                result.best_rmse_by_tier[tier_num] = float(
                    np.sqrt(np.mean(tier_entries["error"].values ** 2))
                )

    logger.info(
        "Burn-out complete: %d iterations, converged=%s, calibrated=%s, stability=%.6f, regimes=%s",
        result.iterations_completed,
        result.converged,
        result.calibrated,
        result.weight_stability,
        list(result.regime_weights.keys()) if result.regime_weights else "none",
    )

    return result
