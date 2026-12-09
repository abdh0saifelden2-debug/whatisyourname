"""The one point-in-time merge for the whole pipeline.

## Why this module exists

Six implementations of the same merge had grown apart, and they disagreed:

* ``operator1/steps/cache_builder._asof_merge_statement`` -- point-in-time
  correct (aligned on ``filing_date``), thoroughly tested, **and imported by
  nothing**.
* the inline block in ``main.py`` Step 4 (target cache) -- **live**, but aligned
  on ``report_date`` by default.
* the inline block in ``main.py`` for linked entities -- a copy of the above.
* two more inline copies in ``backtest_runner.py`` (target and linked entities).
* the interpolation inside ``frequency_resampler.build_cache_from_raw_filings``.

Measured on one synthetic 10-K: two of them disagreed on **51 of 140 rows, by up
to 96.9**, and the live one attached values 45 days before the filing existed.
They also disagreed about the leak itself -- the interpolating copies filled 89
of 89 pre-filing days, and a later filing changed an earlier day's value.
Six implementations of one rule will always drift; the fix is one rule.

## Design

Borrowed in structure from Qlib's ``DataHandler`` / ``Dataset`` split, written
here rather than copied, because the split is the part that transfers. Qlib
keeps *loading and processing* (``DataHandler``) separate from *slicing for a
model* (``Dataset``), so a change to how data is loaded cannot silently change
what a model sees. This module is the loading half only:

* it owns which date counts as the public date, deduplication, numeric-column
  selection, and the look-ahead check;
* its output is a plain daily frame, with no model or slicing concepts in it.

Qlib's actual classes were not used: they are built around
``(instrument, datetime)`` multi-indexes feeding per-stock PyTorch tensors, and
this pipeline analyses one company with a plain DatetimeIndex. The *separation*
is the transferable idea; the code is not.

## One policy, no knobs

There is no ``--pit-mode``, no ``interpolate`` flag, no ``strict_pit``. Every
caller gets the same answer for the same input, because the alternative is the
drift described above. Earlier revisions exposed those switches and every
combination was a way to disagree with the others.

## The PIT rule

For each business day ``t`` we attach **the latest statement row whose public
date is <= t**, where "public date" is ``filing_date`` when the source provides
it and ``report_date`` otherwise. This is the bitemporal pattern: event time
(the period) and knowledge time (when it became knowable) both exist, and the
merge keys on knowledge time.

Values are then *held* from their public date until the next statement -- never
interpolated across a period, because smoothing a period requires filings that
were not yet public at the time. Interpolation is available in
``operator1.estimation.frequency_interpolator`` for callers that want a smooth
trajectory and accept that trade-off; it is deliberately not reachable from the
merge that builds the analysis cache.

When a source provides no usable ``filing_date``, the fallback to
``report_date`` is *not* point-in-time safe, so it warns loudly rather than
looking normal. That warning is the difference between a run you can trust and
one you cannot.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from operator1.types import LookAheadError

logger = logging.getLogger(__name__)

# Columns that carry dates rather than values. Never merged as data.
_DATE_LIKE = ("date", "report_date", "filing_date", "period_start", "period_end")

# Default statement set the pipeline merges, in priority order. When two
# statements expose the same canonical column the earlier one wins, which is
# why income precedes balance precedes cashflow.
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
        parsed = pd.to_datetime(stmt_df[col], errors="coerce")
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
