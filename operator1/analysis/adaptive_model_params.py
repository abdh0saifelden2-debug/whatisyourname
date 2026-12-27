"""Adaptive model parameter calibration for Tier 2 constants.

Replaces fixed model hyperparameters with data-derived values using
established statistical and control-theory methods.

Methods implemented:

1. **Kish Effective Sample Size** (Kish 1965): computes the true
   information content of interpolated time series using interpolation
   confidence weights. Replaces fixed MIN_OBS constants.

2. **Inverse-Variance Blending** (Cochrane 1954): weights Cox PH and
   sigmoid survival models by inverse prediction variance.

3. **Lambda PID Tuning** (Dahlin 1968): auto-tunes PID gains from the
   error series' autocorrelation DECAY TIME (`-1/ln(acf1)` = the AR(1) time
   constant, not its half-life -- see the R148 note on `compute_pid_gains`).
   Per-variable, non-oscillating.

4. **Copula Tail Contagion** (Joe 2014): derives edge-specific contagion
   probabilities from copula lower tail dependence.

5. **Amihud Participation Rate** (Amihud 2002): sets liquidation
   participation rate from stock illiquidity.

6. **Garman-Klass Intraday Factor** (Garman & Klass 1980): derives
   intraday low estimation from OHLC volatility.

7. **Precision-Targeted MC** (Glasserman 2003): sets Monte Carlo path
   count to achieve a target standard error on survival probability.

8. **Adaptive IS Tilt** (Bucklew 2004): sets importance sampling tilt
   proportional to event rarity.

Top-level entry points:
    ``compute_effective_sample_size()`` -- Kish n_eff for a variable
    ``compute_adaptive_min_obs()`` -- per-model minimum observations
    ``compute_blend_weights()`` -- Cox/sigmoid inverse-variance blend
    ``compute_pid_gains()`` -- Lambda-tuned PID gains
    ``compute_adaptive_contagion_prob()`` -- copula-derived contagion
    ``compute_adaptive_participation_rate()`` -- Amihud-derived rate
    ``compute_garman_klass_factor()`` -- OHLC intraday factor
    ``compute_adaptive_mc_params()`` -- precision-targeted MC config
    ``compute_regime_risk_multiplier()`` -- HMM volatility ratio
    ``compute_transition_halflife()`` -- from enriched timeline
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Model complexity multipliers (how much data each model needs per EDoF)
# ---------------------------------------------------------------------------

_MODEL_MULTIPLIERS: dict[str, float] = {
    "kalman": 3.0,
    "garch": 5.0,
    "var": 4.0,
    "lstm": 8.0,
    "tree": 3.0,
    "hmm": 5.0,
    "gmm": 3.0,
    "pelt": 2.0,
    "transformer": 10.0,
    "estimator": 2.0,
    "baseline": 1.0,
}

# Absolute floors (theoretical minimum for any model)
_MODEL_FLOORS: dict[str, int] = {
    "kalman": 10,
    "garch": 20,
    "var": 15,
    "lstm": 30,
    "tree": 10,
    "hmm": 20,
    "gmm": 15,
    "pelt": 15,
    "transformer": 40,
    "estimator": 5,
    "baseline": 1,
}


# ---------------------------------------------------------------------------
# 5. Effective Sample Size (Kish 1965)
# ---------------------------------------------------------------------------


def compute_effective_sample_size(
    cache: pd.DataFrame,
    metric: str,
) -> float:
    """Compute Kish effective sample size weighted by interpolation confidence.

    R142 — the claim that used to be here was FALSE and I measured it:

        "A series with 500 daily rows but only 4 real filings (interpolation
         confidence ~0.3 for most days) will have n_eff of ~20, not 500."

    Kish's n_eff is ``(sum w)^2 / sum(w^2)``, which is **scale-invariant** — multiplying
    every weight by a constant leaves it unchanged, so a *near-uniform* confidence column
    cannot lower it. Measured on the real generator
    (`cache_handler._compute_interpolation_confidence`, 500 business days / 4 quarterly
    filings, conf in [0.255, 0.850], mean 0.444): **n_eff = 416.4**, not ~20. On a clean
    series it is exactly n (500). It only drops when the weights genuinely differ — four
    high-confidence days among 496 low ones gives 158.3.

    So this returns "how uneven are the confidence weights", NOT "how many real
    observations". `monitoring/prediction_ledger.estimate_n_real_obs` already says this in
    its own docstring and is what the ledger uses instead. Kept as-is because two live
    callers (`main.py:3088`, `backtest_runner.py:1714`) feed the value to
    `compute_nn_hyperparams` as a data-size proxy; changing the formula would move that
    model's shape, which is a plan item.

    Parameters
    ----------
    cache:
        Daily cache DataFrame.
    metric:
        Column name to compute n_eff for.

    Returns
    -------
    float
        Effective sample size. Falls back to actual row count if no
        confidence data is available.
    """
    conf_col = f"interp_confidence_{metric}"

    if conf_col in cache.columns:
        w = cache[conf_col].fillna(0.5).values
    elif metric in cache.columns:
        # No confidence data -- estimate from the series' own structure.
        #
        # R142: this branch used to be `w = np.full(len(series), ratio)`, i.e. UNIFORM
        # weights scaled by ratio. Kish's n_eff is scale-invariant, so that is a no-op:
        # measured, a series of 5 distinct values repeated to 500 rows returned **500.0**
        # where the comment right above claimed "n_eff much less". The weights have to
        # DIFFER for Kish to see anything, so a change point (a row that starts a new
        # value — a real filing) is weighted 1.0 and a repeated row carries `ratio`.
        # Measured on the docstring's own shape (4 distinct values over 500 rows):
        # n_eff = 15.7 instead of 500.0. For an OHLCV column every row is unique, so
        # ratio == 1.0 and every weight is 1.0 — n_eff == n, unchanged, which is why the
        # two live callers (`main.py:3088`, `backtest_runner.py:1714`, both on "close")
        # see no change.
        series = cache[metric].dropna()
        if len(series) < 2:
            return float(len(series))
        n_unique = len(np.unique(series.values))
        ratio = n_unique / len(series)
        changed = series.ne(series.shift()).to_numpy()
        w = np.where(changed, 1.0, ratio)
    else:
        return 0.0

    sum_w = np.sum(w)
    sum_w2 = np.sum(w**2)

    if sum_w2 < 1e-10:
        return 0.0

    return float((sum_w**2) / sum_w2)


def compute_adaptive_min_obs(
    model_type: str,
    cache: pd.DataFrame,
    metric: str = "close",
) -> int:
    """Compute the minimum observations a model type needs, from the MODEL alone.

    R142: the return value used to be `n_eff * multiplier` — i.e. the requirement was a
    multiple of the data's OWN effective sample size. Measured: for a 504-row clean cache
    `compute_effective_sample_size` returns 504, so "kalman" required **1512** observations
    while 504 existed, and the same ratio holds for every size (50 -> 150, 200 -> 600,
    1000 -> 3000, 5000 -> 15000). A threshold proportional to the data it judges can never
    be met, so the function was unusable and is called by nothing.

    The requirement is now a property of the MODEL only — the `_MODEL_MULTIPLIERS` comment
    says "how much data each model needs per EDoF", and the floor table is the model's
    absolute minimum — so `required = floor * multiplier`. Two consequences stated plainly:
    it is *data-independent* (the invariant this function must have), and it is NOT wired
    because it disagrees with the hand-tuned `_MIN_OBS_*` constants that live in
    `models/forecasting.py` for 3 of the 6 overlapping models (garch 100 vs 60, var 60 vs
    50, lstm 240 vs 100; kalman 30, tree 30, baseline 1 agree). Wiring it is therefore a
    model-behaviour change and a plan item, not a switch to flip here.

    Parameters
    ----------
    model_type:
        One of: kalman, garch, var, lstm, tree, hmm, gmm, pelt,
        transformer, estimator, baseline.
    cache:
        Daily cache DataFrame. Accepted for signature compatibility; the value returned no
        longer depends on it (see the R142 note above).
    metric:
        Primary metric the model will be fitted on. Unused for the same reason.

    Returns
    -------
    int
        Minimum observations required for that model. Never below the model's
        absolute floor.
    """
    multiplier = _MODEL_MULTIPLIERS.get(model_type, 3.0)
    floor = _MODEL_FLOORS.get(model_type, 10)

    # Model-derived requirement, independent of the data being judged.
    return max(int(floor * multiplier), floor)


# ---------------------------------------------------------------------------
# 6. Cox/Sigmoid Blend Weights (Cochrane 1954)
# ---------------------------------------------------------------------------


def compute_blend_weights(
    sig_series: pd.Series,
    cox_series: pd.Series,
    actual_flags: pd.Series,
    lookback: int = 126,
) -> tuple[float, float]:
    """Compute inverse-variance blend weights for Cox PH and sigmoid models.

    Uses rolling prediction variance against actual survival mode flags
    (Cochrane 1954 inverse-variance combination).

    When ``scoring_weights.yml`` has ``survival_blend.use_adaptive: false``,
    this function returns the manual weights from config without computing
    the inverse-variance blend.

    Parameters
    ----------
    sig_series:
        Sigmoid survival probability series.
    cox_series:
        Cox PH survival score series.
    actual_flags:
        Binary company_survival_mode_flag series (ground truth).
    lookback:
        Rolling window for variance estimation (business days).

    Returns
    -------
    (w_sig, w_cox)
        Weights summing to 1.0. Falls back to (0.4, 0.6) if insufficient data.
    """
    # Check if user disabled adaptive blend via dashboard toggle
    try:
        from operator1.scoring_weights import get_weight

        use_adaptive = get_weight("survival_blend.use_adaptive", True)
        if not use_adaptive:
            w_sig = float(get_weight("survival_blend.sigmoid_weight", 0.4))
            w_cox = float(get_weight("survival_blend.cox_weight", 0.6))
            return w_sig, w_cox
    except Exception as exc:
        logger.warning("%s step %r failed and was skipped: %s", __name__, "scoring_weights", exc)

    if len(sig_series) < lookback or len(cox_series) < lookback:
        return 0.4, 0.6  # original defaults

    actual = actual_flags.fillna(0).astype(float)

    # Rolling variance of prediction error
    sig_err = (sig_series - actual).tail(lookback)
    cox_err = (cox_series - actual).tail(lookback)

    sig_var = float(sig_err.var())
    cox_var = float(cox_err.var())

    # Guard against zero variance
    if sig_var < 1e-10 and cox_var < 1e-10:
        return 0.5, 0.5

    inv_sig = 1.0 / max(sig_var, 1e-10)
    inv_cox = 1.0 / max(cox_var, 1e-10)
    total = inv_sig + inv_cox

    return float(inv_sig / total), float(inv_cox / total)


# ---------------------------------------------------------------------------
# 7. Lambda PID Tuning (Dahlin 1968)
# ---------------------------------------------------------------------------


def compute_pid_gains(
    error_series: pd.Series,
    variable_name: str = "",
) -> tuple[float, float, float]:
    """Compute PID gains from the error series' autocorrelation DECAY TIME.

    Lambda tuning (Dahlin 1968): sets response time proportional to the
    error's natural decay time. Avoids oscillation by design.

    R148: the first line here used to say "half-life", and the variable below was `tau`.
    Measured: `tau = -1/ln(acf1)` is the TIME CONSTANT of the AR(1) error series, not its
    half-life — they differ by ln2 (acf1=0.9 -> tau 9.491, true half-life 6.579; the ratio
    is 1.442 = 1/ln2 at every acf1). The formula is the RIGHT quantity for lambda tuning
    (`lambda = 2*tau` is the time constant of the target closed loop), so the code stands
    and only the NAME was wrong. That is the R103 misnomer class, in its fourth place.

    Parameters
    ----------
    error_series:
        Time series of prediction errors for one variable.
    variable_name:
        For logging only.

    Returns
    -------
    (kp, ki, kd)
        Proportional, integral, derivative gains. Falls back to
        (0.5, 0.1, 0.2) if insufficient data.
    """
    clean = error_series.dropna()
    if len(clean) < 10:
        return 0.5, 0.1, 0.2  # defaults

    # Autocorrelation at lag 1
    try:
        acf1 = float(clean.autocorr(lag=1))
    except Exception:
        return 0.5, 0.1, 0.2

    if math.isnan(acf1) or abs(acf1) < 0.01:
        tau = 1.0  # no autocorrelation -> fast response
    else:
        tau = max(-1.0 / math.log(min(abs(acf1), 0.999)), 0.5)

    # Lambda target: 2x the natural decay, minimum 3 days
    lambda_target = max(2.0 * tau, 3.0)

    # Process gain: steady-state error magnitude
    k_process = max(float(clean.abs().mean()), 0.01)

    # Dahlin formulas (clamped to reasonable ranges)
    kp = min(tau / (lambda_target * k_process), 2.0)
    ki = min(kp / max(tau, 0.1), 0.5)
    kd = min(kp * tau / 4.0, 1.0)

    # Floor: never below minimal correction
    kp = max(kp, 0.05)
    ki = max(ki, 0.01)
    kd = max(kd, 0.01)

    logger.debug(
        "Lambda PID for %s: tau=%.2f, lambda=%.2f, Kp=%.3f, Ki=%.3f, Kd=%.3f",
        variable_name,
        tau,
        lambda_target,
        kp,
        ki,
        kd,
    )

    return round(kp, 4), round(ki, 4), round(kd, 4)


# ---------------------------------------------------------------------------
# 8a. Copula-Derived Contagion Probability (Joe 2014)
# ---------------------------------------------------------------------------


def compute_adaptive_contagion_prob(
    copula_result: Any | None,
    default: float = 0.3,
) -> dict[str, float]:
    """Derive per-entity contagion probabilities from copula tail dependence.

    Parameters
    ----------
    copula_result:
        CopulaResult from ``run_copula_analysis()``. Must have
        ``tail_dependence`` dict attribute.
    default:
        Accepted for signature compatibility and NEVER READ (R148): the body returns `{}`
        when the copula is unavailable, so a caller that wants a fallback must apply it
        itself. The docstring used to say "Fallback probability when copula not
        available", which reads as if this function substituted it -- measured: it does
        not (`default` appears in no `Load` node). Kept rather than removed so the two
        call-site shapes stay valid; the Returns text below is the actual contract.

    Returns
    -------
    Dict mapping variable pairs to contagion probabilities.
    If copula unavailable, returns empty dict (caller uses default).
    """
    if copula_result is None:
        return {}

    tail_dep = getattr(copula_result, "tail_dependence", None)
    if not tail_dep or not isinstance(tail_dep, dict):
        return {}

    probs: dict[str, float] = {}
    for pair_key, lambda_val in tail_dep.items():
        if isinstance(lambda_val, (int, float)) and not math.isnan(lambda_val):
            # Clamp to [0.05, 0.95] -- never zero (always some contagion
            # risk) and never 1.0 (never certain)
            prob = max(0.05, min(0.95, float(lambda_val)))
            probs[str(pair_key)] = prob

    if probs:
        logger.info(
            "Copula-derived contagion: %d pairs, mean=%.3f",
            len(probs),
            np.mean(list(probs.values())),
        )

    return probs


# ---------------------------------------------------------------------------
# 8b. Amihud-Derived Participation Rate (Amihud 2002)
# ---------------------------------------------------------------------------


def compute_adaptive_participation_rate(
    cache: pd.DataFrame,
    default: float = 0.25,
) -> float:
    """Compute participation rate from Amihud illiquidity ratio.

    Highly liquid stocks: rate -> 0.50 (can trade 50% of daily volume).
    Illiquid stocks: rate -> 0.05 (limited to 5% of volume).

    Parameters
    ----------
    cache:
        Daily cache with ``close``, ``volume``, ``return_1d`` columns.
    default:
        Fallback rate when data unavailable.

    Returns
    -------
    float in [0.05, 0.50].
    """
    if "return_1d" not in cache.columns or "volume" not in cache.columns:
        return default

    returns = cache["return_1d"].dropna()
    volume = cache["volume"].dropna()

    if len(returns) < 20 or len(volume) < 20:
        return default

    # Align indices
    aligned = pd.DataFrame(
        {
            "abs_ret": returns.abs(),
            "dollar_vol": volume * cache.get("close", pd.Series(1.0, index=cache.index)),
        }
    ).dropna()

    if len(aligned) < 20 or (aligned["dollar_vol"] < 1e-6).all():
        return default

    # Amihud illiquidity = mean(|return| / dollar_volume)
    amihud = float((aligned["abs_ret"] / aligned["dollar_vol"].clip(lower=1e-6)).mean())

    # Transform to participation rate via logistic
    # amihud = 0 (very liquid) -> rate = 0.50
    # amihud = 1.5e-7 (typical large-cap) -> rate = 0.40
    # amihud = 9e-7 (typical small-cap) -> rate = 0.10
    # amihud >= 1.9e-6 -> the raw rate hits the 0.05 floor (1e-3 gives 0.0476, clamped)
    rate = 1.0 / (1.0 + 10.0 * amihud * 1e6)
    rate = max(0.05, min(0.50, rate))

    logger.debug("Amihud participation rate: amihud=%.2e, rate=%.3f", amihud, rate)
    return round(rate, 4)


# ---------------------------------------------------------------------------
# 9a. Regime-Conditional Risk Multiplier
# ---------------------------------------------------------------------------


def compute_regime_risk_multiplier(
    regime_detector: Any | None,
    cache: pd.DataFrame,
    default: float = 2.0,
) -> float:
    """Compute survival risk multiplier from HMM regime volatilities.

    risk_mult = sigma_worst_regime / sigma_best_regime

    Parameters
    ----------
    regime_detector:
        Fitted regime detector from Step 5.5.
    cache:
        Daily cache with ``return_1d`` and ``regime_label``.
    default:
        Fallback multiplier.

    Returns
    -------
    float >= 1.0. Typically 1.5 to 5.0.
    """
    if regime_detector is None or "regime_label" not in cache.columns:
        return default

    if "return_1d" not in cache.columns:
        return default

    aligned = pd.DataFrame(
        {
            "ret": cache["return_1d"],
            "regime": cache["regime_label"],
        }
    ).dropna()

    if len(aligned) < 30:
        return default

    # Per-regime volatility
    regime_vols: dict[str, float] = {}
    for regime, group in aligned.groupby("regime"):
        if len(group) >= 10:
            regime_vols[str(regime)] = float(group["ret"].std())

    if len(regime_vols) < 2:
        return default

    vols = list(regime_vols.values())
    sigma_max = max(vols)
    sigma_min = max(min(vols), 1e-8)

    mult = sigma_max / sigma_min
    mult = max(1.0, min(10.0, mult))  # clamp to [1, 10]

    logger.debug(
        "Regime risk multiplier: sigma_max=%.4f, sigma_min=%.4f, mult=%.2f",
        sigma_max,
        sigma_min,
        mult,
    )
    return round(mult, 2)


# ---------------------------------------------------------------------------
# 9b. Garman-Klass Intraday Factor (1980)
# ---------------------------------------------------------------------------


def compute_garman_klass_factor(
    cache: pd.DataFrame,
    default: float = 1.5,
) -> float:
    """Compute intraday low factor from Garman-Klass OHLC volatility.

    Uses the ratio of GK volatility to close-to-close volatility
    scaled by the 90% CI z-score.

    Parameters
    ----------
    cache:
        Daily cache with ``open``, ``high``, ``low``, ``close``.
    default:
        Fallback factor.

    Returns
    -------
    float >= 1.0. Typically 1.2 to 3.0.
    """
    required = ["open", "high", "low", "close"]
    if not all(c in cache.columns for c in required):
        return default

    ohlc = cache[required].dropna()
    if len(ohlc) < 20:
        return default

    o, h, l, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]

    # Garman-Klass estimator
    log_hl = np.log(h / l.clip(lower=1e-10))
    log_co = np.log(c / o.clip(lower=1e-10))

    gk_var = 0.5 * log_hl**2 - (2 * math.log(2) - 1) * log_co**2
    sigma_gk = float(np.sqrt(gk_var.mean()))

    # Close-to-close volatility
    sigma_cc = float(c.pct_change(fill_method=None).std())

    if sigma_cc < 1e-8:
        return default

    ratio = sigma_gk / sigma_cc
    factor = ratio * 1.645  # 90% CI

    factor = max(1.0, min(5.0, factor))

    logger.debug(
        "Garman-Klass factor: sigma_gk=%.4f, sigma_cc=%.4f, factor=%.2f",
        sigma_gk,
        sigma_cc,
        factor,
    )
    return round(factor, 2)


# ---------------------------------------------------------------------------
# 9c. Transition Half-Life from Enriched Timeline
# ---------------------------------------------------------------------------


def compute_transition_halflife(
    enriched_timeline_result: Any | None,
    default: int = 5,
) -> int:
    """Compute regime transition blend half-life from switch point durations.

    half_life = median(transition_durations) / 2

    Parameters
    ----------
    enriched_timeline_result:
        From ``compute_enriched_survival_timeline()``.
    default:
        Fallback half-life in days.

    Returns
    -------
    int >= 2. Typically 3-15 days.
    """
    if enriched_timeline_result is None:
        return default

    base = getattr(enriched_timeline_result, "base", None)
    if base is None:
        return default

    switch_points = getattr(base, "switch_points", [])
    if len(switch_points) < 2:
        return default

    # Extract mode durations from switch points
    durations: list[int] = []
    timeline = getattr(base, "timeline", None)
    if timeline is not None and "days_in_mode" in timeline.columns:
        # Get the days_in_mode at each switch point
        for sp in switch_points:
            date = sp.get("date")
            if date and date in timeline.index:
                days = int(timeline.loc[date, "days_in_mode"])
                if days > 0:
                    durations.append(days)

    if not durations:
        return default

    median_duration = float(np.median(durations))
    halflife = max(2, int(median_duration / 2))
    halflife = min(halflife, 30)  # cap at 30 days

    logger.debug(
        "Transition half-life: median_duration=%.1f, halflife=%d",
        median_duration,
        halflife,
    )
    return halflife


# ---------------------------------------------------------------------------
# 10. Precision-Targeted Monte Carlo (Glasserman 2003)
# ---------------------------------------------------------------------------


def compute_adaptive_mc_params(
    cache: pd.DataFrame,
    preliminary_survival: float | None = None,
    target_se: float = 0.005,
) -> tuple[int, float]:
    """Compute adaptive Monte Carlo path count and IS tilt.

    Path count: precision-targeted for target_se standard error on
    survival probability (Glasserman 2003).

    IS tilt: adaptive exponential tilting proportional to event rarity
    (Bucklew 2004).

    When ``scoring_weights.yml`` has ``monte_carlo.use_adaptive: false``,
    returns the manual values from config without computing adaptive params.

    Parameters
    ----------
    cache:
        Daily cache DataFrame.
    preliminary_survival:
        Preliminary survival probability estimate. If None, uses
        the latest cache value.
    target_se:
        Target standard error for survival probability (default 0.5%).

    Returns
    -------
    (n_paths, is_tilt)
        n_paths in [1000, 50000], is_tilt in [0.5, 5.0].
    """
    # Check if user disabled adaptive MC via dashboard toggle
    try:
        from operator1.scoring_weights import get_weight

        use_adaptive = get_weight("monte_carlo.use_adaptive", True)
        if not use_adaptive:
            n = int(get_weight("monte_carlo.n_paths", 10000))
            tilt = float(get_weight("monte_carlo.importance_tilt", 1.5))
            return n, tilt
    except Exception as exc:
        logger.warning("%s step %r failed and was skipped: %s", __name__, "scoring_weights", exc)

    # Get preliminary survival probability
    if preliminary_survival is None:
        surv_col = cache.get("survival_probability")
        if surv_col is not None and surv_col.notna().any():
            preliminary_survival = float(surv_col.dropna().iloc[-1])
        else:
            preliminary_survival = 0.90  # assume healthy

    p = max(0.01, min(0.99, preliminary_survival))

    # Precision-targeted path count: n = p*(1-p) / se^2
    n_paths = int(p * (1 - p) / (target_se**2))
    n_paths = max(1000, min(50000, n_paths))

    # Adaptive IS tilt: -log(p_tail) / (sigma * sqrt(252))
    p_tail = 1.0 - p
    vol = 0.02  # default
    if "volatility_21d" in cache.columns:
        vol_series = cache["volatility_21d"].dropna()
        if not vol_series.empty:
            vol = max(float(vol_series.iloc[-1]), 0.005)

    from operator1.freq_constants import get_vol_annualization as _gva

    annual_vol = vol * _gva()
    if p_tail > 0.01 and annual_vol > 0.01:
        is_tilt = min(-math.log(p_tail) / annual_vol, 5.0)
    else:
        is_tilt = 3.0  # aggressive tilt for very safe companies

    is_tilt = max(0.5, is_tilt)

    logger.debug(
        "Adaptive MC: p=%.3f, n_paths=%d, is_tilt=%.2f (vol=%.4f)",
        p,
        n_paths,
        is_tilt,
        vol,
    )
    return n_paths, round(is_tilt, 2)


# ---------------------------------------------------------------------------
# Aggregate result container
# ---------------------------------------------------------------------------


@dataclass
class AdaptiveModelParams:
    """Collection of all Tier 2 adaptive parameters.

    Each field has a sensible default matching current fixed values.

    .. warning::
       The "drop-in replacement" was never wired. Measured across the repo: **7 of these
       fields are referenced NOWHERE AT ALL** (``min_obs``, ``pid_gains``, ``pid_default``,
       ``contagion_probs``, ``default_contagion_prob``, ``train_split_fracs``,
       ``conformal_fallback_width``) and two more are written but never read
       (``blend_w_sig``, ``blend_w_cox``). Consumers still use their own hardcoded
       constants, which are byte-equal to the defaults here --
       e.g. ``graph_risk.DEFAULT_CONTAGION_PROB = 0.3`` vs ``default_contagion_prob = 0.3``,
       and ``(0.5, 0.1, 0.2)`` is hardcoded twice below in this very module.

       This is the F15 defect class: a declared knob that no code reads, so a future reader
       reasonably assumes the values are live. They are not. Only the fields actually
       assigned at ``main.py:2831-2866`` (``survival_risk_multiplier``,
       ``intraday_low_factor``, ``transition_halflife``, ``participation_rate``,
       ``mc_n_paths``, ``mc_is_tilt``, ``adapted``, ``methods_used``, and the two blend
       weights) carry real data. Making the dead ones live is a MODEL change and needs
       research + a plan first (standing rules 6-8); they are marked here instead.
    """

    # Min obs per model (dict: model_type -> min_obs)
    # DEAD: referenced nowhere in the repo.
    min_obs: dict[str, int] = field(default_factory=lambda: dict(_MODEL_FLOORS))

    # Cox/sigmoid blend weights
    blend_w_sig: float = 0.4
    blend_w_cox: float = 0.6

    # PID gains (dict: variable_name -> (kp, ki, kd))
    # DEAD: referenced nowhere in the repo.
    pid_gains: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    # DEAD: never consumed; the same tuple is hardcoded at :287 and :293 below.
    pid_default: tuple[float, float, float] = (0.5, 0.1, 0.2)

    # Graph risk / contagion
    # DEAD: referenced nowhere in the repo.
    contagion_probs: dict[str, float] = field(default_factory=dict)
    # DEAD: never consumed; graph_risk.DEFAULT_CONTAGION_PROB (same 0.3) is what runs.
    default_contagion_prob: float = 0.3
    participation_rate: float = 0.25

    # Prediction aggregator
    survival_risk_multiplier: float = 2.0
    intraday_low_factor: float = 1.5
    transition_halflife: int = 5

    # Monte Carlo
    mc_n_paths: int = 10_000
    mc_is_tilt: float = 1.5

    # Category A: train/test splits, confidence, vanity
    # DEAD: referenced nowhere in the repo.
    train_split_fracs: dict[str, float] = field(default_factory=dict)
    # DEAD: referenced nowhere in the repo.
    conformal_fallback_width: float | None = None

    # Metadata
    adapted: bool = False
    methods_used: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# A1. Variance-Optimized Train/Test Split (Arlot & Celisse 2010)
# ---------------------------------------------------------------------------

# Model-specific constants for split sizing.
# Higher c -> larger test set (more evaluation data needed).
_SPLIT_C: dict[str, float] = {
    "kalman": 2.0,
    "garch": 2.5,
    "var": 2.0,
    "lstm": 3.5,
    "tree": 3.0,
    "transformer": 4.0,
    "baseline": 1.5,
}


def compute_adaptive_split(
    n_eff: float,
    model_type: str = "tree",
) -> float:
    """Compute optimal train fraction from effective sample size.

    Uses Arlot & Celisse (2010) variance-optimized split:
    test_frac = c / sqrt(n_eff), clamped to [0.10, 0.30].

    Parameters
    ----------
    n_eff:
        Effective sample size (from Kish computation).
    model_type:
        Model identifier for complexity-specific constant.

    Returns
    -------
    float
        Train fraction in [0.70, 0.90].

    R145: the sentence that used to be here — "Default 0.85 when n_eff is moderate (~200
    for tree models)" — was FALSE. Measured for `tree` (c=3.0): n_eff=100 -> 0.70,
    **n_eff=200 -> 0.788**, n_eff=400 -> 0.85, n_eff=2000 -> 0.90. 0.85 is reached at
    n_eff = 400, not 200, because `test_frac = 3.0/sqrt(n)` hits 0.15 only at n=400.
    """
    c = _SPLIT_C.get(model_type, 2.5)
    test_frac = c / math.sqrt(max(n_eff, 4))
    test_frac = max(0.10, min(0.30, test_frac))
    return round(1.0 - test_frac, 3)


# ---------------------------------------------------------------------------
# A2. Conformal-Derived Confidence (Vovk et al. 2005)
# ---------------------------------------------------------------------------


def compute_calibrated_confidence(
    residuals: list[float] | np.ndarray,
    coverage_target: float = 0.90,
    value_range: float | None = None,
) -> float:
    """Compute confidence score from residual coverage and tightness.

    confidence = empirical_coverage * interval_tightness

    R144: the coverage term was a TAUTOLOGY and the function returned a constant.
    It computed `q = percentile(|arr|, target*100)` then `coverage = mean(|arr| <= q)` —
    by definition of a percentile that is always the target, whatever the residuals, so
    the "confidence score" could never detect a miscalibrated interval. Measured on six
    residual scales (std 1.0 → 5.9) the function returned **0.09 every time**.

    Fixed to the split-sample conformal check the citation (Vovk et al. 2005) implies:
    calibrate the quantile on one half of the residuals and measure the coverage the OTHER
    half achieves against it. Measured afterwards — gaussian 0.893, fat-tail t(3) 0.903,
    uniform 0.918, and a drifted series (half the residuals 3x wider) **0.411** where the
    old code reported 0.90. It discriminates now.

    Parameters
    ----------
    residuals:
        Array of (actual - predicted) values.
    coverage_target:
        Target coverage level (default 90%).
    value_range:
        Range of the variable (max - min). If None, estimated
        from residuals.

    Returns
    -------
    float in [0.05, 0.95].
    """
    arr = np.asarray(residuals, dtype=float)
    arr = arr[~np.isnan(arr)]

    if len(arr) < 10:
        return 0.50  # insufficient data, neutral confidence

    # Split-sample conformal coverage: calibrate the quantile on one half and measure the
    # coverage the other half actually achieves against it (Vovk et al. 2005). The old
    # `percentile(|arr|, target) -> mean(|arr| <= q)` was the target by construction.
    half = len(arr) // 2
    calib = np.abs(arr[:half])
    check = np.abs(arr[half:])
    q = float(np.percentile(calib, coverage_target * 100))
    coverage = float(np.mean(check <= q))

    # Interval tightness: how narrow is the interval relative to value range
    if value_range is None or value_range < 1e-8:
        # R144: this fallback was `percentile(|arr|,95) - percentile(|arr|,5)` -- the spread
        # of the ABSOLUTE residuals, while the docstring says "range of the variable
        # (max - min)". Because q is the 90th percentile of |arr| and that spread is only
        # ~1.2x it, `2*q/value_range` landed near 1.6 on every distribution, so `tightness`
        # hit its 0.10 floor ALWAYS (measured: gaussian 0.010, uniform 0.010, t(3) 0.010,
        # constant 0.010) and the confidence could only ever be coverage * 0.10.
        # The signed range is what the docstring means and it lets the term vary
        # (measured: gaussian 0.566, uniform 0.132, t(3) 0.688).
        value_range = float(arr.max() - arr.min())
        value_range = max(value_range, 1e-8)

    tightness = 1.0 - min(2 * q / value_range, 0.99)

    confidence = coverage * max(tightness, 0.10)
    return round(max(0.05, min(0.95, confidence)), 3)


# ---------------------------------------------------------------------------
# A3. Percentile Rank Score -- REMOVED (R147), see financial_health._normalize_series
# ---------------------------------------------------------------------------
# `percentile_rank_score(series, higher_is_worse, min_periods)` was a second copy of the
# expanding percentile-rank rule that `operator1/models/financial_health._normalize_series`
# already owns (18 call sites). Measured: with `min_periods=1` the two are identical
# (`np.allclose` on the same series), and the dead one had ZERO callers. Rather than keep two
# implementations, `min_periods` (default 1 = the old behaviour) was added to the live
# function, so one implementation now covers both, and this copy was deleted.
# Use: `_normalize_series(series, invert=not higher_is_worse, min_periods=N)`.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# A4. IQR-Based Conformal Fallback (Hyndman & Athanasopoulos 2021)
# ---------------------------------------------------------------------------


def compute_conformal_fallback_width(
    residuals: list[float] | np.ndarray | None,
    point_forecast: float = 0.0,
    coverage: float = 0.90,
) -> float:
    """Compute conformal prediction interval fallback width from residuals.

    Uses IQR of residuals scaled to desired coverage (Hyndman 2021).
    Falls back to 10% of forecast value when no residuals available.

    Parameters
    ----------
    residuals:
        Array of forecast residuals.
    point_forecast:
        The point forecast value (for percentage-based fallback).
    coverage:
        Desired coverage level.

    Returns
    -------
    float
        Half-width of the prediction interval.
    """
    if residuals is not None:
        arr = np.asarray(residuals, dtype=float)
        arr = arr[~np.isnan(arr)]
        if len(arr) >= 10:
            # R144: the IQR must be taken on the SIGNED residuals. `1.349` is the
            # sigma = IQR/1.349 relation for a signed normal; measured on |arr| (a
            # half-normal) the IQR is 0.831 so the same division gives 0.62 sigma
            # instead of 1.0 — 38% too small — and the 90% width came out 1.021 where
            # 1.645 was correct. Together with the 1.82x error this replaced, the two
            # mistakes had been cancelling to within 10%.
            iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
            z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(coverage, 1.645)
            width = max((iqr / 1.349) * z, abs(point_forecast) * 0.001)
            return round(width, 6)

    # Last resort
    return round(abs(point_forecast) * 0.10, 6)


# ---------------------------------------------------------------------------
# A5. Calibration-Derived Confidence Bounds (Platt 1999)
# ---------------------------------------------------------------------------


def compute_confidence_bounds(
    empirical_coverage: float = 0.90,
    method_type: str = "mar",
) -> tuple[float, float]:
    """Compute adaptive confidence clip bounds from empirical coverage.

    Parameters
    ----------
    empirical_coverage:
        Fraction of held-out values within predicted intervals.
    method_type:
        "mar" for Missing At Random path, "mnar" for Missing Not
        At Random, "gain" for adversarial imputation.

    Returns
    -------
    (lower_bound, upper_bound) for confidence clipping.
    """
    # Upper bound: slightly above empirical coverage (optimistic ceiling)
    upper = min(0.95, empirical_coverage * 1.05)

    # Lower bound: depends on method type
    lower_map = {
        "mar": 0.05,  # MICE/GP/Matrix completion have good priors
        "mnar": 0.10,  # Heckman has structural model
        "gain": 0.10,  # adversarial has distribution matching
        "vae": 0.05,  # VAE reconstruction
    }
    lower = lower_map.get(method_type, 0.05)

    return round(lower, 3), round(upper, 3)


# =========================================================================
# Category C: Edge-case adaptive parameters
# =========================================================================


# ---------------------------------------------------------------------------
# C1. Country-Relative Conflict Event Scoring (Gleditsch 2002, Poisson Z)
# ---------------------------------------------------------------------------


def compute_conflict_event_score(
    events_30d: int,
    baseline_monthly_events: float = 0.0,
) -> float:
    """Score conflict events relative to the country's baseline rate.

    Uses a Poisson Z-score: z = (observed - expected) / sqrt(expected).
    Then applies sigmoid to map to [0, 1].

    R149 — two problems with what this docstring used to promise:

    * It said the absolute fallback applies "if 0 or unknown", but the branch is
      `baseline > 1.0`: a baseline of exactly 1.0 takes the absolute path and 1.001
      takes the Poisson path, so the same `events_30d=10` scores **0.5207 vs 0.9999**
      (events=3: 0.3010 vs 0.8806). The 1.0 cut is not arbitrary — it is exactly where
      `max(sqrt(b), 1.0)` in the z denominator stops binding — but the docstring did not
      say so. Documented rather than moved: the Poisson normal approximation is itself
      unreliable for an expected count below ~1, so a `> 0` threshold would be worse.
    * **`baseline_monthly_events=None` raised `TypeError: '>' not supported between
      instances of 'NoneType' and 'float'`** — and "unknown" is precisely the case the
      docstring says should fall back. Now coerced to 0.0, so an unknown baseline takes
      the absolute path as documented.

    Parameters
    ----------
    events_30d:
        Number of conflict events in the last 30 days.
    baseline_monthly_events:
        Country's typical monthly event count (from UCDP history). `None` or <= 1.0
        takes the absolute log-scaling path; > 1.0 uses the Poisson z-score.

    Returns
    -------
    float in [0, 1]. Higher = more concerning.
    """
    if events_30d == 0:
        return 0.0

    # "unknown" is a documented input (R149); without this it raised TypeError.
    if baseline_monthly_events is None:
        baseline_monthly_events = 0.0

    if baseline_monthly_events > 1.0:
        # Poisson Z-score. The `max(sqrt(b), 1.0)` guard that used to be in this
        # denominator is unreachable: this branch only runs for b > 1.0, where
        # sqrt(b) > 1.0 always (R149). Dropped rather than left as a decoy.
        z = (events_30d - baseline_monthly_events) / math.sqrt(baseline_monthly_events)
        # Sigmoid mapping: z=0 -> 0.5, z=2 -> 0.88, z=-2 -> 0.12
        score = 1.0 / (1.0 + math.exp(-z))
    else:
        # No baseline: absolute log-scaling (current-style fallback)
        score = min(math.log10(events_30d + 1) / 2.0, 1.0)

    return round(max(0.0, min(1.0, score)), 4)


# ---------------------------------------------------------------------------
# C3. Parkinson/Yang-Zhang OHLC Noise Decomposition (1980/2000)
# ---------------------------------------------------------------------------


def compute_ohlc_noise_factors(
    cache: pd.DataFrame,
    lookback: int = 63,
) -> dict[str, float]:
    """Decompose price noise into overnight gap and intraday components.

    R150 — the citation here was wrong in one half. It said "Uses Parkinson (1980) for
    intraday and Yang-Zhang (2000) for overnight gap variance decomposition". The Parkinson
    half is accurate (`mean(log(H/L)^2) / (4*ln2)` -> sqrt, the standard estimator). The
    Yang-Zhang half is NOT: Yang-Zhang combines an overnight variance, an open-to-close
    variance and a Rogers-Satchell term with a k-blend, and this function computes only
    `std(log(open/prev_close))` — a plain standard deviation with none of those other terms.
    Corrected rather than implemented: adding the missing terms would change `gap_factor`,
    which propagates to interval widths, so it is a model change (rules 6-8), not a doc fix.

    Measured behaviourally: the two factors respond only to their own input — a series with
    2% overnight gaps and tight intraday ranges gives `gap_factor=1.0, high_low_factor=0.385`,
    while zero gaps with +-4% intraday ranges gives `gap_factor=0.05, high_low_factor=1.5`
    (both at their clamps).

    Parameters
    ----------
    cache:
        Daily cache with open, high, low, close columns.
    lookback:
        Days of recent data.

    Returns
    -------
    Dict with keys: gap_factor, high_low_factor, horizon_growth_rate.
    Defaults: gap_factor=0.3, high_low_factor=0.5, horizon_growth=0.02.
    """
    defaults = {"gap_factor": 0.3, "high_low_factor": 0.5, "horizon_growth_rate": 0.02}

    required = ["open", "high", "low", "close"]
    if not all(c in cache.columns for c in required):
        return defaults

    ohlc = cache[required].dropna().tail(lookback)
    if len(ohlc) < 20:
        return defaults

    o, h, l, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
    prev_c = c.shift(1).dropna()

    if len(prev_c) < 15:
        return defaults

    # Align
    o_a = o.iloc[1:]
    h_a = h.iloc[1:]
    l_a = l.iloc[1:]
    c_a = c.iloc[1:]
    pc = prev_c

    # Close-to-close volatility
    cc_ret = np.log(c_a.values / pc.values)
    sigma_cc = max(float(np.std(cc_ret)), 1e-8)

    # Overnight (gap) volatility: var(log(open / prev_close))
    gap_ret = np.log(o_a.values / pc.values)
    sigma_overnight = max(float(np.std(gap_ret)), 1e-10)

    # Parkinson intraday volatility: var(log(high/low)) / (4*ln2)
    hl_ratio = np.log(h_a.values / np.maximum(l_a.values, 1e-10))
    sigma_parkinson = max(float(np.sqrt(np.mean(hl_ratio**2) / (4 * math.log(2)))), 1e-10)

    gap_factor = round(sigma_overnight / sigma_cc, 4)
    high_low_factor = round(sigma_parkinson / sigma_cc * 0.5, 4)

    # Hurst exponent for horizon noise scaling (R/S analysis)
    horizon_growth = _compute_hurst_growth_rate(cc_ret)

    # Clamp to reasonable ranges
    gap_factor = max(0.05, min(1.0, gap_factor))
    high_low_factor = max(0.1, min(1.5, high_low_factor))
    horizon_growth = max(0.0, min(0.10, horizon_growth))

    return {
        "gap_factor": gap_factor,
        "high_low_factor": high_low_factor,
        "horizon_growth_rate": horizon_growth,
    }


# ---------------------------------------------------------------------------
# C6. Hurst Exponent Noise Scaling (Hurst 1951, Lo 1991)
# ---------------------------------------------------------------------------


def _compute_hurst_growth_rate(
    returns: np.ndarray,
) -> float:
    """Compute per-day noise growth rate from the Hurst exponent.

    Uses R/S (rescaled range) analysis. H > 0.5 = trending (noise grows),
    H < 0.5 = mean-reverting (noise shrinks), H = 0.5 = random walk.

    Returns the per-day growth rate: (2*H - 1) / 252.

    R146: this was a SECOND R/S implementation, and it was the biased one. Measured over
    20 iid seeds (true H = 0.5): this estimator averaged **0.611** (+0.111 bias) while
    `derived_variables._hurst_rs` — the one the pipeline actually uses to produce
    `hurst_exponent_rolling` — averaged **0.522** (+0.022). On the same input the two
    disagreed by up to **0.24** in H. So the tree carried two R/S estimators that did not
    agree, which is the clause-14 drift vector. Delegating to the canonical one: the H
    computed here is now identical to the H published in the cache column.

    R148 follow-up: the old signature also took `max_lag: int = 50` (the R/S window
    count). `_hurst_rs` has no such parameter, so after delegating it was accepted,
    documented and never read -- the R114 unused-parameter class. Removed; no caller passed
    it (checked: the only two callers call it with one argument).
    """
    returns = returns[~np.isnan(returns)]
    if len(returns) < 20:
        return 0.02  # too short for R/S

    from operator1.features.derived_variables import _hurst_rs

    H = _hurst_rs(returns)
    if not math.isfinite(H):
        return 0.02
    H = max(0.2, min(0.8, H))

    # Per-day growth rate: positive if trending, negative if mean-reverting
    growth = (2 * H - 1.0) / 252.0
    return round(growth, 6)


def compute_hurst_exponent(
    cache: pd.DataFrame,
    column: str = "return_1d",
) -> float:
    """Compute the Hurst exponent for a cache column.

    Parameters
    ----------
    cache:
        Daily cache DataFrame.
    column:
        Column to analyze (typically return_1d).

    Returns
    -------
    Hurst exponent in [0.2, 0.8]. 0.5 = random walk.
    """
    if column not in cache.columns:
        return 0.5

    returns = cache[column].dropna().values
    if len(returns) < 20:
        return 0.5

    growth = _compute_hurst_growth_rate(returns)
    H = (growth * 252 + 1.0) / 2.0
    return round(max(0.2, min(0.8, H)), 3)


# ---------------------------------------------------------------------------
# C4. Bootstrap Prediction Spread (Efron 1979)
# ---------------------------------------------------------------------------


def compute_bootstrap_spread(
    model_predictions: dict[str, float],
    default_spread_pct: float = 0.10,
) -> float:
    """Compute prediction interval spread from model ensemble disagreement.

    Instead of a fixed percentage, uses the actual spread between
    model predictions as the uncertainty measure.

    Parameters
    ----------
    model_predictions:
        Dict of {model_name: point_forecast}.
    default_spread_pct:
        Fallback spread as fraction of forecast.

    Returns
    -------
    float: half-width of the prediction spread.
    """
    if not model_predictions or len(model_predictions) < 2:
        # Can't compute spread from 0-1 models
        vals = list(model_predictions.values()) if model_predictions else [0.0]
        return abs(vals[0]) * default_spread_pct if vals else 0.0

    vals = [v for v in model_predictions.values() if not math.isnan(v)]
    if len(vals) < 2:
        return abs(vals[0]) * default_spread_pct if vals else 0.0

    arr = np.array(vals)
    # IQR of model predictions (robust to outlier models)
    q25 = float(np.percentile(arr, 25))
    q75 = float(np.percentile(arr, 75))
    iqr = q75 - q25

    # Scale to 90% CI. R144: the conversion was `1.35 * IQR ~= 1 sigma` — wrong by 1.82x.
    # For a normal distribution sigma = IQR / 1.349 (measured: IQR 1.3489 for sigma 1), so
    # `1.35 * IQR` is 1.82 sigma, not 1. Corrected to the division.
    sigma_robust = iqr / 1.349
    spread = sigma_robust * 1.645 / 2.0

    return max(spread, abs(float(np.mean(arr))) * 0.001)
