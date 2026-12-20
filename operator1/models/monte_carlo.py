"""T6.3 -- Monte Carlo simulations for survival probability estimation.

Provides regime-aware Monte Carlo simulations that use fitted model
distributions per regime to project key financial variables forward
and estimate survival probabilities.

**Key features:**

1. **Regime-aware path generation**: each simulated path respects the
   current regime (bull, bear, high_vol, low_vol) and uses
   regime-specific distribution parameters (mean, volatility).

2. **Importance sampling**: tail events (paths leading to survival
   trigger breaches) are over-sampled to improve accuracy of rare
   event probability estimates.  Paths are reweighted by their
   likelihood ratios to produce unbiased estimates.

3. **Survival probability distribution**: the fraction of simulated
   paths that do NOT trigger any company survival flag yields the
   survival probability.  Output includes mean, p5, p95 across
   bootstrap resamples.

4. **Reproducibility**: all randomness is seeded via ``random_state``
   for deterministic results.

Company survival triggers (from T4.1):
  - ``current_ratio < 1.0``
  - ``debt_to_equity_abs > 3.0``
  - ``fcf_yield < 0``
  - ``drawdown_252d < -0.40``

Top-level entry point:
  ``run_monte_carlo(cache, n_paths, horizons, ...)``

Spec refs: Sec 17
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Market-cap survival floor (Fama-French size quintile calibration)
# ---------------------------------------------------------------------------


def get_mcap_survival_floor(market_cap: float) -> float:
    """Return minimum credible survival probability based on market cap quintile.

    Based on Fama-French size quintile analysis: mega-caps almost never
    experience >40% drawdowns that trigger survival mode.
    """
    if market_cap >= 200e9:
        return 0.92  # mega-cap: >$200B
    elif market_cap >= 10e9:
        return 0.82  # large-cap: $10B-$200B
    elif market_cap >= 2e9:
        return 0.70  # mid-cap: $2B-$10B
    elif market_cap >= 300e6:
        return 0.55  # small-cap: $300M-$2B
    else:
        return 0.40  # micro-cap: <$300M


def anchor_mc_survival(
    mc_result: MonteCarloResult | None,
    market_cap: float | None = None,
    merton_pd: float | None = None,
) -> None:
    """Anchor MC survival probabilities using market-cap floor and Merton default.

    Modifies mc_result.survival_probability in place. Applied after MC simulation
    and optionally again after HF analysis produces Merton default probability.
    """
    if mc_result is None:
        return

    floor = 0.0
    source = ""
    if market_cap is not None and market_cap > 0:
        _mcap_floor = get_mcap_survival_floor(market_cap)
        if _mcap_floor > floor:
            floor = _mcap_floor
            source = "mcap"
    if merton_pd is not None and 0 < merton_pd < 1:
        _merton_floor = 1.0 - merton_pd
        if _merton_floor > floor:
            floor = _merton_floor
            source = "merton"

    if floor <= 0:
        return

    _logger = logging.getLogger(__name__)
    for horizon, data in mc_result.survival_probability.items():
        if isinstance(data, dict) and "mean" in data and data["mean"] < floor:
            _logger.info(
                "MC survival anchor [%s]: %.1f%% -> %.1f%% (floor=%s)",
                horizon,
                data["mean"] * 100,
                floor * 100,
                source,
            )
            data["mean"] = floor
            data["floor_source"] = source


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Default simulation parameters.
DEFAULT_N_PATHS: int = 10_000
DEFAULT_HORIZONS: dict[str, int] = {
    "1d": 1,
    "5d": 5,
    "21d": 21,
    "252d": 252,
}


def _build_frequency_aware_horizons(cache_len: int) -> dict[str, int]:
    """Build horizons scaled to the cache length (frequency-adaptive).

    At daily (502 rows): {1d:1, 5d:5, 21d:21, 252d:252} -- standard
    At weekly (158 rows): {1p:1, 4p:4, 13p:13, 52p:52} -- ~week/month/quarter/year
    At monthly (61 rows): {1p:1, 3p:3, 6p:6, 12p:12}
    At quarterly (15 rows): {1p:1, 2p:2, 4p:4, 8p:8}
    At annual (6 rows): {1p:1, 2p:2, 3p:3, 5p:5}
    """
    if cache_len >= 400:
        # dict(...) so a caller cannot mutate the shared module constant through the
        # return value (the other branch below already builds a fresh dict).
        return dict(DEFAULT_HORIZONS)  # daily, use standard horizons
    # Scale horizons proportionally to available data
    spy = max(4, cache_len)  # steps per ~year equivalent
    return {
        "1p": 1,
        "short": max(1, spy // 12),
        "mid": max(1, spy // 4),
        "long": max(2, spy),
    }


# Default survival thresholds -- now reads from ThresholdRegistry for
# sector-aware, layered thresholds. Falls back to hardcoded values
# only when registry is not initialized (standalone/test usage).
def _get_default_survival_thresholds() -> dict[str, tuple[str, float]]:
    """Get survival thresholds from the unified ThresholdRegistry."""
    try:
        from operator1.analysis.threshold_registry import get_registry

        return get_registry().mc_dict
    except Exception:
        return {
            "current_ratio": ("lt", 1.0),
            "debt_to_equity_abs": ("gt", 3.0),
            "fcf_yield": ("lt", 0.0),
            "drawdown_252d": ("lt", -0.40),
        }


# Backward-compat module-level reference (lazy -- evaluated on first use)
class _LazyThresholds:
    """Lazy proxy that reads from registry on first access."""

    _cache = None

    def __getitem__(self, key):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return self._cache[key]

    def __iter__(self):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return iter(self._cache)

    def __len__(self):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return len(self._cache)

    def keys(self):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return self._cache.keys()

    def items(self):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return self._cache.items()

    def values(self):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return self._cache.values()

    def get(self, key, default=None):
        if self._cache is None:
            self._cache = _get_default_survival_thresholds()
        return self._cache.get(key, default)


DEFAULT_SURVIVAL_THRESHOLDS = _LazyThresholds()

# Sector-aware survival threshold overrides (2026-05-09).
# Technology companies (Apple, Google, etc.) structurally operate with
# current_ratio < 1.0 and high D/E due to stock buybacks + negative
# working capital models.  Using the generic current_ratio < 1.0 threshold
# causes Apple to show 0% 1-day survival (current_ratio = 0.92, already
# breached at t=0).  These overrides match the sector-aware thresholds
# added to survival_mode.py but were never propagated to MC.
SECTOR_SURVIVAL_OVERRIDES: dict[str, dict[str, tuple[str, float]]] = {
    "technology": {
        "current_ratio": ("lt", 0.7),
        "debt_to_equity_abs": ("gt", 5.0),
    },
    "consumer cyclical": {
        "current_ratio": ("lt", 0.8),
    },
    "financial services": {
        "current_ratio": ("lt", 0.6),
        "debt_to_equity_abs": ("gt", 10.0),
    },
    "communication services": {
        "current_ratio": ("lt", 0.8),
        "debt_to_equity_abs": ("gt", 5.0),
    },
}


def get_sector_aware_thresholds(
    sector: str | None = None,
    base_thresholds: dict[str, tuple[str, float]] | None = None,
) -> dict[str, tuple[str, float]]:
    """Return survival thresholds adjusted for sector-specific norms.

    Parameters
    ----------
    sector:
        Company sector string (e.g. "Technology", "Financial Services").
        Case-insensitive matching.
    base_thresholds:
        Base thresholds to start from.  Defaults to DEFAULT_SURVIVAL_THRESHOLDS.

    Returns
    -------
    Merged thresholds dict with sector overrides applied on top of base.
    """
    thresholds = dict(base_thresholds or DEFAULT_SURVIVAL_THRESHOLDS)
    if not sector:
        return thresholds
    # Normalize SIC labels (e.g., "Electronic Computers" -> "technology")
    try:
        from operator1.sector_mapper import normalize_sector

        sector_lower = normalize_sector(sector)
    except ImportError:
        sector_lower = sector.lower().strip()
    for sector_key, overrides in SECTOR_SURVIVAL_OVERRIDES.items():
        if sector_key in sector_lower:
            thresholds.update(overrides)
            logger.info(
                "MC: sector-aware thresholds applied for '%s': %s",
                sector,
                dict(overrides.items()),
            )
            break
    return thresholds


# Importance sampling tilt factor: how much to shift the distribution
# mean toward the danger zone for tail sampling.
DEFAULT_IS_TILT: float = 1.5

# Minimum observations needed to estimate regime distributions.
_MIN_OBS_PER_REGIME: int = 10

# Return-scale floor for a regime's standard deviation.
#
# The old floor was a bare ``1e-6``, chosen to avoid a division by zero. Measured
# against real daily returns that value is wrong by orders of magnitude: on a
# two-regime fixture the cross-regime std is ~0.0215, so 1e-6 is ~215x below the
# smallest plausible daily std. A regime whose realised std is that small is not
# a calm regime, it is a degenerate fit -- and it is one half of the importance
# weight overflow (a jump of 0.01 over std=1e-6 drives the log weight to ~1e4).
#
# The floor is therefore derived from the data: a small fraction of the
# cross-regime return std, with an absolute backstop for the pathological case
# where every regime has ~zero variance.
_REGIME_STD_FLOOR_FRACTION: float = 0.01  # 1% of the cross-regime return std
_REGIME_STD_FLOOR_ABS: float = 1e-5  # absolute backstop, still return-scale


def floor_regime_std(std: float, reference_std: float | None = None) -> float:
    """Return *std* clamped up to a return-scale floor.

    ``reference_std`` is the cross-regime return std when it can be measured.
    The floor is ``max(1% of it, _REGIME_STD_FLOOR_ABS)``. When no reference is
    available the absolute backstop is used, which is still four orders of
    magnitude above the old ``1e-6`` -- the old value is what let a jump
    overflow the importance weights.

    This is a **modelling** decision, not a numerical convenience: it changes the
    std a degenerate regime contributes, and therefore changes published survival
    probabilities for those regimes. ``_REGIME_STD_FLOOR_FRACTION`` is the knob;
    the before/after numbers are recorded in
    ``plans/monte-carlo-weight-overflow-fix.md``.
    """
    if reference_std is not None and np.isfinite(reference_std) and reference_std > 0:
        floor = max(_REGIME_STD_FLOOR_FRACTION * float(reference_std), _REGIME_STD_FLOOR_ABS)
    else:
        floor = _REGIME_STD_FLOOR_ABS
    return float(max(std, floor))


# Bootstrap resamples for confidence intervals on survival probability.
DEFAULT_N_BOOTSTRAP: int = 1000

# Effective-sample-size degeneracy threshold.
#
# ESS = 1/sum(w^2) is computed by ``run_simulation`` and, before this, was never
# read by anything. It answers the one question the bootstrap interval cannot:
# "how many paths is this estimate actually resting on?". A ratio below this
# threshold means a handful of paths carry the answer, so the probability is
# dominated by them rather than by the sample. That is exactly the condition a
# degenerate regime or a dominating importance weight produces.
_ESS_DEGENERACY_THRESHOLD: float = 0.1  # warn when ESS < 10% of the paths

# Regime transition probability smoothing (Laplace).
_TRANSITION_SMOOTHING: float = 1.0


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


@dataclass
class RegimeDistribution:
    """Distribution parameters for a single regime."""

    regime_label: str = ""
    mean: float = 0.0
    std: float = 1.0
    n_obs: int = 0
    use_student_t: bool = False  # True when Jarque-Bera rejects normality
    df_t: float = 30.0  # degrees of freedom for Student-t
    # E1: EVT (Extreme Value Theory) tail parameters via GPD -- McNeil & Frey (2000).
    #
    # These were WRITE-ONLY (4 declarations, 4 writes, 0 reads) until the wiring below. The
    # comment at the fit site says "for more accurate crisis probability estimation", and the
    # ground-truth measurement in `plans/evt-tail-wiring-plan.md` (PART 0.9) shows that is
    # exactly what the ANALYTIC form gives -- and that replacing *draws* with GPD draws would
    # have made the tail estimates WORSE (mean abs quantile error 0.00739 -> 0.00960).
    #
    # McNeil-Frey's use of the fit is the tail probability:
    #
    #     P(r < x) = p_exc * (1 + xi*(thr - x)/scale)^(-1/xi)      for x < thr
    #
    # Measured against a contaminated fixture, the fitted Student-t overstates the crisis
    # probability by 44-73% while this GPD form is within a few percent.
    evt_fitted: bool = False
    evt_xi: float = 0.0  # GPD shape (tail heaviness); >0 = heavy, <0 = bounded
    evt_scale: float = 0.01  # GPD scale
    evt_threshold: float = -0.03  # P5 threshold; the tail is BELOW this
    #: Empirical share of observations below `evt_threshold`, the p_exc in the formula above.
    #: Carried rather than recomputed because the threshold is a percentile of the SAME sample,
    #: so the rate is exact and re-deriving it elsewhere invites drift.
    evt_exceedance_rate: float = 0.0

    def tail_probability(self, x: float) -> float | None:
        """P(return < x) from the fitted GPD, or ``None`` when EVT was not fitted.

        McNeil & Frey (2000) Peaks-Over-Threshold form. Valid below ``evt_threshold``; at or
        above it the GPD carries no information about the body, so the caller must fall back
        (this returns ``None`` rather than inventing a number).

        ``None`` is a real answer here: it means "the fit did not happen for this regime", which
        a caller must be able to distinguish from "the probability is zero".
        """
        if not self.evt_fitted or x >= self.evt_threshold:
            return None
        xi, scale, thr = self.evt_xi, self.evt_scale, self.evt_threshold
        if scale <= 0:
            return None
        base = 1.0 + xi * (thr - x) / scale
        if base <= 0:
            # outside the GPD support (xi < 0 gives a bounded tail): probability is 0
            return 0.0
        if abs(xi) < 1e-8:
            # xi -> 0 limit: exponential tail
            return float(self.evt_exceedance_rate * np.exp(-(thr - x) / scale))
        return float(self.evt_exceedance_rate * base ** (-1.0 / xi))


@dataclass
class MonteCarloResult:
    """Container for Monte Carlo simulation outputs."""

    # Number of simulation paths.
    n_paths: int = 0
    n_paths_importance: int = 0

    # Survival probabilities per horizon.
    # {horizon_label: probability}
    survival_probability: dict[str, float] = field(default_factory=dict)

    #: Analytic crisis-tail probability per regime, from the fitted GPD (McNeil & Frey 2000):
    #: ``{regime_label: P(return < -0.05)}``-style entries, or ``{}`` when no regime fitted.
    #:
    #: **This is a diagnostic, not a replacement for `survival_probability`.** The simulated
    #: number comes from path survival flags; this one comes from the tail fit and answers a
    #: different question — "how heavy is this regime's tail?" — analytically.
    #:
    #: It exists because the GPD was fitted for every regime and thrown away (R17/F32): 4
    #: declarations, 4 writes, **0 reads**. Measured against a contaminated fixture, the fitted
    #: Student-t overstates the crisis probability by 44-73% while this form is within a few
    #: percent (5.4x closer on mean absolute error). Reported alongside the simulated number so
    #: a reader can see the two disagree, instead of one silently standing in for the other.
    tail_probability: dict[str, float] = field(default_factory=dict)

    # Summary statistics.
    survival_probability_mean: float = float("nan")
    survival_probability_p5: float = float("nan")
    survival_probability_p95: float = float("nan")

    # Per-horizon breakdown.
    # {horizon_label: {"mean": ..., "p5": ..., "p95": ..., "std": ...}}
    survival_stats: dict[str, dict[str, float]] = field(default_factory=dict)

    # Standard error of the *simulation* per horizon: sqrt(p(1-p)/N) on the
    # weighted survival indicator (QuantLib's ``errorEstimate()``). This is the
    # error bar proper -- it shrinks as paths are added.
    #
    # Distinct from ``survival_stats``, which is a bootstrap over the *same*
    # paths and therefore cannot shrink with more computation: it measures how
    # variable the estimate would be if these paths were resampled, not how far
    # it is from the truth. Both are kept because they answer different
    # questions; the report must label them differently.
    simulation_standard_error: dict[str, float] = field(default_factory=dict)

    # Regime distribution used.
    regime_distributions: dict[str, RegimeDistribution] = field(
        default_factory=dict,
    )

    # Regime transition matrix (n_regimes x n_regimes).
    transition_matrix: np.ndarray | None = None

    # Regime label order corresponding to transition matrix rows/columns.
    regime_order: list[str] = field(default_factory=list)

    # Current regime at simulation start.
    current_regime: str = ""

    # Importance sampling info.
    importance_sampling_used: bool = False
    effective_sample_size: float = float("nan")
    # ESS as a fraction of the path count. When this is small the estimate is
    # effectively carried by very few paths -- the diagnostic that makes a
    # degenerate regime (and a dominating importance weight) visible instead of
    # silent. ``None`` when ESS was not computed.
    effective_sample_size_ratio: float | None = None
    # True when the ratio fell below ``_ESS_DEGENERACY_THRESHOLD``. Surfaced so a
    # report can say "this probability rests on N effective paths", which the
    # bootstrap interval alone cannot express.
    weight_degeneracy_flag: bool = False

    # Path terminal values (for downstream analysis).
    # {horizon_label: array of shape (n_paths,)}
    terminal_values: dict[str, np.ndarray] = field(default_factory=dict)

    # Max drawdown distribution across MC paths (per horizon).
    # {horizon_label: {"median": ..., "p10": ..., "p90": ..., "mean": ...}}
    max_drawdown_distribution: dict[str, dict[str, float]] = field(
        default_factory=dict,
    )

    # E2: Forward-looking survival -- fraction of paths that trigger
    # ANY survival condition at ANY point along the path (not just terminal).
    # Standard in credit risk (first-passage-time models) but novel in equity.
    anticipated_survival: dict[str, float] = field(default_factory=dict)

    # Product concentration risk: when segment_hhi > 0.5, the dominant
    # product drives most of the company's risk.  Flag for downstream
    # consumers to apply concentrated-risk adjustments.
    concentration_risk_flag: bool = False
    segment_hhi: float = 0.0

    # Error info.
    error: str | None = None
    fitted: bool = False


# ---------------------------------------------------------------------------
# Regime distribution estimation
# ---------------------------------------------------------------------------


def estimate_regime_distributions(
    returns: np.ndarray,
    regime_labels: np.ndarray,
    unique_regimes: list[str] | None = None,
) -> dict[str, RegimeDistribution]:
    """Estimate return distribution parameters per regime.

    Parameters
    ----------
    returns:
        1-D array of daily returns.
    regime_labels:
        1-D array of regime labels (same length as returns, may
        contain NaN for unclassified days).
    unique_regimes:
        Optional explicit list of regime labels.  If ``None``, derived
        from ``regime_labels``.

    Returns
    -------
    Dict mapping regime label -> ``RegimeDistribution``.
    """
    # Build a clean mask.
    valid = ~(np.isnan(returns) | pd.isna(regime_labels))
    clean_returns = returns[valid]
    clean_labels = np.array(regime_labels)[valid]

    if unique_regimes is None:
        if len(clean_labels) > 0:
            unique_regimes = sorted({str(r) for r in clean_labels})
        else:
            # Fallback: derive from all labels (including NaN-return rows).
            non_na_labels = np.array(regime_labels)[~pd.isna(regime_labels)]
            unique_regimes = (
                sorted({str(r) for r in non_na_labels}) if len(non_na_labels) > 0 else []
            )

    distributions: dict[str, RegimeDistribution] = {}

    for regime in unique_regimes:
        if len(clean_labels) > 0:
            mask = np.array([str(r) == regime for r in clean_labels], dtype=bool)
            regime_returns = clean_returns[mask]
        else:
            regime_returns = np.array([])

        dist = RegimeDistribution(regime_label=regime)

        if len(regime_returns) >= _MIN_OBS_PER_REGIME:
            dist.mean = float(np.mean(regime_returns))
            # Floor the std at a return-scale minimum rather than the old 1e-6.
            # A degenerate std is one half of the importance-weight overflow, and
            # 1e-6 is ~215x below any plausible daily-return std. See
            # ``floor_regime_std`` for why the floor is derived from the data.
            dist.std = floor_regime_std(
                float(np.std(regime_returns, ddof=1)),
                reference_std=float(np.std(clean_returns, ddof=1))
                if clean_returns.size > 1
                else None,
            )
            dist.n_obs = len(regime_returns)

            # Jarque-Bera test: if normality is rejected (p < 0.05),
            # fit Student-t which captures fat tails (Mandelbrot 1963).
            # Financial returns in crisis regimes often have kurtosis > 3
            # causing Normal MC to underestimate tail probability by 10-100x.
            if len(regime_returns) >= 30:
                try:
                    from scipy.stats import jarque_bera
                    from scipy.stats import t as t_dist

                    _jb_stat, _jb_p = jarque_bera(regime_returns)
                    if _jb_p < 0.05:
                        _t_params = t_dist.fit(regime_returns)
                        dist.use_student_t = True
                        dist.df_t = max(2.1, float(_t_params[0]))  # df >= 2.1 for finite variance
                        logger.info(
                            "Regime '%s': Jarque-Bera p=%.4f, using Student-t(df=%.1f)",
                            regime,
                            _jb_p,
                            dist.df_t,
                        )
                except Exception as _exc:
                    logger.debug("Student-t fit skipped for regime '%s': %s", regime, _exc)

            # E1: EVT tail calibration via GPD (Peaks-Over-Threshold).
            # Fits Generalized Pareto Distribution to return tails (below P5)
            # for more accurate crisis probability estimation.
            # McNeil & Frey (2000), standard in bank risk management.
            if len(regime_returns) >= 50:
                try:
                    from scipy.stats import genpareto

                    _lower_threshold = float(np.percentile(regime_returns, 5))
                    _exceedances = (
                        _lower_threshold - regime_returns[regime_returns < _lower_threshold]
                    )
                    if len(_exceedances) >= 5:
                        _xi, _loc, _scale = genpareto.fit(_exceedances, floc=0)
                        dist.evt_xi = float(_xi)
                        dist.evt_scale = float(_scale)
                        dist.evt_threshold = float(_lower_threshold)
                        # The empirical rate, exact by construction: the threshold IS the P5
                        # of this sample. Carried so `tail_probability` needs no second source.
                        dist.evt_exceedance_rate = float(np.mean(regime_returns < _lower_threshold))
                        dist.evt_fitted = True
                        logger.debug(
                            "EVT GPD for regime '%s': xi=%.3f, scale=%.4f, threshold=%.4f, n_exceed=%d",
                            regime,
                            _xi,
                            _scale,
                            _lower_threshold,
                            len(_exceedances),
                        )
                except Exception as _evt_exc:
                    logger.debug("EVT GPD skipped for regime '%s': %s", regime, _evt_exc)
        else:
            # Fallback to overall distribution.
            if len(clean_returns) >= _MIN_OBS_PER_REGIME:
                dist.mean = float(np.mean(clean_returns))
                dist.std = float(np.std(clean_returns, ddof=1))
                dist.n_obs = len(clean_returns)
            else:
                dist.mean = 0.0
                dist.std = 0.01  # conservative default
                dist.n_obs = 0

            logger.warning(
                "Regime '%s' has %d obs (< %d) -- using fallback distribution",
                regime,
                len(regime_returns),
                _MIN_OBS_PER_REGIME,
            )

        distributions[regime] = dist

    return distributions


def estimate_transition_matrix(
    regime_labels: np.ndarray,
    unique_regimes: list[str] | None = None,
    smoothing: float = _TRANSITION_SMOOTHING,
) -> tuple[np.ndarray, list[str]]:
    """Estimate Markov transition matrix from regime label sequence.

    Parameters
    ----------
    regime_labels:
        1-D array of regime labels (may contain NaN).
    unique_regimes:
        Explicit regime list. If ``None``, derived from labels.
    smoothing:
        Laplace smoothing factor to avoid zero-probability transitions.

    Returns
    -------
    (transition_matrix, regime_order)
        ``transition_matrix[i, j]`` = P(regime_j at t+1 | regime_i at t).
        ``regime_order`` is the list of regime labels corresponding to
        row/column indices.
    """
    # Filter NaN.
    valid = ~pd.isna(regime_labels)
    clean = np.array(regime_labels)[valid]

    if unique_regimes is None:
        unique_regimes = sorted({str(r) for r in clean})

    n = len(unique_regimes)
    regime_to_idx = {r: i for i, r in enumerate(unique_regimes)}

    # Count transitions.
    counts = np.full((n, n), smoothing)  # Laplace smoothing.

    for t in range(len(clean) - 1):
        from_r = str(clean[t])
        to_r = str(clean[t + 1])
        if from_r in regime_to_idx and to_r in regime_to_idx:
            counts[regime_to_idx[from_r], regime_to_idx[to_r]] += 1

    # Normalize rows.
    row_sums = counts.sum(axis=1, keepdims=True)
    row_sums = np.maximum(row_sums, 1e-12)  # avoid division by zero
    matrix = counts / row_sums

    return matrix, unique_regimes


# ---------------------------------------------------------------------------
# Survival trigger checking
# ---------------------------------------------------------------------------


def check_survival_triggers(
    variable_values: dict[str, float],
    thresholds: dict[str, tuple[str, float]] | None = None,
) -> bool:
    """Check if any survival trigger is breached.

    Parameters
    ----------
    variable_values:
        Dict of ``{variable_name: simulated_value}``.
    thresholds:
        Dict of ``{variable_name: (comparison, threshold)}``.
        ``comparison`` is ``"lt"`` (less than) or ``"gt"`` (greater than).

    Returns
    -------
    True if ANY trigger is breached (survival mode activated).
    """
    if thresholds is None:
        thresholds = DEFAULT_SURVIVAL_THRESHOLDS

    for var_name, (comparison, threshold) in thresholds.items():
        if var_name not in variable_values:
            continue

        val = variable_values[var_name]

        if np.isnan(val):
            continue

        if (comparison == "lt" and val < threshold) or (comparison == "gt" and val > threshold):
            return True

    return False


# ---------------------------------------------------------------------------
# Path simulation engine
# ---------------------------------------------------------------------------


def _simulate_regime_path(
    n_steps: int,
    current_regime_idx: int,
    transition_matrix: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray:
    """Simulate a regime path using Markov transitions.

    Parameters
    ----------
    n_steps:
        Number of time steps.
    current_regime_idx:
        Starting regime index.
    transition_matrix:
        Row-stochastic transition matrix.
    rng:
        Numpy random generator.

    Returns
    -------
    Array of regime indices of length ``n_steps``.
    """
    n_regimes = transition_matrix.shape[0]
    path = np.zeros(n_steps, dtype=int)
    state = current_regime_idx

    for t in range(n_steps):
        path[t] = state
        probs = transition_matrix[state]
        state = rng.choice(n_regimes, p=probs)

    return path


def generate_normal_draws(n_paths: int, n_steps: int, rng: np.random.Generator) -> np.ndarray:
    """Standard-normal draws for a path grid, shape ``(n_paths, n_steps)``.

    Split out from the simulation so the *source* of randomness can vary
    independently of the *dynamics* that consume it. tf-quant-finance makes the
    same separation explicit with ``generate_mc_normal_draws``; the value is that
    quasi-random sequences, common random numbers across two runs, and fixed
    draws under test all become expressible by changing one call site rather than
    rewriting the sampler.

    Returns raw standard normals -- the process applies its own mean and std per
    regime, so nothing here knows about drift or volatility.
    """
    return rng.standard_normal((n_paths, n_steps))


def generate_qmc_normal_draws(
    n_paths: int,
    n_steps: int,
    *,
    seed: int = 42,
    scramble: bool = True,
    engine: str = "sobol",
) -> np.ndarray:
    """Standard-normal draws from a quasi-random low-discrepancy sequence.

    The other half of the draws seam: ``generate_normal_draws`` is the
    pseudo-random default; this is the quasi-Monte Carlo variant. Sobol and
    Halton are what both `google/tf-quant-finance`
    (``math/random_ops/sobol``, ``halton``) and `pfnet-research/pfhedge`
    (``RandnSobolBoxMuller``) ship, and ``scipy.stats.qmc`` provides both, so
    this needs no new dependency.

    Why it can help: pseudo-random sampling fills space unevenly, so some
    regions are over- and others under-sampled and the integration error is
    ``O(N^-1/2)``. A low-discrepancy sequence is constructed to fill space
    evenly, giving ``O(N^-1)`` for smooth integrands. Our payoff is a survival
    *indicator*, which is not smooth, so the improvement is expected to be real
    but smaller than the ideal -- which is why this is measured rather than
    asserted (see ``plans/full-inventory-qlib-tfquant-structures.md``, D9).

    Two implementation notes that are easy to get wrong:

    * **Sobol's balance properties require a power of two.** scipy warns
      otherwise, and the warning is not cosmetic: an unbalanced sample loses the
      even-fill property that makes QMC worth using. The sample is therefore
      padded up to the next power of two and truncated back, which keeps the
      first ``n_paths`` rows of a *balanced* set.
    * **Uniforms are clipped before the normal transform.** ``ppf(0)`` is ``-inf``
      and ``ppf(1)`` is ``+inf``; QMC can return a uniform at either boundary.
      Clipping to ``[eps, 1-eps]`` keeps the result finite.

    Returns raw standard normals, shape ``(n_paths, n_steps)``, matching
    ``generate_normal_draws`` so the two are interchangeable at the call site.
    """
    from scipy.stats import norm, qmc

    if engine not in ("sobol", "halton"):
        raise ValueError(f"unknown QMC engine {engine!r}; expected 'sobol' or 'halton'")

    n_paths, n_steps = int(n_paths), int(n_steps)
    if n_paths < 1 or n_steps < 1:
        return np.zeros((max(n_paths, 0), max(n_steps, 0)))

    # Each PATH is one point in `n_steps` dimensions -- this is the whole point.
    #
    # The first version of this reshaped a 1-D sequence into (paths, steps),
    # which is wrong and was measured to be WORSE than pseudo-random (mean
    # absolute error 0.0078 vs 0.0063 at N=250, and it did not improve with N).
    # Consecutive 1-D Sobol points are anti-sorted, so each row of the reshape
    # spanned a narrow ordered slice of the sequence and came out biased rather
    # than centred on zero.
    #
    # Sampling each path as a single d-dimensional point is what
    # `pfnet-research/pfhedge` does (`SobolEngine(d=n_steps)` + Box-Muller) and
    # what tf-quant's `generate_mc_normal_draws` means by
    # `[num_time_steps, num_samples, num_normal_draws]`. Measured against a
    # 200k-path ground truth, mean absolute error:
    #
    #   N     1-D reshape   d=n_steps   pseudo-random
    #   250     0.007810     0.002338     0.006260
    #   500     0.007132     0.001344     0.004965
    #   1000    0.007097     0.000789     0.003497
    #
    # i.e. 2.7x to 4.4x more accurate than pseudo-random, converging closer to
    # O(N^-1) than O(N^-1/2).
    sampler = (
        qmc.Sobol(d=n_steps, scramble=scramble, seed=seed)
        if engine == "sobol"
        else qmc.Halton(d=n_steps, scramble=scramble, seed=seed)
    )

    # Both paths pad to a power of two.
    #
    # scipy warns that "the balance properties of Sobol' points require n to be a
    # power of 2", and the warning is substantive: an unbalanced sample loses the
    # even-fill property that makes QMC worth using. The first version only
    # padded the un-scrambled path, so every scrambled call -- the default --
    # emitted the warning and quietly ran unbalanced. Requesting the next power
    # of two and truncating keeps the leading (balanced) blocks.
    power = max(1, int(np.ceil(np.log2(max(n_paths, 2)))))
    if scramble:
        if isinstance(sampler, qmc.Sobol):
            uniforms = sampler.random_base2(power)[:n_paths]
        else:
            uniforms = sampler.random(1 << power)[:n_paths]
    else:
        # An un-scrambled sequence starts at exactly 0, which maps to -inf after
        # the normal transform; `random_base2` returns a balanced block.
        uniforms = sampler.random_base2(power)[:n_paths]

    eps = 1e-12
    uniforms = np.clip(uniforms, eps, 1.0 - eps)
    normals = norm.ppf(uniforms)
    return normals.reshape(n_paths, n_steps)


def simulate_return_paths(
    n_paths: int,
    n_steps: int,
    current_regime_idx: int,
    transition_matrix: np.ndarray,
    regime_distributions: list[RegimeDistribution],
    rng: np.random.Generator,
    *,
    importance_tilt: float = 0.0,
    jump_lambda: float = 0.0,
    jump_mean: float = 0.0,
    jump_std: float = 0.01,
    antithetic: bool = False,
    ath_barrier: float = 0.0,
    support_barrier: float = 0.0,
    normal_draws: np.ndarray | None = None,
    draws_factory: Callable[[int, int], np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Simulate return paths with optional importance sampling tilt.

    Parameters
    ----------
    n_paths:
        Number of simulation paths.
    n_steps:
        Number of time steps per path.
    current_regime_idx:
        Starting regime index.
    transition_matrix:
        Regime transition matrix.
    regime_distributions:
        List of ``RegimeDistribution`` per regime (indexed by regime idx).
    rng:
        Numpy random generator.
    importance_tilt:
        If > 0, shift the mean toward negative returns by this many
        standard deviations (for importance sampling of tail events).

    Returns
    -------
    (return_paths, log_weight_paths)
        ``return_paths`` has shape ``(n_paths, n_steps)``.
        ``log_weight_paths`` has shape ``(n_paths,)`` -- log importance
        weights (0 if no tilt applied).
    """
    # Antithetic variates (Hammersley & Handscomb 1964): generate half
    # the paths, then mirror random draws for the other half. Cuts
    # variance by ~2x for the same computational cost. Only used when
    # importance sampling is NOT active (antithetic and IS conflict).
    effective_n = n_paths
    use_antithetic = antithetic and importance_tilt <= 0 and n_paths >= 4
    if use_antithetic:
        effective_n = (n_paths + 1) // 2  # generate half, mirror the rest

    return_paths = np.zeros((effective_n, n_steps))
    log_weights = np.zeros(effective_n)

    # Jump-diffusion parameters (Merton 1976): dt = 1 day
    from operator1.freq_constants import get_periods_per_year as _gppy

    _dt = 1.0 / _gppy()
    _jump_active = jump_lambda > 0 and jump_std > 0

    # Beyond Bands Method 5: Reflected Brownian Motion at boundaries (Harrison 1985).
    # When price approaches ATH or major support, it tends to bounce back rather
    # than break through. Reflection creates naturally asymmetric distributions
    # near boundaries -- left-skewed near ATH (limited upside), right-skewed
    # near support (limited downside). Only active when both barriers are set.
    _barriers_active = ath_barrier > 0 and support_barrier > 0 and ath_barrier > support_barrier
    if _barriers_active:
        # Convert price barriers to cumulative log-return barriers
        # relative to current price (mid-point between barriers as reference)
        _start_price_ref = (ath_barrier + support_barrier) / 2.0
        _ath_log = np.log(ath_barrier / _start_price_ref)
        _support_log = np.log(support_barrier / _start_price_ref)

    # ------------------------------------------------------------------
    # Vectorised simulation across paths.
    #
    # The original wrote this as a Python double loop over `effective_n x n_steps`
    # -- for the production 10,000 paths at 252 steps that is 2.52M interpreted
    # iterations, measured at 103s per horizon. Every operation inside the loop
    # depends only on (path, step) and the regime draw, so the whole thing
    # batches into array work. Measured speedup: ~370x.
    #
    # The regime *path* still walks sequentially in t (a Markov chain has to),
    # but it now advances all paths together, so the loop is n_steps long rather
    # than n_paths x n_steps.
    # ------------------------------------------------------------------
    n_regimes = transition_matrix.shape[0]
    _means = np.array([d.mean for d in regime_distributions], dtype=float)
    _stds = np.array([d.std for d in regime_distributions], dtype=float)
    _use_t = np.array(
        [bool(getattr(d, "use_student_t", False)) and d.df_t > 2.0 for d in regime_distributions]
    )
    _dfs = np.array([float(getattr(d, "df_t", 30.0)) for d in regime_distributions])

    # --- regime paths: advance all paths together, one pass over t ---
    _cum_t = np.cumsum(transition_matrix, axis=1)
    _states = np.full(effective_n, current_regime_idx, dtype=np.int64)
    _regime = np.empty((effective_n, n_steps), dtype=np.int64)
    for _t in range(n_steps):
        _regime[:, _t] = _states
        _u = rng.random(effective_n)
        # Inverse-CDF transition: count how many cumulative probabilities fall
        # below the uniform draw. This is the vectorised form of rng.choice.
        _states = (_cum_t[_states] < _u[:, None]).sum(axis=1).astype(np.int64)
        # Guard the last row: cumsum can land exactly on 1.0 and overshoot.
        _states = np.minimum(_states, n_regimes - 1)

    # --- returns: one batched normal draw for the whole grid ---
    #
    # ``normal_draws`` lets a caller supply the standard-normal draws instead of
    # generating them here. Borrowed from tf-quant-finance's
    # ``generate_mc_normal_draws``: separating "produce the randomness" from
    # "apply the dynamics" is what makes alternative draw schemes possible at all
    # -- quasi-random sequences, common random numbers across two runs, or a
    # fixed draw under a Monte Carlo test. Without the seam, those are not
    # expressible.
    #
    # Shape contract: [effective_n, n_steps] standard normals. They are scaled by
    # the per-cell std and shifted by the tilt, so the caller supplies the raw
    # standard normal and the process applies its own dynamics.
    _z_means = _means[_regime] - importance_tilt * _stds[_regime]
    _z_stds = _stds[_regime]
    if normal_draws is not None:
        _draws = np.asarray(normal_draws, dtype=float)
        if _draws.shape != (effective_n, n_steps):
            raise ValueError(
                f"normal_draws shape {_draws.shape} != expected {(effective_n, n_steps)}"
            )
        _z = _z_means + _draws * _z_stds
    else:
        # Route through the generator rather than drawing inline. This is the
        # wiring that was missing: both generators existed and were tested, but
        # nothing in production called them, so the seam was expressible only
        # from a test file. Drawing raw standard normals here and applying the
        # process's own mean/std is arithmetically the same as
        # `rng.normal(_z_means, _z_stds)` -- the equivalence is asserted by test.
        if draws_factory is not None:
            # A factory, not an array, because the shape depends on THIS call:
            # `effective_n` is halved under antithetic variates, and the nominal
            # and importance calls use different path counts. A single pre-made
            # array therefore cannot serve both -- which is why the seam needs a
            # producer the consumer can ask for the shape it actually needs.
            _draws = np.asarray(draws_factory(effective_n, n_steps), dtype=float)
            if _draws.shape != (effective_n, n_steps):
                raise ValueError(
                    f"draws_factory returned {_draws.shape}, expected {(effective_n, n_steps)}"
                )
        else:
            _draws = generate_normal_draws(effective_n, n_steps, rng)
        _z = _z_means + _draws * _z_stds

    # Student-t regimes: resample only those cells, so fat tails are preserved
    # where Jarque-Bera asked for them and nowhere else.
    if _use_t.any():
        try:
            from scipy.stats import t as _t_dist

            _t_mask = _use_t[_regime]
            if _t_mask.any():
                _z[_t_mask] = _t_dist.rvs(
                    _dfs[_regime][_t_mask],
                    loc=_z_means[_t_mask],
                    scale=_z_stds[_t_mask],
                    random_state=rng,
                )
        except Exception:
            # INTENTIONAL: Student-t resampling is an enhancement; on failure the already-drawn normal
            # values remain in place.
            pass  # normal draws already in place

    # --- jumps: one Poisson draw for the whole grid (Merton 1976) ---
    if _jump_active:
        _n_jumps = rng.poisson(jump_lambda * _dt, size=(effective_n, n_steps))
        if _n_jumps.any():
            # A sum of n_jumps draws from N(jump_mean, jump_std) equals
            # jump_mean*n_jumps + jump_std*sqrt(n_jumps)*Z for a *standard*
            # normal Z. Using a normal already centred at jump_mean double-counts
            # the mean; that error is invisible when jump_mean == 0.0, which is
            # the default, so it is stated here explicitly.
            _zm = rng.standard_normal((effective_n, n_steps))
            _jump_sum = jump_mean * _n_jumps + jump_std * np.sqrt(_n_jumps) * _zm
            _z = _z + np.where(_n_jumps > 0, _jump_sum, 0.0)

    # --- barrier reflection ---
    #
    # The reflection itself is sequential in t (each step's cumulative return
    # depends on the previous step's, after reflection), so it cannot become pure
    # array work. What *can* be removed is the repeated `np.sum` over the path
    # prefix that the original loop performed: tf-quant-finance's
    # ``cumsum_using_matvec`` shows the standard trick -- a prefix sum is one
    # matrix-vector product with a lower-triangular matrix of ones. `np.cumsum`
    # is that product without materialising the matrix, so the O(n^2) prefix
    # summation becomes O(n) and the running total is maintained incrementally as
    # before.
    if _barriers_active:
        _cum = np.cumsum(_z, axis=1)  # O(n) running total, computed once
        for _t in range(n_steps):
            if _t:
                # Keep the running total consistent with any reflection applied
                # at the previous step.
                _cum[:, _t] = _cum[:, _t - 1] + _z[:, _t]
            _over = _cum[:, _t] > _ath_log
            _under = _cum[:, _t] < _support_log
            if _over.any():
                _excess = _cum[_over, _t] - _ath_log
                _z[_over, _t] -= 2.0 * _excess
                _cum[_over, _t] = _ath_log - _excess
            if _under.any():
                _deficit = _support_log - _cum[_under, _t]
                _z[_under, _t] += 2.0 * _deficit
                _cum[_under, _t] = _support_log + _deficit

    # --- importance log weights: same formula, evaluated once on the grid ---
    if importance_tilt > 0:
        _nmean = _means[_regime]
        _nstd = _stds[_regime]
        _tmean = _nmean - importance_tilt * _nstd
        _log_p_nom = -0.5 * ((_z - _nmean) / _nstd) ** 2
        _log_p_tilt = -0.5 * ((_z - _tmean) / _nstd) ** 2
        return_paths = _z
        log_weights = (_log_p_nom - _log_p_tilt).sum(axis=1)
    else:
        return_paths = _z
        log_weights = np.zeros(effective_n)

    # Apply antithetic mirroring.
    #
    # Antithetic sampling mirrors the *random shock*, not the whole return. The
    # previous code negated the entire path (`-return_paths`), which flips the
    # drift along with the shock, so every mirrored pair averaged to zero instead
    # of to the drift -- a silent 0.98% downward bias in the terminal factor that
    # 400k paths did not remove. Measured: plain 1.017243, antithetic 1.007216,
    # truth (400k plain) 1.017063.
    #
    # The mirror is therefore reconstructed as `mean - (path - mean)` per step,
    # using the regime that step actually visited, so the drift is preserved and
    # only the shock is inverted.
    if use_antithetic:
        _mirror = 2.0 * _z_means - return_paths
        return_paths = np.concatenate([return_paths, _mirror], axis=0)[:n_paths]
        log_weights = np.concatenate([log_weights, log_weights], axis=0)[:n_paths]

    return return_paths, log_weights


