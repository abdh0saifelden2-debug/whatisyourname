"""Durable prediction ledger + outcome metrics for Operator 1.

The pipeline produces forecasts but has no way to report whether they were
correct: ``validation_results.json`` is written and read by nothing, and
``predictions_summary.json`` is overwritten on every run.  This module adds an
*append-only* record of every prediction, so accuracy can be measured across
many runs.

Design constraints:

* **Additive.** Nothing in the analysis pipeline reads the ledger.  Recording a
  prediction can never change a run's output.
* **Idempotent.** Re-running a backtest for the same ``run_id`` must not
  double-count; ``(run_id, variable, horizon)`` is the key.
* **Auditable.** ``n_real_obs`` records how much *real* data backed a series,
  because the interpolator turns 8 quarterly filings into ~500 daily rows.
  Both the value and the method that produced it are stored.

Storage is JSONL: no new dependency, human-inspectable, and appends of a single
short line are atomic under POSIX ``O_APPEND``.
"""

from __future__ import annotations

import json
import logging
import math
import os
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from operator1 import jsonl_log
from operator1.jsonl_log import json_safe

logger = logging.getLogger(__name__)


# Bump when a record's shape changes incompatibly. Readers skip unknown versions
# rather than guessing, so an old ledger stays readable by new code.
SCHEMA_VERSION = 1

LEDGER_PATH = Path("cache") / "prediction_ledger.jsonl"

# The daily spine: these columns come straight from the OHLCV fetch, so every
# row is a genuine observation.
_OHLCV = frozenset({"open", "high", "low", "close", "volume", "adjusted_close"})

# Horizon label -> trading days. Used to derive the date a prediction is due.
_HORIZON_DAYS: dict[str, int] = {
    "1d": 1,
    "5d": 5,
    "21d": 21,
    "63d": 63,
    "252d": 252,
}

# How many times the scorer may try to fill an outcome before giving up
# (target date may still be in the future, or the price feed may lag).
_MAX_SCORE_ATTEMPTS = 3


# Coverage snapshots across successive scoring runs. Append-only JSONL so a
# truncated tail costs at most one line, and so history is never rewritten.
HISTORY_PATH = Path("cache") / "prediction_metrics_history.jsonl"


def snapshot(
    report: dict[str, Any],
    path: Path | str | None = None,
) -> Path:
    """Append a compact summary of *report* to the metrics history.

    The rest of this module describes the *current* calibration. Without a
    history there is no way to tell a genuine fix from a coincidence: coverage
    that moved from 0.71 to 0.88 after a change looks identical to noise unless
    the earlier value was recorded. Only the fields needed to plot a trend are
    kept -- the full report already exists in ``prediction_metrics.json``.

    Returns the path written. Never raises on a write failure: measurement must
    not be able to abort a scoring run.
    """
    target = Path(path) if path else HISTORY_PATH
    entry = {
        "generated_at": report.get("generated_at") or _utcnow(),
        "n_scored": report.get("n_scored", 0),
        "overall": {
            k: v
            for k, v in (report.get("overall") or {}).items()
            if k in ("mae", "coverage", "mean_width", "coverage_width_criterion", "hit_rate")
        },
        "by_horizon": {
            h: {
                k: v
                for k, v in (b or {}).items()
                if k in ("n_scored", "coverage", "mean_width", "coverage_width_criterion")
            }
            for h, b in (report.get("by_horizon") or {}).items()
        },
    }
    # strict=True: the dashboard reads this history and JSON.parse() rejects a
    # bare NaN token, so non-finite floats must be encoded as null here.
    jsonl_log.append_jsonl(entry, target, strict=True)
    return target


def _progress(stage: str, done: int, total: int, detail: str = "") -> None:
    """Emit a machine-readable progress line (consumed by the dashboard)."""
    line = json.dumps(
        {"stage": stage, "done": done, "total": total, "detail": detail},
        default=str,
    )
    print(f"ALPHACODE_PROGRESS {line}", flush=True)


def _utcnow() -> str:
    """Kept as a local alias so existing call sites and tests keep working."""
    return jsonl_log.utcnow()


