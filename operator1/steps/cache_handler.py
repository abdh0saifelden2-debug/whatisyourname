"""One cache handler for construction, persistence, and frequency.

Assembled verbatim from five modules that each did part of this job:

* ``operator1/steps/pit_merge.py``
* ``operator1/steps/cache_builder.py``
* ``operator1/estimation/frequency_interpolator.py``
* ``operator1/features/frequency_resampler.py``
* ``operator1/clients/frequency_separator.py``

Why one file: the five shared one vocabulary (statements in, daily
frame out, then resampled frames) but lived apart, so the rule for
"what is point in time" had to be re-imported at every seam and the
parts could drift. Bodies here are the original source, not a rewrite;
the merge rule and the string "NOT strict point-in-time" are unchanged.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd

from operator1.config_loader import get_global_config
from operator1.constants import CACHE_DIR, DATE_END, DATE_START
from operator1.types import EntityData, ExtractionResult, LookAheadError

logger = logging.getLogger(__name__)


# ==========================================================================
# From operator1/steps/pit_merge.py
# The point-in-time merge: one rule, no knobs.
# ==========================================================================

_DATE_LIKE = ("date", "report_date", "filing_date", "period_start", "period_end")

# Date strings the PIT clients actually emit, tried in this order. ISO first
# because it is unambiguous; the day/month orderings follow because providers
# differ and `pd.to_datetime` without a format cannot tell 03/04/2024 apart.
# `_parse_date_column` only accepts an explicit format when it parses at least as
# many rows as bare inference would, so a wrong guess here cannot lose data.
_PROVIDER_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%Y%m%d",
)

DEFAULT_STATEMENTS: tuple[str, ...] = (
    "income_statement",
    "balance_sheet",
    "cashflow_statement",
)


@dataclass
class MergeResult:
    """A merged daily frame plus what happened while building it."""

    frame: pd.DataFrame
    merged_columns: list[str] = field(default_factory=list)
    # True only when every statement aligned on a real filing_date. A run with
    # this False is not point-in-time safe and says so.
    pit_safe: bool = True
    warnings: list[str] = field(default_factory=list)
    # Counted by the look-ahead assertion's callers when a value is found on a
    # day earlier than the first public date. Should always be zero on the held
    # path; non-zero means the hold logic regressed.
    leaked_days: int = 0
    first_leaked_day: str = ""


def resolve_public_date(
    stmt_df: pd.DataFrame,
    *,
    entity_id: str = "",
    stmt_name: str = "statement",
) -> tuple[pd.Series | None, str]:
    """Return ``(public_date_series, column_used)`` for *stmt_df*.

    The public date is the day a statement became knowable. Candidates are tried
    in a fixed order -- ``filing_date`` first, then ``report_date`` and the other
    provider spellings -- and there is no way to ask for a different order.
    Aligning on ``report_date`` puts a figure on the market up to a quarter
    before it was filed, so the fallback to it warns loudly instead of looking
    normal.

    Returns ``(None, "")`` when no usable date column exists, so the caller
    skips the statement rather than merging on something arbitrary.
    """
    for col in ("filing_date", "report_date", "date", "filed", "acceptedDate"):
        if col not in stmt_df.columns:
            continue
        parsed = _parse_date_column(stmt_df[col], col, stmt_name, entity_id)
        usable = parsed.notna()
        if not usable.any():
            logger.warning(
                "%s present but all-null in %s for %s; trying the next date column",
                col,
                stmt_name,
                entity_id,
            )
            continue
        nulls = int((~usable).sum())
        if nulls:
            logger.debug(
                "%s: %d row(s) dropped for an unparseable %s in %s",
                stmt_name,
                nulls,
                col,
                entity_id,
            )
        if col == "report_date":
            logger.warning(
                "Aligning %s for %s on report_date (period end) because no "
                "filing_date is available. This is NOT strict point-in-time -- "
                "expect look-ahead bias.",
                stmt_name,
                entity_id,
            )
        return parsed, col

    return None, ""


def _parse_date_column(series: pd.Series, col: str, stmt_name: str, entity_id: str) -> pd.Series:
    """Parse a provider date column, preferring explicit formats.

    Parsing without a ``format`` makes pandas infer from the first non-null value
    and fall back to ``dateutil`` per element. That is slow, and the inference
    heuristic has changed between pandas releases -- so the same statements could
    align differently after an upgrade. In this function a dropped row means the
    statement is dropped from the PIT merge, so silent loss is the failure mode
    that matters.

    The explicit formats are tried FIRST, so the unambiguous majority (ISO, and
    any slash/dash form where the day is > 12) never reaches pandas' inference
    heuristic and never emits its warning.

    Ambiguous values such as ``03/04/2024`` cannot be resolved by any format
    list -- day-first and month-first are both valid readings -- so only those
    fall through to inference. That is a real ambiguity in the provider's data,
    not something a format string can fix, and it is logged as such.
    """
    raw = series
    best: pd.Series | None = None
    best_n = -1
    for fmt in _PROVIDER_DATE_FORMATS:
        explicit = pd.to_datetime(raw, format=fmt, errors="coerce")
        n = int(explicit.notna().sum())
        if n > best_n:
            best, best_n = explicit, n
        if n == len(raw):
            # Every row parsed by this format: unambiguous, stop here.
            return explicit

    if best is not None and best_n == len(raw):
        return best

    # Some value resisted every explicit format. Fall back to inference, which is
    # what the previous code always used, so this can never be worse.
    inferred = pd.to_datetime(raw, errors="coerce")
    if int(inferred.notna().sum()) > best_n:
        logger.debug(
            "%s in %s for %s: %d row(s) needed pandas inference (ambiguous or "
            "unlisted format); using it rather than losing the rows",
            col,
            stmt_name,
            entity_id,
            int(inferred.notna().sum()) - max(best_n, 0),
        )
        return inferred
    return best if best is not None else inferred


def _numeric_columns(df: pd.DataFrame, date_col: str) -> list[str]:
    """Value columns to merge: numeric, minus anything date-like."""
    cols = df.select_dtypes(include=["number"]).columns.tolist()
    return [c for c in cols if c != date_col and c.lower() not in _DATE_LIKE]


def merge_statement(
    daily_index: pd.DatetimeIndex,
    stmt_df: pd.DataFrame,
    *,
    entity_id: str = "",
    stmt_name: str = "statement",
    fields: tuple[str, ...] | None = None,
    column_aliases: dict[str, str] | None = None,
) -> MergeResult:
    """Align one periodic statement onto *daily_index*.

    This is the **only** point-in-time policy in the pipeline. There are no
    mode flags: alignment always keys on the public date (``filing_date`` when
    the source provides one, else ``report_date`` with a loud warning), and
    values are always held from their public date forward.

    That is deliberate. This function previously accepted ``preferred_date``,
    ``interpolate`` and ``strict_pit``, and every combination was a way to
    produce a different answer from the same input -- which is how six
    divergent merge implementations grew. A single policy that is always
    point-in-time removes the class of bug rather than the instance.

    Holding rather than interpolating is the safe choice: smoothing a period
    uses filings that were not yet public at the time, so it is look-ahead by
    construction. ``operator1.estimation.frequency_interpolator`` still exists
    for callers that need a smooth trajectory and accept that trade-off, but it
    is not reachable from the merge that produces the analysis cache.

    Never raises for missing or malformed data -- an unusable statement yields
    NaN so one bad source cannot abort a run.
    """
    result = MergeResult(frame=pd.DataFrame(index=daily_index))

    if stmt_df is None or stmt_df.empty:
        return _fill_nan(result, fields)

    public_date, date_col = resolve_public_date(
        stmt_df,
        entity_id=entity_id,
        stmt_name=stmt_name,
    )
    if public_date is None:
        result.pit_safe = False
        result.warnings.append(f"{stmt_name}: no usable date column")
        logger.warning("No usable date column in %s for %s -- skipping", stmt_name, entity_id)
        return _fill_nan(result, fields)

    if date_col != "filing_date":
        result.pit_safe = False
        result.warnings.append(f"{stmt_name}: aligned on {date_col}, not filing_date")

    df = stmt_df.copy()
    df["_public_date"] = public_date
    df = df.dropna(subset=["_public_date"])

    if column_aliases:
        # Rename raw provider names to canonical ones before selection, so
        # `fields` matches the canonical vocabulary regardless of source
        # spelling. Unknown columns pass through untouched.
        rename = {
            c: column_aliases[c]
            for c in df.columns
            if c in column_aliases and column_aliases[c] != c
        }
        if rename:
            df = df.rename(columns=rename)

    numeric = _numeric_columns(df, "_public_date")
    if fields:
        numeric = [c for c in numeric if c in fields]
    if not numeric:
        return _fill_nan(result, fields)

    # One row per public date. keep="last" takes the most recent filing for a
    # date.
    df = df.sort_values("_public_date").drop_duplicates(subset=["_public_date"], keep="last")
    indexed = df.set_index("_public_date")[numeric]

    aligned = _asof_hold(indexed, daily_index)

    result.frame = aligned
    result.merged_columns = list(aligned.columns)
    _assert_no_lookahead(aligned, indexed.index, entity_id, stmt_name)
    return result


def _asof_hold(indexed: pd.DataFrame, daily_index: pd.DatetimeIndex) -> pd.DataFrame:
    """Hold each value from its public date forward until the next statement.

    A forward fill from the public date only -- never backward -- so a value can
    never appear on a day before it was knowable.
    """
    combined = daily_index.union(indexed.index).sort_values()
    out = indexed.reindex(combined).ffill()
    return out.reindex(daily_index)


def _fill_nan(result: MergeResult, fields: tuple[str, ...] | None) -> MergeResult:
    """Give the caller the columns it asked for, as NaN."""
    frame = result.frame
    for f in fields or ():
        if f not in frame.columns:
            frame[f] = np.nan
    result.frame = frame
    return result


def pre_public_rows(
    aligned: pd.DataFrame,
    public_dates: pd.DatetimeIndex,
) -> tuple[pd.Index, pd.Timestamp | None]:
    """Rows of *aligned* that fall before the first public date, and that date."""
    if aligned.empty or len(public_dates) == 0:
        return aligned.index[:0], None
    first_public = public_dates.min()
    if not isinstance(first_public, pd.Timestamp):
        return aligned.index[:0], None
    return aligned.index[aligned.index < first_public], first_public


def clamp_pre_public(
    aligned: pd.DataFrame,
    public_dates: pd.DatetimeIndex,
) -> tuple[int, str]:
    """Blank values on rows earlier than the first public date, in place.

    Returns ``(days_blanked, first_blanked_day)``. This is the single
    implementation of "remove what the data could not yet have contained", so
    every caller -- the daily merge and the W/M/Q resampler -- applies the same
    rule instead of each inventing its own.

    Blanking in place keeps callers simple; the returned count is what makes the
    removal visible in a log rather than a silent shrink.
    """
    early, _first = pre_public_rows(aligned, public_dates)
    if len(early) == 0 or not aligned.loc[early].notna().to_numpy().any():
        return 0, ""
    offending = aligned.loc[early].dropna(how="all")
    if offending.empty:
        return 0, ""
    first_day = str(offending.index[0].date())
    aligned.loc[early] = np.nan
    return len(offending), first_day


def _assert_no_lookahead(
    aligned: pd.DataFrame,
    public_dates: pd.DatetimeIndex,
    entity_id: str,
    stmt_name: str,
) -> None:
    """Raise if any value survives on a day before the first public date.

    On the held-value path this should be impossible: a forward fill from the
    public date cannot reach backwards. So reaching here means the hold logic
    itself is wrong -- an internal bug, not a data problem, and worth failing
    loudly rather than shipping a leaky cache.
    """
    early, first_public = pre_public_rows(aligned, public_dates)
    if len(early) == 0 or first_public is None:
        return
    if aligned.loc[early].notna().to_numpy().any():
        bad = aligned.loc[early].dropna(how="all")
        raise LookAheadError(
            entity=entity_id,
            statement=stmt_name,
            day=str(bad.index[0].date()),
            report_date=str(first_public.date()),
        )


def merge_statements(
    daily_index: pd.DatetimeIndex,
    statements: dict[str, pd.DataFrame],
    *,
    entity_id: str = "",
    fields: tuple[str, ...] | None = None,
    column_aliases: dict[str, str] | None = None,
    base: pd.DataFrame | None = None,
) -> MergeResult:
    """Merge several statements onto *daily_index*, one shared implementation.

    This is the single entry point for the whole pipeline -- the live run, the
    backtest runner, the linked-entity fetch and the cache builder all call it,
    so they cannot disagree about what "point in time" means.

    Earlier statements in *statements* win a column-name collision, so the
    caller's ordering is the priority (income > balance > cashflow).

    ``base`` is an existing daily frame to join onto; its columns are treated as
    already present and are not overwritten.
    """
    out = MergeResult(frame=base.copy() if base is not None else pd.DataFrame(index=daily_index))
    taken = set(out.frame.columns)

    for stmt_name, stmt_df in statements.items():
        r = merge_statement(
            daily_index,
            stmt_df,
            entity_id=entity_id,
            stmt_name=stmt_name,
            fields=fields,
            column_aliases=column_aliases,
        )
        out.pit_safe = out.pit_safe and r.pit_safe
        out.warnings.extend(r.warnings)
        out.leaked_days += r.leaked_days
        if not out.first_leaked_day and r.first_leaked_day:
            out.first_leaked_day = r.first_leaked_day

        new_cols = [c for c in r.frame.columns if c not in taken]
        if new_cols:
            out.frame = out.frame.join(r.frame[new_cols], how="left")
            taken.update(new_cols)
            out.merged_columns.extend(new_cols)
            logger.info(
                "Merged %s: %d columns (%d new)", stmt_name, r.frame.shape[1], len(new_cols)
            )

    if not out.pit_safe:
        logger.warning(
            "Merge for %s is NOT point-in-time safe: %s",
            entity_id or "target",
            "; ".join(out.warnings) or "unspecified",
        )
    return out


def summarise(result: MergeResult) -> dict[str, Any]:
    """Compact description for the run log and the dashboard."""
    return {
        "columns_merged": len(result.merged_columns),
        "pit_safe": result.pit_safe,
        "leaked_days": result.leaked_days,
        "first_leaked_day": result.first_leaked_day,
        "warnings": result.warnings,
    }


# ==========================================================================
# From operator1/steps/cache_builder.py
# Column registries, the date index, and cache assembly.
# ==========================================================================

PROFILE_FIELDS = (
    "isin",
    "ticker",
    "exchange",
    "currency",
    "country",
    "sector",
    "industry",
    "sub_industry",
)

QUOTE_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adjusted_close",
    "vwap",
    "market_cap",
    "shares_outstanding",
)

STATEMENT_FIELDS = (
    "revenue",
    "cost_of_revenue",
    "gross_profit",
    "operating_income",
    "ebit",
    "ebitda",
    "net_income",
    "interest_expense",
    "taxes",
    "total_assets",
    "total_liabilities",
    "total_equity",
    "current_assets",
    "current_liabilities",
    "cash_and_equivalents",
    "short_term_debt",
    "long_term_debt",
    "total_debt",
    "retained_earnings",
    "goodwill",
    "intangible_assets",
    "receivables",
    "inventory",
    "payables",
    "operating_cash_flow",
    "capex",
    "free_cash_flow",
    "investing_cf",
    "financing_cf",
    "dividends_paid",
    "stock_buybacks",
    "sga_expenses",
    "rd_expenses",
    "eps",
    "eps_diluted",
)

MACRO_INDICATOR_FIELDS = (
    "gdp_growth",
    "gdp_current_usd",
    "inflation_rate_yoy",
    "inflation_rate_daily_equivalent",
    "real_interest_rate",
    "lending_interest_rate",
    "unemployment_rate",
    "official_exchange_rate_lcu_per_usd",
    "credit_spread",
    "yield_curve_slope",
    "fx_volatility",
    "real_return_1d",
)

PROTECTION_SCORE_FIELDS = (
    "company_survival_mode_flag",
    "country_survival_mode_flag",
    "country_protected_flag",
    "fuzzy_protection_degree",
    "fuzzy_sector_score",
    "fuzzy_economic_score",
    "fuzzy_policy_score",
    "sector_strategicness",
)

CONFLICT_RISK_FIELDS = (
    "country_conflict_flag",
    "company_conflict_flag",
    "conflict_intensity_score",
    "sanctions_flag",
    "fragile_state_flag",
    "conflict_type",
    "supply_chain_risk_score",
    "revenue_exposure_score",
    "competitive_advantage_score",
)

COLUMN_NAMESPACES: dict[str, tuple[str, ...]] = {
    "core": (
        "close",
        "open",
        "high",
        "low",
        "volume",
        "adjusted_close",
        "vwap",
        "market_cap",
        "shares_outstanding",
    ),
    "profile": PROFILE_FIELDS,
    "stmt": STATEMENT_FIELDS,
    "macro": MACRO_INDICATOR_FIELDS,
    "protection": PROTECTION_SCORE_FIELDS,
    "conflict": CONFLICT_RISK_FIELDS,
}

COLUMN_PREFIXES: tuple[str, ...] = (
    "is_missing_",  # companion missing flags
    "invalid_math_",  # invalid ratio flags
    "fh_",  # financial health scores
    "regime_",  # regime detection columns
    "hierarchy_tier",  # hierarchy weight columns
    "survival_",  # survival timeline columns
    "peer_",  # peer ranking columns
    "sentiment_",  # news sentiment columns
    "vanity_",  # vanity score columns
    "competitors_",  # linked aggregate: competitors
    "suppliers_",  # linked aggregate: suppliers
    "customers_",  # linked aggregate: customers
    "cycle_phase_",  # cycle decomposition features
    "structural_break",  # breakpoint detection
    "breakpoint_",  # breakpoint method
)

DERIVED_COLUMN_NAMES: tuple[str, ...] = (
    "return_1d",
    "log_return_1d",
    "return_5d",
    "return_21d",
    "volatility_21d",
    "volatility_63d",
    "drawdown_252d",
    "max_drawdown_252d",
    "current_ratio",
    "debt_to_equity_abs",
    "net_debt",
    "cash_ratio",
    "quick_ratio",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "ebitda_margin",
    "fcf_yield",
    "pe_ratio_calc",
    "ev_ebitda_calc",
    "revenue_ttm",
    "net_income_ttm",
    "operating_cash_flow_ttm",
    "free_cash_flow_ttm",
    "ebitda_ttm",
    "total_debt_asof",
)


def validate_cache_columns(cache: pd.DataFrame) -> list[str]:
    """Return list of cache columns not in any registered namespace.

    Used during data quality audit to catch columns from unregistered
    modules or typos in column names.
    """
    all_known = set()
    for cols in COLUMN_NAMESPACES.values():
        all_known.update(cols)
    all_known.update(DERIVED_COLUMN_NAMES)

    unknown = []
    for col in cache.columns:
        if col in all_known:
            continue
        if any(col.startswith(p) for p in COLUMN_PREFIXES):
            continue
        unknown.append(col)

    if unknown:
        logger.debug(
            "Cache has %d unregistered columns: %s",
            len(unknown),
            unknown[:10],
        )

    return unknown


def build_date_index(
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> pd.DatetimeIndex:
    """Generate a complete business-day index for the 2-year window.

    Parameters
    ----------
    start, end:
        Override start/end dates (mainly for testing).  Defaults to
        ``DATE_START`` / ``DATE_END`` from constants.

    Returns
    -------
    pd.DatetimeIndex
        Business-day frequency index.
    """
    s = pd.Timestamp(start or DATE_START)
    e = pd.Timestamp(end or DATE_END)
    return pd.bdate_range(start=s, end=e, name="date")


def _asof_merge_statement(
    daily_index: pd.DatetimeIndex,
    stmt_df: pd.DataFrame,
    entity_id: str,
    stmt_name: str,
    fields: tuple[str, ...] | None = None,
) -> pd.DataFrame:
    """As-of merge a periodic statement onto a daily date index.

    For each business day ``t``, we attach the latest statement row
    whose ``report_date <= t``.

    Parameters
    ----------
    daily_index:
        The business-day DatetimeIndex to align to.
    stmt_df:
        Periodic statement DataFrame.  Must contain a ``report_date``
        column (datetime).
    entity_id:
        Used for error messages.
    stmt_name:
        E.g. ``"income_statement"``, used for error messages.
    fields:
        Subset of columns to keep from the statement.  If *None*, all
        non-date columns are kept.

    Returns
    -------
    pd.DataFrame
        Indexed by ``daily_index`` with statement columns filled via
        as-of logic.
    """
    if stmt_df.empty:
        logger.debug("Empty %s for %s -- returning nulls", stmt_name, entity_id)
        result = pd.DataFrame(index=daily_index)
        if fields:
            for f in fields:
                result[f] = np.nan
        return result

    # Delegate to the one shared merge. This function used to hold a second
    # implementation of the same rule, which drifted from the live pipeline's:
    # on a single synthetic filing the two disagreed on 51 of 140 rows, by up
    # to 96.9. Keeping one implementation is the point of pit_merge.
    # (``merge_statement`` is defined in this module; no import needed.)

    merged = merge_statement(
        daily_index,
        stmt_df,
        entity_id=entity_id,
        stmt_name=stmt_name,
        fields=fields,
        column_aliases=_build_column_rename_map(stmt_df.columns.tolist()) or None,
    )
    if not merged.pit_safe:
        # Re-logged here so a caller watching this module's logger still sees
        # it. The phrase is kept verbatim: operators grep for it, and
        # test_falls_back_to_report_date_and_warns pins it.
        logger.warning(
            "%s for %s: NOT strict point-in-time -- %s",
            stmt_name,
            entity_id,
            "; ".join(merged.warnings) or "no usable filing_date, aligned on report_date",
        )
    return merged.frame


def _build_column_rename_map(columns: list[str]) -> dict[str, str]:
    """Build a mapping from camelCase / odd API names to snake_case decision vars.

    Only returns mappings for columns that match known statement fields.
    Covers PIT provider field names across all supported markets.
    """
    # Common API -> canonical mappings
    known: dict[str, str] = {
        "totalRevenue": "revenue",
        "grossProfit": "gross_profit",
        "operatingIncome": "ebit",
        "ebitda": "ebitda",
        "netIncome": "net_income",
        "interestExpense": "interest_expense",
        "incomeTaxExpense": "taxes",
        "totalAssets": "total_assets",
        "totalLiabilities": "total_liabilities",
        # Some data sources may use "totalLiab" as an abbreviation;
        # kept here as a safety net for column normalisation.
        "totalLiab": "total_liabilities",
        "totalStockholdersEquity": "total_equity",
        "totalStockholderEquity": "total_equity",  # alternate spelling variant
        "totalEquity": "total_equity",
        "totalCurrentAssets": "current_assets",
        "currentAssets": "current_assets",
        "totalCurrentLiabilities": "current_liabilities",
        "currentLiabilities": "current_liabilities",
        "cashAndCashEquivalents": "cash_and_equivalents",
        "cashAndShortTermInvestments": "cash_and_equivalents",
        "cash": "cash_and_equivalents",  # EOD short name
        "shortTermDebt": "short_term_debt",
        "longTermDebt": "long_term_debt",
        "longTermDebtTotal": "long_term_debt",  # EOD variant
        "netReceivables": "receivables",
        "accountsReceivable": "receivables",
        "operatingCashFlow": "operating_cash_flow",
        "totalCashFromOperatingActivities": "operating_cash_flow",  # EOD
        "capitalExpenditure": "capex",
        "capitalExpenditures": "capex",  # EOD variant
        "investingCashFlow": "investing_cf",
        "investingActivitiesCashflow": "investing_cf",
        "totalCashflowsFromInvestingActivities": "investing_cf",  # EOD
        "financingCashFlow": "financing_cf",
        "financingActivitiesCashflow": "financing_cf",
        "totalCashFromFinancingActivities": "financing_cf",  # EOD
        "dividendsPaid": "dividends_paid",
        "paymentOfDividends": "dividends_paid",  # EOD variant
        "freeCashFlow": "free_cash_flow",
        "commonStockRepurchased": "stock_buybacks",
        "stockBuybacks": "stock_buybacks",
        "totalDebt": "total_debt",
        "sgaExpenses": "sga_expenses",
        "sellingGeneralAndAdministrativeExpenses": "sga_expenses",
        "sga_expense": "sga_expenses",  # alias from older client output
        "rdExpenses": "rd_expenses",
        "researchAndDevelopmentExpenses": "rd_expenses",
        "research_and_development": "rd_expenses",  # alias from older client output
        # J-Quants V2 wide-format column names (jp_jquants_wrapper.py)
        "operating_cashflow": "operating_cash_flow",
        "investing_cashflow": "investing_cf",
        "financing_cashflow": "financing_cf",
        "pretax_income": "ebit",
        "eps": "eps",
        "eps_basic": "eps",  # canonical translator outputs eps_basic
        "epsDiluted": "eps_diluted",
        "sharesOutstanding": "shares_outstanding",
        "marketCap": "market_cap",
        "marketCapitalization": "market_cap",  # EOD variant
        "adjustedClose": "adjusted_close",
    }
    return {k: v for k, v in known.items() if k in columns and k != v}


def _align_price_data(
    daily_index: pd.DatetimeIndex,
    price_df: pd.DataFrame,
    entity_id: str,
) -> pd.DataFrame:
    """Align price data (OHLCV from PIT provider) to the daily index.

    Forward-fills the last known price for non-trading days that fall on
    business days (e.g. holidays).
    """
    if price_df.empty:
        logger.warning("No price data for %s -- columns will be null", entity_id)
        result = pd.DataFrame(index=daily_index)
        for f in QUOTE_FIELDS:
            result[f] = np.nan
        return result

    df = price_df.copy()

    # Normalise column names
    rename_map = _build_column_rename_map(df.columns.tolist())
    if rename_map:
        df = df.rename(columns=rename_map)

    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"]).set_index("date").sort_index()

    # Reindex to daily and forward-fill
    df = df.reindex(daily_index)
    df = df.ffill()

    # Keep only known quote columns (plus any extras that exist)
    return df


def _add_profile_columns(
    daily: pd.DataFrame,
    profile: dict[str, Any],
) -> pd.DataFrame:
    """Add static profile fields as constant columns."""
    for f in PROFILE_FIELDS:
        daily[f] = profile.get(f)
    return daily


def add_missing_flags(df: pd.DataFrame) -> pd.DataFrame:
    """For every non-flag column, add ``is_missing_<col>`` companion.

    Flags are 1 where the original value is NaN/None, 0 otherwise.
    """
    flag_cols: dict[str, pd.Series] = {}
    for col in df.columns:
        if col.startswith(("is_missing_", "invalid_math_")):
            continue
        flag_name = f"is_missing_{col}"
        if flag_name not in df.columns:
            flag_cols[flag_name] = df[col].isna().astype(int)
    if flag_cols:
        flags_df = pd.DataFrame(flag_cols, index=df.index)
        df = pd.concat([df, flags_df], axis=1)
    return df


def build_entity_daily_cache(
    entity: EntityData,
    daily_index: pd.DatetimeIndex,
    use_ohlcv_prices: bool = False,
) -> pd.DataFrame:
    """Build a single daily DataFrame for one entity.

    Parameters
    ----------
    entity:
        Raw ``EntityData`` from the extraction phase.
    daily_index:
        Business-day date index.
    use_ohlcv_prices:
        If True, use ``entity.ohlcv`` as the price source (target).
        Otherwise use ``entity.quotes`` (linked entities).

    Returns
    -------
    pd.DataFrame
        Daily-frequency DataFrame with all direct fields and missing flags.
    """
    isin = entity.isin

    # 1. Price data
    price_source = entity.ohlcv if use_ohlcv_prices else entity.quotes
    daily = _align_price_data(daily_index, price_source, isin)

    # 2. Financial statements -- as-of merge
    for stmt_name, stmt_df in [
        ("income_statement", entity.income_statement),
        ("balance_sheet", entity.balance_sheet),
        ("cashflow_statement", entity.cashflow_statement),
    ]:
        stmt_daily = _asof_merge_statement(
            daily_index,
            stmt_df,
            isin,
            stmt_name,
            fields=STATEMENT_FIELDS,
        )
        # Merge, avoiding duplicate columns
        new_cols = [c for c in stmt_daily.columns if c not in daily.columns]
        if new_cols:
            daily = daily.join(stmt_daily[new_cols])

    # 3. Profile fields
    daily = _add_profile_columns(daily, entity.profile)

    # 4. Ensure all expected columns exist
    for f in QUOTE_FIELDS:
        if f not in daily.columns:
            daily[f] = np.nan
    for f in STATEMENT_FIELDS:
        if f not in daily.columns:
            daily[f] = np.nan

    # 4b. Ensure macro indicator placeholders exist (filled later by
    # enrich_cache_with_indicators) so downstream code can always
    # reference them without KeyError.
    for f in MACRO_INDICATOR_FIELDS:
        if f not in daily.columns:
            daily[f] = np.nan
    for f in PROTECTION_SCORE_FIELDS:
        if f not in daily.columns:
            daily[f] = np.nan

    # 5. Missing-data flags
    daily = add_missing_flags(daily)

    return daily


def enrich_cache_with_indicators(
    daily: pd.DataFrame,
    macro_aligned: pd.DataFrame | None = None,
    survival_flags: pd.DataFrame | None = None,
    fuzzy_result_series: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Merge macro indicators and protection scores into the daily cache.

    This is the Phase 1 entry point that ensures every model-consumable
    feature is persisted in the 2-year daily Parquet cache.

    Parameters
    ----------
    daily:
        The entity daily cache (output of ``build_entity_daily_cache``).
    macro_aligned:
        Output of ``align_macro_to_daily()`` -- contains GDP, inflation,
        unemployment, rates, FX vol columns aligned to daily frequency.
    survival_flags:
        DataFrame with ``company_survival_mode_flag``,
        ``country_survival_mode_flag``, ``country_protected_flag`` columns
        (output of ``compute_survival_flags``).
    fuzzy_result_series:
        DataFrame with fuzzy protection columns:
        ``fuzzy_protection_degree``, ``fuzzy_sector_score``,
        ``fuzzy_economic_score``, ``fuzzy_policy_score``.

    Returns
    -------
    pd.DataFrame
        Enriched daily cache with all indicator columns populated.
    """
    result = daily.copy()

    # --- Macro indicators ---
    if macro_aligned is not None and not macro_aligned.empty:
        for col in MACRO_INDICATOR_FIELDS:
            if col in macro_aligned.columns:
                result[col] = macro_aligned[col].reindex(result.index)
        logger.info(
            "Enriched cache with %d macro indicator columns",
            sum(1 for c in MACRO_INDICATOR_FIELDS if c in macro_aligned.columns),
        )

    # --- Survival flags ---
    if survival_flags is not None and not survival_flags.empty:
        for col in (
            "company_survival_mode_flag",
            "country_survival_mode_flag",
            "country_protected_flag",
        ):
            if col in survival_flags.columns:
                result[col] = survival_flags[col].reindex(result.index)

    # --- Fuzzy protection scores ---
    if fuzzy_result_series is not None and not fuzzy_result_series.empty:
        fuzzy_cols = (
            "fuzzy_protection_degree",
            "fuzzy_sector_score",
            "fuzzy_economic_score",
            "fuzzy_policy_score",
        )
        for col in fuzzy_cols:
            if col in fuzzy_result_series.columns:
                result[col] = fuzzy_result_series[col].reindex(result.index)

    # --- Sector strategicness (static per entity, from profile) ---
    if "sector" in result.columns:
        try:
            from operator1.analysis.fuzzy_protection import _sector_membership

            sector_vals = result["sector"].fillna("")
            result["sector_strategicness"] = sector_vals.apply(
                lambda s: _sector_membership(s) if isinstance(s, str) else 0.1,
            )
        except ImportError:
            pass

    # Refresh missing-data flags for newly added columns
    result = add_missing_flags(result)

    logger.info(
        "Cache enrichment complete: %d total columns",
        len(result.columns),
    )
    return result


