"""Options-derived forward-looking signals for equity prediction.

Fetches the full options surface for a stock and computes 6 features that
capture institutional positioning, tail risk pricing, and volatility
expectations.  These signals are leading indicators -- they move before
price does because informed traders express directional views through
options before the underlying.

Features computed:
  - put_call_ratio: put volume / call volume (>1.0 = bearish positioning)
  - risk_reversal_25d: 25-delta call IV minus 25-delta put IV (negative = bearish skew)
  - iv_skew: OTM put IV / ATM IV (>1.2 = elevated tail fear)
  - vix_term_structure: VIX / VIX3M ratio (>1.0 = backwardation = imminent stress)
  - skew_index: CBOE SKEW index (100-170, higher = more tail risk priced in)
  - variance_risk_premium: IV^2 - RV^2 (positive = market expects more vol than realized)

Data source: yfinance (already installed, no new packages).

References:
  - Bollen & Whaley (2004): risk reversal as directional predictor
  - Bollerslev, Tauchen & Zhou (2009): variance risk premium predicts returns
  - Squeezemetrics: gamma exposure (GEX) and market maker positioning

Pipeline integration:
  - Called in main.py Step 4a.7 (after IV fetch, before estimation)
  - All 6 features added to _extra_vars for temporal model consumption
  - Profile key: options_signals
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

import pandas as pd

from operator1.json_safe import safe_float

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class OptionsSignalResult:
    """Container for options-derived signal computation results."""

    available: bool = False
    put_call_ratio: float | None = None
    risk_reversal_25d: float | None = None
    iv_skew: float | None = None
    vix_term_structure: float | None = None
    skew_index: float | None = None
    variance_risk_premium: float | None = None
    n_calls: int = 0
    n_puts: int = 0
    nearest_expiry: str = ""
    error: str = ""
    # Options-implied tail probability (Carr & Wu 2011). RISK-NEUTRAL, so deliberately not named
    # `default_probability` -- that is Merton's structural quantity and the two read different
    # surfaces. None when the chain had no usable deep-OTM puts.
    implied_pd_tail: float | None = None
    implied_pd_strike: float | None = None
    implied_pd_n_strikes: int = 0

    def to_profile_dict(self) -> dict[str, Any]:
        """Convert to profile-ready dict."""
        return {
            "available": self.available,
            "put_call_ratio": _safe_float(self.put_call_ratio),
            "risk_reversal_25d": _safe_float(self.risk_reversal_25d),
            "iv_skew": _safe_float(self.iv_skew),
            "vix_term_structure": _safe_float(self.vix_term_structure),
            "skew_index": _safe_float(self.skew_index),
            "variance_risk_premium": _safe_float(self.variance_risk_premium),
            "n_calls": self.n_calls,
            "n_puts": self.n_puts,
            "nearest_expiry": self.nearest_expiry,
            "implied_pd_tail": _safe_float(self.implied_pd_tail),
            "implied_pd_strike": _safe_float(self.implied_pd_strike),
            "implied_pd_n_strikes": self.implied_pd_n_strikes,
        }


# Delegates to `operator1.json_safe.safe_float` (ledger R106). Five copies existed
# and disagreed on precision: this one ROUNDED to 6 decimals. One rule now.
_safe_float = safe_float


# ---------------------------------------------------------------------------
# Black-Scholes delta approximation (for 25-delta strike interpolation)
# ---------------------------------------------------------------------------


def _bs_delta_call(S: float, K: float, T: float, sigma: float, r: float = 0.05) -> float:
    """Approximate Black-Scholes call delta.

    Parameters
    ----------
    S : spot price
    K : strike price
    T : time to expiry in years
    sigma : implied volatility (annualized)
    r : risk-free rate
    """
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return 0.0
    from scipy.stats import norm

    d1 = (math.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * math.sqrt(T))
    return float(norm.cdf(d1))


def _interpolate_iv_at_delta(
    chain_df: pd.DataFrame,
    spot: float,
    T: float,
    target_delta: float,
    is_call: bool = True,
) -> float | None:
    """Interpolate IV at a target delta from an options chain.

    Finds the two strikes whose deltas bracket the target and linearly
    interpolates the IV between them.

    Parameters
    ----------
    chain_df : DataFrame with 'strike' and 'impliedVolatility' columns
    spot : current stock price
    T : time to expiry in years
    target_delta : desired delta (e.g. 0.25 for 25-delta)
    is_call : True for calls, False for puts

    Returns
    -------
    Interpolated IV at the target delta, or None if interpolation fails.
    """
    if chain_df.empty or "strike" not in chain_df.columns:
        return None

    iv_col = "impliedVolatility"
    if iv_col not in chain_df.columns:
        return None

    # Filter to rows with valid IV
    valid = chain_df[chain_df[iv_col].notna() & (chain_df[iv_col] > 0.01)].copy()
    if len(valid) < 2:
        return None

    # Compute delta for each strike
    deltas = []
    for _, row in valid.iterrows():
        K = float(row["strike"])
        sigma = float(row[iv_col])
        d = _bs_delta_call(spot, K, T, sigma)
        if not is_call:
            d = d - 1.0  # put delta = call delta - 1
            d = abs(d)  # work with absolute delta for puts
        deltas.append(d)

    valid = valid.copy()
    valid["delta"] = deltas

    # Sort by distance to target delta
    if len(valid) < 2:
        return float(valid.iloc[0][iv_col])

    # R498: interpolate between the strikes that BRACKET the target delta.
    #
    # The previous code took the two rows closest IN ABSOLUTE DISTANCE to the
    # target and clamped the interpolation weight to [0, 1]. Both halves are
    # wrong when the target sits at the edge of the chain's delta span:
    #
    #  * The two nearest rows need not bracket the target at all. Measured on a
    #    well-formed 80..120 call chain at 25 delta: the deltas around the
    #    target are 0.245 (K=115), 0.331 (K=110) and 0.180 (K=120); the two
    #    CLOSEST are 0.245 and 0.180 -- both BELOW 0.25 -- so the pair does not
    #    contain the target and the clamped weight silently extrapolates from
    #    two strikes that are not a bracket.
    #  * When no strike is near the target at all, the clamp returns the nearer
    #    row's IV as if it were the 25-delta IV. Measured on a deep-OTM chain
    #    whose call deltas are [0.0001, 0.0002, 0.0004]: the function returned
    #    **0.3** (an arbitrary wing strike) and the risk reversal came out as
    #    exactly **0.0** -- a fabricated "no skew" reading. Degenerate inputs do
    #    the same: with T <= 0 or spot <= 0 every `_bs_delta_call` is 0.0, so
    #    all deltas tie and the answer is whichever row sorts first.
    #
    # A 25-delta IV exists only when the chain spans the target: take the
    # largest delta <= target and the smallest delta >= target, interpolate
    # between them, and return None when either side is missing.
    if T <= 0 or spot <= 0:
        return None
    below = valid[valid["delta"] <= target_delta]
    above = valid[valid["delta"] >= target_delta]
    if below.empty or above.empty:
        return None
    row1 = below.loc[valid.loc[below.index, "delta"].idxmax()]
    row2 = above.loc[valid.loc[above.index, "delta"].idxmin()]

    d1, iv1 = float(row1["delta"]), float(row1[iv_col])
    d2, iv2 = float(row2["delta"]), float(row2[iv_col])

    if abs(d2 - d1) < 1e-8:
        return float(iv1)

    # Linear interpolation between the bracketing pair
    weight = (target_delta - d1) / (d2 - d1)
    weight = max(0.0, min(1.0, weight))  # clamp
    iv = iv1 + weight * (iv2 - iv1)
    return float(iv)


# ---------------------------------------------------------------------------
# Individual signal computations
# ---------------------------------------------------------------------------


def _compute_put_call_ratio(
    calls_df: pd.DataFrame,
    puts_df: pd.DataFrame,
    min_volume: int = 100,
) -> float | None:
    """Compute put/call volume ratio from options chain.

    Parameters
    ----------
    calls_df : call options chain
    puts_df : put options chain
    min_volume : minimum total volume to consider valid

    Returns
    -------
    Put volume / call volume ratio, or None if insufficient data.
    """
    call_vol = 0
    put_vol = 0

    if "volume" in calls_df.columns:
        call_vol = int(calls_df["volume"].fillna(0).sum())
    if "volume" in puts_df.columns:
        put_vol = int(puts_df["volume"].fillna(0).sum())

    if call_vol < min_volume and put_vol < min_volume:
        return None

    if call_vol == 0:
        return 5.0  # cap at 5.0 for extreme bearish

    return round(put_vol / call_vol, 4)


def _compute_risk_reversal(
    calls_df: pd.DataFrame,
    puts_df: pd.DataFrame,
    spot: float,
    T: float,
) -> float | None:
    """Compute 25-delta risk reversal (call IV - put IV at 25-delta).

    Negative value = puts more expensive than calls = bearish expectations.
    This is the single best options-derived predictor of large moves.

    Parameters
    ----------
    calls_df : call options chain with strike and impliedVolatility
    puts_df : put options chain with strike and impliedVolatility
    spot : current stock price
    T : time to expiry in years
    """
    call_iv_25d = _interpolate_iv_at_delta(calls_df, spot, T, 0.25, is_call=True)
    put_iv_25d = _interpolate_iv_at_delta(puts_df, spot, T, 0.25, is_call=False)

    if call_iv_25d is None or put_iv_25d is None:
        return None

    return round(call_iv_25d - put_iv_25d, 6)


def _compute_iv_skew(
    puts_df: pd.DataFrame,
    spot: float,
) -> float | None:
    """Compute IV skew: OTM put IV / ATM IV.

    Values above 1.2 indicate elevated tail fear (puts are disproportionately
    expensive relative to ATM options).

    Parameters
    ----------
    puts_df : put options chain with strike and impliedVolatility
    spot : current stock price
    """
    iv_col = "impliedVolatility"
    if puts_df.empty or iv_col not in puts_df.columns:
        return None
    # R489: the sibling `_interpolate_iv_at_delta` guards `"strike" not in
    # columns` and returns None; this function did not, so a puts chain with
    # impliedVolatility but no strike raised `KeyError: 'strike'` out of
    # `compute_options_signals`.  In production (`main.py`) that is caught and
    # logged at DEBUG, so ONE missing vendor column silently dropped all seven
    # options signals.
    if "strike" not in puts_df.columns:
        return None

    valid = puts_df[puts_df[iv_col].notna() & (puts_df[iv_col] > 0.01)].copy()
    if len(valid) < 3:
        return None

    # ATM: strike closest to spot
    valid["moneyness"] = (valid["strike"] / spot).astype(float)

    atm_mask = (valid["moneyness"] > 0.95) & (valid["moneyness"] < 1.05)
    atm_rows = valid[atm_mask]
    if atm_rows.empty:
        # Fallback: closest strike to spot
        valid["dist"] = (valid["strike"] - spot).abs()
        atm_iv = float(valid.sort_values("dist").iloc[0][iv_col])
    else:
        atm_iv = float(atm_rows[iv_col].mean())

    if atm_iv < 0.01:
        return None

    # OTM put: strike at ~90% of spot
    otm_mask = (valid["moneyness"] > 0.85) & (valid["moneyness"] < 0.95)
    otm_rows = valid[otm_mask]
    if otm_rows.empty:
        return None

    otm_iv = float(otm_rows[iv_col].mean())

    return round(otm_iv / atm_iv, 4)


# ---------------------------------------------------------------------------
# Options-implied default probability (Carr & Wu 2011)
# ---------------------------------------------------------------------------
#
# Deep-OTM put prices embed a risk-neutral probability of a large fall, so they carry
# default-relevant information that a structural (Merton) model cannot see: Merton reads the
# equity surface, puts read the OPTION surface. Ported from `py_vollib`'s structure -- see
# `plans/hf-1.3-options-implied-pd-plan.md` for the donor comparison and the ripple analysis.
#
# The donor's two transferable ideas, neither needing its dependency:
#   1. price -> sigma is an INVERSION, not a fit (we consume the vendor's impliedVolatility
#      instead, because the chain already carries it);
#   2. RANGE-REJECT before trusting a quote: a put price outside [0, K*D] is bad data, and the
#      donor says so explicitly rather than returning a number.
#
# Deliberately NOT a physical default frequency: `implied_pd_tail` is risk-neutral and carries a
# risk premium. It is named so it cannot be confused with Merton's `default_probability`.

#: Annual risk-free rate used for discounting. A documented constant, matching the default of
#: `_bs_delta_call` above, NOT a fitted parameter -- recorded because it is an assumption.
_PD_RISK_FREE_RATE = 0.05

#: A strike counts as "deep OTM" below this fraction of spot. 0.90 keeps the sample to puts whose
#: payoff requires a real decline, which is the quantity Carr & Wu relate to credit risk.
_PD_OTM_MONEYNESS = 0.90

#: Minimum open interest for a quote to be trusted; illiquid strikes carry stale prices.
_PD_MIN_OPEN_INTEREST = 1


def _compute_implied_default_probability(
    puts_df: pd.DataFrame,
    spot: float,
    T: float,
) -> dict[str, float | int | None]:
    """Risk-neutral probability of finishing below the deep-OTM put strikes.

    A put's payoff is at most its strike, so its price can never exceed the discounted strike.
    Under a risk-neutral measure the price IS the discounted expected payoff, so
    ``price / (K * D)`` is the market-implied probability that the underlying finishes below
    ``K``. Averaging that across the deepest liquid strikes gives one tail probability.

    Parameters
    ----------
    puts_df : raw put chain (needs ``strike``, ``lastPrice`` or ``bid``, and ``openInterest``
        when present). The chain is passed through untouched by ``_load_options_inputs``, which
        is what makes this computable here rather than after the surface has been discarded.
    spot : current underlying price; used only to select the OTM subset.
    T : time to expiry in years.

    Returns
    -------
    dict with ``implied_pd_tail`` (0-1 or None), ``implied_pd_strike`` (the strike the mean
    refers to, or None) and ``implied_pd_n_strikes``. Never raises: a malformed or thin chain
    yields ``None`` values, because a step that crashes on bad vendor data is worse than one that
    reports it could not measure.
    """
    out: dict[str, float | int | None] = {
        "implied_pd_tail": None,
        "implied_pd_strike": None,
        "implied_pd_n_strikes": 0,
    }
    try:
        if puts_df is None or not isinstance(puts_df, pd.DataFrame) or puts_df.empty:
            return out
        if not (spot and spot > 0) or not (T and T > 0):
            return out
        if "strike" not in puts_df.columns:
            return out

        # Prefer a traded price; fall back to the bid, then to the mid of bid/ask.
        price_col = None
        for candidate in ("lastPrice", "bid"):
            if candidate in puts_df.columns and puts_df[candidate].notna().any():
                price_col = candidate
                break
        if price_col is None:
            return out

        df = puts_df[puts_df["strike"].notna() & puts_df[price_col].notna()].copy()
        if df.empty:
            return out
        df["strike"] = df["strike"].astype(float)
        df = df[df["strike"] > 0]
        if df.empty:
            return out

        # Deep OTM only: these are the strikes whose payoff requires a genuine decline.
        otm = df[df["strike"] < spot * _PD_OTM_MONEYNESS]
        if otm.empty:
            return out

        if "openInterest" in otm.columns:
            liquid = otm[otm["openInterest"].fillna(0) >= _PD_MIN_OPEN_INTEREST]
            if not liquid.empty:
                otm = liquid

        discount = math.exp(-_PD_RISK_FREE_RATE * T)
        if discount <= 0:
            return out

        probs: list[float] = []
        # `strict=True`: both arrays come from the same frame, so unequal lengths would mean the
        # frame changed underneath us — a bug worth raising, not tolerating.
        for strike, price in zip(otm["strike"].to_numpy(), otm[price_col].to_numpy(), strict=True):
            k = float(strike)
            p = float(price)
            cap = k * discount
            # RANGE-REJECT (the donor's discipline): a price outside [0, K*D] is not a
            # probability problem, it is bad data. Skip it rather than let one stale quote move
            # the average.
            if cap <= 0 or p < 0 or p > cap:
                continue
            probs.append(p / cap)

        if not probs:
            return out

        out["implied_pd_tail"] = round(sum(probs) / len(probs), 6)
        out["implied_pd_strike"] = round(float(otm["strike"].min()), 4)
        out["implied_pd_n_strikes"] = len(probs)
        return out
    except Exception as exc:  # a measurement helper must not break the step
        logger.debug("Implied default probability unavailable: %s", exc)
        return out


def _fetch_vix_term_structure() -> float | None:
    """Fetch VIX term structure: VIX / VIX3M ratio.

    Above 1.0 = backwardation = market expects near-term stress to exceed
    longer-term expectations (historically precedes selloffs).
    """
    try:
        import yfinance as yf

        # Batch fetch VIX and VIX3M
        data = yf.download(
            ["^VIX", "^VIX3M"],
            period="5d",
            progress=False,
            threads=False,
        )

        if data.empty:
            return None

        # yfinance multi-ticker returns MultiIndex columns: (metric, ticker)
        close = data.get("Close", data)

        vix_val = None
        vix3m_val = None

        if isinstance(close.columns, pd.MultiIndex):
            if "^VIX" in close.columns.get_level_values(-1):
                vix_series = (
                    close.xs("^VIX", axis=1, level=-1)
                    if close.columns.nlevels > 1
                    else close["^VIX"]
                )
                vix_val = float(vix_series.dropna().iloc[-1])
            if "^VIX3M" in close.columns.get_level_values(-1):
                vix3m_series = (
                    close.xs("^VIX3M", axis=1, level=-1)
                    if close.columns.nlevels > 1
                    else close["^VIX3M"]
                )
                vix3m_val = float(vix3m_series.dropna().iloc[-1])
        else:
            if "^VIX" in close.columns:
                vix_val = float(close["^VIX"].dropna().iloc[-1])
            if "^VIX3M" in close.columns:
                vix3m_val = float(close["^VIX3M"].dropna().iloc[-1])

        if vix_val is None or vix3m_val is None or vix3m_val < 1.0:
            return None

        return round(vix_val / vix3m_val, 4)

    except Exception as exc:
        logger.debug("VIX term structure fetch failed: %s", exc)
        return None


def _fetch_skew_index() -> float | None:
    """Fetch CBOE SKEW index value.

    The SKEW index measures tail risk priced into S&P 500 options.
    Range: ~100 (no tail risk) to ~170 (extreme tail risk priced in).
    """
    try:
        import yfinance as yf

        skew = yf.Ticker("^SKEW")
        hist = skew.history(period="5d")
        if hist.empty:
            return None

        return round(float(hist["Close"].dropna().iloc[-1]), 2)

    except Exception as exc:
        logger.debug("SKEW index fetch failed: %s", exc)
        return None


def _compute_variance_risk_premium(
    iv30: float | None,
    realized_vol: float | None,
) -> float | None:
    """Compute variance risk premium: IV^2 - RV^2 (annualized).

    Positive = market expects more volatility than recently realized.
    Bollerslev, Tauchen & Zhou (2009) show this predicts equity returns
    1-6 months ahead.

    Parameters
    ----------
    iv30 : 30-day implied volatility (annualized, e.g. 0.25 for 25%)
    realized_vol : realized volatility (annualized, e.g. 0.20 for 20%)
    """
    if iv30 is None or realized_vol is None:
        return None
    if iv30 < 0.001 or realized_vol < 0.001:
        return None

    return round(iv30**2 - realized_vol**2, 6)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


@dataclass
class OptionsInputs:
    """Everything :func:`compute_options_signals` needs from outside the frame.

    This is the injection seam. The step's *fetch* half produces one of these; the *compute*
    half consumes it. Splitting them is what makes the step reproducible, because the compute
    half is then a pure function of ``(cache, inputs)`` -- the same shape as a Qlib
    ``Processor``, which transforms a frame it is handed and never fetches.

    ``time_to_expiry`` is part of the payload rather than derived inside the step because the
    fetch path derives it from ``datetime.now()``; carrying it makes the injection pin the
    clock as well as the network.
    """

    nearest_expiry: str = ""
    calls: pd.DataFrame = None  # type: ignore[assignment]
    puts: pd.DataFrame = None  # type: ignore[assignment]
    time_to_expiry: float = 0.001
    vix_term_structure: float | None = None
    skew_index: float | None = None

    def __post_init__(self) -> None:
        # Empty frames, not None: the compute half calls ``.empty`` on both immediately, and a
        # bare None here would be an AttributeError instead of the "empty options chain" result
        # the pre-seam code produced.
        if self.calls is None:
            self.calls = pd.DataFrame()
        if self.puts is None:
            self.puts = pd.DataFrame()


def _load_options_inputs(ticker: str) -> OptionsInputs | None:
    """Fetch the options inputs for *ticker* -- the step's I/O half.

    Takes no frame: the fetch needs none (the spot price comes from the cache in the compute
    half). An earlier draft passed ``cache`` and never read it, which is the kind of unused
    parameter that later invites a caller to assume it matters.

    Returns ``None`` when yfinance is unavailable (the pre-seam behaviour: log and return the
    cache unchanged). Raises for a fetch/parse failure, which the caller records on the result
    exactly as the pre-seam ``except`` did.
    """
    try:
        import yfinance as yf
    except ImportError:
        logger.debug("yfinance not available for options signals")
        return None

    tick = yf.Ticker(ticker)

    expirations = tick.options
    if not expirations:
        raise ValueError("no options expirations available")

    # Use the nearest expiration (most liquid, most informative)
    nearest_exp = expirations[0]

    # Compute time to expiry in years
    from datetime import datetime

    exp_date = datetime.strptime(nearest_exp, "%Y-%m-%d")
    now = datetime.now()
    T = max((exp_date - now).days / 365.0, 0.001)

    chain = tick.option_chain(nearest_exp)

    return OptionsInputs(
        nearest_expiry=nearest_exp,
        calls=chain.calls,
        puts=chain.puts,
        time_to_expiry=T,
        vix_term_structure=_fetch_vix_term_structure(),
        skew_index=_fetch_skew_index(),
    )


def compute_options_signals(
    cache: pd.DataFrame,
    ticker: str,
    market_id: str = "",
    options_data: OptionsInputs | None = None,
) -> tuple[pd.DataFrame, OptionsSignalResult]:
    """Compute options-derived forward-looking signals and inject into cache.

    Only works for US-listed stocks with liquid options chains (via yfinance).
    For non-US markets, returns the cache unchanged with an empty result.

    Parameters
    ----------
    cache : daily cache DataFrame
    ticker : stock ticker symbol (e.g. "AAPL")
    market_id : market identifier (options only available for US markets)
    options_data : optional pre-loaded chain to compute on instead of fetching.

        ``None`` (the default) fetches -- ``yf.Ticker``, ``option_chain``,
        :func:`_fetch_vix_term_structure` and :func:`_fetch_skew_index` -- which is what
        production does, so behaviour is unchanged. Supplying an :class:`OptionsInputs`
        makes this step a *pure transform* with no network call and no wall-clock read,
        which is what lets the byte-identical gate run it twice and get the same frame.
        It also pins ``time_to_expiry``: the fetch path derives it from ``datetime.now()``,
        so two runs on different days would otherwise differ even with identical chains.

    Returns
    -------
    (cache, OptionsSignalResult) -- cache with 6 new constant columns
    """
    result = OptionsSignalResult()

    # Options chains are only reliably available for US-listed stocks
    # via yfinance. Non-US markets return empty chains.
    us_markets = {"us_sec_edgar", ""}
    if market_id and market_id not in us_markets:
        logger.debug("Options signals skipped for non-US market: %s", market_id)
        return cache, result

    if not ticker:
        return cache, result

    try:
        inputs = options_data if options_data is not None else _load_options_inputs(ticker)
    except Exception as exc:
        # Preserves the pre-seam contract: any fetch/parse failure was caught here and
        # recorded on the result rather than raised.
        result.error = str(exc)
        logger.warning("Options signals failed for %s: %s", ticker, exc)
        return cache, result

    if inputs is None:
        return cache, result

    nearest_exp = inputs.nearest_expiry
    result.nearest_expiry = nearest_exp
    calls_df = inputs.calls
    puts_df = inputs.puts
    T = inputs.time_to_expiry

    result.n_calls = len(calls_df)
    result.n_puts = len(puts_df)

    if calls_df.empty and puts_df.empty:
        result.error = "empty options chain"
        return cache, result

    # Get current spot price from cache
    spot = None
    if "close" in cache.columns and cache["close"].notna().any():
        spot = float(cache["close"].dropna().iloc[-1])

    if spot is None or spot <= 0:
        result.error = "no spot price available"
        return cache, result

    # ---- Compute all 6 signals ----

    # 1. Put/Call Ratio
    pcr = _compute_put_call_ratio(calls_df, puts_df)
    result.put_call_ratio = pcr
    if pcr is not None:
        cache["put_call_ratio"] = pcr

    # 2. Risk Reversal (25-delta)
    rr = _compute_risk_reversal(calls_df, puts_df, spot, T)
    result.risk_reversal_25d = rr
    if rr is not None:
        cache["risk_reversal_25d"] = rr

    # 3. IV Skew (OTM put IV / ATM IV)
    skew = _compute_iv_skew(puts_df, spot)
    result.iv_skew = skew
    if skew is not None:
        cache["iv_skew"] = skew

    # 4. VIX Term Structure
    vts = inputs.vix_term_structure
    result.vix_term_structure = vts
    if vts is not None:
        cache["vix_term_structure"] = vts

    # 5. SKEW Index
    skew_idx = inputs.skew_index
    result.skew_index = skew_idx
    if skew_idx is not None:
        cache["skew_index"] = skew_idx

    # 6. Variance Risk Premium
    iv30 = None
    if "iv30" in cache.columns and cache["iv30"].notna().any():
        iv30 = float(cache["iv30"].dropna().iloc[-1])

    rv = None
    if "volatility_21d" in cache.columns and cache["volatility_21d"].notna().any():
        rv = float(cache["volatility_21d"].dropna().iloc[-1])

    vrp = _compute_variance_risk_premium(iv30, rv)
    result.variance_risk_premium = vrp
    if vrp is not None:
        cache["variance_risk_premium"] = vrp

    # 7. Options-implied tail probability (Carr & Wu 2011).
    # Computed HERE, not in `advanced_methods.py` as the HF plan's own text says: the raw put
    # surface is only alive inside this function (`_load_options_inputs` passes `chain.puts`
    # untouched, and `OptionsSignalResult` keeps aggregates). Moving the computation later would
    # mean the strikes and prices it needs no longer exist. See
    # `plans/hf-1.3-options-implied-pd-plan.md` PART 1.
    _pd = _compute_implied_default_probability(puts_df, spot, T)
    result.implied_pd_tail = _pd["implied_pd_tail"]
    result.implied_pd_strike = _pd["implied_pd_strike"]
    result.implied_pd_n_strikes = int(_pd["implied_pd_n_strikes"] or 0)
    if result.implied_pd_tail is not None:
        cache["options_implied_pd_tail"] = float(result.implied_pd_tail)

    result.available = True
    logger.info(
        "Options signals computed for %s: PCR=%.2f, RR25d=%s, skew=%s, VTS=%s, SKEW=%s, VRP=%s, "
        "implied_PD=%s (%d strikes)",
        ticker,
        pcr if pcr is not None else 0,
        f"{rr:.4f}" if rr is not None else "N/A",
        f"{skew:.3f}" if skew is not None else "N/A",
        f"{vts:.3f}" if vts is not None else "N/A",
        f"{skew_idx:.1f}" if skew_idx is not None else "N/A",
        f"{vrp:.6f}" if vrp is not None else "N/A",
        f"{result.implied_pd_tail:.4%}" if result.implied_pd_tail is not None else "N/A",
        result.implied_pd_n_strikes,
    )

    return cache, result