def _finite(value: Any) -> float | None:
    """Return ``value`` as a float, or None when it is not a usable number."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def estimate_n_real_obs(cache: pd.DataFrame, variable: str) -> tuple[int, str]:
    """Count REAL observations behind a (possibly interpolated) column.

    Returns ``(n_real_obs, method)`` where *method* is one of:

    * ``"ohlcv"``  -- daily spine, every row is real
    * ``"plateau"``-- interpolated column, counted as distinct filing values
    * ``"full"``   -- derived column that legitimately varies daily
    * ``"empty"``  -- column absent or unpopulated

    Why not reuse ``compute_effective_sample_size`` (Kish 1965)?  It is measured
    to be unusable here: its confidence weights are near-uniform, so it returns
    ~490 for a 504-row series backed by 8 filings.  Kish answers "how uneven are
    the weights", not "how many real observations".  The plateau count below is
    crude but honest.
    """
    if cache is None or not hasattr(cache, "columns") or variable not in cache.columns:
        return (0, "empty")

    series = pd.to_numeric(cache[variable], errors="coerce")
    n_present = int(series.notna().sum())
    if n_present == 0:
        return (0, "empty")

    if variable in _OHLCV:
        return (n_present, "ohlcv")

    # An interpolated column is a step function: the same value repeats for every
    # day inside a filing period. Counting the distinct values recovers roughly
    # the number of filings that actually reported something.
    distinct = int(series.dropna().round(12).nunique())
    if distinct < n_present:
        # Guard against a column that is constant but not interpolated.
        return (max(distinct, 1), "plateau")

    return (n_present, "full")


def _effective_n(n_real: int, n_rows: int) -> int:
    """Conservative cap so no metric is computed on inflated statistical power."""
    if n_rows <= 0:
        return 0
    return int(max(0, min(int(n_real), int(n_rows))))


def derive_target_date(as_of: str, horizon: str) -> str | None:
    """Business-day target date for *horizon* after *as_of* (ISO strings).

    Returns an ISO date string, or None when the horizon is unrecognised.
    """
    days = _HORIZON_DAYS.get(str(horizon or "").strip().lower())
    if not days:
        return None
    try:
        start = pd.Timestamp(as_of)
    except (TypeError, ValueError):
        return None
    if pd.isna(start):
        return None
    # bdate_range drops weekends but keeps exchange holidays; that is deliberate,
    # because the outcome joiner tolerates a small mismatch when it searches for
    # the first trading day at or after the target.
    rng = pd.bdate_range(start=start, periods=days + 1)
    if len(rng) <= days:
        return None
    return str(rng[days].date())


def read_ledger(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Read every record.  Tolerant of a torn final line and unknown versions."""
    target = Path(path) if path else LEDGER_PATH
    if not target.exists():
        return []

    records: list[dict[str, Any]] = []
    skipped = 0
    try:
        with open(target, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    # A crash mid-append can leave a partial final line.
                    skipped += 1
                    continue
                if not isinstance(rec, dict):
                    skipped += 1
                    continue
                if rec.get("schema_version") != SCHEMA_VERSION:
                    skipped += 1
                    continue
                records.append(rec)
    except OSError as exc:
        logger.warning("Could not read ledger %s: %s", target, exc)
        return []

    if skipped:
        logger.warning("Ledger: skipped %d unreadable/unknown record(s)", skipped)
    return records


def append_predictions(
    records: Iterable[dict[str, Any]],
    path: Path | str | None = None,
) -> int:
    """Append *records*, skipping keys already present.  Returns the count added.

    Idempotent on ``(run_id, variable, horizon)`` so re-running the same
    backtest does not inflate the sample.
    """
    target = Path(path) if path else LEDGER_PATH

    incoming: dict[tuple[str, str, str], dict[str, Any]] = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        key = (
            str(rec.get("run_id", "")),
            str(rec.get("variable", "")),
            str(rec.get("horizon", "")),
        )
        # First record for a key wins, so a re-append cannot silently overwrite.
        incoming.setdefault(key, rec)

    existing_keys = {
        (
            str(rec.get("run_id", "")),
            str(rec.get("variable", "")),
            str(rec.get("horizon", "")),
        )
        for rec in read_ledger(target)
    }

    to_write: list[dict[str, Any]] = []
    for key, rec in incoming.items():
        if key in existing_keys:
            continue
        rec["schema_version"] = SCHEMA_VERSION
        rec.setdefault("record_id", uuid.uuid4().hex)
        to_write.append(rec)

    if not to_write:
        logger.info("Ledger: nothing new to append (%d candidate records)", len(incoming))
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8") as handle:
        for rec in to_write:
            handle.write(json.dumps(json_safe(rec), default=str) + "\n")

    logger.info("Ledger: appended %d record(s) to %s", len(to_write), target)
    return len(to_write)


def rewrite_ledger(
    records: Iterable[dict[str, Any]],
    path: Path | str | None = None,
) -> int:
    """Atomically replace the ledger (used by the scorer to fill outcomes)."""
    target = Path(path) if path else LEDGER_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    tmp = target.with_suffix(target.suffix + ".tmp")
    written = 0
    with open(tmp, "w", encoding="utf-8") as handle:
        for rec in records or []:
            handle.write(json.dumps(json_safe(rec), default=str) + "\n")
            written += 1
        handle.flush()
        # fsync before replace, so a power loss cannot leave a truncated ledger.
        os.fsync(handle.fileno())

    os.replace(tmp, target)
    return written


# Fields the scorer fills in later. Created as None so every record has the same
# shape and downstream code never needs a KeyError guard.
_SCORE_FIELDS = (
    "n_real_obs",
    "n_real_obs_method",
    "realised",
    "error",
    "abs_pct_error",
    "in_bounds",
    "direction_correct",
    "matched_date",
    "scored_at",
    "score_attempts",
    "last_attempt",
)


def build_records(
    *,
    run_id: str,
    market_id: str = "",
    company: str = "",
    as_of: str = "",
    predictions: dict[str, Any] | None = None,
    model_used: dict[str, str] | None = None,
    cache: pd.DataFrame | None = None,
    n_rows: int = 0,
) -> list[dict[str, Any]]:
    """Flatten ``{variable: {horizon: HorizonPrediction|dict}}`` into records.

    ``HorizonPrediction`` objects and plain dicts are both accepted, so the
    caller does not need to know which it has.
    """
    rows = int(n_rows or (len(cache) if cache is not None else 0))
    created = _utcnow()
    out: list[dict[str, Any]] = []

    for variable, horizons in (predictions or {}).items():
        if not isinstance(horizons, dict):
            continue
        for horizon, pred in horizons.items():
            if isinstance(pred, dict):
                point = _finite(pred.get("point_forecast", pred.get("point")))
                lower = _finite(pred.get("lower_ci", pred.get("lower_bound")))
                upper = _finite(pred.get("upper_ci", pred.get("upper_bound")))
                source = str(pred.get("interval_source", "") or "")
            else:
                point = _finite(getattr(pred, "point_forecast", None))
                lower = _finite(getattr(pred, "lower_ci", None))
                upper = _finite(getattr(pred, "upper_ci", None))
                source = str(getattr(pred, "interval_source", "") or "")

            # A record with no usable point forecast cannot be scored later.
            if point is None:
                continue

            n_real, method = estimate_n_real_obs(cache, variable)
            hlabel = str(horizon)

            rec: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "record_id": uuid.uuid4().hex,
                "run_id": str(run_id),
                "created_at": created,
                "market_id": str(market_id),
                "company": str(company),
                "as_of": str(as_of),
                "target_date": derive_target_date(as_of, hlabel),
                "variable": str(variable),
                "horizon": hlabel,
                "horizon_days": _HORIZON_DAYS.get(hlabel),
                "point": point,
                "lower": lower,
                "upper": upper,
                "interval_source": source,
                "model_used": str((model_used or {}).get(variable, "") or ""),
                "n_rows": rows,
                "n_real_obs": _effective_n(n_real, rows),
                "n_real_obs_method": method,
            }
            for field in _SCORE_FIELDS:
                rec.setdefault(field, None)
            rec["score_attempts"] = 0
            out.append(rec)

    return out


# ---------------------------------------------------------------------------
# Metrics -- measurement only, no gates
# ---------------------------------------------------------------------------


