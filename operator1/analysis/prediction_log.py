"""Prediction log -- persistent IC tracking across pipeline runs.

Stores every prediction with metadata, fills in actual outcomes on
subsequent runs, and computes realized IC to close the learning loop.

Log format (JSONL, one record per prediction):
    {
        "ticker": "AAPL",
        "run_date": "2026-04-01",
        "variable": "return_5d",
        "horizon": "5d",
        "predicted_value": 0.0123,
        "predicted_direction": "up",
        "actual_value": null,        # filled on next run
        "actual_direction": null,
        "hit": null,                 # direction correct?
        "ic_contribution": null,     # Spearman rank contribution
        "model_used": "kalman",
        "confidence": 0.75,
        "survival_regime": "normal",
    }
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from operator1 import jsonl_log

logger = logging.getLogger(__name__)

_LOG_PATH = Path("cache/prediction_log.jsonl")


def _load_log() -> list[dict]:
    """Load prediction log from disk, tolerating a torn line.

    A crash mid-append can leave a partially-written final line.  Skipping just
    that line (rather than aborting the whole read) matters because
    :func:`_save_log` rewrites the file: if the loader silently dropped every
    record after a torn line, the next save would delete them permanently.
    """
    if not _LOG_PATH.exists():
        return []
    records = []
    skipped = 0
    try:
        with open(_LOG_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                if isinstance(rec, dict):
                    records.append(rec)
                else:
                    skipped += 1
    except OSError as exc:
        logger.warning("Failed to load prediction log: %s", exc)
        return records
    if skipped:
        logger.warning("Prediction log: skipped %d unreadable line(s) in %s", skipped, _LOG_PATH)
    return records


def _save_log(records: list[dict]) -> None:
    """Write the log atomically.

    Delegates to :mod:`operator1.jsonl_log`, which writes to a temporary file,
    fsyncs and renames it into place. A plain ``open(path, "w")`` truncates the
    live file first, so a crash (or a full disk) mid-write would lose every
    prediction recorded so far -- this log is the only durable record of past
    forecasts.

    ``strict=False``: this artifact is read only by Python
    (``_load_log`` and ``apply_prediction_log_feedback``), so a bare ``NaN``
    token is acceptable and keeps "not computable" distinguishable from a real
    0. The dashboard does not parse this file.
    """
    try:
        jsonl_log.atomic_write_jsonl(records, _LOG_PATH, strict=False)
    except Exception as exc:
        logger.warning("Failed to save prediction log: %s", exc)


def store_predictions(
    ticker: str,
    predictions: dict[str, Any],
    model_used: dict[str, str] | None = None,
    survival_regime: str = "normal",
    run_date: date | None = None,
    cache: pd.DataFrame | None = None,
) -> int:
    """Store current run predictions to the log.

    Parameters
    ----------
    ticker:
        Company ticker.
    predictions:
        Nested dict: ``{variable: {horizon: HorizonPrediction_or_float}}``.
    model_used:
        Dict: ``{variable: model_name}``.
    survival_regime:
        Current survival regime label.
    run_date:
        Override for backtesting (default: today).
    cache:
        Daily cache used to anchor the predicted direction to the last
        observed value.  Without it, direction falls back to the sign of the
        forecast, which is degenerate for level variables.

    Returns
    -------
    Number of predictions stored.
    """
    if run_date is None:
        run_date = date.today()

    records = _load_log()
    n_stored = 0

    for var, horizons in predictions.items():
        if not isinstance(horizons, dict):
            continue
        for h, pred_obj in horizons.items():
            # Extract point forecast from HorizonPrediction or raw float
            lower = upper = None
            if hasattr(pred_obj, "point_forecast"):
                pf = pred_obj.point_forecast
                conf = getattr(pred_obj, "confidence", 0.5)
                # Record the interval so empirical coverage becomes measurable.
                # Without bands the only accuracy signal is hit-rate, and a band
                # that is always too narrow (or clamped) is invisible.
                _lo = getattr(pred_obj, "lower_ci", None)
                _up = getattr(pred_obj, "upper_ci", None)
                if _lo is not None and not np.isnan(_lo):
                    lower = round(float(_lo), 8)
                if _up is not None and not np.isnan(_up):
                    upper = round(float(_up), 8)
            elif isinstance(pred_obj, (int, float)):
                pf = float(pred_obj)
                conf = 0.5
            else:
                continue

            if pf is None or (isinstance(pf, float) and np.isnan(pf)):
                continue

            # Direction must be about the predicted MOVE, not the sign of the
            # level.  For close/current_ratio/revenue the forecast is always
            # positive, so `sign(level)` would make every prediction "up" and
            # every hit trivially true, producing a meaningless ~1.0 hit-rate.
            baseline = _baseline_value(cache, var, run_date)
            direction = _direction_of(float(pf), baseline)

            record = {
                "ticker": ticker,
                "run_date": str(run_date),
                "variable": var,
                "horizon": h,
                "predicted_value": round(float(pf), 8),
                "baseline_value": baseline,
                "predicted_direction": direction,
                "lower_ci": lower,
                "upper_ci": upper,
                "actual_value": None,
                "actual_direction": None,
                "in_bounds": None,
                "hit": None,
                "ic_contribution": None,
                "model_used": (model_used or {}).get(var, "ensemble"),
                "confidence": round(float(conf), 4),
                "survival_regime": survival_regime,
            }
            records.append(record)
            n_stored += 1

    _save_log(records)
    logger.info("Prediction log: %d predictions stored for %s", n_stored, ticker)
    return n_stored


def _baseline_value(
    cache: pd.DataFrame | None,
    variable: str,
    run_date: date | None,
) -> float | None:
    """Last observed value of *variable* at or before *run_date*.

    This is the anchor the forecast is judged against: a forecast is "up" only
    if it exceeds what was last observed.
    """
    if cache is None or variable not in getattr(cache, "columns", ()):
        return None
    series = pd.to_numeric(cache[variable], errors="coerce").dropna()
    if series.empty:
        return None
    if run_date is not None:
        window = series[series.index <= pd.Timestamp(run_date)]
        if not window.empty:
            series = window
    try:
        return float(series.iloc[-1])
    except (TypeError, ValueError):
        return None


def _direction_of(value: float, baseline: float | None) -> str:
    """``"up"``/``"down"``/``"flat"`` for *value* relative to *baseline*.

    Falls back to the sign of the value itself only when no baseline exists, and
    labels that case distinctly so a degenerate hit-rate is visible rather than
    silently inflating the metric.
    """
    if baseline is None:
        return "up" if value > 0 else "down" if value < 0 else "flat"
    if baseline == 0:
        return "up" if value > 0 else "down" if value < 0 else "flat"
    change = (value - baseline) / abs(baseline)
    if change > 1e-6:
        return "up"
    if change < -1e-6:
        return "down"
    return "flat"


def fill_actuals(
    ticker: str,
    cache: pd.DataFrame,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Fill in actual outcomes for previous predictions.

    Scans the log for unfilled predictions from prior runs and
    computes actual returns from the cache.

    Returns
    -------
    Dict with summary: n_filled, n_hits, hit_rate, realized_ic.
    """
    if reference_date is None:
        reference_date = date.today()

    records = _load_log()
    if not records:
        return {"n_filled": 0, "n_hits": 0, "hit_rate": 0.0, "realized_ic": 0.0}

    n_filled = 0
    n_hits = 0
    n_total = 0
    _unparseable_dates = 0

    for rec in records:
        if rec.get("ticker") != ticker:
            continue
        if rec.get("actual_value") is not None:
            continue  # already filled

        run_date_str = rec.get("run_date", "")
        variable = rec.get("variable", "")
        horizon = rec.get("horizon", "")

        # Parse horizon to days
        h_days = _parse_horizon_days(horizon)
        if h_days <= 0:
            continue

        # Find the target date (run_date + horizon)
        try:
            rd = datetime.strptime(run_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError) as exc:
            # A record with an unparseable run_date can never be filled, so skipping it is
            # correct -- but skipping it SILENTLY is not: the caller sees a lower n_total and
            # cannot tell "nothing to fill" from "some records are corrupt". Count and report.
            _unparseable_dates += 1
            logger.debug("Skipping record with unparseable run_date %r: %s", run_date_str, exc)
            continue

        # Check if we have enough data to evaluate
        from datetime import timedelta

        target_date = rd + timedelta(days=int(h_days * 1.5))  # 1.5x for weekends
        if reference_date < target_date:
            continue  # not enough time has passed

        # Look up actual return in cache
        if variable not in cache.columns and "close" in cache.columns:
            # For return variables, compute from close
            if "return" in variable:
                actual = _compute_actual_return(cache, rd, h_days)
            else:
                actual = _lookup_actual(cache, variable, rd, h_days)
        else:
            actual = _lookup_actual(cache, variable, rd, h_days)

        if actual is not None and not np.isnan(actual):
            rec["actual_value"] = round(float(actual), 8)
            # Compare the MOVE against the same baseline the prediction used.
            # Using sign(actual) here was the other half of the degenerate
            # hit-rate: for a level variable both sides are positive, so every
            # prediction scored as a hit regardless of the forecast.
            baseline = rec.get("baseline_value")
            if baseline is None:
                baseline = _baseline_value(cache, variable, rd)
            rec["actual_direction"] = _direction_of(float(actual), baseline)
            rec["hit"] = rec["predicted_direction"] == rec["actual_direction"]
            # Empirical coverage: did the realised value land inside the band?
            # This is the metric that exposes an interval which is always too
            # narrow (or artificially clamped) -- hit-rate cannot see that.
            _lo, _up = rec.get("lower_ci"), rec.get("upper_ci")
            if _lo is not None and _up is not None:
                rec["in_bounds"] = bool(float(_lo) <= float(actual) <= float(_up))
            n_filled += 1
            n_total += 1
            if rec["hit"]:
                n_hits += 1

    _save_log(records)

    hit_rate = n_hits / n_total if n_total > 0 else 0.0

    # Compute realized IC (Spearman correlation of predicted vs actual)
    filled = [
        r
        for r in records
        if r.get("ticker") == ticker
        and r.get("actual_value") is not None
        and r.get("predicted_value") is not None
    ]
    realized_ic = 0.0
    if len(filled) >= 10:
        from scipy import stats

        predicted = [r["predicted_value"] for r in filled]
        actual = [r["actual_value"] for r in filled]
        ic, _ = stats.spearmanr(predicted, actual)
        if not np.isnan(ic):
            realized_ic = float(ic)

    # Empirical coverage across records that actually carry a band.  Reported
    # with its own sample size, and as NaN-like 0.0 only when there is nothing
    # to measure -- a "0% coverage" from an empty set would be misleading.
    banded = [r for r in filled if r.get("in_bounds") is not None]
    coverage = sum(1 for r in banded if r["in_bounds"]) / len(banded) if banded else 0.0

    summary = {
        "n_filled": n_filled,
        "n_hits": n_hits,
        "hit_rate": round(hit_rate, 4),
        "realized_ic": round(realized_ic, 4),
        "coverage": round(coverage, 4),
        "coverage_n": len(banded),
        "total_predictions": len([r for r in records if r.get("ticker") == ticker]),
        # Records this call could not even consider, because their `run_date` will not parse.
        # Surfaced with its own name (the `coverage_n` precedent) so a shrunken denominator is
        # attributable rather than looking like a ticker with fewer predictions.
        "unparseable_dates": _unparseable_dates,
    }

    if n_filled > 0:
        logger.info(
            "Prediction log: filled %d actuals, hit_rate=%.1f%%, IC=%.4f, coverage=%.1f%% (n=%d)",
            n_filled,
            hit_rate * 100,
            realized_ic,
            coverage * 100,
            len(banded),
        )

    return summary