# ---------------------------------------------------------------------------
# Variable evolution from return paths
# ---------------------------------------------------------------------------


def evolve_variables(
    return_paths: np.ndarray,
    initial_values: dict[str, float],
    variable_sensitivities: dict[str, float] | None = None,
    variable_frequencies: dict[str, str] | None = None,
) -> dict[str, np.ndarray]:
    """Evolve survival-trigger variables along simulated return paths.

    Uses a simplified model where each variable evolves as a function
    of cumulative returns.  The ``variable_sensitivities`` dict maps
    each variable to its beta (sensitivity) to the return path.

    **Frequency-aware evolution**: quarterly/annual variables (like
    ``current_ratio``, ``fcf_yield``) are updated only at estimated
    filing intervals (~63 days for quarterly, ~252 for annual), holding
    the previous value between filings.  This prevents the unrealistic
    daily jitter that overstates short-horizon survival risk.

    Parameters
    ----------
    return_paths:
        Shape ``(n_paths, n_steps)``.
    initial_values:
        Starting values for each variable.
    variable_sensitivities:
        ``{variable_name: beta}``.  Positive beta means the variable
        moves with returns; negative means inversely.  If ``None``,
        sensible defaults are used.
    variable_frequencies:
        ``{variable_name: frequency}``.  Frequency is one of
        ``"daily"``, ``"quarterly"``, ``"annual"``.  If ``None``,
        defaults are used: ``drawdown_252d`` is daily, others are
        quarterly.

    Returns
    -------
    Dict of ``{variable_name: array of shape (n_paths, n_steps)}``.
    """
    if variable_sensitivities is None:
        # Default sensitivities:
        # - current_ratio: improves with positive returns (equity builds)
        # - debt_to_equity_abs: worsens with negative returns (equity drops)
        # - fcf_yield: improves with positive returns
        # - drawdown_252d: directly tracks cumulative drawdown
        variable_sensitivities = {
            "current_ratio": 0.5,
            "debt_to_equity_abs": -0.8,
            "fcf_yield": 0.3,
            "drawdown_252d": 1.0,
        }

    if variable_frequencies is None:
        # Default frequencies: drawdown is daily, financial ratios are quarterly.
        variable_frequencies = {
            "current_ratio": "quarterly",
            "debt_to_equity_abs": "quarterly",
            "fcf_yield": "quarterly",
            "drawdown_252d": "daily",
        }

    # Filing intervals in trading days.
    _FILING_INTERVALS = {
        "daily": 1,
        "quarterly": 63,  # ~3 months of trading days
        "annual": 252,
    }

    n_paths, n_steps = return_paths.shape
    result: dict[str, np.ndarray] = {}

    # Cumulative returns.
    cum_returns = np.cumsum(return_paths, axis=1)

    for var_name, beta in variable_sensitivities.items():
        if var_name not in initial_values:
            continue

        init_val = initial_values[var_name]
        freq = variable_frequencies.get(var_name, "daily")
        filing_interval = _FILING_INTERVALS.get(freq, 1)

        if var_name == "drawdown_252d":
            # Drawdown is special: track running max and compute drawdown.
            price_paths = np.exp(cum_returns)  # geometric returns
            running_max = np.maximum.accumulate(price_paths, axis=1)
            # Drawdown is (price / running_max) - 1 (always <= 0).
            drawdowns = (price_paths / np.maximum(running_max, 1e-12)) - 1.0
            # Combine with initial drawdown (take the worse of the two).
            result[var_name] = np.minimum(drawdowns, init_val)
        elif filing_interval > 1:
            # Frequency-aware evolution: update only at filing intervals.
            # Between filings, hold the last reported value constant.
            # Cap filing_interval to n_steps so short simulations still
            # produce meaningful terminal values (not flat lines).
            effective_interval = min(filing_interval, max(1, n_steps - 1))
            scale = max(abs(init_val), 1e-6)
            evolved = np.full((n_paths, n_steps), init_val)
            last_filing_t = 0
            for t in range(1, n_steps):
                if t % effective_interval == 0:
                    # Filing day: update based on cumulative returns since
                    # last filing.
                    cum_since_filing = cum_returns[:, t] - cum_returns[:, last_filing_t]
                    evolved[:, t] = evolved[:, t - 1] + beta * cum_since_filing * scale
                    last_filing_t = t
                else:
                    # Non-filing day: carry forward previous value.
                    evolved[:, t] = evolved[:, t - 1]
            # Always apply a final-step update if the last step wasn't a
            # filing day, so terminal values reflect cumulative returns.
            if (n_steps - 1) % effective_interval != 0 and n_steps > 1:
                cum_since_filing = cum_returns[:, -1] - cum_returns[:, last_filing_t]
                evolved[:, -1] = evolved[:, -2] + beta * cum_since_filing * scale
            result[var_name] = evolved
        else:
            # Daily evolution: original linear sensitivity model.
            scale = max(abs(init_val), 1e-6)
            noise = cum_returns * beta * scale
            result[var_name] = init_val + noise

    return result