@dataclass
class CacheResult:
    """Output of the full cache-building step."""

    target_daily: pd.DataFrame = field(default_factory=pd.DataFrame)
    linked_daily: dict[str, pd.DataFrame] = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)


def build_all_caches(
    extraction: ExtractionResult,
    force_rebuild: bool | None = None,
) -> CacheResult:
    """Build daily caches for the target and all linked entities.

    Parameters
    ----------
    extraction:
        Raw data from ``extract_all_data()``.
    force_rebuild:
        Override for FORCE_REBUILD config flag.

    Returns
    -------
    CacheResult
        Contains daily DataFrames for target and each linked entity.
    """
    cfg = get_global_config()
    if force_rebuild is None:
        force_rebuild = cfg.get("FORCE_REBUILD", False)

    result = CacheResult()
    daily_index = build_date_index()

    # ------------------------------------------------------------------
    # Target
    # ------------------------------------------------------------------
    target_cache_path = Path(CACHE_DIR) / "target_company_daily.parquet"
    if not force_rebuild and target_cache_path.exists():
        logger.info("Loading target daily cache from disk ...")
        result.target_daily = pd.read_parquet(target_cache_path)
    else:
        logger.info("Building target daily cache (%s) ...", extraction.target.isin)
        try:
            result.target_daily = build_entity_daily_cache(
                extraction.target,
                daily_index,
                use_ohlcv_prices=True,
            )
        except LookAheadError as exc:
            logger.error("FATAL: %s", exc)
            result.errors.append(
                {
                    "entity": extraction.target.isin,
                    "module": "cache_builder",
                    "error": str(exc),
                }
            )
            raise

    # ------------------------------------------------------------------
    # Linked entities
    # ------------------------------------------------------------------
    linked_cache_path = Path(CACHE_DIR) / "linked_entities_daily.parquet"
    if not force_rebuild and linked_cache_path.exists():
        logger.info("Loading linked entities daily cache from disk ...")
        combined = pd.read_parquet(linked_cache_path)
        for isin in combined["isin"].unique():
            result.linked_daily[isin] = combined[combined["isin"] == isin].copy()
    else:
        total = len(extraction.linked)
        for idx, (isin, entity) in enumerate(extraction.linked.items(), 1):
            logger.info(
                "Building linked entity cache %d/%d: %s ...",
                idx,
                total,
                isin,
            )
            try:
                result.linked_daily[isin] = build_entity_daily_cache(
                    entity,
                    daily_index,
                    use_ohlcv_prices=False,
                )
            except LookAheadError as exc:
                logger.error("FATAL: %s", exc)
                result.errors.append(
                    {
                        "entity": isin,
                        "module": "cache_builder",
                        "error": str(exc),
                    }
                )
                raise
            except Exception as exc:
                logger.warning("Cache build failed for %s: %s", isin, exc)
                result.errors.append(
                    {
                        "entity": isin,
                        "module": "cache_builder",
                        "error": str(exc),
                    }
                )

    logger.info(
        "Cache build complete: target=%s, linked=%d, errors=%d",
        bool(not result.target_daily.empty),
        len(result.linked_daily),
        len(result.errors),
    )

    return result