def mae(pred: Iterable[Any], actual: Iterable[Any]) -> float:
    """Mean absolute error.  ``nan`` when no usable pairs exist."""
    pairs: list[float] = []
    # strict=True: a length mismatch between predictions and actuals is a
    # caller bug. Silently truncating to the shorter side would report an MAE
    # over a subset while looking like a full comparison.
    for p, a in zip(pred, actual, strict=True):
        pf = _finite(p)
        af = _finite(a)
        if pf is None or af is None:
            continue
        pairs.append(abs(pf - af))
    if not pairs:
        return float("nan")
    return sum(pairs) / len(pairs)


def empirical_coverage(scored: Iterable[dict[str, Any]]) -> tuple[float, int]:
    """Fraction of realised values inside ``[lower, upper]``.

    Bands with a non-finite bound are excluded, and the usable count is
    returned alongside so a caller never reports coverage from an empty set.
    """
    usable = 0
    inside = 0
    for rec in scored or []:
        realised = _finite(rec.get("realised"))
        lo = _finite(rec.get("lower"))
        hi = _finite(rec.get("upper"))
        if realised is None or lo is None or hi is None:
            continue
        usable += 1
        if lo <= realised <= hi:
            inside += 1
    if usable == 0:
        return (float("nan"), 0)
    return (inside / usable, usable)


def mean_interval_width(scored: Iterable[dict[str, Any]]) -> tuple[float, int]:
    """MAPIE "Regression Mean Width Score": average interval width.

    Reported next to coverage because either alone is trivially gameable --
    infinitely wide intervals always cover, and a point interval is perfectly
    sharp. The pair is what detects an interval that stopped encoding
    uncertainty.
    """
    usable = 0
    total = 0.0
    for rec in scored or []:
        lo = _finite(rec.get("lower"))
        hi = _finite(rec.get("upper"))
        if lo is None or hi is None or hi < lo:
            continue
        usable += 1
        total += hi - lo
    if usable == 0:
        return (float("nan"), 0)
    return (total / usable, usable)


def winkler_interval_score(
    scored: Iterable[dict[str, Any]],
    alpha: float = 0.10,
) -> tuple[float, int]:
    """MAPIE "Mean Winkler Interval Score": width + non-coverage penalty.

    Proper scoring rule for intervals (Winkler 1972). Penalises a miss by
    ``2/alpha`` times the distance outside the band, so narrowing an interval
    to look sharp is immediately punished when it fails to cover.
    """
    if not 0.0 < alpha < 1.0:
        return (float("nan"), 0)
    usable = 0
    total = 0.0
    for rec in scored or []:
        realised = _finite(rec.get("realised"))
        lo = _finite(rec.get("lower"))
        hi = _finite(rec.get("upper"))
        if realised is None or lo is None or hi is None or hi < lo:
            continue
        penalty = 0.0
        if realised < lo:
            penalty = (2.0 / alpha) * (lo - realised)
        elif realised > hi:
            penalty = (2.0 / alpha) * (realised - hi)
        total += (hi - lo) + penalty
        usable += 1
    if usable == 0:
        return (float("nan"), 0)
    return (total / usable, usable)


def _ordered_horizons(mapping: dict[str, Any]) -> list[tuple[str, Any]]:
    """Horizon items in trading-day order; unknown labels last, alphabetical."""
    known = ["1d", "5d", "21d", "63d", "252d"]
    ordered = [(h, mapping[h]) for h in known if h in mapping]
    ordered += sorted((k, v) for k, v in mapping.items() if k not in known)
    return ordered


def coverage_vs_nominal_gap(
    coverage: float,
    nominal: float = 0.90,
) -> float:
    """Absolute distance between measured coverage and its nominal target.

    ``coverage`` and mean width must be read together, so neither is a verdict
    on its own; this is the single number for coverage alone, and it is what the
    Accuracy page sorts on. Returns ``nan`` when coverage was never measured --
    0 would read as "perfectly calibrated", which is the opposite of the truth.
    """
    lo, hi = _finite(coverage), _finite(nominal)
    if lo is None or hi is None:
        return float("nan")
    return abs(lo - hi)


def coverage_width_criterion(
    coverage: float,
    mean_width: float,
    target: float = 0.90,
    eta: float = 50.0,
    width_scale: float | None = None,
) -> float:
    """Coverage Width-Based Criterion: one number to compare runs.

    Rewards narrow intervals but penalises any deviation from the target
    coverage exponentially, so a band that stopped encoding uncertainty (high
    width, wrong coverage) scores near zero.

    MAPIE's textbook form is ``(1 - mean_width) * exp(-eta * (cov - target)^2)``,
    which assumes ``mean_width`` is already normalised to ``[0, 1]``. Our widths
    are in the variable's own units, so that form goes negative and stops being
    comparable. Two changes make it well behaved on raw widths:

    * bound the width term to ``[0, 1]`` by dividing by *width_scale* when given,
      otherwise using a smooth saturating transform;
    * guarantee a non-negative result, so 0 always means "worst".

    Returns a value in ``[0, 1]``: 1 = narrow *and* exactly on-target coverage.
    """
    if math.isnan(coverage) or math.isnan(mean_width):
        return float("nan")

    if width_scale is not None and width_scale > 0:
        normalised_width = min(max(mean_width / width_scale, 0.0), 1.0)
    else:
        # Saturating map: 0 width -> 1, larger widths -> 0, always in [0, 1].
        normalised_width = 1.0 / (1.0 + max(mean_width, 0.0))

    sharpness = 1.0 - normalised_width
    return max(0.0, sharpness * math.exp(-eta * (coverage - target) ** 2))


