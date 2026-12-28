"""Shared helpers for the Hedge Fund Analysis pipeline.

Provides utilities for extracting quarterly/annual data from raw
statement DataFrames, loading HF config weights, and safe math.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "hedge_fund_weights.yml"
_config_cache: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------


def load_hf_config(*, reload: bool = False) -> dict[str, Any]:
    """Load hedge fund weights from config/hedge_fund_weights.yml."""
    global _config_cache
    if _config_cache is not None and not reload:
        return _config_cache
    try:
        if _CONFIG_PATH.exists():
            from operator1.config_loader import load_yaml_strict

            _config_cache = load_yaml_strict(_CONFIG_PATH)
        else:
            logger.debug("HF config not found at %s, using defaults", _CONFIG_PATH)
            _config_cache = {}
    except Exception as exc:
        logger.debug("Failed to load HF config: %s", exc)
        _config_cache = {}
    return _config_cache


def get_hf_weight(dotted_path: str, default: Any = None) -> Any:
    """Get a nested value from HF config using dot notation."""
    cfg = load_hf_config()
    keys = dotted_path.split(".")
    current = cfg
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


# ---------------------------------------------------------------------------
# Raw statement DataFrame extractors
# ---------------------------------------------------------------------------


#: Columns whose magnitude scales with the reporting period. A 10-K flow value covers a
#: full year; a stock (balance-sheet) value is a point-in-time figure and must never be
#: rescaled by the cadence. Used by `extract_quarterly_series` to normalise annual rows
#: onto a quarterly basis (ledger R93).
_FLOW_COLUMNS: frozenset[str] = frozenset(
    {
        "revenue",
        "cost_of_revenue",
        "gross_profit",
        "operating_income",
        "ebit",
        "ebitda",
        "net_income",
        "interest_expense",
        "taxes",
        "sga_expenses",
        "rd_expenses",
        "operating_cash_flow",
        "capex",
        "free_cash_flow",
        "investing_cf",
        "financing_cf",
        "dividends_paid",
        "stock_buybacks",
        "depreciation_amortization",
    }
)


def extract_quarterly_series(
    df: pd.DataFrame,
    column: str,
    n_periods: int = 8,
    date_col: str = "report_date",
) -> pd.Series:
    """Extract a time-ordered Series of quarterly values from a raw DF.

    Parameters
    ----------
    df:
        Raw statement DataFrame (income_df, balance_df, or cashflow_df)
        with one row per filing period.
    column:
        Column name to extract (e.g. ``"revenue"``, ``"total_assets"``).
    n_periods:
        Maximum number of most recent periods to return.
    date_col:
        Date column to use for ordering.

    Returns
    -------
    pd.Series indexed by report_date with the column values.
    Empty Series if column not found or DF is empty.

    Period handling (ledger R93)
    ----------------------------
    Despite this function's name, a statement is NOT guaranteed to hold only
    quarters. The SEC fetch path retrieves 10-K (annual) and 10-Q (quarterly)
    filings into one frame, and the real AAPL income_statement contains two annual
    totals (416B, 478B revenue) among eight rows at uniform 91-day spacing -- so
    the dates look quarterly while two values are yearly.

    When a ``period_type`` column is present it is now honoured: ANNUAL rows are
    converted to per-quarter equivalents (value / 4 for flows) so a caller summing
    four periods still gets a trailing-twelve-month figure, and ``semiannual`` rows
    are divided by 2. Without that conversion a 4-row sum mixes one-year and
    three-month magnitudes, which is how the DCF reached an intrinsic value 6.5x the
    market price.

    If the column is ABSENT, the series is returned as-is -- this function cannot
    invent a periodicity it was not told. That is a deliberate limit, not an
    oversight: guessing from date spacing was measured to fail on exactly this data
    (uniform 91-day gaps around annual rows).
    """
    if df is None or df.empty or column not in df.columns:
        return pd.Series(dtype=float)

    work = df.copy()
    if date_col in work.columns:
        work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
        work = work.dropna(subset=[date_col])
        work = work.sort_values(date_col).drop_duplicates(subset=[date_col], keep="last")
        work = work.set_index(date_col)
    elif work.index.name == date_col or hasattr(work.index, "date"):
        work = work.sort_index()
    else:
        # No date column -- just use row order
        pass

    series = work[column].dropna()

    # Normalise annual/semiannual rows to a quarterly basis when the frame says so.
    if "period_type" in work.columns:
        pt = work["period_type"].astype(str).str.lower().str.strip()
        # Flow variables scale with the period; stock (balance-sheet) variables do
        # NOT -- a total_assets figure is a point-in-time value regardless of the
        # reporting cadence. Dividing a stock value by 4 would be a new error.
        is_flow = column in _FLOW_COLUMNS
        if is_flow:
            annual_mask = pt.isin(["annual", "10-k", "a", "fy"]).reindex(
                series.index, fill_value=False
            )
            semi_mask = pt.isin(["semiannual", "semi-annual", "h"]).reindex(
                series.index, fill_value=False
            )
            if annual_mask.any() or semi_mask.any():
                series = series.copy()
                series[annual_mask] = series[annual_mask] / 4.0
                series[semi_mask] = series[semi_mask] / 2.0

    if len(series) > n_periods:
        series = series.iloc[-n_periods:]
    return series.astype(float)


def extract_latest_value(
    df: pd.DataFrame,
    column: str,
    date_col: str = "report_date",
) -> float | None:
    """Extract the most recent non-NaN value of a column from a raw DF."""
    series = extract_quarterly_series(df, column, n_periods=1, date_col=date_col)
    if series.empty:
        return None
    val = series.iloc[-1]
    if pd.isna(val) or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return float(val)


def extract_qoq_changes(
    df: pd.DataFrame,
    column: str,
    n_periods: int = 8,
    date_col: str = "report_date",
) -> pd.Series:
    """Extract quarter-over-quarter percentage changes.

    Returns a Series of pct_change values (e.g. 0.05 = +5% Q/Q).
    First value is NaN (no prior quarter).
    """
    series = extract_quarterly_series(df, column, n_periods=n_periods + 1, date_col=date_col)
    if len(series) < 2:
        return pd.Series(dtype=float)
    changes = series.pct_change(fill_method=None).iloc[1:]  # drop first NaN
    return changes


def extract_yoy_changes(
    df: pd.DataFrame,
    column: str,
    n_periods: int = 8,
    date_col: str = "report_date",
) -> pd.Series:
    """Extract year-over-year changes (4-period lag for quarterly data).

    Returns pct_change with lag=4 (i.e. same quarter last year).
    """
    series = extract_quarterly_series(df, column, n_periods=n_periods + 4, date_col=date_col)
    if len(series) < 5:
        return pd.Series(dtype=float)
    yoy = series.pct_change(periods=4, fill_method=None).dropna()
    return yoy


def compute_rolling_slope(series: pd.Series, window: int = 8) -> float | None:
    """Compute the OLS slope of the last ``window`` values.

    Returns the slope coefficient (positive = trending up).
    None if insufficient data.
    """
    if series is None or len(series) < max(3, window // 2):
        return None
    recent = series.dropna().iloc[-window:]
    if len(recent) < 3:
        return None
    x = np.arange(len(recent), dtype=float)
    y = recent.values.astype(float)
    # R483: a constant series has slope 0 by definition, but `np.polyfit` returns
    # float noise of either sign (-4.8e-15 at window 8, +2.5e-15 at window 12;
    # measured 5 of 6 window sizes).  Callers test `slope < 0` for a downturn, so
    # that noise flipped `fcf_quality.degradation_flag` to True on a perfectly
    # FLAT series and the narrative read "FCF quality degrading over recent
    # quarters".  A flat input is answered exactly.
    if y.size and np.ptp(y) == 0.0:
        return 0.0
    # Simple OLS: slope = cov(x,y) / var(x)
    try:
        slope = np.polyfit(x, y, 1)[0]
        return float(slope) if np.isfinite(slope) else None
    except (np.linalg.LinAlgError, ValueError):
        return None


def safe_divide(
    numerator: float | None,
    denominator: float | None,
    default: float | None = None,
    epsilon: float = 1e-9,
) -> float | None:
    """Safe division with NaN/zero/tiny protection."""
    if numerator is None or denominator is None:
        return default
    try:
        n, d = float(numerator), float(denominator)
        if not np.isfinite(n) or not np.isfinite(d):
            return default
        if abs(d) < epsilon:
            return default
        result = n / d
        return result if np.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def normalize_score(value: float, floor: float = 0.0, ceiling: float = 100.0) -> float:
    """Clamp a score to [floor, ceiling]."""
    if not np.isfinite(value):
        return (floor + ceiling) / 2
    return max(floor, min(ceiling, value))


# ---------------------------------------------------------------------------
# HF data readiness assessment
# ---------------------------------------------------------------------------

# Minimum columns required per HF tier to produce meaningful (non-default) scores
HF_REQUIRED_COLUMNS: dict[str, dict[str, list[str]]] = {
    "tier1_earnings": {
        "income": ["revenue", "net_income"],
        "cashflow": ["operating_cash_flow"],
        "balance": ["total_assets"],
    },
    "tier2_cashflow": {
        "cashflow": ["operating_cash_flow", "capex"],
        "income": ["interest_expense"],
        "balance": ["total_debt", "total_equity"],
    },
    "tier3_balance_sheet": {
        "balance": ["receivables", "inventory", "goodwill"],
        "income": ["revenue", "cost_of_revenue"],
    },
    "tier4_inflection": {
        "income": ["revenue", "net_income", "gross_profit"],
    },
    "tier5_valuation": {
        "cashflow": ["operating_cash_flow", "capex"],
        "balance": ["total_debt", "cash_and_equivalents"],
    },
}


def assess_hf_readiness(
    income_df: pd.DataFrame | None,
    balance_df: pd.DataFrame | None,
    cashflow_df: pd.DataFrame | None,
) -> dict:
    """Assess whether raw statement DFs have sufficient data for HF analysis.

    Returns a dict with:
    - ``sufficient``: True if minimum viable data is present
    - ``tier_readiness``: per-tier breakdown (ready, present, missing)
    - ``n_tiers_ready``: count of tiers with enough data (0-5)
    - ``min_periods``: fewest rows across non-empty DFs
    - ``warnings``: list of human-readable warnings
    """
    df_map = {
        "income": income_df if income_df is not None else pd.DataFrame(),
        "balance": balance_df if balance_df is not None else pd.DataFrame(),
        "cashflow": cashflow_df if cashflow_df is not None else pd.DataFrame(),
    }

    tier_readiness: dict[str, dict] = {}
    n_ready = 0

    for tier_name, requirements in HF_REQUIRED_COLUMNS.items():
        present: list[str] = []
        missing: list[str] = []

        for df_key, columns in requirements.items():
            df = df_map[df_key]
            for col in columns:
                if not df.empty and col in df.columns and df[col].notna().any():
                    present.append(f"{df_key}.{col}")
                else:
                    missing.append(f"{df_key}.{col}")

        ready = len(missing) == 0
        if ready:
            n_ready += 1
        tier_readiness[tier_name] = {
            "ready": ready,
            "present": present,
            "missing": missing,
        }

    # Min periods across non-empty DFs
    periods = []
    periods.extend(len(df) for df in df_map.values() if not df.empty)
    min_periods = min(periods) if periods else 0

    # Sufficient = tier1 ready AND at least 1 other tier AND min 2 periods
    tier1_ready = tier_readiness["tier1_earnings"]["ready"]
    sufficient = tier1_ready and n_ready >= 2 and min_periods >= 2

    warnings: list[str] = []
    if not tier1_ready:
        warnings.append(
            "Tier 1 (earnings) missing: need revenue + net_income + operating_cash_flow + total_assets"
        )
    if min_periods < 2:
        warnings.append(
            f"Insufficient filing periods: {min_periods} (need >= 2 for trend analysis)"
        )
    for tier_name, info in tier_readiness.items():
        if not info["ready"]:
            warnings.append(f"{tier_name}: missing {', '.join(info['missing'])}")

    return {
        "sufficient": sufficient,
        "tier_readiness": tier_readiness,
        "n_tiers_ready": n_ready,
        "min_periods": min_periods,
        "warnings": warnings,
    }


def get_cache_latest(cache: pd.DataFrame, column: str) -> float | None:
    """Get the latest non-NaN value from the daily cache."""
    if cache is None or cache.empty or column not in cache.columns:
        return None
    series = cache[column].dropna()
    if series.empty:
        return None
    val = series.iloc[-1]
    if pd.isna(val) or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return float(val)