def persist_caches(result: CacheResult) -> None:
    """Write daily caches to disk as Parquet.

    Outputs:
    - ``cache/target_company_daily.parquet``
    - ``cache/linked_entities_daily.parquet``
    """
    os.makedirs(CACHE_DIR, exist_ok=True)

    # Target
    if not result.target_daily.empty:
        path = Path(CACHE_DIR) / "target_company_daily.parquet"
        result.target_daily.to_parquet(path)
        logger.info("Target daily cache saved: %s (%d rows)", path, len(result.target_daily))

    # Linked -- concatenate all into a single Parquet
    if result.linked_daily:
        frames = []
        for isin, df in result.linked_daily.items():
            frame = df.copy()
            # Ensure isin column is present for partitioning
            if "isin" not in frame.columns:
                frame["isin"] = isin
            frames.append(frame)
        combined = pd.concat(frames, ignore_index=False)
        path = Path(CACHE_DIR) / "linked_entities_daily.parquet"
        combined.to_parquet(path)
        logger.info(
            "Linked entities daily cache saved: %s (%d rows, %d entities)",
            path,
            len(combined),
            len(result.linked_daily),
        )


# ==========================================================================
# From operator1/estimation/frequency_interpolator.py
# Frequency-aware interpolation between filings.
# ==========================================================================

STOCK_VARIABLES: frozenset[str] = frozenset(
    {
        "total_assets",
        "total_liabilities",
        "total_equity",
        "current_assets",
        "current_liabilities",
        "cash_and_equivalents",
        "short_term_debt",
        "long_term_debt",
        "total_debt",
        "total_debt_asof",
        "receivables",
        "inventory",
        "payables",
        "retained_earnings",
        "goodwill",
        "intangible_assets",
        "shares_outstanding",
        "net_debt",
    }
)

FLOW_VARIABLES: frozenset[str] = frozenset(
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
        "operating_cash_flow",
        "capex",
        "free_cash_flow",
        "investing_cf",
        "financing_cf",
        "dividends_paid",
        "stock_buybacks",
        "sga_expenses",
        "rd_expenses",
    }
)

_FREQ_CONFIG: dict[str, dict[str, Any]] = {
    "quarterly": {"period_days": 90, "confidence_base": 0.85},
    "semiannual": {"period_days": 180, "confidence_base": 0.70},
    "annual": {"period_days": 365, "confidence_base": 0.50},
    "unknown": {"period_days": 180, "confidence_base": 0.40},
}


def detect_frequency_from_dates(filing_dates: list[pd.Timestamp]) -> str:
    """Detect filing frequency from a list of report/filing dates.

    Returns one of: "quarterly", "semiannual", "annual", "unknown".
    """
    if len(filing_dates) < 2:
        return "unknown"

    dates = sorted(filing_dates)
    gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
    median_gap = float(np.median(gaps))

    if median_gap < 120:
        return "quarterly"
    elif median_gap < 250:
        return "semiannual"
    elif median_gap < 500:
        return "annual"
    return "unknown"


def classify_variable(col_name: str) -> str:
    """Classify a column as 'stock', 'flow', or 'unknown'.

    Parameters
    ----------
    col_name:
        Canonical column name.

    Returns
    -------
    "stock", "flow", or "unknown"
    """
    if col_name in STOCK_VARIABLES:
        return "stock"
    if col_name in FLOW_VARIABLES:
        return "flow"
    return "unknown"


class ExtrapolationType(StrEnum):
    """How to fill the target index outside the range of known filings.

    Named after the same idea in tf-quant-finance's
    ``math/interpolation/linear/linear_interpolation.py``, which takes
    ``left_slope`` and ``right_slope`` so the out-of-range behaviour is a
    **declared argument** rather than an implicit consequence of whatever fill
    the implementation happens to end with.

    In this module the policy used to be unstated: four separate sites ended in
    ``.ffill().bfill()``, which *is* ``HOLD``, but nothing said so and nothing
    prevented a future edit from silently changing it. For a point-in-time
    pipeline that matters -- extrapolating a trend backwards would invent values
    before they were knowable, which is precisely the look-ahead this codebase
    spends most of its effort preventing.
    """

    HOLD = "hold"
    """Flat: the nearest known value carries outward. The current behaviour.

    The only policy safe for a point-in-time cache. It never invents a value
    outside the observed range, and combined with ``clamp_pre_public`` it cannot
    place data on a day before it was filed.
    """

    NONE = "none"
    """Leave the regions outside the filings as NaN.

    Correct when the caller would rather see a hole than a carried-forward value
    -- e.g. when measuring coverage, where a flat fill would read as data.
    """


def apply_edge_policy(series: pd.Series, policy: ExtrapolationType) -> pd.Series:
    """Fill NaN gaps in *series* according to *policy*.

    ``HOLD`` is the pipeline's current behaviour (``ffill`` then ``bfill``, so a
    leading gap is filled from the first known value and a trailing gap from the
    last). ``NONE`` returns the series untouched, leaving gaps as NaN.

    Deliberately does not offer a trend/slope extrapolation. It would be
    trivially easy to add and is wrong here: extending a line backwards past the
    first filing places a value on a day the market could not have known it.
    """
    if policy is ExtrapolationType.NONE:
        return series
    return series.ffill().bfill()


def _interpolate_stock(
    filing_values: pd.Series,
    daily_index: pd.DatetimeIndex,
) -> pd.Series:
    """Linear interpolation for stock (balance sheet) variables.

    Between two filings, the value transitions linearly.
    Before the first filing and after the last: flat extrapolation.

    Parameters
    ----------
    filing_values:
        Series indexed by filing/report dates with the periodic values.
    daily_index:
        Target daily DatetimeIndex to produce values for.

    Returns
    -------
    Daily series with linearly interpolated values.
    """
    if filing_values.empty or filing_values.dropna().empty:
        return pd.Series(np.nan, index=daily_index, dtype=float)

    clean = filing_values.dropna().sort_index()

    if len(clean) == 1:
        # Single filing: flat fill everywhere
        return pd.Series(float(clean.iloc[0]), index=daily_index, dtype=float)

    # Place filing values on the daily index, then interpolate
    combined = pd.Series(np.nan, index=daily_index, dtype=float)

    for dt, val in clean.items():
        # Find the closest daily index date to each filing date
        if dt in combined.index:
            combined.loc[dt] = val
        else:
            # Find nearest date in the daily index
            idx_pos = combined.index.searchsorted(dt)
            if idx_pos < len(combined.index):
                combined.iloc[idx_pos] = val
            elif len(combined.index) > 0:
                combined.iloc[-1] = val

    # Interpolate linearly between placed values
    combined = combined.interpolate(method="time", limit_direction="both")
    # Fill edges. HOLD is the point-in-time-safe policy and the previous
    # behaviour; it is now named rather than implied by the fill used.
    combined = apply_edge_policy(combined, ExtrapolationType.HOLD)

    return combined


def _distribute_flow(
    filing_values: pd.Series,
    filing_dates: list[pd.Timestamp],
    daily_index: pd.DatetimeIndex,
) -> pd.Series:
    """Distribute flow variable period totals across business days.

    Each quarterly/annual total is spread evenly across the business
    days in that period.  The result sums back to the original total
    when aggregated over the period.

    Parameters
    ----------
    filing_values:
        Series indexed by report dates with the period totals.
    filing_dates:
        Sorted list of report dates (period end dates).
    daily_index:
        Target daily DatetimeIndex (business days).

    Returns
    -------
    Daily series with the period total distributed across days.
    """
    if filing_values.empty or filing_values.dropna().empty:
        return pd.Series(np.nan, index=daily_index, dtype=float)

    clean = filing_values.dropna().sort_index()
    sorted_dates = sorted(clean.index)

    result = pd.Series(np.nan, index=daily_index, dtype=float)

    for i, period_end in enumerate(sorted_dates):
        # Determine period start: day after previous period end,
        # or earliest date in the index for the first period.
        if i == 0:
            # First period: estimate start based on frequency
            if len(sorted_dates) >= 2:
                gap = (sorted_dates[1] - sorted_dates[0]).days
            else:
                # Infer gap from global filing dates when the column
                # has only 1 non-NaN value (F5 bug fix).
                gap = _infer_period_gap_from_global_dates(
                    period_end,
                    filing_dates,
                )
            period_start = period_end - pd.Timedelta(days=gap)
        else:
            period_start = sorted_dates[i - 1] + pd.Timedelta(days=1)

        # Get business days in this period (inclusive on both sides to
        # avoid gaps at period boundaries that cause sum overshoot).
        period_mask = (daily_index >= period_start) & (daily_index <= period_end)
        n_bdays = period_mask.sum()

        if n_bdays == 0:
            continue

        # Distribute the total evenly across business days
        period_total = float(clean.iloc[i])
        daily_amount = period_total / n_bdays
        result.loc[period_mask] = daily_amount

    # For days after the last filing: carry forward the last daily rate
    last_date = sorted_dates[-1]
    after_mask = daily_index > last_date
    if after_mask.any() and result.notna().any():
        last_rate = result.dropna().iloc[-1]
        result.loc[after_mask] = last_rate

    # For days before the first period: use the first daily rate
    first_period_start = sorted_dates[0]
    if len(sorted_dates) >= 2:
        gap = (sorted_dates[1] - sorted_dates[0]).days
    else:
        gap = _infer_period_gap_from_global_dates(
            first_period_start,
            filing_dates,
        )
    estimated_start = first_period_start - pd.Timedelta(days=gap)
    before_mask = (daily_index <= estimated_start) & result.isna()
    if before_mask.any() and result.notna().any():
        first_rate = result.dropna().iloc[0]
        result.loc[before_mask] = first_rate

    # Fill any remaining NaN gaps (between estimated period start and
    # actual first value) with the nearest non-null rate.
    result = apply_edge_policy(result, ExtrapolationType.HOLD)

    return result