def size_stratified_coverage(
    scored: Iterable[dict[str, Any]],
    n_buckets: int = 3,
) -> dict[str, float]:
    """MAPIE "Size-Stratified Coverage": coverage within width strata.

    Marginal coverage can look correct while being badly wrong for narrow
    (easy) or wide (hard) predictions. Splitting by interval width exposes
    that. Returned as ``{bucket_label: coverage}``.
    """
    rows = [
        r
        for r in (scored or [])
        if _finite(r.get("realised")) is not None
        and _finite(r.get("lower")) is not None
        and _finite(r.get("upper")) is not None
    ]
    if not rows:
        return {}

    entries = [
        (
            _finite(r["upper"]) - _finite(r["lower"]),
            float(r["realised"]),
            _finite(r["lower"]),
            _finite(r["upper"]),
        )
        for r in rows
    ]
    widths = sorted(e[0] for e in entries)
    bounds = [widths[int(len(widths) * i / n_buckets)] for i in range(1, n_buckets)]

    totals: dict[str, list[int]] = {}
    for width, realised, lo, hi in entries:
        idx = sum(1 for b in bounds if width >= b)
        label = f"width_q{idx + 1}"
        bucket = totals.setdefault(label, [0, 0])
        bucket[0] += 1
        bucket[1] += 1 if lo <= realised <= hi else 0

    return {label: hits / n for label, (n, hits) in totals.items() if n}


def directional_hit_rate(scored: Iterable[dict[str, Any]]) -> tuple[float, int]:
    """Fraction of predictions whose sign matched the realised change.

    Uses ``direction_correct`` when the scorer filled it; otherwise falls back
    to the recorded ``point`` versus the latest observed level, which is only
    meaningful for price-like variables.
    """
    usable = 0
    hits = 0
    for rec in scored or []:
        flag = rec.get("direction_correct")
        if flag is None:
            continue
        usable += 1
        if bool(flag):
            hits += 1
    if usable == 0:
        return (float("nan"), 0)
    return (hits / usable, usable)