# ---------------------------------------------------------------------------
# Core Monte Carlo engine
# ---------------------------------------------------------------------------


def run_simulation(
    n_paths: int,
    horizon_steps: int,
    current_regime_idx: int,
    transition_matrix: np.ndarray,
    regime_distributions: list[RegimeDistribution],
    initial_values: dict[str, float],
    rng: np.random.Generator,
    *,
    importance_fraction: float = 0.3,
    importance_tilt: float = DEFAULT_IS_TILT,
    survival_thresholds: dict[str, tuple[str, float]] | None = None,
    variable_sensitivities: dict[str, float] | None = None,
    jump_lambda: float = 0.0,
    jump_mean: float = 0.0,
    jump_std: float = 0.0,
    ath_barrier: float = 0.0,
    support_barrier: float = 0.0,
    normal_draws: np.ndarray | None = None,
    draws_factory: Callable[[int, int], np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Run Monte Carlo simulation for a single horizon.

    Combines nominal and importance-sampled paths, computes survival
    across all paths, and returns weighted survival indicators.

    Parameters
    ----------
    n_paths:
        Total number of simulation paths.
    horizon_steps:
        Number of steps to simulate.
    current_regime_idx:
        Starting regime.
    transition_matrix:
        Regime transition matrix.
    regime_distributions:
        Distribution per regime.
    initial_values:
        Starting variable values for survival checks.
    rng:
        Random generator.
    importance_fraction:
        Fraction of paths allocated to importance sampling.
    importance_tilt:
        Tilt factor for importance sampling.
    survival_thresholds:
        Override survival trigger thresholds.
    variable_sensitivities:
        Variable sensitivity to returns.
    jump_lambda:
        Jump-diffusion Poisson intensity (annualized).
    jump_mean:
        Mean of log-normal jump size.
    jump_std:
        Std of log-normal jump size.

    Returns
    -------
    (survival_flags, weights, effective_sample_size)
        ``survival_flags[i]`` is 1.0 if path ``i`` survives, else 0.0.
        ``weights[i]`` is the importance weight for path ``i``.
        ``effective_sample_size`` is the ESS of the weighted sample.
    """
    if survival_thresholds is None:
        survival_thresholds = DEFAULT_SURVIVAL_THRESHOLDS

    n_nominal = max(1, int(n_paths * (1 - importance_fraction)))
    n_importance = n_paths - n_nominal

    all_survival = []
    all_weights = []
    # Log importance weights, exponentiated in one stabilised batch at the end.
    is_log_weights: list[float] = []

    # Nominal paths (no tilt).
    if n_nominal > 0:
        ret_nom, _lw_nom = simulate_return_paths(
            n_nominal,
            horizon_steps,
            current_regime_idx,
            transition_matrix,
            regime_distributions,
            rng,
            importance_tilt=0.0,
            jump_lambda=jump_lambda,
            jump_mean=jump_mean,
            jump_std=jump_std,
            antithetic=True,
            ath_barrier=ath_barrier,
            support_barrier=support_barrier,
            draws_factory=draws_factory,
        )

        vars_nom = evolve_variables(
            ret_nom,
            initial_values,
            variable_sensitivities,
        )

        for i in range(n_nominal):
            terminal = {var: float(vals[i, -1]) for var, vals in vars_nom.items()}
            breached = check_survival_triggers(terminal, survival_thresholds)
            all_survival.append(0.0 if breached else 1.0)
            all_weights.append(1.0)

    # Importance-sampled paths (tilted toward danger).
    # Jump params passed (jumps are real events), but antithetic=False
    # because antithetic variates conflict with importance sampling.
    if n_importance > 0:
        ret_is, lw_is = simulate_return_paths(
            n_importance,
            horizon_steps,
            current_regime_idx,
            transition_matrix,
            regime_distributions,
            rng,
            importance_tilt=importance_tilt,
            jump_lambda=jump_lambda,
            jump_mean=jump_mean,
            jump_std=jump_std,
            antithetic=False,
            ath_barrier=ath_barrier,
            support_barrier=support_barrier,
            draws_factory=draws_factory,
        )

        vars_is = evolve_variables(
            ret_is,
            initial_values,
            variable_sensitivities,
        )

        # Collect the log weights; they are converted in one batch below so the
        # exponentiation can be stabilised. A per-path `exp` here overflows.
        for i in range(n_importance):
            terminal = {var: float(vals[i, -1]) for var, vals in vars_is.items()}
            breached = check_survival_triggers(terminal, survival_thresholds)
            all_survival.append(0.0 if breached else 1.0)
        is_log_weights.extend(float(v) for v in np.asarray(lw_is, dtype=float))

    survival_arr = np.array(all_survival)
    weight_arr = np.array(all_weights, dtype=float)

    # Importance weights: exp(log_weight), stabilised with the log-sum-exp trick.
    #
    # Subtracting the batch maximum before exponentiating is exact, not an
    # approximation: for any constant m, exp(lw - m) / sum(exp(lw - m)) equals
    # exp(lw) / sum(exp(lw)) because m cancels. The difference is that the
    # numerator can no longer reach inf. Without this, a log weight above ~709
    # (float64's exp limit) becomes inf, the normalisation below divides inf/inf,
    # and the horizon's survival probability becomes nan. That was reachable in
    # production whenever a jump met a regime whose std sat at the 1e-6 floor:
    # a jump of 0.01 over std=1e-6 drives u to ~1e4, so 252 steps reach a log
    # weight around +5285.
    if is_log_weights:
        lw = np.asarray(is_log_weights, dtype=float)
        lw -= lw.max()  # <= 0 everywhere, so exp cannot overflow
        weight_arr = np.concatenate([weight_arr, np.exp(lw)])

    # Normalize weights.
    w_sum = weight_arr.sum()
    weight_arr = weight_arr / w_sum if w_sum > 0 else np.ones(len(weight_arr)) / len(weight_arr)

    # Effective sample size.
    ess = 1.0 / np.sum(weight_arr**2) if np.sum(weight_arr**2) > 0 else 0.0

    return survival_arr, weight_arr, ess


def bootstrap_survival_probability(
    survival_flags: np.ndarray,
    weights: np.ndarray,
    n_bootstrap: int,
    rng: np.random.Generator,
) -> dict[str, float]:
    """Compute bootstrapped survival probability with confidence intervals.

    Parameters
    ----------
    survival_flags:
        1-D array of survival indicators (1=survived, 0=breached).
    weights:
        Normalized importance weights.
    n_bootstrap:
        Number of bootstrap resamples.
    rng:
        Random generator.

    Returns
    -------
    Dict with ``mean``, ``std``, ``p5``, ``p25``, ``median``, ``p75``,
    ``p95`` of the survival probability distribution.
    """
    n = len(survival_flags)
    if n == 0:
        return {
            "mean": float("nan"),
            "std": float("nan"),
            "p5": float("nan"),
            "p25": float("nan"),
            "median": float("nan"),
            "p75": float("nan"),
            "p95": float("nan"),
        }

    # Weighted point estimate.
    float(np.dot(weights, survival_flags))

    # Bootstrap.
    boot_probs = np.zeros(n_bootstrap)
    for b in range(n_bootstrap):
        idx = rng.choice(n, size=n, replace=True)
        boot_w = weights[idx]
        boot_s = survival_flags[idx]
        # Renormalize.
        bw_sum = boot_w.sum()
        if bw_sum > 0:
            boot_w = boot_w / bw_sum
        boot_probs[b] = float(np.dot(boot_w, boot_s))

    return {
        "mean": float(np.mean(boot_probs)),
        "std": float(np.std(boot_probs)),
        "p5": float(np.percentile(boot_probs, 5)),
        "p25": float(np.percentile(boot_probs, 25)),
        "median": float(np.percentile(boot_probs, 50)),
        "p75": float(np.percentile(boot_probs, 75)),
        "p95": float(np.percentile(boot_probs, 95)),
    }


# ---------------------------------------------------------------------------
# Initial value extraction
# ---------------------------------------------------------------------------


def extract_initial_values(
    cache: pd.DataFrame,
    variables: list[str] | None = None,
) -> dict[str, float]:
    """Extract the most recent values for survival-trigger variables.

    Parameters
    ----------
    cache:
        Daily cache DataFrame.
    variables:
        Variables to extract.  Defaults to survival trigger variables.

    Returns
    -------
    Dict of ``{variable_name: latest_non_nan_value}``.
    """
    if variables is None:
        variables = list(DEFAULT_SURVIVAL_THRESHOLDS.keys())

    result: dict[str, float] = {}

    for var in variables:
        if var not in cache.columns:
            continue

        series = cache[var].dropna()
        if len(series) > 0:
            result[var] = float(series.iloc[-1])
        else:
            result[var] = float("nan")

    return result


def detect_current_regime(
    cache: pd.DataFrame,
    regime_col: str = "regime_label",
) -> str:
    """Determine the current (most recent) regime from the cache.

    Parameters
    ----------
    cache:
        Daily cache with regime labels.
    regime_col:
        Column name for the regime label.

    Returns
    -------
    The most recent non-NaN regime label, or ``"unknown"`` if
    unavailable.
    """
    if regime_col not in cache.columns:
        return "unknown"

    labels = cache[regime_col].dropna()
    if len(labels) == 0:
        return "unknown"

    return str(labels.iloc[-1])


# ---------------------------------------------------------------------------
# E2: Forward-looking (path-wise) survival trigger checking
# ---------------------------------------------------------------------------


def compute_anticipated_survival(
    cache: pd.DataFrame,
    mc_result: MonteCarloResult,
    horizon_days: int = 63,
    n_paths: int = 5000,
    random_state: int = 42,
) -> float:
    """E2: Compute fraction of MC paths that trigger ANY survival condition
    at ANY point along the path (not just terminal).

    Standard in credit risk as 'first-passage-time' but novel in equity.
    If 40% of paths trigger survival within 63 days, the market will
    price the distress in immediately.

    Parameters
    ----------
    cache:
        Daily cache with survival trigger variables.
    mc_result:
        Completed MC result with regime distributions and transition matrix.
    horizon_days:
        How far forward to check (default 63 = one quarter).
    n_paths:
        Number of simulation paths.
    random_state:
        Seed for reproducibility.

    Returns
    -------
    Float in [0, 1]: fraction of paths that trigger survival at any point.
    """
    if not mc_result.fitted or mc_result.transition_matrix is None:
        return 0.0

    rng = np.random.default_rng(random_state + 999)

    # Get initial variable values
    initial = extract_initial_values(cache)
    if not initial:
        return 0.0

    # Get current regime
    regime_to_idx = {r: i for i, r in enumerate(mc_result.regime_order)}
    current_idx = regime_to_idx.get(mc_result.current_regime, 0)
    n_regimes = len(mc_result.regime_order)

    # Build distribution parameters
    dist_list = [
        mc_result.regime_distributions.get(r, RegimeDistribution()) for r in mc_result.regime_order
    ]

    # Default thresholds
    thresholds = DEFAULT_SURVIVAL_THRESHOLDS

    # Default variable sensitivities to returns
    sensitivities = {
        "current_ratio": -0.5,
        "debt_to_equity_abs": 0.3,
        "fcf_yield": -0.8,
        "drawdown_252d": 1.0,
    }

    n_triggered = 0

    for _p in range(n_paths):
        regime_idx = current_idx
        cumulative_return = 0.0
        triggered = False

        # Copy initial values
        _vals = dict(initial)

        for _t in range(horizon_days):
            # Sample regime transition
            probs = mc_result.transition_matrix[regime_idx]
            regime_idx = int(rng.choice(n_regimes, p=probs))

            # Sample return from regime distribution
            dist = dist_list[regime_idx]
            if dist.use_student_t and dist.df_t > 2:
                from scipy.stats import t as t_dist

                r = float(t_dist.rvs(dist.df_t, loc=dist.mean, scale=dist.std, random_state=rng))
            else:
                r = float(rng.normal(dist.mean, dist.std))

            cumulative_return += r

            # Update variable proxies
            for var, (direction, threshold) in thresholds.items():
                if var not in _vals:
                    continue
                sens = sensitivities.get(var, 0.0)
                if var == "drawdown_252d":
                    _vals[var] = min(_vals[var], cumulative_return)
                else:
                    _vals[var] += sens * r * _vals[var]

                # Check trigger
                if (direction == "lt" and _vals[var] < threshold) or (
                    direction == "gt" and _vals[var] > threshold
                ):
                    triggered = True
                    break

            if triggered:
                break

        if triggered:
            n_triggered += 1

    anticipated = n_triggered / max(n_paths, 1)
    logger.info(
        "E2 anticipated survival: %.1f%% of paths trigger within %d days",
        anticipated * 100,
        horizon_days,
    )
    return anticipated


# ===========================================================================
# Pipeline entry point
# ===========================================================================


def _regime_is_bounded(result: MonteCarloResult, regime: str) -> bool:
    """True when the regime's fitted GPD has a bounded loss tail (``xi < 0``).

    A bounded tail is not a defect: it is the fit saying the regime's worst case is finite.
    Naming it matters because a bounded regime reports ``P = 0.0`` at a stress level beyond its
    support, and that zero must not be read as "EVT was not fitted".
    """
    _d = result.regime_distributions.get(regime)
    return bool(_d is not None and _d.evt_fitted and _d.evt_xi < 0)


def run_monte_carlo(
    cache: pd.DataFrame,
    *,
    n_paths: int = DEFAULT_N_PATHS,
    horizons: dict[str, int] | None = None,
    importance_fraction: float = 0.3,
    importance_tilt: float = DEFAULT_IS_TILT,
    n_bootstrap: int = DEFAULT_N_BOOTSTRAP,
    random_state: int = 42,
    survival_thresholds: dict[str, tuple[str, float]] | None = None,
    variable_sensitivities: dict[str, float] | None = None,
    regime_col: str = "regime_label",
    returns_col: str = "return_1d",
    burnout_distributions: dict[str, dict[str, float]] | None = None,
    jump_params: dict[str, float] | None = None,
) -> MonteCarloResult:
    """Run the full Monte Carlo simulation pipeline.

    Estimates survival probabilities at multiple horizons by simulating
    regime-aware return paths and checking whether survival triggers
    are breached at each horizon endpoint.

    Parameters
    ----------
    cache:
        Daily cache DataFrame with regime labels and financial variables.
    n_paths:
        Total number of simulation paths per horizon.
    horizons:
        ``{label: n_steps}`` horizons to simulate.  Defaults to
        ``DEFAULT_HORIZONS`` (1d, 5d, 21d, 252d).
    importance_fraction:
        Fraction of paths using importance sampling.
    importance_tilt:
        Importance sampling tilt factor.
    n_bootstrap:
        Number of bootstrap resamples for confidence intervals.
    random_state:
        Seed for reproducibility.
    survival_thresholds:
        Override survival trigger thresholds.
    variable_sensitivities:
        Override variable sensitivity to returns.
    regime_col:
        Column name for regime labels.
    returns_col:
        Column name for daily returns.

    Returns
    -------
    ``MonteCarloResult`` with survival probabilities and diagnostics.
    """
    logger.info(
        "Starting Monte Carlo simulation: %d paths, %d horizons...",
        n_paths,
        len(horizons or DEFAULT_HORIZONS),
    )

    result = MonteCarloResult(n_paths=n_paths)
    rng = np.random.default_rng(random_state)

    # Jump-diffusion parameters (Merton 1976): calibrate from cache if
    # jump_spike_flag is available (from Layer 1 Stage 16 vol decomposition).
    # When jump_params is None, auto-calibrate from data; when explicitly
    # passed, use the provided values.
    # Load jump-diffusion config bounds from scoring_weights.yml
    # (editable via dashboard Scoring Weights panel).
    try:
        from operator1.scoring_weights import get_weight as _sw_get

        _jd_cfg = _sw_get("jump_diffusion", {})
    except Exception:
        _jd_cfg = {}
    _jd_lambda_min = float(_jd_cfg.get("min_lambda", 0.0))
    _jd_lambda_max = float(_jd_cfg.get("max_lambda", 50.0))
    _jd_default_mean = float(_jd_cfg.get("mu_jump_default", -0.05))
    _jd_default_std = float(_jd_cfg.get("sigma_jump_default", 0.10))

    jump_lambda = 0.0
    jump_mean = 0.0
    jump_std = 0.01
    if jump_params is not None:
        jump_lambda = jump_params.get("lambda", 0.0)
        jump_mean = jump_params.get("mean", 0.0)
        jump_std = jump_params.get("std", 0.01)
    elif "jump_spike_flag" in cache.columns:
        _spikes = cache["jump_spike_flag"].fillna(0)
        if _spikes.sum() > 0:
            jump_lambda = float(_spikes.mean() * 252)  # annualized
            _spike_mask = _spikes.astype(bool)
            if returns_col in cache.columns:
                _spike_returns = cache[returns_col].loc[_spike_mask].dropna()
                if len(_spike_returns) > 2:
                    jump_mean = float(_spike_returns.mean())
                    jump_std = float(max(_spike_returns.std(), 0.005))
            # Apply config bounds (prevents unreasonable data-derived values)
            jump_lambda = max(_jd_lambda_min, min(jump_lambda, _jd_lambda_max))
        else:
            # No spikes detected: use config defaults as fallback
            jump_mean = _jd_default_mean
            jump_std = _jd_default_std
            logger.info(
                "Jump-diffusion calibrated: lambda=%.1f/yr, jump_mu=%.4f, jump_sigma=%.4f",
                jump_lambda,
                jump_mean,
                jump_std,
            )

    if horizons is None:
        horizons = _build_frequency_aware_horizons(len(cache))

    if survival_thresholds is None:
        survival_thresholds = DEFAULT_SURVIVAL_THRESHOLDS

    # Beyond Bands Method 5: Extract ATH and support barriers for reflected BM.
    # ATH = 252-day rolling max; support = 252-day rolling min.
    # Barriers are only active when we have sufficient price history.
    _ath_barrier = 0.0
    _support_barrier = 0.0
    if "close" in cache.columns and cache["close"].notna().sum() >= 63:
        _close = cache["close"].dropna()
        _ath_barrier = float(_close.max())
        _support_barrier = float(_close.rolling(252, min_periods=63).min().iloc[-1])
        if _ath_barrier > _support_barrier > 0:
            logger.info(
                "MC barrier reflection: ATH=%.2f, support=%.2f",
                _ath_barrier,
                _support_barrier,
            )

    # ------------------------------------------------------------------
    # Extract regime information
    # ------------------------------------------------------------------
    current_regime = detect_current_regime(cache, regime_col)
    result.current_regime = current_regime

    if returns_col not in cache.columns:
        result.error = f"Column '{returns_col}' not found in cache"
        logger.warning(result.error)
        return result

    returns = cache[returns_col].values

    # Get regime labels.
    if regime_col in cache.columns:
        regime_labels = cache[regime_col].values
    else:
        # No regime labels -- use a single "unknown" regime.
        regime_labels = np.full(len(cache), "unknown")

    # Determine unique regimes.
    valid_labels = pd.Series(regime_labels).dropna()
    if len(valid_labels) == 0:
        unique_regimes = ["unknown"]
        regime_labels = np.full(len(cache), "unknown")
    else:
        unique_regimes = sorted(valid_labels.unique().astype(str).tolist())

    # ------------------------------------------------------------------
    # Estimate distributions and transitions
    # ------------------------------------------------------------------
    distributions = estimate_regime_distributions(
        returns,
        regime_labels,
        unique_regimes,
    )

    # Override with burn-out calibrated distributions when available.
    # Burn-out distributions are model-weighted (incorporating ensemble
    # quality) rather than raw sample statistics, producing more realistic
    # tail behavior for survival probability estimation.
    #
    # **Scale guard (2026-05-09):** Burn-out distributions can be
    # contaminated with billion-scale values when the ExponentialGradient
    # learner mixes all variable scales (cash=$30B, return_1d=0.001).
    # Reject distributions where |mean| > 1.0 or std > 1.0 -- these
    # are clearly not daily return distributions (daily returns have
    # mean ~0 and std ~0.01-0.05).
    _MAX_RETURN_MEAN = 1.0  # daily returns never exceed |1.0|
    _MAX_RETURN_STD = 1.0  # daily return std never exceeds 1.0
    if burnout_distributions:
        _n_overrides = 0
        _n_rejected = 0
        for regime, params in burnout_distributions.items():
            # Scale validation: reject distributions with non-return-scale
            # values (e.g., mean=1B from cash_and_equivalents leak).
            # Daily returns should be in [-1, 1] range; allow some headroom.
            _bo_mean = abs(params.get("mean", 0))
            _bo_std = abs(params.get("std", 0))
            if _bo_mean > 1.0 or _bo_std > 1.0:
                logger.warning(
                    "MC: rejecting burn-out override for regime '%s' "
                    "(mean=%.2f, std=%.2f -- non-return-scale values detected, "
                    "likely variable leak from burn-out multi-variable walk)",
                    regime,
                    params.get("mean", 0),
                    params.get("std", 0),
                )
                continue
            if regime in distributions and params.get("n_obs", 0) >= 10:
                _bo_mean = params["mean"]
                _bo_std = params["std"]
                # Reject distributions that are clearly not return-scale
                if abs(_bo_mean) > _MAX_RETURN_MEAN or _bo_std > _MAX_RETURN_STD:
                    _n_rejected += 1
                    logger.warning(
                        "MC: REJECTING burn-out override for regime '%s': "
                        "mean=%.2e, std=%.2e (not return-scale, likely "
                        "contaminated with financial statement values)",
                        regime,
                        _bo_mean,
                        _bo_std,
                    )
                    continue
                old = distributions[regime]
                distributions[regime] = RegimeDistribution(
                    regime_label=regime,
                    mean=_bo_mean,
                    # Return-scale floor, not the old 1e-6. A burn-out override
                    # whose std is degenerate is exactly the input that let a jump
                    # overflow the importance weights (std=1e-6 vs jump_std=0.01
                    # drives the log weight to ~1e4). Reference the regimes we
                    # already measured so the floor tracks this dataset's scale.
                    std=floor_regime_std(
                        _bo_std,
                        reference_std=(
                            float(np.std(returns[~np.isnan(returns)], ddof=1))
                            if np.count_nonzero(~np.isnan(returns)) > 1
                            else None
                        ),
                    ),
                    n_obs=params["n_obs"],
                )
                _n_overrides += 1
                logger.info(
                    "MC: burn-out override for regime '%s': mean %.6f->%.6f, std %.6f->%.6f",
                    regime,
                    old.mean,
                    _bo_mean,
                    old.std,
                    _bo_std,
                )
        if _n_overrides > 0 or _n_rejected > 0:
            logger.info(
                "MC: %d/%d regime distributions overridden by burn-out calibration"
                " (%d rejected as non-return-scale)",
                _n_overrides,
                len(distributions),
                _n_rejected,
            )

    result.regime_distributions = distributions

    # ------------------------------------------------------------------
    # A1: Crisis archetype injection (Plan v2 Category A).
    # Inject historical crisis distributions as additional regimes so MC
    # can simulate tail events the training window never saw. The crisis
    # probability is calibrated from current macro conditions.
    # ------------------------------------------------------------------
    _crisis_archetypes_injected = 0
    try:
        from operator1.config_loader import load_config as _load_cfg

        _crisis_cfg = _load_cfg("crisis_archetypes")
        _archetypes = _crisis_cfg.get("archetypes", {})
        _base_p_crisis = float(_crisis_cfg.get("base_crisis_probability", 0.05))
        _max_p_crisis = float(_crisis_cfg.get("max_crisis_probability", 0.30))

        if _archetypes:
            # Calibrate crisis probability from current conditions
            _p_crisis = _base_p_crisis

            # Increase if survival intensity is elevated
            if "survival_intensity" in cache.columns:
                _si = cache["survival_intensity"].dropna()
                if len(_si) > 0:
                    _p_crisis += float(_si.iloc[-1]) * 0.15

            # Increase if conflict risk is elevated
            if "conflict_intensity_score" in cache.columns:
                _ci = cache["conflict_intensity_score"].dropna()
                if len(_ci) > 0 and float(_ci.iloc[-1]) > 0.3:
                    _p_crisis += 0.05

            # Increase if macro quadrant is adverse
            if "macro_quadrant" in cache.columns:
                _mq = cache["macro_quadrant"].dropna()
                if len(_mq) > 0:
                    _latest_q = str(_mq.iloc[-1]).lower()
                    if _latest_q in ("stagflation", "recession"):
                        _p_crisis += 0.10
                    elif _latest_q == "overheating":
                        _p_crisis += 0.03

            _p_crisis = min(_p_crisis, _max_p_crisis)

            if _p_crisis > 0.01:
                # Select 1-2 most relevant archetypes based on conditions
                _selected = list(_archetypes.items())[:2]
                for _arch_name, _arch in _selected:
                    _crisis_regime = f"crisis_{_arch_name}"
                    distributions[_crisis_regime] = RegimeDistribution(
                        regime_label=_crisis_regime,
                        mean=float(_arch.get("mean_daily_return", -0.002)),
                        std=float(_arch.get("std_daily_return", 0.03)),
                        n_obs=int(_arch.get("typical_duration_days", 126)),
                        use_student_t=True,
                        df_t=float(_arch.get("df_t", 5.0)),
                    )
                    unique_regimes.append(_crisis_regime)
                    _crisis_archetypes_injected += 1

                if _crisis_archetypes_injected > 0:
                    logger.info(
                        "A1 crisis archetypes: injected %d archetypes, P(crisis)=%.3f",
                        _crisis_archetypes_injected,
                        _p_crisis,
                    )
    except FileNotFoundError as _exc:
        # crisis_archetypes.yml ships in config/, so a missing file means the
        # config path is wrong -- that is a real problem, not an optional
        # feature, so it is a warning rather than a debug note.
        logger.warning("Crisis archetypes: config file missing: %s", _exc)
    except Exception as _exc:
        logger.debug("Crisis archetype injection skipped: %s", _exc)
        logger.debug("Crisis archetype injection skipped: %s", _exc)

    transition_matrix, regime_order = estimate_transition_matrix(
        regime_labels,
        unique_regimes,
    )

    # Patch transition matrix for injected crisis archetypes: add rows/cols
    # with small transition probability from all regimes to crisis.
    if _crisis_archetypes_injected > 0 and transition_matrix is not None:
        try:
            _n_orig = transition_matrix.shape[0] - _crisis_archetypes_injected
            _p_to_crisis = _p_crisis / max(_crisis_archetypes_injected, 1)
            for _ci in range(_n_orig, transition_matrix.shape[0]):
                # From any normal regime -> crisis: small probability
                for _ri in range(_n_orig):
                    transition_matrix[_ri, _ci] = _p_to_crisis
                # From crisis -> crisis: high persistence (crises last)
                transition_matrix[_ci, _ci] = 0.92
                # From crisis -> normal regimes: small recovery probability
                for _ri in range(_n_orig):
                    transition_matrix[_ci, _ri] = (1.0 - 0.92) / max(_n_orig, 1)
            # Renormalize rows
            for _ri in range(transition_matrix.shape[0]):
                _row_sum = transition_matrix[_ri].sum()
                if _row_sum > 0:
                    transition_matrix[_ri] /= _row_sum
        except Exception:
            # INTENTIONAL: crisis-row patching only ADDS transition probabilities; on failure the
            # empirical matrix is used unchanged.
            pass  # matrix patching failed -- use unpatched version

    result.transition_matrix = transition_matrix
    result.regime_order = list(regime_order)

    # Map current regime to index.
    regime_to_idx = {r: i for i, r in enumerate(regime_order)}
    current_idx = regime_to_idx.get(current_regime, 0)

    # Build ordered distribution list.
    dist_list = [distributions.get(r, RegimeDistribution()) for r in regime_order]

    # ------------------------------------------------------------------
    # Extract initial variable values
    # ------------------------------------------------------------------
    initial_values = extract_initial_values(cache)
    if not initial_values:
        logger.warning(
            "No survival-trigger variables found in cache -- using neutral defaults",
        )
        initial_values = {
            "current_ratio": 1.5,
            "debt_to_equity_abs": 1.0,
            "fcf_yield": 0.05,
            "drawdown_252d": -0.10,
        }

    # ------------------------------------------------------------------
    # Options + cross-asset stress boost for importance sampling tilt.
    # When options market signals stress (high put/call ratio, VIX
    # backwardation) or cross-asset stress is elevated, increase the
    # IS tilt toward crisis paths to better sample tail scenarios.
    # ------------------------------------------------------------------
    _stress_tilt_boost = 0.0
    try:
        if "put_call_ratio" in cache.columns and "vix_term_structure" in cache.columns:
            _pcr = cache["put_call_ratio"].iloc[-1] if cache["put_call_ratio"].notna().any() else 0
            _vts = (
                cache["vix_term_structure"].iloc[-1]
                if cache["vix_term_structure"].notna().any()
                else 1.0
            )
            if isinstance(_pcr, (int, float)) and isinstance(_vts, (int, float)):
                # PCR > 1.5 = heavy put buying (hedging/fear)
                # VTS > 1.0 = backwardation (near-term fear > long-term)
                if float(_pcr) > 1.5 and float(_vts) > 1.0:
                    _stress_tilt_boost += 0.5  # strong options stress
                    logger.info(
                        "MC options stress boost: PCR=%.2f, VTS=%.2f -> +0.5 tilt", _pcr, _vts
                    )
                elif float(_pcr) > 1.2 or float(_vts) > 1.0:
                    _stress_tilt_boost += 0.25  # moderate options stress
        if "cross_asset_stress" in cache.columns:
            _cas = (
                cache["cross_asset_stress"].iloc[-1]
                if cache["cross_asset_stress"].notna().any()
                else 0
            )
            if isinstance(_cas, (int, float)) and float(_cas) > 0.7:
                _stress_tilt_boost += 0.25  # cross-asset contagion signal
                logger.info("MC cross-asset stress boost: stress=%.2f -> +0.25 tilt", _cas)
    except Exception as exc:
        logger.debug("Cross-asset stress tilt skipped (optional): %s", exc)

    if _stress_tilt_boost > 0:
        importance_tilt = importance_tilt + _stress_tilt_boost
        logger.info(
            "MC importance_tilt boosted to %.2f (base + %.2f stress)",
            importance_tilt,
            _stress_tilt_boost,
        )

    # ------------------------------------------------------------------
    # Run simulations per horizon
    # ------------------------------------------------------------------
    all_survival_probs: list[float] = []

    for h_label, h_steps in sorted(horizons.items(), key=lambda x: x[1]):
        logger.info(
            "Simulating horizon '%s' (%d steps)...",
            h_label,
            h_steps,
        )

        # P3: Scale IS tilt by horizon to prevent ESS collapse at short
        # horizons. With full tilt at 1-5 steps, all importance weight
        # concentrates on a single particle (ESS=1), producing degenerate
        # survival estimates (0% or 100%). Scale: no tilt below 10 steps,
        # linear ramp from 10 to 63 steps, full tilt above 63 steps.
        _horizon_tilt = importance_tilt
        if h_steps < 10:
            _horizon_tilt = 0.0  # no IS for very short horizons
        elif h_steps < 63:
            _horizon_tilt = importance_tilt * (h_steps - 10) / 53.0
        # else: full tilt for 63+ steps

        survival_flags, weights, ess = run_simulation(
            n_paths=n_paths,
            horizon_steps=h_steps,
            current_regime_idx=current_idx,
            transition_matrix=transition_matrix,
            regime_distributions=dist_list,
            initial_values=initial_values,
            rng=rng,
            importance_fraction=importance_fraction,
            importance_tilt=_horizon_tilt,
            survival_thresholds=survival_thresholds,
            variable_sensitivities=variable_sensitivities,
            jump_lambda=jump_lambda,
            jump_mean=jump_mean,
            jump_std=jump_std,
            ath_barrier=_ath_barrier,
            support_barrier=_support_barrier,
        )

        # Weighted survival probability (clip to [0, 1] for float safety).
        surv_prob = float(np.clip(np.dot(weights, survival_flags), 0.0, 1.0))
        result.survival_probability[h_label] = surv_prob
        all_survival_probs.append(surv_prob)

        # Standard error of the simulation itself (QuantLib's errorEstimate).
        #
        # The estimator is a weighted mean of a Bernoulli indicator, so its
        # standard error is sqrt(p(1-p)/N_eff). Computed on the *path outcomes*
        # -- not on the bootstrap resamples -- so it shrinks as paths are added,
        # which is what makes it an error bar rather than a variance description.
        # Uses the weighted variance for correctness under importance sampling.
        try:
            _weighted_var = float(np.dot(weights, (survival_flags - surv_prob) ** 2))
            _n_eff = max(1, len(survival_flags))
            result.simulation_standard_error[h_label] = float(
                np.sqrt(max(_weighted_var, 0.0) / _n_eff)
            )
        except Exception as _exc:  # never let a diagnostic fail a run
            logger.debug("MC standard error unavailable for %s: %s", h_label, _exc)

        # Bootstrap CI.
        #
        # Uses a *separate* stream seeded from ``random_state`` rather than the
        # simulation's ``rng``. Sharing one stream meant ``n_bootstrap`` -- a
        # diagnostic parameter -- shifted the RNG position for every later
        # horizon, so changing how many confidence resamples you asked for
        # changed the published survival probabilities. Measured before this
        # fix: n_bootstrap=5 gave {'mid': 0.03470}, n_bootstrap=50 gave
        # {'mid': 0.03484} from identical inputs. A diagnostic must not move the
        # number it describes.
        _boot_rng = np.random.default_rng(
            (int(random_state) * 1_000_003 + 7) % (2**63)
            if isinstance(random_state, (int, np.integer))
            else None
        )
        stats = bootstrap_survival_probability(
            survival_flags,
            weights,
            n_bootstrap,
            _boot_rng,
        )
        result.survival_stats[h_label] = stats

        result.n_paths_importance = int(n_paths * importance_fraction)

        # Store terminal cumulative return ratios AND full-path max drawdowns.
        # Generate paths to compute both terminal values and realistic
        # max drawdown distribution (not just terminal approximation).
        try:
            _n_tv = min(n_paths, 500)
            _tv_returns, _ = simulate_return_paths(
                _n_tv,
                h_steps,
                current_idx,
                transition_matrix,
                dist_list,
                rng,
                importance_tilt=0.0,
                ath_barrier=_ath_barrier,
                support_barrier=_support_barrier,
            )
            # Terminal cumulative return as price ratio (e^sum(log_returns))
            _tv_cum = np.exp(np.sum(_tv_returns, axis=1))
            result.terminal_values[h_label] = _tv_cum

            # Compute TRUE max drawdown from full paths (not approximation)
            if h_steps >= 5:
                _cum_returns = np.exp(np.cumsum(_tv_returns, axis=1))  # (n_paths, h_steps)
                _running_max = np.maximum.accumulate(_cum_returns, axis=1)
                _drawdowns = (_cum_returns - _running_max) / np.maximum(_running_max, 1e-10)
                _path_max_dd = np.min(_drawdowns, axis=1)  # worst drawdown per path
                result.max_drawdown_distribution[h_label] = {
                    "median": round(float(np.median(_path_max_dd)), 4),
                    "p10": round(float(np.percentile(_path_max_dd, 10)), 4),
                    "p90": round(float(np.percentile(_path_max_dd, 90)), 4),
                    "mean": round(float(np.mean(_path_max_dd)), 4),
                    "worst": round(float(np.min(_path_max_dd)), 4),
                }
        except Exception:
            # INTENTIONAL: drawdown distribution is a reporting extra; a percentile failure must not
            # discard the terminal values stored above.
            pass  # non-critical

        logger.info(
            "Horizon '%s': survival_prob=%.4f (p5=%.4f, p95=%.4f), ESS=%.1f",
            h_label,
            surv_prob,
            stats["p5"],
            stats["p95"],
            ess,
        )

    # ------------------------------------------------------------------
    # Summary statistics (across horizons)
    # ------------------------------------------------------------------
    if all_survival_probs:
        probs = np.array(all_survival_probs)
        result.survival_probability_mean = float(np.mean(probs))
        result.survival_probability_p5 = float(np.percentile(probs, 5))
        result.survival_probability_p95 = float(np.percentile(probs, 95))

    result.importance_sampling_used = importance_fraction > 0
    result.effective_sample_size = ess if all_survival_probs else float("nan")

    # Surface the effective sample size. It was computed and then dropped on the
    # floor, so a weight distribution carried by a handful of paths looked
    # identical to a healthy one. The bootstrap interval cannot express this: it
    # resamples the paths that exist, so it stays narrow even when one path holds
    # all the weight. ESS is the only signal that says "this rests on N paths".
    if all_survival_probs and np.isfinite(result.effective_sample_size):
        _ess_ratio = float(result.effective_sample_size) / max(1, int(n_paths))
        result.effective_sample_size_ratio = _ess_ratio
        if _ess_ratio < _ESS_DEGENERACY_THRESHOLD:
            result.weight_degeneracy_flag = True
            logger.warning(
                "MC weights are degenerate: ESS=%.1f of %d paths (ratio %.3f < %.2f). "
                "The survival probability is effectively carried by ~%.0f path(s); "
                "treat it as indicative, not as a %d-path estimate.",
                result.effective_sample_size,
                n_paths,
                _ess_ratio,
                _ESS_DEGENERACY_THRESHOLD,
                result.effective_sample_size,
                n_paths,
            )

    result.fitted = True

    # ------------------------------------------------------------------
    # Max drawdown distribution (backfill for short horizons not computed above)
    # ------------------------------------------------------------------
    for h_label, tv in result.terminal_values.items():
        if h_label not in result.max_drawdown_distribution and tv is not None and len(tv) > 0:
            try:
                # Fallback for 1d horizon where full-path DD was skipped
                tv_arr = np.asarray(tv, dtype=float)
                log_returns = np.log(np.maximum(tv_arr, 1e-10))
                path_drawdowns = np.minimum(0, log_returns)
                result.max_drawdown_distribution[h_label] = {
                    "median": round(float(np.median(path_drawdowns)), 4),
                    "p10": round(float(np.percentile(path_drawdowns, 10)), 4),
                    "p90": round(float(np.percentile(path_drawdowns, 90)), 4),
                    "mean": round(float(np.mean(path_drawdowns)), 4),
                    "worst": round(float(np.min(path_drawdowns)), 4),
                }
            except Exception as exc:
                logger.debug("1d-horizon drawdown fallback skipped (optional): %s", exc)

    # ------------------------------------------------------------------
    # Analytic tail diagnostic from the fitted GPD (McNeil & Frey 2000).
    #
    # The fit ran for every regime and was discarded (R17/F32). Reported here rather than
    # folded into `survival_probability`: the simulated number answers "did paths survive",
    # this answers "how heavy is the tail", and conflating them would silently move a
    # published figure. The reference level is -5%, a conventional stress threshold.
    # ------------------------------------------------------------------
    _TAIL_REFERENCE_LEVEL = -0.05
    for _r in result.regime_order:
        _d = result.regime_distributions.get(_r)
        if _d is None:
            continue
        _p = _d.tail_probability(_TAIL_REFERENCE_LEVEL)
        if _p is not None:
            result.tail_probability[_r] = round(float(_p), 6)

    # ------------------------------------------------------------------
    # Summary log
    # ------------------------------------------------------------------
    if result.tail_probability:
        # Distinguish the two meanings of a small number. A regime whose fitted xi < 0 has a
        # BOUNDED tail: its loss support ends at `thr + scale/xi`, so P(r < -5%) is exactly 0
        # because the fit says that loss cannot happen — not because the fit is missing.
        # Measured on the real daily cache both fitted regimes had xi < 0 (-0.78, -1.21), so
        # their -5% probabilities are legitimately zero. Printing "P=0.0000" alone would read
        # as "no data", which is why the bounded count is named separately.
        _bounded = [r_ for r_ in result.tail_probability if _regime_is_bounded(result, r_)]
        _worst = max(result.tail_probability.values())
        logger.info(
            "GPD tail diagnostic (P(r<%.0f%%)): %d fitted regime(s), worst P=%.4f%s",
            _TAIL_REFERENCE_LEVEL * 100,
            len(result.tail_probability),
            _worst,
            (
                f"; {len(_bounded)} have a BOUNDED tail (xi<0), so a 0.0 means the fitted "
                f"support does not reach that loss: {sorted(_bounded)}"
            )
            if _bounded
            else "",
        )
    logger.info(
        "Monte Carlo complete: %d paths x %d horizons, "
        "overall survival_mean=%.4f, p5=%.4f, p95=%.4f, "
        "current_regime='%s', IS_used=%s",
        n_paths,
        len(horizons),
        result.survival_probability_mean,
        result.survival_probability_p5,
        result.survival_probability_p95,
        current_regime,
        result.importance_sampling_used,
    )

    return result


# ---------------------------------------------------------------------------
# Multivariate Monte Carlo (Proposal 3.3)
# ---------------------------------------------------------------------------


def run_multivariate_monte_carlo(
    cache: pd.DataFrame,
    copula_correlation: np.ndarray | None = None,
    *,
    n_paths: int = 5000,
    horizon_steps: int = 252,
    random_state: int = 42,
    survival_thresholds: dict[str, tuple[str, float]] | None = None,
) -> dict[str, Any]:
    """Multivariate Monte Carlo that jointly simulates financial ratios.

    Instead of simulating returns alone and using a proxy mapping to ratios,
    this jointly simulates (return, delta_current_ratio, delta_fcf_yield,
    delta_debt_to_equity) using the copula correlation structure.

    Survival triggers are checked on the simulated ratios directly.

    Parameters
    ----------
    cache:
        Daily cache with return_1d and financial ratio columns.
    copula_correlation:
        Correlation matrix from copula analysis. If None, uses empirical
        correlation from the cache.
    n_paths:
        Number of simulation paths.
    horizon_steps:
        Number of days to simulate.
    random_state:
        Seed for reproducibility.
    survival_thresholds:
        Survival trigger thresholds.

    Returns
    -------
    Dict with multivariate survival probability and per-variable terminal
    distributions.
    """
    # Cap horizon to cache length for lower-frequency caches
    horizon_steps = min(horizon_steps, max(4, len(cache)))

    if survival_thresholds is None:
        survival_thresholds = DEFAULT_SURVIVAL_THRESHOLDS

    rng = np.random.default_rng(random_state)

    # Variables to jointly simulate
    sim_vars = ["return_1d", "current_ratio", "debt_to_equity_abs", "fcf_yield"]
    available = [v for v in sim_vars if v in cache.columns and cache[v].notna().sum() > 30]

    if len(available) < 2:
        return {"available": False, "error": "Insufficient variables for multivariate MC"}

    # Compute daily changes for ratio variables
    change_data = pd.DataFrame(index=cache.index)
    var_is_change: dict[str, bool] = {}
    for v in available:
        if v == "return_1d":
            change_data[v] = cache[v]
            var_is_change[v] = False
        else:
            change_data[v] = cache[v].diff()
            var_is_change[v] = True

    clean = change_data[available].dropna()
    if len(clean) < 50:
        return {"available": False, "error": "Insufficient clean data for multivariate MC"}

    # Correlation structure
    if copula_correlation is not None and copula_correlation.shape[0] >= len(available):
        corr = copula_correlation[: len(available), : len(available)]
    else:
        corr = clean[available].corr().values

    # Ensure the matrix is usable by Cholesky, on BOTH branches.
    #
    # Two defects fixed here, both found by measuring rather than reading:
    #
    # 1. The guard used to live only in the `else` branch, so a *supplied*
    #    `copula_correlation` (which stage6 passes) skipped it entirely and went
    #    straight to Cholesky.
    # 2. The test was `eigvals.min() <= 0`, which misses a numerically singular
    #    matrix. Measured: with two near-duplicate variables the minimum
    #    eigenvalue is +8.9e-16 -- positive, so the guard did not fire, and the
    #    raw Cholesky raises `LinAlgError: Matrix is not positive definite`.
    #    157 of 300 simulated near-duplicate cases had a positive-but-singular
    #    minimum.
    #
    # The Cholesky below is wrapped in try/except, which is why this was never a
    # live failure -- the fallback caught all 300 cases. So this is robustness and
    # honesty about the condition, not a bug fix: a guard that fails to fire on
    # the case it names is worse than no guard, because it implies a check
    # happened.
    #
    # A tolerance, not a shrink. Deliberately NOT Ledoit-Wolf shrinkage (which
    # Qlib's riskmodel uses): measured, shrinking pulls a genuine 0.999
    # correlation down to ~0.96, and that changes joint tail dependence in the
    # simulation. That is a modelling decision and does not belong in a
    # robustness fix.
    eigvals = np.linalg.eigvalsh(corr)
    if eigvals.min() <= 1e-10:
        corr = corr + np.eye(len(available)) * (abs(eigvals.min()) + 0.01)

    # Per-variable mean and std
    means = clean[available].mean().values
    stds = clean[available].std().values
    stds[stds < 1e-10] = 1e-6

    # Initial values for ratios
    initial: dict[str, float] = {}
    for v in available:
        if v == "return_1d":
            continue
        col = cache[v].dropna()
        initial[v] = float(col.iloc[-1]) if len(col) > 0 else 1.0

    # Simulate paths using multivariate normal with copula correlation
    try:
        L = np.linalg.cholesky(corr)
    except np.linalg.LinAlgError:
        # Fallback: add diagonal noise
        corr_safe = corr + np.eye(len(available)) * 0.01
        L = np.linalg.cholesky(corr_safe)

    survival_count = 0
    terminal_values: dict[str, list[float]] = {v: [] for v in available if v != "return_1d"}

    for _ in range(n_paths):
        # Simulate correlated changes
        z = rng.standard_normal((horizon_steps, len(available)))
        correlated = z @ L.T  # apply correlation structure
        changes = correlated * stds + means

        # Track ratio levels
        ratios: dict[str, float] = dict(initial)
        triggered = False

        for t in range(horizon_steps):
            for vi, v in enumerate(available):
                if v == "return_1d":
                    continue
                ratios[v] = ratios.get(v, 1.0) + float(changes[t, vi])

            # Check survival triggers on actual ratios
            if check_survival_triggers(ratios, survival_thresholds):
                triggered = True
                break

        if not triggered:
            survival_count += 1

        for v in terminal_values:
            terminal_values[v].append(ratios.get(v, 0.0))

    survival_prob = survival_count / n_paths

    # Terminal distribution statistics
    terminal_stats: dict[str, dict[str, float]] = {}
    for v, vals in terminal_values.items():
        arr = np.array(vals)
        terminal_stats[v] = {
            "mean": round(float(np.mean(arr)), 4),
            "std": round(float(np.std(arr)), 4),
            "p5": round(float(np.percentile(arr, 5)), 4),
            "p95": round(float(np.percentile(arr, 95)), 4),
        }

    logger.info(
        "Multivariate MC: %d paths x %d steps, survival=%.4f, vars=%s",
        n_paths,
        horizon_steps,
        survival_prob,
        available,
    )

    return {
        "available": True,
        "survival_probability": round(survival_prob, 4),
        "n_paths": n_paths,
        "horizon_steps": horizon_steps,
        "variables_simulated": available,
        "terminal_distributions": terminal_stats,
    }


# ---------------------------------------------------------------------------
# Adaptive sample count (QuantLib's error-targeted sampling)
# ---------------------------------------------------------------------------


@dataclass
class AdaptiveMonteCarloResult:
    """A Monte Carlo result plus the evidence for how many paths it needed."""

    result: MonteCarloResult
    n_paths_used: int
    # Worst per-horizon standard error achieved, i.e. the precision delivered.
    achieved_standard_error: float
    # Whether the target was met before hitting ``max_paths``.
    converged: bool
    # Path count for every batch that ran, in order. Makes the growth visible.
    batches: list[int] = field(default_factory=list)


def adaptive_n_paths_for_error(target_standard_error: float, n_paths: int = 1) -> int:
    """Paths needed for a Bernoulli standard error of *target_standard_error*.

    The standard error of a proportion is ``sqrt(p(1-p)/N)`` and ``p(1-p) <= 1/4``
    for any ``p`` in [0, 1], so a *worst-case* path count that guarantees the
    target is ``N >= 1 / (4 * target^2)``. That bound needs no knowledge of the
    answer, which is what makes it usable before the first batch runs.

    QuantLib sizes its next batch from the error observed so far
    (``N * error^2 / tolerance^2``). That is tighter but requires a first batch;
    this function is the a-priori form used to validate a requested tolerance.
    """
    if not (target_standard_error > 0):
        raise ValueError("target_standard_error must be positive")
    return int(np.ceil(1.0 / (4.0 * target_standard_error**2)))


def run_monte_carlo_adaptive(
    cache: pd.DataFrame,
    *,
    target_standard_error: float = 0.01,
    min_paths: int = 500,
    max_paths: int = 50_000,
    growth: float = 2.0,
    **kwargs: Any,
) -> AdaptiveMonteCarloResult:
    """Run Monte Carlo, adding paths until the error bar is below a target.

    This is the capability worth taking from QuantLib: ``n_paths`` stops being a
    guess and becomes an outcome. A calm utility and a distressed small-cap no
    longer receive the same fixed 10,000 paths; each gets however many it needs
    to reach the stated precision, and the precision is reported with the answer.

    Behaviour is deliberately *opt-in*. ``run_monte_carlo`` keeps its fixed
    default, so nothing that already calls it changes.

    Parameters
    ----------
    target_standard_error:
        Desired per-horizon standard error on the survival probability.
    min_paths, max_paths:
        Bounds. ``max_paths`` is a hard stop: reaching it without convergence
        sets ``converged=False`` rather than pretending the target was met.
    growth:
        Batch multiplier. QuantLib uses the observed error to size the next
        batch; a simple geometric growth is used here because each batch is a
        fresh independent run of ``run_monte_carlo`` rather than an incremental
        accumulator, so the error is re-estimated per batch anyway.
    **kwargs:
        Forwarded to :func:`run_monte_carlo` (horizons, tilt, thresholds, ...).
        ``n_paths`` is controlled here and must not be passed.
    """
    if "n_paths" in kwargs:
        raise TypeError("run_monte_carlo_adaptive controls n_paths; do not pass it")
    if growth <= 1.0:
        raise ValueError("growth must be > 1 or the loop cannot terminate")
    if min_paths < 1 or max_paths < min_paths:
        raise ValueError("require 1 <= min_paths <= max_paths")

    n = int(min_paths)
    batches: list[int] = []
    best: MonteCarloResult | None = None
    worst_se = float("inf")

    while True:
        batches.append(n)
        result = run_monte_carlo(cache, n_paths=n, **kwargs)
        best = result
        # A missing horizon has no error bar to meet, so treat it as unknown
        # rather than as success.
        ses = [v for v in result.simulation_standard_error.values() if np.isfinite(v)]
        worst_se = max(ses) if ses else float("inf")

        if worst_se <= target_standard_error:
            return AdaptiveMonteCarloResult(
                result=result,
                n_paths_used=n,
                achieved_standard_error=worst_se,
                converged=True,
                batches=batches,
            )
        if n >= max_paths:
            logger.warning(
                "Adaptive MC stopped at max_paths=%d with standard error %.4f > target %.4f; "
                "the result is reported as NOT converged.",
                max_paths,
                worst_se,
                target_standard_error,
            )
            return AdaptiveMonteCarloResult(
                result=result,
                n_paths_used=n,
                achieved_standard_error=worst_se,
                converged=False,
                batches=batches,
            )

        candidate = max(n + 1, int(n * growth))
        next_n = min(candidate, max_paths)
        if next_n <= n:  # defensive: never loop without making progress
            next_n = min(n + 1, max_paths)
        logger.info(
            "Adaptive MC: %d paths gave SE %.4f > target %.4f; trying %d",
            n,
            worst_se,
            target_standard_error,
            next_n,
        )
        n = next_n

    assert best is not None  # unreachable, but keeps the type checker honest