def _interpolate_stock_to_index(
    filing_values: pd.Series,
    target_index: pd.DatetimeIndex,
) -> pd.Series:
    """Linear interpolation for stock variables onto any target index.

    Generalised version of ``_interpolate_stock()`` that works with
    daily, weekly, or monthly target indices.  Between two filings the
    value transitions linearly; before the first and after the last
    filing, values are flat-extrapolated.

    Parameters
    ----------
    filing_values:
        Series indexed by filing/report dates with the periodic values.
    target_index:
        Target DatetimeIndex at any frequency.

    Returns
    -------
    Series with linearly interpolated values at the target frequency.
    """
    if filing_values.empty or filing_values.dropna().empty:
        return pd.Series(np.nan, index=target_index, dtype=float)

    clean = filing_values.dropna().sort_index()

    if len(clean) == 1:
        return pd.Series(float(clean.iloc[0]), index=target_index, dtype=float)

    # Place filing values on the target index, then interpolate
    combined = pd.Series(np.nan, index=target_index, dtype=float)

    for dt, val in clean.items():
        if dt in combined.index:
            combined.loc[dt] = val
        else:
            idx_pos = combined.index.searchsorted(dt)
            if idx_pos < len(combined.index):
                combined.iloc[idx_pos] = val
            elif len(combined.index) > 0:
                combined.iloc[-1] = val

    combined = combined.interpolate(method="time", limit_direction="both")
    combined = apply_edge_policy(combined, ExtrapolationType.HOLD)
    return combined


def _infer_period_gap_from_global_dates(
    period_end: pd.Timestamp,
    filing_dates: list[pd.Timestamp],
) -> int:
    """Infer the filing period gap for a sparse column using global dates.

    When a flow column has only 1 non-NaN value but the statement has
    multiple filing dates, the column likely covers a longer period
    than the statement's native frequency.  For example, annual
    gross_profit in a quarterly income statement covers 4 quarters.

    Returns estimated gap in calendar days.
    """
    if not filing_dates or len(filing_dates) < 2:
        return 90  # genuine single-filing fallback

    sorted_global = sorted(filing_dates)
    gaps = [(sorted_global[i + 1] - sorted_global[i]).days for i in range(len(sorted_global) - 1)]
    median_gap = int(np.median(gaps))

    # Count how many global filing dates precede period_end where
    # this column was NaN (i.e., the column skipped those periods).
    preceding = [d for d in sorted_global if d < period_end]
    n_covered_periods = len(preceding) + 1
    inferred_gap = median_gap * n_covered_periods

    # Cap at 730 days (2 years max) to avoid runaway estimates
    return min(inferred_gap, 730)


def _distribute_flow_to_index(
    filing_values: pd.Series,
    filing_dates: list[pd.Timestamp],
    target_index: pd.DatetimeIndex,
    target_freq: str = "D",
) -> pd.Series:
    """Distribute flow variable period totals across target-frequency periods.

    Generalised version of ``_distribute_flow()`` that works with daily,
    weekly, or monthly target indices.

    For daily targets, each quarterly/annual total is spread evenly
    across the business days in the period.  For weekly targets, the
    total is spread across weeks.  For monthly targets, across months.

    Parameters
    ----------
    filing_values:
        Series indexed by report dates with the period totals.
    filing_dates:
        Sorted list of report dates (period end dates).
    target_index:
        Target DatetimeIndex at the desired frequency.
    target_freq:
        ``"D"`` (daily), ``"W"`` (weekly), or ``"M"`` (monthly).

    Returns
    -------
    Series at target frequency with period totals distributed.
    """
    if filing_values.empty or filing_values.dropna().empty:
        return pd.Series(np.nan, index=target_index, dtype=float)

    clean = filing_values.dropna().sort_index()
    sorted_dates = sorted(clean.index)

    result = pd.Series(np.nan, index=target_index, dtype=float)

    for i, period_end in enumerate(sorted_dates):
        # Determine period start
        if i == 0:
            if len(sorted_dates) >= 2:
                gap = (sorted_dates[1] - sorted_dates[0]).days
            else:
                # Infer gap from global filing dates when the column
                # has only 1 non-NaN value.  Prevents distributing an
                # annual total over a quarterly window (F5 bug fix).
                gap = _infer_period_gap_from_global_dates(
                    period_end,
                    filing_dates,
                )
            period_start = period_end - pd.Timedelta(days=gap)
        else:
            period_start = sorted_dates[i - 1] + pd.Timedelta(days=1)

        # Count target-frequency periods in this filing period
        period_mask = (target_index >= period_start) & (target_index <= period_end)
        n_periods = period_mask.sum()

        if n_periods == 0:
            continue

        period_total = float(clean.iloc[i])
        per_period_amount = period_total / n_periods
        result.loc[period_mask] = per_period_amount

    # Carry forward the last rate after the final filing
    last_date = sorted_dates[-1]
    after_mask = target_index > last_date
    if after_mask.any() and result.notna().any():
        last_rate = result.dropna().iloc[-1]
        result.loc[after_mask] = last_rate

    # Fill before the first period
    first_end = sorted_dates[0]
    if len(sorted_dates) >= 2:
        gap = (sorted_dates[1] - sorted_dates[0]).days
    else:
        gap = _infer_period_gap_from_global_dates(
            first_end,
            filing_dates,
        )
    estimated_start = first_end - pd.Timedelta(days=gap)
    before_mask = (target_index <= estimated_start) & result.isna()
    if before_mask.any() and result.notna().any():
        first_rate = result.dropna().iloc[0]
        result.loc[before_mask] = first_rate

    result = apply_edge_policy(result, ExtrapolationType.HOLD)
    return result


def _compute_interpolation_confidence(
    target_index: pd.DatetimeIndex,
    filing_dates: list[pd.Timestamp],
    frequency: str,
    variable_type: str,
) -> pd.Series:
    """Compute per-period interpolation confidence.

    Higher confidence for periods closer to a filing.
    Lower confidence for annual filers and flow variables.

    Parameters
    ----------
    target_index:
        Target index at any frequency (daily, weekly, monthly).
    filing_dates:
        Sorted list of filing dates.
    frequency:
        "quarterly", "semiannual", "annual", "unknown"
    variable_type:
        "stock" or "flow"

    Returns
    -------
    Series of confidence scores in [0, 1].
    """
    if not filing_dates:
        return pd.Series(0.3, index=target_index, dtype=float)

    config = _FREQ_CONFIG.get(frequency, _FREQ_CONFIG["unknown"])
    base_conf = config["confidence_base"]
    max_gap_days = config["period_days"] // 2  # half-period is max distance

    # Compute distance to nearest filing for each target-frequency date
    filing_ts = pd.DatetimeIndex(sorted(filing_dates))
    distances = pd.Series(0, index=target_index, dtype=float)

    for i, day in enumerate(target_index):
        # Binary search for nearest filing
        pos = filing_ts.searchsorted(day)
        candidates = []
        if pos > 0:
            candidates.append(abs((day - filing_ts[pos - 1]).days))
        if pos < len(filing_ts):
            candidates.append(abs((day - filing_ts[pos]).days))
        distances.iloc[i] = min(candidates) if candidates else max_gap_days

    # Decay confidence with distance from nearest filing
    distance_decay = (1.0 - (distances / max(max_gap_days, 1)) * 0.5).clip(0.3, 1.0)

    # Flow variables are slightly less reliable than stock variables
    type_mult = 1.0 if variable_type == "stock" else 0.85

    confidence = (base_conf * distance_decay * type_mult).clip(0.1, 0.95)
    return confidence