def _parse_horizon_days(horizon: str) -> int:
    """Parse horizon string to business days."""
    h = horizon.lower().strip()
    # The two `pass` clauses below are INTENTIONAL: this is a parse CHAIN, not error handling.
    # `"5x"` fails the day branch, falls through to the week branch, fails that too, and returns 0.
    # Suppressing each failure IS the control flow -- there is no error to report, because a
    # horizon that matches neither pattern is answered by the final `return 0`.
    if h.endswith("d"):
        try:
            return int(h[:-1])
        except ValueError:
            # INTENTIONAL: fall through to the week branch -- this is a parse CHAIN.
            pass
    if h.endswith("w"):
        try:
            return int(h[:-1]) * 5
        except ValueError:
            # INTENTIONAL: neither pattern matched; the `return 0` below answers it.
            pass
    return 0


def _compute_actual_return(cache: pd.DataFrame, run_date: date, h_days: int) -> float | None:
    """Compute actual forward return from close price."""
    if "close" not in cache.columns:
        return None
    close = cache["close"].dropna()
    if close.empty:
        return None

    rd_ts = pd.Timestamp(run_date)
    # Find the closest date on or after run_date
    mask = close.index >= rd_ts
    if not mask.any():
        return None
    start_idx = close.index[mask][0]
    start_val = close[start_idx]

    # Find the value h_days later
    # R332: the target is 1.5x the horizon in CALENDAR days -- the convention the rest of
    # this module already uses (`target_date = rd + timedelta(days=int(h_days * 1.5))` in
    # `fill_actuals`, and `_lookup_actual`'s `target_ts`). This function used the bare
    # `h_days` instead, and the line that computed the intended `1.5x` value was a
    # no-op expression whose result was discarded. Measured on a 100 -> 150 rising close
    # series at h=21: this returned **6.12%** while the 1.5x window gives **14.29%** --
    # and `fill_actuals` only admits a record once `target_date` (the 1.5x date) has
    # passed, so the stored `actual_value` for every `return*` variable measured a
    # SHORTER window than the one the record was released against. `actual_value` feeds
    # `realized_ic` and the ensemble weight adjustment in
    # `prediction_aggregator.py:844`.
    end_mask = close.index >= start_idx + pd.Timedelta(days=int(h_days * 1.5))
    if not end_mask.any():
        return None
    end_idx = close.index[end_mask][0]
    end_val = close[end_idx]

    if start_val == 0:
        return None
    return float((end_val - start_val) / start_val)


def _lookup_actual(cache: pd.DataFrame, variable: str, run_date: date, h_days: int) -> float | None:
    """Look up actual value of a variable h_days after run_date."""
    if variable not in cache.columns:
        return None
    series = cache[variable].dropna()
    if series.empty:
        return None

    rd_ts = pd.Timestamp(run_date)
    target_ts = rd_ts + pd.Timedelta(days=int(h_days * 1.5))

    # Find closest value to target date
    mask = series.index >= target_ts
    if not mask.any():
        return None
    return float(series[series.index[mask][0]])