def _bucket(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Metrics for one stratum of scored records."""
    coverage, coverage_n = empirical_coverage(rows)
    hit_rate, hit_n = directional_hit_rate(rows)
    mean_width, width_n = mean_interval_width(rows)
    winkler, winkler_n = winkler_interval_score(rows)
    return {
        "n_scored": len(rows),
        "mae": mae(
            [r.get("point") for r in rows],
            [r.get("realised") for r in rows],
        ),
        "coverage": coverage,
        "coverage_n": coverage_n,
        "hit_rate": hit_rate,
        "hit_rate_n": hit_n,
        # Interval-quality metrics. Coverage and width must be read together:
        # wide intervals always cover, narrow ones are always sharp.
        "mean_width": mean_width,
        "mean_width_n": width_n,
        "winkler_score": winkler,
        "winkler_score_n": winkler_n,
        "coverage_width_criterion": coverage_width_criterion(coverage, mean_width),
    }


def prediction_autocorrelation(
    scored: Iterable[dict[str, Any]],
    *,
    lag: int = 1,
) -> dict[str, Any]:
    """Autocorrelation of our own forecasts, per variable.

    Borrowed in idea from Qlib's ``contrib/eva/alpha.py::pred_autocorr``, which
    correlates each prediction with the previous one. Their motivation is a
    cross-section of instruments; ours is a single company over time, so the
    correlation is taken along the time axis for each variable.

    Why this is worth measuring: a forecast that barely changes day to day is
    not necessarily wrong -- a slow-moving fundamental should be persistent --
    but at a **short** horizon a near-1.0 autocorrelation means the model has
    stopped reacting to new data and is echoing its previous output. That failure
    is invisible to MAE, coverage and hit-rate: an echoing model scores exactly
    as well as a lazy-but-honest one until the market moves.

    We already check autocorrelation of the *input* returns
    (``model_diagnostics``, ``prediction_aggregator``); this is the first check
    of our own *output*.

    Returns ``{variable: {lag, ac, n, constant}}``.

    Two caveats, measured rather than assumed, because a naive reading of ``ac``
    would get both wrong:

    * **A constant forecast is the most stale signal there is, and its
      autocorrelation is undefined.** ``autocorr`` on a flat series returns
      ``nan``, so a caller testing ``ac > 0.95`` would miss the worst case.
      ``constant=True`` is therefore reported alongside, and it is the flag to
      check first.
    * **A deterministic trend also gives ``ac == 1.0``.** A perfect linear ramp
      correlates with itself at every lag, so a high ``ac`` is evidence of
      *low variation*, not proof of staleness. The two are distinguished by
      looking at whether the series moves at all (the ``constant`` flag and
      ``n_distinct``), not by the correlation alone.

    ``nan`` is never 0: 0 would read as "definitely not stale".
    """
    rows = [r for r in (scored or []) if isinstance(r, dict)]
    # One observation per (variable, as_of): several horizons for the same day
    # would otherwise be stacked as if they were sequential days.
    by_var: dict[str, dict[str, float]] = {}
    for r in rows:
        var = str(r.get("variable", ""))
        as_of = str(r.get("as_of", ""))
        point = _finite(r.get("point"))
        if not var or not as_of or point is None:
            continue
        by_var.setdefault(var, {})[as_of] = point

    out: dict[str, Any] = {}
    for var, series in by_var.items():
        s = pd.Series(series).sort_index()
        n_distinct = int(s.nunique())
        base = {
            "lag": lag,
            "n": int(s.size),
            "n_distinct": n_distinct,
            "constant": n_distinct <= 1,
        }
        if s.size < 3:
            out[var] = {**base, "ac": float("nan")}
            continue
        if n_distinct < 2:
            # Constant: undefined correlation. `constant=True` carries the
            # signal that the correlation cannot.
            out[var] = {**base, "ac": float("nan")}
            continue
        try:
            ac = float(s.autocorr(lag=lag))
        except Exception:
            ac = float("nan")
        out[var] = {**base, "ac": ac}
    return out


def prediction_turnover(
    scored: Iterable[dict[str, Any]],
    *,
    lag: int = 1,
) -> dict[str, Any]:
    """How much our forecasts churn between consecutive observations, per variable.

    Borrowed from Qlib's ``contrib/report/analysis_model/analysis_model_performance.py:241``
    ``_pred_turnover(pred_label, N=5, lag=1)``, whose algorithm is exactly

        turnover_t = 1 - |Top_N(t) ∩ Top_N(t-lag)| / N

    where ``Top_N(t)`` is the set of the N highest-scored instruments at time ``t``.
    0.0 means the recommendation did not change; 1.0 means it changed completely.
    Qlib reports it beside IC and autocorrelation because a model can have a good IC
    and still be unusable if it reshuffles its whole ranking every period -- turnover
    is what a cost-aware backtest pays.

    **Adapted, not copied, and the difference is stated rather than hidden.** Qlib's
    frame is a cross-section: a MultiIndex ``(datetime, instrument)`` with a ``score``
    column, so ``Top_N`` is a set of *instruments on one day*. ``prediction_ledger``
    is one company over time, a flat list of per-record rows already carrying
    ``horizon``, and has no instrument axis to rank. So:

    * ``relative_change`` -- the primary number for a single series: the median
      ``|x_t - x_(t-lag)| / (|x_(t-lag)| + eps)`` across consecutive observations,
      per variable. This is the honest single-series analogue of churn.
    * ``set_turnover`` -- Qlib's exact ``1 - overlap/N`` formula, applied to the
      **horizon set** at each ``as_of``: which horizons survived into the top-N by
      magnitude. This keeps the donor formula present and testable instead of
      silently dropped, and the question is real ("how often does the horizon ranking
      reshuffle"). A single-element set would make the ratio 0 or 1 by construction,
      which is why it is NOT presented as the per-variable turnover.

    Returns ``{variable: {...}}`` with ``nan`` -- never 0 -- where the number cannot
    be measured, matching the module's stated convention. Note the asymmetry with
    :func:`prediction_autocorrelation` and why it is correct: a *constant* forecast
    has undefined autocorrelation (``nan``) but a **turnover of exactly 0.0**, because
    "it did not change" is a measured fact. ``constant`` is still reported so the two
    situations stay distinguishable.

    ``eps`` guards the division by zero when a previous forecast was exactly 0, and
    ``p95`` is reported beside the median so one exploding ratio cannot masquerade as
    a typical one.
    """
    rows = [r for r in (scored or []) if isinstance(r, dict)]
    eps = 1e-12

    # One observation per (variable, as_of, horizon). Several rows can share an
    # as_of for different horizons; treating those as sequential would invent churn.
    by_var: dict[str, dict[str, dict[str, float]]] = {}
    for r in rows:
        var = str(r.get("variable", ""))
        as_of = str(r.get("as_of", ""))
        horizon = str(r.get("horizon", "")) or "unknown"
        point = _finite(r.get("point"))
        if not var or not as_of or point is None:
            continue
        by_var.setdefault(var, {}).setdefault(as_of, {})[horizon] = point

    out: dict[str, Any] = {}
    for var, by_date in by_var.items():
        dates = sorted(by_date)
        # --- relative_change: the single-series churn measure ---------------
        # For each horizon with enough dates, compare consecutive point forecasts.
        rel_by_horizon: dict[str, list[float]] = {}
        for d in dates:
            for h, v in by_date[d].items():
                rel_by_horizon.setdefault(h, []).append(v)
        rel_ratios: list[float] = []
        for values in rel_by_horizon.values():
            if len(values) > lag:
                s = pd.Series(values)
                prev = s.shift(lag)
                denom = prev.abs() + eps
                ratios = ((s - prev).abs() / denom).replace([np.inf, -np.inf], np.nan).dropna()
                rel_ratios.extend(float(x) for x in ratios)
        n_distinct = len({v for d in dates for v in by_date[d].values()})
        base = {
            "lag": lag,
            "n_dates": len(dates),
            "n_distinct": n_distinct,
            "constant": n_distinct <= 1,
            "method": "single-series relative change per horizon",
        }
        if len(dates) <= lag or not rel_ratios:
            out[var] = {
                **base,
                "relative_change": float("nan"),
                "relative_change_p95": float("nan"),
                "set_turnover": float("nan"),
                "set_turnover_n": 0,
            }
            continue
        rel = np.asarray(rel_ratios, dtype=float)
        entry: dict[str, Any] = {
            **base,
            "relative_change": float(np.median(rel)),
            # Median is robust to a single explosion; p95 shows the tail so a
            # pathological ratio cannot hide behind the median.
            "relative_change_p95": float(np.percentile(rel, 95)),
        }

        # --- set_turnover: Qlib's exact 1 - overlap/N formula ----------------
        # Applied to the horizon set at each as_of, ranked by forecast magnitude.
        tops: list[set[str]] = []
        n_groups_total = 0
        for d in dates:
            hz = by_date[d]
            if len(hz) < 2:
                continue
            k = max(1, len(hz) // 5)  # Qlib's len(x)//N with N=5
            ranked = sorted(hz.items(), key=lambda kv: abs(kv[1]), reverse=True)
            tops.append({name for name, _ in ranked[:k]})
            n_groups_total = len(hz)
        if len(tops) > lag:
            overlaps: list[float] = []
            for i in range(lag, len(tops)):
                cur, prev = tops[i], tops[i - lag]
                denom_k = max(len(cur), 1)
                overlaps.append(1.0 - len(cur & prev) / denom_k)
            entry["set_turnover"] = float(np.median(overlaps))
            entry["set_turnover_n"] = len(overlaps)
        else:
            entry["set_turnover"] = float("nan")
            entry["set_turnover_n"] = 0
        entry["n_groups"] = n_groups_total
        out[var] = entry
    return out


def information_coefficient_stability(
    scored: Iterable[dict[str, Any]],
    *,
    min_obs: int = 5,
) -> dict[str, Any]:
    """IC and its stability (ICIR) for the scored ledger, per horizon.

    Qlib's ``SigAnaRecord`` reports ``IC`` and ``ICIR = IC.mean() / IC.std()``
    together and that pairing is the point: an IC of 0.05 that is stable every
    period is a usable signal, while the same mean IC that swings between +0.4
    and -0.3 is noise that happens to average out. We already compute ICIR in
    ``analysis/signal_ic.py`` for the *feature* layer; the ledger -- which holds
    what our *models* actually predicted and what happened -- did not.

    Sign convention: this is a time-series IC (per date, forecast vs realised),
    not a cross-sectional one. ``cross_sectional_ic`` above answers "did it rank
    instruments on one day"; this answers "was the forecast right repeatedly".

    Returns ``{horizon: {ic_mean, ic_std, icir, n_periods}}``. ``nan`` -- never 0
    -- when there are too few periods or no dispersion, because 0 would read as
    "measured and uncorrelated".
    """
    rows = [r for r in (scored or []) if isinstance(r, dict)]
    by_horizon: dict[str, dict[str, list[float]]] = {}
    for r in rows:
        point = _finite(r.get("point"))
        realised = _finite(r.get("realised"))
        if point is None or realised is None:
            continue
        horizon = str(r.get("horizon", "")) or "unknown"
        # Group by date so each period contributes one (forecast, realised)
        # pair; several variables on one day are different bets, not extra
        # periods, and stacking them would inflate n and shrink the std.
        by_horizon.setdefault(horizon, {}).setdefault(
            str(r.get("as_of", "") or r.get("target_date", "")), []
        ).append((point, realised))

    out: dict[str, Any] = {}
    for horizon, by_date in by_horizon.items():
        per_period: list[float] = []
        for _date, pairs in sorted(by_date.items()):
            if len(pairs) < 2:
                continue
            pts = pd.Series([p for p, _ in pairs])
            rls = pd.Series([x for _, x in pairs])
            # Pearson IC, guarded for zero variance on either side.
            if pts.nunique() < 2 or rls.nunique() < 2:
                continue
            ic = float(pts.corr(rls))
            if math.isfinite(ic):
                per_period.append(ic)

        n = len(per_period)
        if n < min_obs:
            out[horizon] = {
                "ic_mean": float("nan"),
                "ic_std": float("nan"),
                "icir": float("nan"),
                "n_periods": n,
            }
            continue
        series = pd.Series(per_period)
        mean = float(series.mean())
        std = float(series.std())
        out[horizon] = {
            "ic_mean": mean,
            "ic_std": std,
            # Undefined when there is no dispersion -- reported as nan, not as a
            # huge ratio, which is what division by a near-zero std would give.
            "icir": float(mean / std) if std > 1e-12 else float("nan"),
            "n_periods": n,
        }
    return out


def cross_sectional_ic(
    scored: Iterable[dict[str, Any]],
    *,
    horizon: str | None = None,
    min_instruments: int = 5,
    n_buckets: int = 5,
) -> dict[str, Any]:
    """Rank IC and quantile spread across instruments in one cross-section.

    The existing ``signal_ic`` measures time-series IC: within one company, does
    a signal correlate with that company's own later return. This answers a
    different question -- *across companies on the same date*, does the point
    forecast rank them in the right order? A signal can look useful in
    time-series and carry no cross-sectional information at all, which is the
    failure mode that matters when comparing peers.

    Records are grouped by ``target_date`` so each group is a genuine
    cross-section (every instrument scored against the same realised date).

    Parameters
    ----------
    horizon:
        Restrict to one horizon label (e.g. ``"5d"``). Different horizons have
        different target dates, so mixing them splits the cross-section.
    min_instruments:
        A cross-section below this size is skipped; a rank correlation over
        three names is noise.
    n_buckets:
        Quantile buckets for the spread. The returned spread is
        ``mean(top bucket) - mean(bottom bucket)`` on realised returns.

    Returns
    -------
    dict with:
        ``n_cross_sections``, ``mean_rank_ic``, ``median_rank_ic``,
        ``rank_ic_by_date`` (date -> ic), ``quantile_spreads``
        (bucket -> mean realised), ``long_short`` / ``long_average`` (Qlib's
        ``_group_return`` spreads: top bucket minus bottom / minus the cross-sectional
        mean), ``monotonic`` (buckets rise with rank), and ``horizon`` /
        ``n_instruments_total``.

        Both spreads are ``nan`` -- never 0 -- when fewer than two buckets exist or a bucket
        mean is unavailable, because "0" would read as "measured and flat". Note the sign
        convention: our buckets are ``q1`` lowest .. ``qN`` highest, so ``long_short`` is
        ``qN - q1``; Qlib sorts descending and writes ``Group1 - GroupN``. The two are the
        same quantity with opposite label order.
    """
    rows = [
        r
        for r in (scored or [])
        if isinstance(r, dict)
        and _finite(r.get("point")) is not None
        and _finite(r.get("realised")) is not None
        and r.get("target_date")
        and (horizon is None or str(r.get("horizon")) == horizon)
    ]
    empty: dict[str, Any] = {
        "n_cross_sections": 0,
        "mean_rank_ic": float("nan"),
        "median_rank_ic": float("nan"),
        "rank_ic_by_date": {},
        "quantile_spreads": {},
        "long_short": float("nan"),
        "long_average": float("nan"),
        "quantile_spreads_by_date": {},
        "long_short_by_date": {},
        "long_average_by_date": {},
        "monotonic": None,
        "horizon": horizon,
        "n_instruments_total": 0,
    }
    if not rows:
        return empty

    # One record per (date, company): a company with several variables would
    # otherwise be counted several times in the same cross-section.
    by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in rows:
        d = str(r["target_date"])
        key = f"{r.get('market_id', '')}:{r.get('company', '')}"
        by_date.setdefault(d, {})[key] = r

    rank_ics: dict[str, float] = {}
    bucket_values: dict[int, list[float]] = {}
    # Per-date bucket means. Qlib's `_group_return` builds a date x Group matrix and plots its
    # `cumsum()`; a cumulative chart needs one row per period, which the POOLED
    # `quantile_spreads` cannot provide (measured: the pooled dict has no date axis at all).
    # Keeping the per-date series here is what makes that chart and the spread histogram
    # possible. It also matches this module's existing `rank_ic_by_date`, which already keeps
    # a per-date series rather than only its mean.
    bucket_by_date: dict[str, dict[int, float]] = {}
    for d, instruments in sorted(by_date.items()):
        if len(instruments) < min_instruments:
            continue
        recs = list(instruments.values())
        points = pd.Series([float(r["point"]) for r in recs])
        realised = pd.Series([float(r["realised"]) for r in recs])
        # Rank IC = Spearman = Pearson on ranks. Guard zero variance, which
        # happens when every forecast is identical.
        if points.nunique() < 2 or realised.nunique() < 2:
            continue
        ic = float(points.rank().corr(realised.rank()))
        if math.isnan(ic):
            continue
        rank_ics[d] = ic

        # Quantile spread over realised returns.
        try:
            buckets = pd.qcut(points.rank(method="first"), n_buckets, labels=False)
            _per_date: dict[int, list[float]] = {}
            for b, v in zip(buckets, realised, strict=True):
                bucket_values.setdefault(int(b), []).append(float(v))
                _per_date.setdefault(int(b), []).append(float(v))
            # Inside the same try: a date whose qcut raises contributes NOTHING, rather than a
            # partial bucket set that would distort a later cumulative sum.
            bucket_by_date[d] = {b: sum(vs) / len(vs) for b, vs in _per_date.items()}
        except ValueError:
            # INTENTIONAL: a date with too few distinct values to qcut contributes nothing rather than
            # a partial bucket set that would distort a later cumulative sum.
            pass  # too few distinct values to cut

    if not rank_ics:
        return {**empty, "n_instruments_total": sum(len(v) for v in by_date.values())}

    ics = list(rank_ics.values())
    spreads = {
        f"q{b + 1}": (sum(v) / len(v) if v else float("nan"))
        for b, v in sorted(bucket_values.items())
    }
    ordered = [spreads[k] for k in sorted(spreads)]
    monotonic = None
    if len(ordered) >= 2 and not any(math.isnan(x) for x in ordered):
        monotonic = all(ordered[i] <= ordered[i + 1] for i in range(len(ordered) - 1))

    # --- Qlib's two group spreads (`_group_return`, analysis_model_performance.py:22) ---
    #
    # Qlib forms `long-short = Group1 - GroupN` and `long-average = Group1 - mean(label)`,
    # where Group1 is the TOP score bucket. Our buckets are labelled q1 (lowest) .. qN
    # (highest) because they are built from `sorted(bucket_values.items())`, so the sign
    # convention FLIPS relative to Qlib: top-minus-bottom is `qN - q1` here.
    #
    # Getting that backwards would invert every reported spread while still looking
    # plausible, so the sign is asserted in tests/test_group_returns.py rather than left to
    # the reader.
    #
    # `long_average` subtracts the mean over the same cross-sections the buckets came from,
    # and it must be the mean REALISED outcome (not the mean forecast) -- mixing the two
    # would compare a spread of outcomes against a level of forecasts.
    long_short = float("nan")
    long_average = float("nan")
    if len(ordered) >= 2 and not any(math.isnan(x) for x in ordered):
        _bottom = ordered[0]
        _top = ordered[-1]
        long_short = _top - _bottom
        _all_vals = [v for vals in bucket_values.values() for v in vals]
        if _all_vals:
            long_average = _top - (sum(_all_vals) / len(_all_vals))

    # Per-date spreads, from Qlib's two formulas applied per date (`_group_return`). These are
    # the SAMPLE a distribution chart needs; the scalars above are its mean.
    _by_date_named: dict[str, dict[str, float]] = {}
    _ls_by_date: dict[str, float] = {}
    _la_by_date: dict[str, float] = {}
    # Hoisted out of the loop: `all_vals` is the pooled sample, so recomputing it per date
    # would be O(dates x rows) for a value that never changes.
    _all_vals = [v for vals in bucket_values.values() for v in vals]
    _all_mean = (sum(_all_vals) / len(_all_vals)) if _all_vals else None
    for d, bk in bucket_by_date.items():
        if len(bk) < 2:
            continue
        keys = sorted(bk)
        top, bottom = bk[keys[-1]], bk[keys[0]]
        _by_date_named[d] = {f"q{k + 1}": round(bk[k], 6) for k in keys}
        _ls_by_date[d] = round(top - bottom, 6)
        if _all_mean is not None:
            _la_by_date[d] = round(top - _all_mean, 6)

    return {
        "n_cross_sections": len(rank_ics),
        "mean_rank_ic": sum(ics) / len(ics),
        "median_rank_ic": sorted(ics)[len(ics) // 2],
        "rank_ic_by_date": {d: round(v, 4) for d, v in rank_ics.items()},
        "quantile_spreads": {k: round(v, 4) for k, v in spreads.items()},
        "long_short": round(long_short, 6) if not math.isnan(long_short) else float("nan"),
        "long_average": round(long_average, 6) if not math.isnan(long_average) else float("nan"),
        "monotonic": monotonic,
        "quantile_spreads_by_date": _by_date_named,
        "long_short_by_date": _ls_by_date,
        "long_average_by_date": _la_by_date,
        "horizon": horizon,
        "n_instruments_total": sum(len(v) for v in by_date.values()),
    }


def summarise(scored: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Build the full metrics report, stratified by horizon/model/n_real_obs."""
    rows = [r for r in (scored or []) if isinstance(r, dict)]
    report: dict[str, Any] = {
        "generated_at": _utcnow(),
        "n_scored": len(rows),
        "note": "Measurement only -- no gates. Small samples report nan, never 0.",
        "overall": _bucket(rows),
    }

    by_horizon: dict[str, list[dict[str, Any]]] = {}
    by_model: dict[str, list[dict[str, Any]]] = {}
    by_nreal: dict[str, list[dict[str, Any]]] = {}

    for rec in rows:
        horizon = str(rec.get("horizon", "unknown"))
        model = str(rec.get("model_used") or "unknown")
        by_horizon.setdefault(horizon, []).append(rec)
        by_model.setdefault(model, []).append(rec)

        # Bucket by real sample size: this is what exposes the interpolation
        # illusion (a 504-row series backed by 8 filings belongs with the tiny
        # samples, not the large ones).
        n_real = rec.get("n_real_obs")
        try:
            n_real_i = int(n_real) if n_real is not None else -1
        except (TypeError, ValueError):
            n_real_i = -1
        if n_real_i < 0:
            label = "unknown"
        elif n_real_i < 20:
            label = "0-19 (too small for model metrics)"
        elif n_real_i < 100:
            label = "20-99"
        else:
            label = "100+"
        by_nreal.setdefault(label, []).append(rec)

    report["by_horizon"] = {k: _bucket(v) for k, v in sorted(by_horizon.items())}
    report["by_model_used"] = {k: _bucket(v) for k, v in sorted(by_model.items())}
    report["by_n_real_obs"] = {k: _bucket(v) for k, v in sorted(by_nreal.items())}
    # Conditional coverage: marginal coverage can look correct while being
    # badly wrong for narrow (easy) or wide (hard) predictions.
    report["size_stratified_coverage"] = size_stratified_coverage(rows)
    # Cross-sectional view: does the forecast rank instruments correctly on the
    # same date? Reported per horizon because each horizon has its own target
    # date, so a mixed set would not be a single cross-section.
    horizons_seen = sorted({str(r.get("horizon", "")) for r in rows} - {""})
    report["cross_sectional"] = {h: cross_sectional_ic(rows, horizon=h) for h in horizons_seen}
    # Are our own forecasts still reacting to new data? A near-1.0 lag-1
    # autocorrelation at a short horizon means the model is echoing its last
    # output. No other metric here can see that: an echoing model has the same
    # MAE and coverage as an honest one until the market moves.
    report["prediction_autocorrelation"] = prediction_autocorrelation(rows)
    # IC and its stability together (Qlib's SigAnaRecord pairing). A mean IC
    # alone cannot distinguish a steady edge from noise that happens to average
    # out; the ratio is what does.
    report["information_coefficient"] = information_coefficient_stability(rows)
    # Forecast churn (Qlib's `_pred_turnover` idea). A model can have a fine IC and
    # still be unusable if it reshuffles its recommendation every period, because
    # turnover is what a cost-aware backtest pays. Deliberately NOT support-gated,
    # for the same reason as prediction_autocorrelation: it is a property of the
    # forecast sequence, not of sample support (see n-real-obs-gating-plan.md R3).
    report["prediction_turnover"] = prediction_turnover(rows)
    return report


def render_report_markdown(report: dict[str, Any]) -> str:
    """Human-readable view of :func:`summarise`."""

    def _fmt(value: Any, digits: int = 4) -> str:
        try:
            f = float(value)
        except (TypeError, ValueError):
            return "n/a"
        if math.isnan(f):
            return "n/a"
        return f"{f:.{digits}f}"

    def _table(title: str, buckets: dict[str, dict[str, Any]], label: str) -> list[str]:
        if not buckets:
            return []
        lines = [
            f"## {title}",
            "",
            f"| {label} | scored | MAE | coverage | mean width | Winkler | CWC | hit-rate |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for key, b in buckets.items():
            lines.append(
                f"| {key} | {b.get('n_scored', 0)} | {_fmt(b.get('mae'))} | "
                f"{_fmt(b.get('coverage'))} | {_fmt(b.get('mean_width'))} | "
                f"{_fmt(b.get('winkler_score'))} | "
                f"{_fmt(b.get('coverage_width_criterion'))} | "
                f"{_fmt(b.get('hit_rate'))} |"
            )
        lines.append("")
        return lines

    overall = report.get("overall") or {}
    lines = [
        "# Prediction accuracy — measurement only (no gates)",
        "",
        f"Scored predictions: **{report.get('n_scored', 0)}**",
        "",
        f"Overall MAE **{_fmt(overall.get('mae'))}**, "
        f"coverage **{_fmt(overall.get('coverage'))}**, "
        f"mean width **{_fmt(overall.get('mean_width'))}**, "
        f"hit-rate **{_fmt(overall.get('hit_rate'))}**.",
        "",
        "*Coverage and mean width must be read together: wide intervals always "
        "cover, and a band that stopped encoding uncertainty shows up as "
        "coverage far from 0.90 with a collapsed CWC.*",
        "",
    ]
    lines += _table("By horizon", report.get("by_horizon") or {}, "Horizon")

    # State the coverage deviation numerically. "coverage 0.87" requires the
    # reader to know the target is 0.90 and do the subtraction; the Accuracy page
    # plots this, so the text should agree with the picture.
    _bh = report.get("by_horizon") or {}
    _gaps = (
        [
            (h, _fmt(b.get("coverage")), coverage_vs_nominal_gap(b.get("coverage")))
            for h, b in _ordered_horizons(_bh)
        ]
        if _bh
        else []
    )
    _gaps = [(h, cov, g) for h, cov, g in _gaps if not math.isnan(g)]
    if _gaps:
        lines += [
            "### Coverage vs nominal (target 0.90)",
            "",
            "| horizon | measured | gap |",
            "|---|---|---|",
        ]
        lines += [f"| {h} | {cov} | {g:.3f} |" for h, cov, g in _gaps]
        lines.append("")

    lines += _table("By model", report.get("by_model_used") or {}, "Model")
    lines += _table(
        "By effective sample size (real filings behind the series)",
        report.get("by_n_real_obs") or {},
        "Real observations",
    )

    ssc = report.get("size_stratified_coverage") or {}
    if ssc:
        lines += ["## Coverage by interval width (conditional coverage)", ""]
        lines += ["| width stratum | coverage |", "|---|---|"]
        for k, v in ssc.items():
            lines.append(f"| {k} | {_fmt(v)} |")
        lines.append("")

    xs_all = report.get("cross_sectional") or {}
    xs_any = {h: v for h, v in xs_all.items() if v.get("n_cross_sections")}
    if xs_any:
        lines += [
            "## Cross-sectional ranking (does the forecast order peers correctly?)",
            "",
            "*Rank IC across instruments on the same target date. A signal can "
            "correlate with a company's own later return (time-series IC) and "
            "still carry no cross-sectional information.*",
            "",
            "| horizon | cross-sections | instruments | mean rank IC | median | monotonic |",
            "|---|---|---|---|---|---|",
        ]
        for h, v in sorted(xs_any.items()):
            lines.append(
                f"| {h} | {v['n_cross_sections']} | {v['n_instruments_total']} | "
                f"{_fmt(v['mean_rank_ic'])} | {_fmt(v['median_rank_ic'])} | "
                f"{v.get('monotonic')} |"
            )
        lines.append("")
        for h, v in sorted(xs_any.items()):
            spreads = v.get("quantile_spreads") or {}
            if spreads:
                lines.append(f"Mean realised return by forecast quintile ({h}):")
                lines.append("")
                lines += ["| " + " | ".join(spreads) + " |", "|" + "---|" * len(spreads)]
                lines.append("| " + " | ".join(_fmt(x) for x in spreads.values()) + " |")
                # Qlib's two group spreads (`_group_return`), so the headline number is in
                # the report rather than left for a reader to subtract mentally.
                lines.append("")
                lines.append(
                    f"Long-short (top quintile - bottom): **{_fmt(v.get('long_short'))}**  "
                    f"|  Long-average (top quintile - mean): **{_fmt(v.get('long_average'))}**"
                )
                lines.append("")
    return "\n".join(lines)