def interpolate_statement_to_frequency(
    stmt_indexed: pd.DataFrame,
    target_index: pd.DatetimeIndex,
    target_freq: str = "D",
    market_id: str = "",
    frequency: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Interpolate periodic financial statement data to any target frequency.

    Generalised interpolation that works at daily, weekly, or monthly
    granularity.  Respects the nature of each variable:

    - **Stock variables**: linear interpolation between filings
    - **Flow variables**: distribute period totals across target-frequency
      periods (business days for D, weeks for W, months for M)
    - **Unknown variables**: linear interpolation (conservative default)

    Parameters
    ----------
    stmt_indexed:
        Financial statement DataFrame indexed by report_date with
        one row per filing period and columns for each financial field.
    target_index:
        Target DatetimeIndex at the desired frequency.  For daily this
        is a business-day index; for weekly it is a week-ending-Friday
        index; for monthly it is a month-end index.
    target_freq:
        Target frequency code: ``"D"`` (daily, default), ``"W"``
        (weekly), or ``"M"`` (monthly).
    market_id:
        Market identifier (used for frequency lookup if not detected).
    frequency:
        Override filing frequency ("quarterly", "semiannual", "annual").
        If None, detected from filing dates.

    Returns
    -------
    (interpolated_df, confidence_df)
        interpolated_df: Values at the target frequency with smooth
        trajectories.
        confidence_df: Per-column confidence scores for each period.
    """
    if stmt_indexed.empty:
        return (
            pd.DataFrame(index=target_index),
            pd.DataFrame(index=target_index),
        )

    # Detect filing frequency
    filing_dates = sorted(stmt_indexed.index.tolist())
    if frequency is None:
        frequency = detect_frequency_from_dates(filing_dates)

    freq_label = {"D": "daily", "W": "weekly", "M": "monthly"}.get(target_freq, target_freq)
    logger.info(
        "Interpolating %d filing periods (%s frequency) to %d %s rows",
        len(filing_dates),
        frequency,
        len(target_index),
        freq_label,
    )

    result = pd.DataFrame(index=target_index)
    confidence = pd.DataFrame(index=target_index)

    for col in stmt_indexed.columns:
        col_values = stmt_indexed[col].dropna()
        if col_values.empty:
            result[col] = np.nan
            confidence[col] = 0.0
            continue

        var_type = classify_variable(col)

        if var_type == "flow":
            result[col] = _distribute_flow_to_index(
                col_values,
                filing_dates,
                target_index,
                target_freq,
            )
        else:
            # Stock or unknown: linear interpolation
            result[col] = _interpolate_stock_to_index(
                col_values,
                target_index,
            )

        confidence[col] = _compute_interpolation_confidence(
            target_index,
            filing_dates,
            frequency,
            variable_type=var_type if var_type != "unknown" else "stock",
        )

    n_stock = sum(1 for c in stmt_indexed.columns if classify_variable(c) == "stock")
    n_flow = sum(1 for c in stmt_indexed.columns if classify_variable(c) == "flow")
    n_other = len(stmt_indexed.columns) - n_stock - n_flow
    logger.info(
        "  Interpolated (%s): %d stock (linear), %d flow (distributed), %d other",
        freq_label,
        n_stock,
        n_flow,
        n_other,
    )

    return result, confidence


def interpolate_statement_to_daily(
    stmt_indexed: pd.DataFrame,
    daily_index: pd.DatetimeIndex,
    market_id: str = "",
    frequency: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Interpolate periodic financial statement data to daily frequency.

    Convenience wrapper around ``interpolate_statement_to_frequency()``
    for backward compatibility.  Equivalent to calling
    ``interpolate_statement_to_frequency(stmt_indexed, daily_index, "D")``.

    Parameters
    ----------
    stmt_indexed:
        Financial statement DataFrame indexed by report_date with
        one row per filing period and columns for each financial field.
    daily_index:
        Target daily DatetimeIndex (business days) to interpolate onto.
    market_id:
        Market identifier (used for frequency lookup if not detected).
    frequency:
        Override filing frequency ("quarterly", "semiannual", "annual").
        If None, detected from filing dates.

    Returns
    -------
    (interpolated_df, confidence_df)
        interpolated_df: Daily values with smooth trajectories.
        confidence_df: Per-column confidence scores for each daily value.
    """
    return interpolate_statement_to_frequency(
        stmt_indexed=stmt_indexed,
        target_index=daily_index,
        target_freq="D",
        market_id=market_id,
        frequency=frequency,
    )


# ==========================================================================
# From operator1/features/frequency_resampler.py
# Daily to weekly/monthly/quarterly/semi-annual/annual.
# ==========================================================================

FREQUENCY_CONFIG: dict[str, dict[str, Any]] = {
    "D": {
        "label": "Daily",
        "pd_freq": "B",  # business day
        "lookback_years": 2,
        "resample_rule": None,  # no resampling needed
    },
    "W": {
        "label": "Weekly",
        "pd_freq": "W-FRI",  # week ending Friday
        "lookback_years": 3,
        "resample_rule": "W-FRI",
    },
    "M": {
        "label": "Monthly",
        "pd_freq": "ME",  # month end
        "lookback_years": 5,
        "resample_rule": "ME",
    },
    "Q": {
        "label": "Quarterly",
        "pd_freq": "QE",  # quarter end
        "lookback_years": 6,
        "resample_rule": "QE",
    },
    "S": {
        "label": "Semi-Annual",
        "pd_freq": "2QE",  # every 2 quarter ends (6-month period)
        "lookback_years": 7,
        "resample_rule": "2QE",
    },
    "A": {
        "label": "Annual",
        "pd_freq": "YE",  # year end
        "lookback_years": 8,
        "resample_rule": "YE",
    },
}

ANNUAL_ONLY_MARKETS: frozenset[str] = frozenset(
    {
        # EU ESEF markets (ESEF regulation mandates annual XBRL only)
        "eu_esef",
        "fr_esef",
        "de_esef",
        "nl_esef",
        "es_esef",
        "it_esef",
        "se_esef",
        # UK Companies House (most companies file annual accounts only)
        "uk_companies_house",
        # Switzerland (synthetic financials from SIX data, annual)
        "ch_six",
        # Chile (US ADR 20-F annual filings)
        "cl_cmf",
        # Tier 2 markets with annual-only filing discovery
        "au_asx",
        "sg_sgx",
        # Note: za_jse NOT included -- JSE SENS provides semi-annual (interim)
        # and quarterly financial filings (e.g. "Six Months Ended", "Three Months
        # Ended"). detect_native_filing_frequency() handles the Q->S auto-switch.
        # Note: ae_dfm NOT included -- DFM eFsah provides quarterly financial
        # statements (e.g. "Financial statements for the 3rd QTR of 2025").
    }
)


def is_annual_only_market(market_id: str) -> bool:
    """Check if a market only provides annual financial statements."""
    return market_id in ANNUAL_ONLY_MARKETS


_OHLCV_COLS = {"open", "high", "low", "close", "volume", "adjusted_close", "vwap"}

_FLOW_VARIABLES = {
    "revenue",
    "cost_of_revenue",
    "gross_profit",
    "operating_income",
    "ebit",
    "ebitda",
    "net_income",
    "interest_expense",
    "taxes",
    "operating_cash_flow",
    "capex",
    "free_cash_flow",
    "investing_cf",
    "financing_cf",
    "dividends_paid",
    "stock_buybacks",
    "sga_expenses",
    "rd_expenses",
}


@dataclass
class ResampledCache:
    """Container for a resampled cache at a specific frequency."""

    frequency: str
    label: str
    lookback_years: int
    cache: pd.DataFrame
    n_periods: int
    is_partial_last_period: bool
    original_daily_rows: int
    resampled_rows: int
    data_source: str = "unknown"


def resample_cache_to_frequency(
    daily_cache: pd.DataFrame,
    frequency: str,
    reference_date: date | None = None,
) -> ResampledCache:
    """Resample a daily cache to the target frequency.

    Parameters
    ----------
    daily_cache:
        Daily-frequency DataFrame with DatetimeIndex.
    frequency:
        Target frequency: ``"D"``, ``"W"``, ``"M"``, ``"Q"``, ``"A"``.
    reference_date:
        The "today" date for truncation.  Defaults to the last date
        in the cache.

    Returns
    -------
    ResampledCache with the resampled DataFrame and metadata.

    No-Look-Ahead:
        The last period is truncated to ``reference_date``.  If the
        current week/month/quarter/year is incomplete, only data up
        to and including ``reference_date`` is used.
    """
    config = FREQUENCY_CONFIG.get(frequency)
    if config is None:
        raise ValueError(f"Unknown frequency: {frequency}")

    if daily_cache.empty:
        return ResampledCache(
            frequency=frequency,
            label=config["label"],
            lookback_years=config["lookback_years"],
            cache=daily_cache.copy(),
            n_periods=0,
            is_partial_last_period=False,
            original_daily_rows=0,
            resampled_rows=0,
            data_source="daily_native" if frequency == "D" else "resampled_daily",
        )

    if reference_date is None:
        reference_date = (
            daily_cache.index[-1].date() if hasattr(daily_cache.index[-1], "date") else date.today()
        )

    ref_ts = pd.Timestamp(reference_date)

    # Determine lookback start date
    lookback_years = config["lookback_years"]
    start_date = ref_ts - pd.DateOffset(years=lookback_years)

    # Trim daily cache to lookback window (no-look-ahead: end at reference_date)
    mask = (daily_cache.index >= start_date) & (daily_cache.index <= ref_ts)
    trimmed = daily_cache.loc[mask].copy()

    if trimmed.empty:
        return ResampledCache(
            frequency=frequency,
            label=config["label"],
            lookback_years=lookback_years,
            cache=trimmed,
            n_periods=0,
            is_partial_last_period=False,
            original_daily_rows=len(daily_cache),
            resampled_rows=0,
            data_source="daily_native" if frequency == "D" else "resampled_daily",
        )

    # Daily frequency: no resampling needed, just trim
    if frequency == "D":
        return ResampledCache(
            frequency=frequency,
            label=config["label"],
            lookback_years=lookback_years,
            cache=trimmed,
            n_periods=len(trimmed),
            is_partial_last_period=False,
            original_daily_rows=len(daily_cache),
            resampled_rows=len(trimmed),
            data_source="daily_native",
        )

    # Resample to target frequency
    resample_rule = config["resample_rule"]
    resampled = _resample_dataframe(trimmed, resample_rule, ref_ts)

    # Detect partial last period
    is_partial = _is_last_period_partial(ref_ts, frequency)

    # Mark partial period
    if is_partial and not resampled.empty:
        resampled.loc[resampled.index[-1], "is_partial_period"] = 1
    if "is_partial_period" not in resampled.columns:
        resampled["is_partial_period"] = 0

    logger.info(
        "Resampled %s: %d daily rows -> %d %s periods (%s lookback, partial_last=%s)",
        frequency,
        len(trimmed),
        len(resampled),
        config["label"].lower(),
        f"{lookback_years}yr",
        is_partial,
    )

    # Ensure resampled cache has return_1d and volatility_21d columns
    # so regime detection and derived variables work at all frequencies.
    # For non-daily frequencies, return_1d represents the period return.
    if "close" in resampled.columns and "return_1d" not in resampled.columns:
        resampled["return_1d"] = resampled["close"].pct_change(fill_method=None)
    if "return_1d" in resampled.columns and "volatility_21d" not in resampled.columns:
        _vol_window = min(21, max(3, len(resampled) // 3))
        resampled["volatility_21d"] = (
            resampled["return_1d"].rolling(_vol_window, min_periods=2).std()
        )

    return ResampledCache(
        frequency=frequency,
        label=config["label"],
        lookback_years=lookback_years,
        cache=resampled,
        n_periods=len(resampled),
        is_partial_last_period=is_partial,
        original_daily_rows=len(daily_cache),
        resampled_rows=len(resampled),
        data_source="resampled_daily",
    )


def _resample_dataframe(
    df: pd.DataFrame,
    rule: str,
    ref_ts: pd.Timestamp,
) -> pd.DataFrame:
    """Resample a daily DataFrame to the target frequency.

    OHLCV columns use standard OHLC aggregation rules.
    Financial statement columns use stock (last) or flow (sum) rules.
    Other numeric columns use last-value.
    """
    ohlcv_present = [c for c in df.columns if c in _OHLCV_COLS]
    flow_present = [c for c in df.columns if c in _FLOW_VARIABLES and c not in _OHLCV_COLS]
    other_numeric = [
        c
        for c in df.select_dtypes(include=["number"]).columns
        if c not in _OHLCV_COLS and c not in _FLOW_VARIABLES
    ]

    parts = []

    # OHLCV resampling with proper aggregation
    if ohlcv_present:
        ohlcv_agg = {}
        if "open" in df.columns:
            ohlcv_agg["open"] = "first"
        if "high" in df.columns:
            ohlcv_agg["high"] = "max"
        if "low" in df.columns:
            ohlcv_agg["low"] = "min"
        if "close" in df.columns:
            ohlcv_agg["close"] = "last"
        if "volume" in df.columns:
            ohlcv_agg["volume"] = "sum"
        if "adjusted_close" in df.columns:
            ohlcv_agg["adjusted_close"] = "last"
        if "vwap" in df.columns:
            ohlcv_agg["vwap"] = "mean"

        ohlcv_resampled = df[list(ohlcv_agg.keys())].resample(rule).agg(ohlcv_agg)
        parts.append(ohlcv_resampled)

    # Flow variables: sum if distributed by interpolator, last if flat-ffilled
    if flow_present:
        # Detect whether flow variables were distributed to daily amounts
        # (by frequency_interpolator) or are flat forward-filled periodic totals.
        # If values within a resample period are all identical -> flat ffill -> use last()
        # If values vary within periods -> distributed -> sum() reconstructs period total
        _use_sum = False
        _sample_col = flow_present[0]
        _sample = df[_sample_col].dropna()
        if len(_sample) > 5:
            # Check first non-trivial resample group for value variation
            _groups = _sample.resample(rule)
            for _name, _group in _groups:
                if len(_group) >= 3:
                    _nunique = _group.nunique()
                    _use_sum = _nunique > 1  # values vary -> distributed
                    break
        if _use_sum:
            flow_resampled = df[flow_present].resample(rule).sum()
        else:
            # Flat forward-fill: each day carries the full periodic total.
            # Use last() to avoid N-fold inflation.
            flow_resampled = df[flow_present].resample(rule).last()
        parts.append(flow_resampled)

    # Stock/other numeric variables: last value in period
    if other_numeric:
        stock_resampled = df[other_numeric].resample(rule).last()
        parts.append(stock_resampled)

    if not parts:
        return pd.DataFrame(index=df.resample(rule).last().index)

    result = pd.concat(parts, axis=1)

    # Drop rows that are entirely NaN (periods with no data)
    result = result.dropna(how="all")

    return result


def _is_last_period_partial(ref_ts: pd.Timestamp, frequency: str) -> bool:
    """Check if the reference date falls before the end of its period."""
    if frequency == "W":
        # Friday is end of week
        return ref_ts.weekday() < 4  # 0=Mon ... 4=Fri
    elif frequency == "M":
        # Check if reference date is the last business day of the month
        month_end = ref_ts + pd.offsets.MonthEnd(0)
        return ref_ts.date() < month_end.date()
    elif frequency == "Q":
        quarter_end = ref_ts + pd.offsets.QuarterEnd(0)
        return ref_ts.date() < quarter_end.date()
    elif frequency == "S":
        # Semi-annual: periods end at Jun 30 and Dec 31.
        # Check if we are before the next semi-annual boundary.
        if ref_ts.month <= 6:
            period_end = pd.Timestamp(ref_ts.year, 6, 30)
        else:
            period_end = pd.Timestamp(ref_ts.year, 12, 31)
        return ref_ts.date() < period_end.date()
    elif frequency == "A":
        year_end = pd.Timestamp(ref_ts.year, 12, 31)
        return ref_ts.date() < year_end.date()
    return False


def build_cache_from_raw_filings(
    income_df: pd.DataFrame | None = None,
    balance_df: pd.DataFrame | None = None,
    cashflow_df: pd.DataFrame | None = None,
    quotes_df: pd.DataFrame | None = None,
    frequency: str = "Q",
    reference_date: date | None = None,
) -> ResampledCache:
    """Build a cache at any frequency directly from raw filing DataFrames.

    For quarterly and annual frequencies, filing data is used as-is
    (one row per filing period with actual reported values).

    For weekly and monthly frequencies, raw filing data is interpolated
    to the target frequency using the frequency-aware interpolator,
    producing smooth trajectories without daily-then-resample artifacts.

    OHLCV data is always resampled from daily to the target frequency
    using standard OHLC aggregation (first/max/min/last/sum).

    Parameters
    ----------
    income_df, balance_df, cashflow_df:
        Wide-format statement DataFrames with ``report_date`` column.
        One row per filing period with actual reported values.
    quotes_df:
        Daily OHLCV DataFrame (will be resampled to target frequency).
    frequency:
        Target frequency: ``"Q"``, ``"A"``, ``"W"``, or ``"M"``.
    reference_date:
        The "today" date for truncation.
    """
    config = FREQUENCY_CONFIG.get(frequency)
    if config is None or frequency not in ("Q", "A", "W", "M", "S"):
        raise ValueError(f"build_cache_from_raw_filings supports Q/A/W/M/S, got: {frequency}")

    resample_rule = config["resample_rule"]
    lookback_years = config["lookback_years"]

    if reference_date is None:
        reference_date = date.today()
    ref_ts = pd.Timestamp(reference_date)
    start_ts = ref_ts - pd.DateOffset(years=lookback_years)

    parts: list[pd.DataFrame] = []

    # --- OHLCV: resample daily to target frequency ---
    if quotes_df is not None and not quotes_df.empty:
        ohlcv = quotes_df.copy()
        if "date" in ohlcv.columns:
            ohlcv["date"] = pd.to_datetime(ohlcv["date"])
            ohlcv = ohlcv.set_index("date").sort_index()
        # Trim to lookback window
        ohlcv = ohlcv[(ohlcv.index >= start_ts) & (ohlcv.index <= ref_ts)]
        if not ohlcv.empty:
            ohlcv_resampled = _resample_dataframe(ohlcv, resample_rule, ref_ts)
            if not ohlcv_resampled.empty:
                parts.append(ohlcv_resampled)

    # --- Financial statements ---
    # For A: use raw filing data as-is (each row IS an annual period)
    # For Q: use raw filing data as-is IF quarterly filings exist,
    #        OR interpolate annual filings to quarterly if the data is
    #        annual-only (detected by median filing gap > 250 days).
    # For W/M: always interpolate raw filings to native frequency index.
    _needs_interpolation = frequency in ("W", "M")

    # For Q frequency: detect if raw data is actually annual-spaced.
    # If so, interpolate annual -> quarterly rather than leaving sparse gaps.
    if frequency == "Q":
        _all_filing_dates: list[pd.Timestamp] = []
        for _sdf in [income_df, balance_df, cashflow_df]:
            if _sdf is not None and not _sdf.empty:
                for _dc in ("report_date", "filing_date"):
                    if _dc in _sdf.columns:
                        _all_filing_dates.extend(pd.to_datetime(_sdf[_dc]).dropna().tolist())
                        break
        if len(_all_filing_dates) >= 2:
            _sorted = sorted(set(_all_filing_dates))
            _gaps = [(_sorted[i + 1] - _sorted[i]).days for i in range(len(_sorted) - 1)]
            _median_gap = float(np.median(_gaps)) if _gaps else 0
            if _median_gap > 250:
                _needs_interpolation = True
                logger.info(
                    "[Q] Raw filings have annual spacing (median gap=%.0fd) -- "
                    "interpolating annual to quarterly",
                    _median_gap,
                )
            else:
                # Data is already at quarterly (or higher) frequency.
                # No interpolation needed -- use raw values as-is.
                logger.info(
                    "[Q] Raw filings already at sub-annual spacing (median gap=%.0fd) -- "
                    "using as-is, no annual-to-Q interpolation",
                    _median_gap,
                )

    # Build the target-frequency index for interpolation (W/M/Q-from-annual)
    _target_index = None
    if _needs_interpolation:
        _target_index = pd.date_range(start_ts, ref_ts, freq=resample_rule)

    for label, stmt_df in [
        ("income", income_df),
        ("balance", balance_df),
        ("cashflow", cashflow_df),
    ]:
        if stmt_df is None or stmt_df.empty:
            continue

        df = stmt_df.copy()

        # Find the date column
        date_col = None
        # Prefer the filing date: aligning on the period end attaches a figure
        # before it was public. This order used to be reversed, which made the
        # resampled series look-ahead by construction.
        for dc in ("filing_date", "report_date"):
            if dc in df.columns:
                date_col = dc
                break
        if date_col is None:
            continue

        df[date_col] = pd.to_datetime(df[date_col])
        df = df.sort_values(date_col).drop_duplicates(subset=[date_col], keep="last")

        # Trim to lookback window
        df = df[(df[date_col] >= start_ts) & (df[date_col] <= ref_ts)]
        if df.empty:
            continue

        # Extract numeric columns only
        numeric_cols = [
            c
            for c in df.select_dtypes(include=["number"]).columns
            if c != date_col and "date" not in c.lower()
        ]
        if not numeric_cols:
            continue

        # Set report_date as index (these are the ACTUAL filing period dates)
        stmt_indexed = df.set_index(date_col)[numeric_cols]

        if _needs_interpolation and _target_index is not None and len(_target_index) >= 2:
            # W/M: interpolate raw filings to native frequency index
            # using the frequency-aware interpolator (stock=linear, flow=distribute)
            try:
                # ``interpolate_statement_to_frequency`` is in this module.
                interpolated, _conf = interpolate_statement_to_frequency(
                    stmt_indexed,
                    target_index=_target_index,
                    target_freq=frequency,
                )
                if not interpolated.empty:
                    # The interpolator spreads each period across its own dates,
                    # so it fills periods that begin before the first filing.
                    # Blank those rows: a figure must not exist before the day
                    # it became public. Same rule as the daily merge, one
                    # implementation, so the two cannot drift.
                    # (``clamp_pre_public`` is in this module.)

                    _blanked, _first = clamp_pre_public(interpolated, stmt_indexed.index)
                    if _blanked:
                        logger.info(
                            "[%s] %s: blanked %d value(s) before the first filing (%s) "
                            "-- interpolation had filled pre-public periods",
                            frequency,
                            label,
                            _blanked,
                            _first,
                        )
                    parts.append(interpolated)
                    logger.info(
                        "[%s] Interpolated %s to %s: %d periods",
                        frequency,
                        label,
                        config["label"],
                        len(interpolated),
                    )
                    continue
            except Exception as exc:
                logger.warning(
                    "[%s] Interpolation of %s failed, falling back to raw: %s",
                    frequency,
                    label,
                    exc,
                )
            # Fallback: use raw filing data (sparse at W/M frequency)
            parts.append(stmt_indexed)
        else:
            # Q/A: use raw values as-is -- each row IS a Q or A period
            parts.append(stmt_indexed)

    if not parts:
        return ResampledCache(
            frequency=frequency,
            label=config["label"],
            lookback_years=lookback_years,
            cache=pd.DataFrame(),
            n_periods=0,
            is_partial_last_period=False,
            original_daily_rows=0,
            resampled_rows=0,
            data_source="raw_filings",
        )

    # Combine OHLCV + statements, aligning by date
    # Use outer join to preserve all filing dates
    combined = parts[0]
    for part in parts[1:]:
        # Join on index, keeping both date grids
        combined = combined.join(part, how="outer", rsuffix="_dup")
        # Drop duplicate columns (first wins)
        dup_cols = [c for c in combined.columns if c.endswith("_dup")]
        for dc in dup_cols:
            orig = dc.replace("_dup", "")
            if orig in combined.columns:
                # Fill gaps in original from duplicate
                combined[orig] = combined[orig].fillna(combined[dc])
            combined = combined.drop(columns=[dc])

    # Sort by date and drop all-NaN rows
    combined = combined.sort_index().dropna(how="all")

    is_partial = _is_last_period_partial(ref_ts, frequency)
    if is_partial and not combined.empty:
        combined.loc[combined.index[-1], "is_partial_period"] = 1
    if "is_partial_period" not in combined.columns:
        combined["is_partial_period"] = 0

    n_daily = len(quotes_df) if quotes_df is not None else 0

    logger.info(
        "Built %s cache from raw filings: %d periods (%d statements merged, partial_last=%s)",
        config["label"],
        len(combined),
        sum(1 for d in [income_df, balance_df, cashflow_df] if d is not None and not d.empty),
        is_partial,
    )

    # Ensure return_1d and volatility_21d exist for regime detection at all frequencies
    if "close" in combined.columns and "return_1d" not in combined.columns:
        combined["return_1d"] = combined["close"].pct_change(fill_method=None)
    if "return_1d" in combined.columns and "volatility_21d" not in combined.columns:
        _vol_window = min(21, max(3, len(combined) // 3))
        combined["volatility_21d"] = combined["return_1d"].rolling(_vol_window, min_periods=2).std()

    return ResampledCache(
        frequency=frequency,
        label=config["label"],
        lookback_years=lookback_years,
        cache=combined,
        n_periods=len(combined),
        is_partial_last_period=is_partial,
        original_daily_rows=n_daily,
        resampled_rows=len(combined),
        data_source="raw_filings",
    )


def detect_native_filing_frequency(
    income_df: pd.DataFrame | None = None,
    balance_df: pd.DataFrame | None = None,
    cashflow_df: pd.DataFrame | None = None,
) -> str:
    """Detect the dominant filing frequency from raw statement DataFrames.

    Examines the median gap between filing dates to classify:
    - ``"Q"`` (quarterly): median gap < 120 days
    - ``"S"`` (semi-annual): median gap 120-250 days
    - ``"A"`` (annual): median gap > 250 days
    - ``"unknown"``: insufficient data

    Returns
    -------
    Dominant frequency code: ``"Q"``, ``"S"``, ``"A"``, or ``"unknown"``.
    """
    all_dates: list[pd.Timestamp] = []
    for df in [income_df, balance_df, cashflow_df]:
        if df is not None and not df.empty:
            for dc in ("report_date", "filing_date"):
                if dc in df.columns:
                    all_dates.extend(pd.to_datetime(df[dc]).dropna().tolist())
                    break

    if len(all_dates) < 2:
        return "unknown"

    sorted_dates = sorted(set(all_dates))
    gaps = [(sorted_dates[i + 1] - sorted_dates[i]).days for i in range(len(sorted_dates) - 1)]
    median_gap = float(np.median(gaps))

    if median_gap < 120:
        return "Q"
    elif median_gap < 250:
        return "S"
    else:
        return "A"


def detect_all_filing_frequencies(
    income_df: pd.DataFrame | None = None,
    balance_df: pd.DataFrame | None = None,
    cashflow_df: pd.DataFrame | None = None,
) -> set[str]:
    """Detect ALL filing frequencies present in the raw statement data.

    Unlike ``detect_native_filing_frequency()`` which returns only the
    dominant frequency, this function detects every frequency band that
    has at least 2 filing gaps.  Useful for markets like JSE where a
    company may file both semi-annually (full results) and quarterly
    (business metrics).

    Returns
    -------
    Set of frequency codes present: subset of ``{"Q", "S", "A"}``.
    """
    all_dates: list[pd.Timestamp] = []
    for df in [income_df, balance_df, cashflow_df]:
        if df is not None and not df.empty:
            for dc in ("report_date", "filing_date"):
                if dc in df.columns:
                    all_dates.extend(pd.to_datetime(df[dc]).dropna().tolist())
                    break

    if len(all_dates) < 2:
        return set()

    sorted_dates = sorted(set(all_dates))
    gaps = [(sorted_dates[i + 1] - sorted_dates[i]).days for i in range(len(sorted_dates) - 1)]

    frequencies: set[str] = set()
    q_count = sum(1 for g in gaps if g < 120)
    s_count = sum(1 for g in gaps if 120 <= g < 250)
    a_count = sum(1 for g in gaps if g >= 250)

    if q_count >= 2:
        frequencies.add("Q")
    if s_count >= 2:
        frequencies.add("S")
    if a_count >= 1:
        frequencies.add("A")

    return frequencies


def get_frequencies_slow_to_fast() -> list[str]:
    """Return frequency codes in execution order: Annual -> Daily."""
    return ["A", "Q", "M", "W", "D"]


def get_frequency_config(frequency: str) -> dict[str, Any]:
    """Return configuration for a frequency."""
    return FREQUENCY_CONFIG.get(frequency, {})


# ==========================================================================
# From operator1/clients/frequency_separator.py
# Mixed-frequency filing separation and disaggregation.
# ==========================================================================

_FREQ_PRIORITY = ["quarterly", "semiannual", "annual"]

_config_cache: dict[str, Any] | None = None


def _load_freq_config() -> dict[str, Any]:
    """Load and cache frequency separator config."""
    global _config_cache
    if _config_cache is not None:
        return _config_cache
    try:
        from operator1.config_loader import load_config

        _config_cache = load_config("frequency_separator")
    except Exception:
        _config_cache = {}
    return _config_cache


def separate_by_period_type(
    stmt_df: pd.DataFrame,
    date_col: str = "report_date",
    market_id: str = "",
) -> dict[str, pd.DataFrame]:
    """Split a mixed-frequency statement DF into per-frequency groups.

    Parameters
    ----------
    stmt_df:
        Financial statement DataFrame.  May contain a ``period_type``
        column (values: "annual", "quarterly", "semiannual") set by
        the PIT client.  If absent, frequency is inferred using
        Bayesian gap classification with market-specific priors.
    date_col:
        Name of the date column for gap-based inference.
    market_id:
        Market identifier for Bayesian priors (e.g. "us_sec_edgar").

    Returns
    -------
    Dict keyed by frequency label ("quarterly", "semiannual", "annual").
    Each value is a DataFrame containing only rows of that frequency.
    Empty frequencies are omitted.
    """
    if stmt_df is None or stmt_df.empty:
        return {}

    # Step 0: Deduplicate amendments (keep latest filing per report_date)
    stmt_df = _deduplicate_amendments(stmt_df, date_col)

    # Path 1: explicit period_type column
    if "period_type" in stmt_df.columns:
        groups: dict[str, pd.DataFrame] = {}
        for pt in stmt_df["period_type"].dropna().unique():
            pt_str = str(pt).lower().strip()
            # Normalize aliases
            if pt_str in ("10-q", "q", "quarter"):
                pt_str = "quarterly"
            elif pt_str in ("10-k", "a", "annual", "yearly"):
                pt_str = "annual"
            elif pt_str in ("h", "half", "semi", "semiannual", "semi-annual"):
                pt_str = "semiannual"
            mask = (
                stmt_df["period_type"]
                .astype(str)
                .str.lower()
                .str.strip()
                .isin(_period_type_aliases(pt_str))
            )
            sub = stmt_df[mask].copy()
            if not sub.empty:
                groups[pt_str] = sub
        if groups:
            _log_separation(groups)
            return groups

    # Path 2: Bayesian inference from date gaps
    if date_col not in stmt_df.columns:
        return {"unknown": stmt_df.copy()}

    stmt_df = stmt_df.copy()
    stmt_df[date_col] = pd.to_datetime(stmt_df[date_col], errors="coerce")
    stmt_df = stmt_df.dropna(subset=[date_col]).sort_values(date_col)

    if len(stmt_df) < 2:
        freq = detect_frequency_from_dates(stmt_df[date_col].tolist())
        return {freq: stmt_df}

    # Compute gap from each row to the next
    dates = stmt_df[date_col].values
    gaps = np.diff(dates).astype("timedelta64[D]").astype(int)

    # Bayesian classification with market priors
    gap_list = list(gaps)
    labels = _bayesian_classify_gaps(gap_list, market_id)
    # First row gets same label as the first gap
    all_labels = [labels[0], *labels]

    stmt_df["_inferred_freq"] = all_labels
    groups = {}
    for freq_label in stmt_df["_inferred_freq"].unique():
        sub = stmt_df[stmt_df["_inferred_freq"] == freq_label].drop(columns=["_inferred_freq"])
        if not sub.empty:
            groups[freq_label] = sub

    _log_separation(groups)
    return groups


def backfill_from_lower_frequency(
    high_freq_df: pd.DataFrame,
    low_freq_df: pd.DataFrame,
    date_col: str = "report_date",
) -> pd.DataFrame:
    """Fill missing columns in high-freq DF from low-freq DF with scaling.

    For FLOW variables (revenue, gross_profit, etc.), uses Chow-Lin
    temporal disaggregation (tempdisagg library) to produce quarterly
    estimates that sum to the annual total and correlate with revenue.
    Falls back to revenue-ratio scaling if tempdisagg is unavailable.

    For STOCK variables (total_assets, etc.), uses Denton-Cholette
    proportional benchmarking or direct copy as fallback.

    Parameters
    ----------
    high_freq_df:
        Higher-frequency wide-format DF (e.g., quarterly).
    low_freq_df:
        Lower-frequency wide-format DF (e.g., annual).
    date_col:
        Date column name.

    Returns
    -------
    high_freq_df with missing columns backfilled from low_freq_df.
    """
    if low_freq_df is None or low_freq_df.empty:
        return high_freq_df
    if high_freq_df is None or high_freq_df.empty:
        return low_freq_df

    result = high_freq_df.copy()

    # Identify columns that need backfill
    high_cols = set(result.columns)
    low_only_cols: list[str] = []

    for c in low_freq_df.columns:
        if c == date_col or "date" in c.lower() or c == "period_type":
            continue
        if c not in high_cols or (c in result.columns and result[c].isna().all()):
            low_only_cols.append(c)

    if not low_only_cols:
        return result

    # Try Chow-Lin / Denton via tempdisagg first
    _has_tempdisagg = _check_tempdisagg()

    # Build revenue ratio as fallback for flow variables
    revenue_ratio = _compute_revenue_ratio(result, low_freq_df, date_col)

    for col in low_only_cols:
        if col not in low_freq_df.columns:
            continue

        var_type = classify_variable(col)
        low_values = low_freq_df[[date_col, col]].dropna(subset=[col]).copy()
        if low_values.empty:
            continue

        filled = False

        if var_type == "flow" and _has_tempdisagg:
            # Primary: Chow-Lin temporal disaggregation
            scaled = _disaggregate_flow_chow_lin(
                low_freq_df,
                result,
                col,
                date_col,
            )
            if scaled is not None:
                result = _merge_column_vectorized(result, scaled, col, date_col)
                logger.debug("Backfilled flow '%s' via Chow-Lin", col)
                filled = True

        if not filled and var_type == "flow" and revenue_ratio is not None:
            # Fallback: revenue-ratio scaling
            scaled = _scale_flow_by_revenue_ratio(
                low_values,
                revenue_ratio,
                col,
                date_col,
            )
            if scaled is not None:
                result = _merge_column_vectorized(result, scaled, col, date_col)
                logger.debug("Backfilled flow '%s' via revenue-ratio scaling", col)
                filled = True

        if not filled and var_type == "stock" and _has_tempdisagg:
            # Denton-Cholette benchmarking for stock variables
            benchmarked = _benchmark_stock_denton(
                low_freq_df,
                result,
                col,
                date_col,
            )
            if benchmarked is not None:
                result = _merge_column_vectorized(result, benchmarked, col, date_col)
                logger.debug("Backfilled stock '%s' via Denton-Cholette", col)
                filled = True

        if not filled:
            # Final fallback: direct merge from low-freq (nearest date)
            result = _merge_column_vectorized(result, low_values, col, date_col)
            logger.debug("Backfilled %s '%s' via direct copy", var_type, col)

    n_filled = len(low_only_cols)
    if n_filled > 0:
        logger.info("Backfilled %d columns from lower-frequency data", n_filled)

    return result


def build_highest_frequency_statement(
    freq_groups: dict[str, pd.DataFrame],
    date_col: str = "report_date",
) -> pd.DataFrame:
    """Build a single statement DF using highest-frequency data first.

    Prefers quarterly over semi-annual over annual.  Missing columns
    are backfilled from lower frequencies with proper scaling.
    Post-disaggregation reconciliation validates flow variable sums.

    Parameters
    ----------
    freq_groups:
        Dict from ``separate_by_period_type()``.
    date_col:
        Date column name.

    Returns
    -------
    Single DF at the highest available frequency with missing columns
    scaled from lower frequencies.
    """
    if not freq_groups:
        return pd.DataFrame()

    # Sort by priority
    sorted_freqs = sorted(
        freq_groups.keys(),
        key=lambda f: _FREQ_PRIORITY.index(f) if f in _FREQ_PRIORITY else 99,
    )

    # Start with highest frequency
    result = freq_groups[sorted_freqs[0]].copy()

    # Backfill from each lower frequency
    for freq in sorted_freqs[1:]:
        result = backfill_from_lower_frequency(
            result,
            freq_groups[freq],
            date_col,
        )

    # Post-disaggregation reconciliation
    result = _reconcile_disaggregated(result, freq_groups, date_col)

    return result


def _deduplicate_amendments(
    stmt_df: pd.DataFrame,
    date_col: str = "report_date",
) -> pd.DataFrame:
    """Remove duplicate filings, keeping latest amendment per report_date.

    When a company restates a filing, the PIT client returns both the
    original and amended version.  We keep only the latest filing_date
    per report_date (SCD Type 2 pattern).

    Also detects material restatements (>10% value change) and logs warnings.
    """
    if stmt_df is None or stmt_df.empty:
        return stmt_df

    if "filing_date" not in stmt_df.columns or date_col not in stmt_df.columns:
        return stmt_df

    df = stmt_df.copy()
    df["filing_date"] = pd.to_datetime(df["filing_date"], errors="coerce")
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")

    # Check for material restatements before dedup
    config = _load_freq_config()
    restatement_threshold = config.get("reconciliation", {}).get(
        "restatement_threshold",
        0.10,
    )
    dupes = df[df.duplicated(subset=[date_col], keep=False)]
    if len(dupes) > 0:
        numeric_cols = df.select_dtypes(include=["number"]).columns
        for report_date, group in dupes.groupby(date_col):
            if len(group) < 2:
                continue
            original = group.sort_values("filing_date").iloc[0]
            amended = group.sort_values("filing_date").iloc[-1]
            for col in numeric_cols:
                orig_val = original.get(col)
                amend_val = amended.get(col)
                if pd.notna(orig_val) and pd.notna(amend_val) and abs(orig_val) > 1e-6:
                    pct_change = abs(amend_val - orig_val) / abs(orig_val)
                    if pct_change > restatement_threshold:
                        logger.warning(
                            "Material restatement: %s changed %.1f%% on %s",
                            col,
                            pct_change * 100,
                            report_date,
                        )

    # Keep latest filing per report_date
    before = len(df)
    df = df.sort_values("filing_date").drop_duplicates(
        subset=[date_col],
        keep="last",
    )
    removed = before - len(df)
    if removed > 0:
        logger.info("Removed %d duplicate/amended filings", removed)

    return df


def _bayesian_classify_gaps(
    gaps: list[int],
    market_id: str = "",
) -> list[str]:
    """Classify filing date gaps using Bayesian posterior with market priors.

    For each gap, computes P(freq | gap) = P(gap | freq) * P(freq | market)
    and assigns the maximum a posteriori frequency class.

    Parameters
    ----------
    gaps:
        List of gap sizes in calendar days between consecutive filings.
    market_id:
        Market identifier for loading priors from config.

    Returns
    -------
    List of frequency labels, one per gap.
    """
    config = _load_freq_config()

    # Load market-specific priors or defaults
    cal = config.get("fiscal_calendars", {}).get(market_id, {})
    priors = cal.get(
        "freq_prior",
        config.get(
            "default_freq_prior",
            {"quarterly": 0.50, "semiannual": 0.20, "annual": 0.30},
        ),
    )

    # Load Gaussian parameters for each frequency class
    bp = config.get("bayesian_detection", {})
    freq_params = {
        "quarterly": (
            bp.get("gap_mean_quarterly", 90),
            bp.get("gap_std_quarterly", 15),
        ),
        "semiannual": (
            bp.get("gap_mean_semiannual", 180),
            bp.get("gap_std_semiannual", 25),
        ),
        "annual": (
            bp.get("gap_mean_annual", 365),
            bp.get("gap_std_annual", 40),
        ),
    }

    labels = []
    for gap in gaps:
        posteriors = {}
        for freq, (mu, sigma) in freq_params.items():
            # Gaussian likelihood
            likelihood = np.exp(-0.5 * ((gap - mu) / sigma) ** 2) / (sigma * np.sqrt(2 * np.pi))
            posteriors[freq] = likelihood * priors.get(freq, 0.33)

        total = sum(posteriors.values())
        if total > 0:
            posteriors = {k: v / total for k, v in posteriors.items()}

        # Assign MAP (maximum a posteriori) label
        best = max(posteriors, key=posteriors.get)
        labels.append(best)

    return labels


_tempdisagg_available: bool | None = None


def _check_tempdisagg() -> bool:
    """Check if tempdisagg library is available."""
    global _tempdisagg_available
    if _tempdisagg_available is not None:
        return _tempdisagg_available
    try:
        import tempdisagg  # noqa: F401

        _tempdisagg_available = True
    except ImportError:
        _tempdisagg_available = False
        logger.debug("tempdisagg not available -- falling back to revenue-ratio scaling")
    return _tempdisagg_available


def _disaggregate_flow_chow_lin(
    low_freq_df: pd.DataFrame,
    high_freq_df: pd.DataFrame,
    col: str,
    date_col: str,
) -> pd.DataFrame | None:
    """Disaggregate a low-freq flow variable to high-freq using Chow-Lin.

    Uses quarterly revenue as the indicator variable (Chow & Lin 1971).
    The disaggregated series sums to the annual total and correlates
    with the seasonal pattern of revenue.

    Returns a DataFrame with [date_col, col] or None on failure.
    """
    try:
        from tempdisagg import TempDisaggModel

        # Need revenue in both frequencies as indicator
        if "revenue" not in high_freq_df.columns or "revenue" not in low_freq_df.columns:
            return None
        if col not in low_freq_df.columns:
            return None

        # Prepare data for tempdisagg: needs grain (high-freq ID), index (low-freq group)
        hf = high_freq_df[[date_col, "revenue"]].dropna(subset=["revenue"]).copy()
        lf = low_freq_df[[date_col, col]].dropna(subset=[col]).copy()

        if hf.empty or lf.empty or len(hf) < 3 or len(lf) < 1:
            return None

        hf[date_col] = pd.to_datetime(hf[date_col])
        lf[date_col] = pd.to_datetime(lf[date_col])

        # Assign fiscal years
        hf["_year"] = hf[date_col].dt.year
        lf["_year"] = lf[date_col].dt.year

        # Build tempdisagg input DataFrame
        # Grain = quarter index, Index = fiscal year, X = revenue, y = target
        hf = hf.sort_values(date_col).reset_index(drop=True)
        hf["_grain"] = range(len(hf))

        td_df = hf[["_grain", "_year", "revenue"]].rename(
            columns={
                "_grain": "Grain",
                "_year": "Index",
                "revenue": "X",
            }
        )

        # Merge annual target values by year
        lf_yearly = lf.groupby("_year")[col].last().reset_index()
        lf_yearly.columns = ["Index", "y"]
        td_df = td_df.merge(lf_yearly, on="Index", how="left")

        # tempdisagg requires non-null y for all Index groups that have X
        td_df = td_df.dropna(subset=["X"])
        if td_df["y"].isna().all():
            return None

        config = _load_freq_config()
        method = config.get("disaggregation", {}).get("flow_method", "chow-lin-opt")
        fallback = config.get("disaggregation", {}).get("fallback_method", "fast")

        try:
            model = TempDisaggModel(
                method=method,
                conversion="sum",
                grain_col="Grain",
                index_col="Index",
                y_col="y",
                X_col="X",
            )
            model.fit(td_df)
            predicted = model.predict()
        except Exception:
            # Fallback method
            try:
                model = TempDisaggModel(
                    method=fallback,
                    conversion="sum",
                    grain_col="Grain",
                    index_col="Index",
                    y_col="y",
                    X_col="X",
                )
                model.fit(td_df)
                predicted = model.predict()
            except Exception:
                return None

        if predicted is None or len(predicted) == 0:
            return None

        # Map predictions back to dates
        result_rows = []
        pred_values = (
            predicted.values.flatten() if hasattr(predicted, "values") else list(predicted)
        )
        for i, val in enumerate(pred_values):
            if i < len(hf) and not np.isnan(val):
                result_rows.append(
                    {
                        date_col: hf.iloc[i][date_col],
                        col: float(val),
                    }
                )

        if not result_rows:
            return None

        return pd.DataFrame(result_rows)

    except Exception as exc:
        logger.debug("Chow-Lin disaggregation failed for '%s': %s", col, exc)
        return None


def _benchmark_stock_denton(
    low_freq_df: pd.DataFrame,
    high_freq_df: pd.DataFrame,
    col: str,
    date_col: str,
) -> pd.DataFrame | None:
    """Benchmark a stock variable using Denton-Cholette (via tempdisagg).

    Adjusts preliminary quarterly values so annual averages match exactly.

    Returns a DataFrame with [date_col, col] or None on failure.
    """
    try:
        from tempdisagg import TempDisaggModel

        if col not in low_freq_df.columns:
            return None

        hf = high_freq_df[[date_col]].copy()
        lf = low_freq_df[[date_col, col]].dropna(subset=[col]).copy()

        if hf.empty or lf.empty or len(hf) < 3:
            return None

        hf[date_col] = pd.to_datetime(hf[date_col])
        lf[date_col] = pd.to_datetime(lf[date_col])

        hf["_year"] = hf[date_col].dt.year
        lf["_year"] = lf[date_col].dt.year

        hf = hf.sort_values(date_col).reset_index(drop=True)
        hf["_grain"] = range(len(hf))
        # Use a constant indicator (uniform)
        hf["_X"] = 1.0

        td_df = hf[["_grain", "_year", "_X"]].rename(
            columns={
                "_grain": "Grain",
                "_year": "Index",
                "_X": "X",
            }
        )

        lf_yearly = lf.groupby("_year")[col].last().reset_index()
        lf_yearly.columns = ["Index", "y"]
        td_df = td_df.merge(lf_yearly, on="Index", how="left")
        td_df = td_df.dropna(subset=["X"])

        if td_df["y"].isna().all():
            return None

        config = _load_freq_config()
        method = config.get("disaggregation", {}).get("stock_method", "denton-cholette")

        model = TempDisaggModel(
            method=method,
            conversion="last",
            grain_col="Grain",
            index_col="Index",
            y_col="y",
            X_col="X",
        )
        model.fit(td_df)
        predicted = model.predict()

        if predicted is None or len(predicted) == 0:
            return None

        result_rows = []
        pred_values = (
            predicted.values.flatten() if hasattr(predicted, "values") else list(predicted)
        )
        for i, val in enumerate(pred_values):
            if i < len(hf) and not np.isnan(val):
                result_rows.append(
                    {
                        date_col: hf.iloc[i][date_col],
                        col: float(val),
                    }
                )

        return pd.DataFrame(result_rows) if result_rows else None

    except Exception as exc:
        logger.debug("Denton-Cholette benchmarking failed for '%s': %s", col, exc)
        return None


def _reconcile_disaggregated(
    result_df: pd.DataFrame,
    freq_groups: dict[str, pd.DataFrame],
    date_col: str = "report_date",
) -> pd.DataFrame:
    """Validate and adjust disaggregated flow variables against annual totals.

    For each flow variable, checks that quarterly sums approximate the
    annual total.  Applies pro-rata adjustment when deviation exceeds
    the configured tolerance (ISA 520 analytical review pattern).
    """
    annual = freq_groups.get("annual")
    if annual is None or annual.empty:
        return result_df
    if date_col not in result_df.columns or date_col not in annual.columns:
        return result_df

    config = _load_freq_config()
    tolerance = config.get("reconciliation", {}).get("sum_tolerance", 0.05)

    result = result_df.copy()
    result[date_col] = pd.to_datetime(result[date_col], errors="coerce")
    annual_copy = annual.copy()
    annual_copy[date_col] = pd.to_datetime(annual_copy[date_col], errors="coerce")

    n_adjusted = 0
    for col in result.columns:
        if classify_variable(col) != "flow":
            continue
        if col not in annual_copy.columns:
            continue
        if result[col].isna().all():
            continue

        # Group quarterly values by fiscal year
        result["_fy"] = result[date_col].dt.year
        for year, group in result.groupby("_fy"):
            q_sum = group[col].sum()
            if pd.isna(q_sum) or abs(q_sum) < 1e-6:
                continue

            # Find matching annual value
            ann_mask = annual_copy[date_col].dt.year == year
            ann_rows = annual_copy[ann_mask]
            if ann_rows.empty:
                continue

            annual_val = ann_rows.iloc[-1].get(col)
            if pd.isna(annual_val) or abs(annual_val) < 1e-6:
                continue

            discrepancy = abs(q_sum - annual_val) / abs(annual_val)
            if discrepancy > tolerance:
                # Pro-rata adjustment
                adjustment = annual_val / q_sum
                mask = (result["_fy"] == year) & result[col].notna()
                result.loc[mask, col] = result.loc[mask, col] * adjustment
                n_adjusted += 1
                logger.debug(
                    "Reconciled %s FY%d: sum=%.0f vs annual=%.0f (%.1f%% off, adjusted)",
                    col,
                    year,
                    q_sum,
                    annual_val,
                    discrepancy * 100,
                )

    if "_fy" in result.columns:
        result = result.drop(columns=["_fy"])

    if n_adjusted > 0:
        logger.info("Reconciliation: adjusted %d flow variable-year pairs", n_adjusted)

    return result


def _compute_revenue_ratio(
    high_freq_df: pd.DataFrame,
    low_freq_df: pd.DataFrame,
    date_col: str,
) -> pd.DataFrame | None:
    """Compute ratio of high-freq revenue to low-freq revenue per period.

    Returns a DF with columns [date_col, 'revenue_ratio'] where
    revenue_ratio = high_freq_revenue / annual_revenue for the
    corresponding fiscal year.
    """
    if "revenue" not in high_freq_df.columns or "revenue" not in low_freq_df.columns:
        return None

    hf = high_freq_df[[date_col, "revenue"]].dropna(subset=["revenue"]).copy()
    lf = low_freq_df[[date_col, "revenue"]].dropna(subset=["revenue"]).copy()

    if hf.empty or lf.empty:
        return None

    hf[date_col] = pd.to_datetime(hf[date_col])
    lf[date_col] = pd.to_datetime(lf[date_col])
    lf = lf.sort_values(date_col)

    ratios = []
    for _, row in hf.iterrows():
        hf_date = row[date_col]
        hf_rev = row["revenue"]
        if pd.isna(hf_rev) or hf_rev == 0:
            continue

        year = hf_date.year
        annual_mask = lf[date_col].dt.year == year
        if not annual_mask.any():
            annual_mask = lf[date_col].dt.year == year - 1
        annual_rows = lf[annual_mask]

        if annual_rows.empty:
            continue

        annual_rev = float(annual_rows.iloc[-1]["revenue"])
        if annual_rev == 0 or pd.isna(annual_rev):
            continue

        ratio = hf_rev / annual_rev
        ratio = max(0.01, min(1.0, ratio))
        ratios.append({date_col: hf_date, "revenue_ratio": ratio})

    if not ratios:
        return None

    return pd.DataFrame(ratios)


def _scale_flow_by_revenue_ratio(
    low_values: pd.DataFrame,
    revenue_ratio: pd.DataFrame,
    col: str,
    date_col: str,
) -> pd.DataFrame | None:
    """Scale a low-freq flow variable by the revenue ratio (fallback)."""
    if revenue_ratio.empty:
        return None

    result_rows = []
    for _, rr_row in revenue_ratio.iterrows():
        hf_date = rr_row[date_col]
        ratio = rr_row["revenue_ratio"]

        year = hf_date.year
        lv = low_values.copy()
        lv[date_col] = pd.to_datetime(lv[date_col])
        annual_mask = lv[date_col].dt.year == year
        if not annual_mask.any():
            annual_mask = lv[date_col].dt.year == year - 1
        matched = lv[annual_mask]

        if matched.empty:
            continue

        annual_val = float(matched.iloc[-1][col])
        if pd.isna(annual_val):
            continue

        scaled_val = annual_val * ratio
        result_rows.append({date_col: hf_date, col: scaled_val})

    if not result_rows:
        return None

    return pd.DataFrame(result_rows)


def _merge_column_vectorized(
    target: pd.DataFrame,
    source: pd.DataFrame,
    col: str,
    date_col: str,
) -> pd.DataFrame:
    """Merge a single column from source into target using vectorized ops.

    Uses pd.merge_asof for backward-looking date matching instead of
    row-by-row Python loop.
    """
    src = source[[date_col, col]].dropna(subset=[col]).copy()
    src[date_col] = pd.to_datetime(src[date_col])
    target = target.copy()
    target[date_col] = pd.to_datetime(target[date_col])

    if col not in target.columns:
        target[col] = np.nan

    # Only fill where target has NaN
    mask = target[col].isna()
    if not mask.any():
        return target

    needs_fill = target.loc[mask, [date_col]].sort_values(date_col)
    if needs_fill.empty or src.empty:
        return target

    merged = pd.merge_asof(
        needs_fill,
        src.sort_values(date_col),
        on=date_col,
        direction="backward",
    )

    # Write back the filled values
    target.loc[mask, col] = merged[col].values

    return target


def _period_type_aliases(normalized: str) -> set[str]:
    """Return all string variants that map to a normalized period type."""
    aliases = {
        "quarterly": {"quarterly", "10-q", "q", "quarter"},
        "annual": {"annual", "10-k", "a", "yearly", "fy"},
        "semiannual": {"semiannual", "semi-annual", "h", "half", "semi"},
    }
    return aliases.get(normalized, {normalized})


def _log_separation(groups: dict[str, pd.DataFrame]) -> None:
    """Log the frequency separation result."""
    parts = [f"{k}: {len(v)} rows" for k, v in groups.items()]
    logger.info("Frequency separation: %s", ", ".join(parts))


# ==========================================================================
# The handler layer (Qlib structure)
#
# Qlib separates *what the data is* (DataHandler + its raw/infer/learn keys)
# from *what processes it* (Processor objects with fit/__call__). The
# separation is what transfers: it makes "which version of the cache is this?"
# a value rather than a convention. Qlib's own classes are not used -- they are
# built around an (instrument, datetime) multi-index feeding per-stock tensors,
# and this pipeline analyses one company on a plain DatetimeIndex.
# ==========================================================================

DATA_KEYS = ("raw", "infer", "learn")
"""Which layer of the cache a read wants.

``raw``   -- exactly what the merge produced.
``infer`` -- plus enrichment (macro, survival, fuzzy) applied.
``learn`` -- plus the ``is_missing_*`` companions models train against.
"""


class Processor(Protocol):
    """A named step that transforms the daily frame.

    Mirrors Qlib's ``Processor``: ``apply`` returns a frame, states its name
    for the provenance record, and can say whether it is usable at inference
    time.
    """

    name: str

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return a transformed copy. Must not mutate the input in place."""

    def is_for_infer(self) -> bool:
        """Whether this step may run on data the model has never seen."""


@dataclass
class EnrichmentProcessor:
    """Wraps :func:`enrich_cache_with_indicators` in the Processor shape."""

    macro_aligned: pd.DataFrame | None = None
    survival_flags: pd.DataFrame | None = None
    fuzzy_result_series: pd.DataFrame | None = None
    name: str = "enrich_cache_with_indicators"

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        return enrich_cache_with_indicators(
            df,
            macro_aligned=self.macro_aligned,
            survival_flags=self.survival_flags,
            fuzzy_result_series=self.fuzzy_result_series,
        )

    def is_for_infer(self) -> bool:
        return True


@dataclass
class MissingFlagsProcessor:
    """Wraps :func:`add_missing_flags` in the Processor shape."""

    name: str = "add_missing_flags"

    def apply(self, df: pd.DataFrame) -> pd.DataFrame:
        return add_missing_flags(df)

    def is_for_infer(self) -> bool:
        return True


def build_daily(
    daily_index: pd.DatetimeIndex,
    statements: dict[str, pd.DataFrame] | None = None,
    *,
    base: pd.DataFrame | None = None,
    entity_id: str = "",
    target_profile: dict[str, Any] | None = None,
    fields: tuple[str, ...] | None = None,
    column_aliases: dict[str, str] | None = None,
) -> MergeResult:
    """Build the daily analysis cache: spine, point-in-time merge, injections.

    This is the whole of ``main.py`` Step 4 in one call. It is the cache-
    construction job, and it delegates the merge to the one shared rule rather
    than restating it -- the injections are the only logic that lives here.

    The ``shares_outstanding`` and ``market_cap`` steps are not incidental:
    ``shares_outstanding`` is absent from every statement DataFrame (it comes
    from the profile), and without it market cap, PE, EV, fcf_yield and the
    cash-adequacy survival floor all break. They are preserved exactly as the
    pipeline performs them today, including the guard conditions.
    """
    result = merge_statements(
        daily_index,
        statements or {},
        entity_id=entity_id,
        fields=fields,
        column_aliases=column_aliases,
        base=base,
    )
    cache = result.frame

    profile = target_profile or {}

    # --- shares_outstanding, from the profile, only when the cache lacks it ---
    if (
        "shares_outstanding" not in cache.columns
        or cache.get("shares_outstanding") is None
        or (
            cache["shares_outstanding"].isna().all()
            if "shares_outstanding" in cache.columns
            else True
        )
    ):
        shares = profile.get("shares_outstanding")
        if shares is not None:
            try:
                shares_val = float(shares)
                if shares_val > 0:
                    cache["shares_outstanding"] = shares_val
                    logger.info("Injected shares_outstanding from profile: %.0f", shares_val)
            except (TypeError, ValueError):
                pass

    # --- market_cap = close * shares_outstanding, only when absent ---
    if (
        "close" in cache.columns
        and "shares_outstanding" in cache.columns
        and cache["shares_outstanding"].notna().any()
        and ("market_cap" not in cache.columns or cache["market_cap"].isna().all())
    ):
        cache["market_cap"] = cache["close"] * cache["shares_outstanding"]
        logger.info(
            "Computed market_cap: latest=%.0f",
            cache["market_cap"].dropna().iloc[-1] if cache["market_cap"].notna().any() else 0,
        )

    result.frame = cache
    return result


def trim_to_window(
    cache: pd.DataFrame,
    end_date: str | None,
    years: float,
) -> pd.DataFrame:
    """Trim *cache* to the backtest window ``[end - years*365, end]``.

    Mirrors ``main.py``'s backtest date filter. ``None`` end date means no
    trimming, which is the non-backtest path.
    """
    if end_date is None:
        return cache
    end_ts = pd.Timestamp(end_date)
    start_ts = end_ts - pd.Timedelta(days=int(years * 365))
    before = len(cache)
    out = cache[(cache.index >= start_ts) & (cache.index <= end_ts)]
    logger.info(
        "Backtest filter: %d -> %d rows (window %s to %s)",
        before,
        len(out),
        start_ts.date(),
        end_ts.date(),
    )
    return out


class CacheHandler:
    """Owns the daily cache and every frame derived from it by frequency.

    One object answers the questions that were previously spread across four
    modules: build the daily frame, persist it, resample it, split raw filings
    by frequency, and hand out a named version of it.

    Qlib-shaped in three specific ways:

    * :meth:`fetch` is the single read path, with ``data_key`` selecting
      ``raw`` / ``infer`` / ``learn`` so a caller states which cache it means.
    * processors are objects (:class:`Processor`), applied in order and
      recorded by name.
    * :meth:`resample` and :meth:`build_from_filings` return the existing
      :class:`ResampledCache`, so no downstream consumer changes.
    """

    def __init__(
        self,
        daily: pd.DataFrame | None = None,
        *,
        entity_id: str = "",
        market_id: str = "",
        reference_date: date | None = None,
    ) -> None:
        self._raw: pd.DataFrame | None = daily.copy() if daily is not None else None
        self._infer: pd.DataFrame | None = None
        self._learn: pd.DataFrame | None = None
        self._processors: list[Processor] = []
        self.entity_id = entity_id
        self.market_id = market_id
        self.reference_date = reference_date

    # -- construction ------------------------------------------------------

    def build(
        self,
        daily_index: pd.DatetimeIndex,
        statements: dict[str, pd.DataFrame] | None = None,
        *,
        base: pd.DataFrame | None = None,
        target_profile: dict[str, Any] | None = None,
        fields: tuple[str, ...] | None = None,
        column_aliases: dict[str, str] | None = None,
    ) -> CacheHandler:
        """Build the raw layer. Equivalent to ``main.py`` Step 4."""
        result = build_daily(
            daily_index,
            statements,
            base=base,
            entity_id=self.entity_id,
            target_profile=target_profile,
            fields=fields,
            column_aliases=column_aliases,
        )
        self._raw = result.frame
        self._infer = None
        self._learn = None
        self.last_merge = result
        return self

    def add_processor(self, processor: Processor) -> CacheHandler:
        """Queue a processor. Order is preserved and reported."""
        self._processors.append(processor)
        return self

    def _materialise(self) -> None:
        """Apply processors once, filling the infer and learn layers."""
        if self._raw is None:
            raise ValueError("CacheHandler has no data; call build() or pass daily=")
        if self._infer is not None:
            return
        frame = self._raw.copy()
        for proc in self._processors:
            frame = proc.apply(frame)
        self._infer = frame
        self._learn = add_missing_flags(frame.copy())

    # -- reading -----------------------------------------------------------

    def fetch(self, data_key: str = "infer") -> pd.DataFrame:
        """Return the named layer, materialising processors if needed.

        ``raw`` needs no processors. ``infer`` and ``learn`` apply them.
        """
        if data_key not in DATA_KEYS:
            raise ValueError(f"Unknown data_key {data_key!r}; expected one of {DATA_KEYS}")
        if data_key == "raw":
            if self._raw is None:
                raise ValueError("CacheHandler has no data; call build() or pass daily=")
            return self._raw
        self._materialise()
        assert self._infer is not None
        return self._infer if data_key == "infer" else self._learn  # type: ignore[return-value]

    @property
    def processors(self) -> list[str]:
        """Names of the queued processors, in application order."""
        return [p.name for p in self._processors]

    # -- persistence -------------------------------------------------------

    def persist(self, run_dir: str | Path) -> dict[str, Path]:
        """Write daily frames to ``run_dir``. Additive; never replaces cache.parquet.

        Returns the paths written, keyed by role, so a caller can assert on them.
        """
        out_dir = Path(run_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, Path] = {}
        target = self.fetch("raw")
        if not target.empty:
            path = out_dir / "target_company_daily.parquet"
            target.to_parquet(path)
            written["target"] = path
            logger.info("Target daily cache saved: %s (%d rows)", path, len(target))
        return written

    # -- frequency ---------------------------------------------------------

    def resample(self, frequency: str) -> ResampledCache:
        """Resample the daily frame to *frequency*. Delegates to the one rule."""
        return resample_cache_to_frequency(
            self.fetch("raw"),
            frequency,
            reference_date=self.reference_date,
        )

    def build_from_filings(
        self,
        income_df: pd.DataFrame | None = None,
        balance_df: pd.DataFrame | None = None,
        cashflow_df: pd.DataFrame | None = None,
        quotes_df: pd.DataFrame | None = None,
        frequency: str = "Q",
    ) -> ResampledCache:
        """Build a frequency cache straight from raw filings."""
        return build_cache_from_raw_filings(
            income_df=income_df,
            balance_df=balance_df,
            cashflow_df=cashflow_df,
            quotes_df=quotes_df,
            frequency=frequency,
            reference_date=self.reference_date,
        )

    def separate(
        self, stmt_df: pd.DataFrame, date_col: str = "report_date"
    ) -> dict[str, pd.DataFrame]:
        """Split a mixed-frequency statement into per-frequency groups."""
        return separate_by_period_type(stmt_df, date_col=date_col, market_id=self.market_id)

    def native_frequency(
        self,
        income_df: pd.DataFrame | None = None,
        balance_df: pd.DataFrame | None = None,
        cashflow_df: pd.DataFrame | None = None,
    ) -> str:
        """Detect the dominant filing frequency of the raw statements."""
        return detect_native_filing_frequency(income_df, balance_df, cashflow_df)

    # -- contract ----------------------------------------------------------

    def assert_contract(self) -> list[str]:
        """Warn about columns outside every registered namespace.

        Warning only -- it never raises, because a new column is normal and a
        run must not die for one. ``validate_cache_columns`` had no caller at
        all before this method existed, which is why the check was never made.
        """
        unknown = validate_cache_columns(self.fetch("raw"))
        if unknown:
            logger.warning(
                "Cache has %d column(s) in no registered namespace: %s",
                len(unknown),
                unknown[:10],
            )
        return unknown

    def summary(self) -> dict[str, Any]:
        """Layer shapes plus the merge record, for logs and the run ledger."""
        out: dict[str, Any] = {
            "entity_id": self.entity_id,
            "market_id": self.market_id,
            "processors": self.processors,
        }
        raw = self.fetch("raw")
        out["raw_shape"] = raw.shape
        if getattr(self, "last_merge", None) is not None:
            out["merge"] = summarise(self.last_merge)
        return out
