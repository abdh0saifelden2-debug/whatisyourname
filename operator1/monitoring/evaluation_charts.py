"""Evaluation charts: is the forecast any good, not what does the company look like.

Split of responsibilities, stated once because it is the reason this module is
separate from the nine charts in ``operator1.report.report_generator``:

* ``report_generator`` answers *"what does this company look like"* -- price
  history, survival timeline, financial health, sentiment. Those charts read the
  company profile.
* This module answers *"is the prediction any good"* -- coverage against
  nominal, interval width, cross-sectional IC, quantile spread. These charts read
  the scored-prediction report produced by
  :func:`operator1.monitoring.prediction_ledger.summarise`.

Design follows Qlib's ``contrib/report`` arrangement, deliberately:

* every function is pure -- it takes the report dict and returns a
  ``plotly.graph_objects.Figure``, or ``None`` when the data is absent. Nothing
  here reads a file, renders, or writes.
* charts are addressed by name through :data:`CHART_FUNCTIONS`, so a caller asks
  for ``"coverage_vs_nominal"`` rather than importing a function. This mirrors
  ``GRAPH_FUNCTIONS`` in Qlib and ``MODEL_TESTS`` in
  :mod:`operator1.monitoring.model_tests`.
* the axis-gap helper :func:`rangebreaks` is a port of Qlib's
  ``guess_plotly_rangebreaks``, which removes weekend/holiday gaps from
  financial time axes.

Why that matters here more than usual: ``cache/prediction_metrics.json``
currently reports ``n_scored: 0``. Every chart in this module can therefore be
called with a report that has no usable data, and every one is required to
return ``None`` rather than raise. The empty case is the *current* case, not an
edge case, and ``tests/test_evaluation_charts.py`` pins it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import plotly.graph_objects as go

__all__ = [
    "CHART_FUNCTIONS",
    "DEFAULT_CHARTS",
    "build_charts",
    "coverage_history",
    "coverage_vs_nominal",
    "coverage_width_scatter",
    "cwc_series",
    "hit_rate_series",
    "quantile_spread",
    "rangebreaks",
    "rank_ic_series",
    "size_stratified_coverage_chart",
    "width_by_horizon",
    "winkler_series",
]

# Nominal coverage the intervals are supposed to achieve. 90% is the level the
# pipeline targets (Z_SCORE_90 = 1.645 in prediction_aggregator), so it is the
# reference line every coverage chart is measured against.
NOMINAL_COVERAGE = 0.90

# Colour-blind-safe pair: one for "measured", one for "nominal".
_MEASURED = "#00b894"
_NOMINAL_REF = "#a29bfe"
_WARN = "#e17055"

# Horizon ordering, so charts read 1d -> 252d rather than alphabetically.
_HORIZON_ORDER = ["1d", "5d", "21d", "63d", "252d"]


def _finite(value: Any) -> float | None:
    """Return *value* as a finite float, or ``None``.

    The report deliberately stores ``nan`` for "not enough data" rather than 0.
    Every chart must treat ``nan`` as absent, or it would draw a confident zero
    bar for a metric that was never measured.
    """
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _bucket_field(buckets: dict[str, Any], horizon: Any, field: str) -> Any:
    """Read *field* from one horizon bucket, tolerating a malformed bucket.

    R503: every per-horizon chart did `(buckets.get(h) or {}).get(field)`. That
    guards a MISSING bucket but not a bucket that is not a dict: measured with
    `{"by_horizon": {"1d": "oops"}}`, SIX charts raised
    `AttributeError: 'str' object has no attribute 'get'` (coverage_vs_nominal,
    coverage_width_scatter, width_by_horizon, cwc_series, winkler_series,
    hit_rate_series). The report is read with `json.loads` off disk
    (`dashboard.py:2009`), so a hand-edited or older-format file is reachable.
    `build_charts` catches per-chart exceptions, so the page does not blank --
    but each affected chart silently disappears instead of being drawn. One
    guard here keeps the six call sites from drifting apart.
    """
    bucket = buckets.get(horizon)
    if not isinstance(bucket, dict):
        return None
    return bucket.get(field)


def _ordered_horizons(mapping: dict[str, Any]) -> list[str]:
    """Horizon labels from *mapping*, in trading-day order, unknown ones last."""
    present = [h for h in _HORIZON_ORDER if h in mapping]
    present += sorted(k for k in mapping if k not in _HORIZON_ORDER)
    return present


def _sorted_dict(mapping: dict[str, Any]) -> list[tuple[str, Any]]:
    """Size-stratum labels sorted by their numeric lower bound (not lexically).

    ``size_stratified_coverage`` keys look like ``"0-19 (too small...)"``. Sorted
    as strings, ``"100+"`` would come before ``"20-99"``.
    """

    def key(item: tuple[str, Any]) -> tuple[int, str]:
        label = str(item[0])
        head = label.split("-")[0].split("+")[0].strip()
        try:
            return (int(head), label)
        except ValueError:
            return (10**9, label)

    return sorted(mapping.items(), key=key)


def rangebreaks(index: Any) -> list[dict[str, Any]] | None:
    """Plotly ``rangebreaks`` that hide non-trading gaps in a date axis.

    Port of Qlib's ``guess_plotly_rangebreaks``. Without it a daily series drawn
    on a calendar axis shows a flat stretch every weekend and a wider one every
    holiday, which reads as "the forecast went quiet" when nothing happened.

    Returns ``None`` when the index is continuous or unusable, so callers can
    pass the result straight into ``xaxis``.
    """
    try:
        import pandas as pd

        idx = pd.DatetimeIndex(sorted(set(index)))
        if len(idx) < 3:
            return None
        gaps = idx[1:] - idx[:-1]
        min_gap = gaps.min()
        if min_gap <= pd.Timedelta(0):
            return None
        buckets: dict[Any, list[Any]] = {}
        for gap, start in zip(gaps, idx[:-1], strict=True):
            if gap > min_gap:
                buckets.setdefault(gap - min_gap, []).append(start + min_gap)
        breaks = [
            {"values": [d.isoformat() for d in dates], "dvalue": int(delta.total_seconds() * 1000)}
            for delta, dates in buckets.items()
        ]
        return breaks or None
    except Exception:
        # A malformed index must never blank the page; drawing the series with
        # visible gaps is strictly better than drawing nothing.
        return None


def _layout(title: str, **extra: Any) -> dict[str, Any]:
    base = {
        "title": {"text": title, "x": 0.02, "xanchor": "left"},
        "margin": {"l": 60, "r": 20, "t": 50, "b": 60},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"color": "#ccc"},
    }
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# Coverage / calibration family -- the charts that would have caught abs_cap
# ---------------------------------------------------------------------------


def coverage_vs_nominal(report: dict[str, Any]) -> go.Figure | None:
    """Measured coverage per horizon, with the nominal level drawn alongside.

    The single most diagnostic interval chart. A band that stopped encoding
    uncertainty shows up as coverage pinned far from nominal, or as identical
    coverage at every horizon -- which is exactly the ``abs_cap`` signature.
    """
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    horizons = _ordered_horizons(buckets)
    measured: list[float | None] = []
    counts: list[int] = []
    keep: list[str] = []
    for h in horizons:
        cov = _finite(_bucket_field(buckets, h, "coverage"))
        if cov is None:
            continue
        measured.append(cov)
        counts.append(int(_bucket_field(buckets, h, "coverage_n") or 0))
        keep.append(h)
    if not measured:
        return None

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=keep,
            y=measured,
            name="measured",
            marker_color=_MEASURED,
            text=[f"n={c}" for c in counts],
            textposition="outside",
            hovertemplate="%{x}<br>coverage %{y:.3f}<br>%{text}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=keep,
            y=[NOMINAL_COVERAGE] * len(keep),
            name=f"nominal {NOMINAL_COVERAGE:.0%}",
            mode="lines+markers",
            line={"color": _NOMINAL_REF, "dash": "dash"},
            hovertemplate="nominal %{y:.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        _layout(
            "Interval coverage vs nominal",
            yaxis={"title": "coverage", "range": [0, 1.05]},
            barmode="group",
            legend={"orientation": "h", "y": -0.2},
        )
    )
    return fig


def width_by_horizon(report: dict[str, Any]) -> go.Figure | None:
    """Mean interval width per horizon.

    Must be read with :func:`coverage_vs_nominal`: wide intervals always cover,
    so coverage alone cannot distinguish "well calibrated" from "uselessly wide".
    """
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    keep, widths = [], []
    for h in _ordered_horizons(buckets):
        w = _finite(_bucket_field(buckets, h, "mean_width"))
        if w is not None:
            keep.append(h)
            widths.append(w)
    if not widths:
        return None
    fig = go.Figure(
        go.Bar(
            x=keep,
            y=widths,
            marker_color=_MEASURED,
            hovertemplate="%{x}<br>width %{y:.4f}<extra></extra>",
        )
    )
    fig.update_layout(_layout("Mean interval width", yaxis={"title": "width"}))
    return fig


def coverage_width_scatter(report: dict[str, Any]) -> go.Figure | None:
    """Coverage against mean width, one point per horizon.

    This is the calibration plane. A well-behaved interval family walks along
    the top as width grows; the ``abs_cap`` failure mode is a *vertical* stack --
    several horizons at the same coverage with different widths, because the cap
    erased the width differences. Points are labelled by horizon so a stack is
    visible at a glance.
    """
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    xs, ys, labels = [], [], []
    for h in _ordered_horizons(buckets):
        cov = _finite(_bucket_field(buckets, h, "coverage"))
        wid = _finite(_bucket_field(buckets, h, "mean_width"))
        if cov is None or wid is None:
            continue
        xs.append(wid)
        ys.append(cov)
        labels.append(h)
    if not xs:
        return None
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="markers+text",
            text=labels,
            textposition="top center",
            marker={"size": 12, "color": _MEASURED},
            hovertemplate="%{text}<br>width %{x:.4f}<br>coverage %{y:.3f}<extra></extra>",
        )
    )
    fig.add_hline(y=NOMINAL_COVERAGE, line={"color": _NOMINAL_REF, "dash": "dash"})
    fig.update_layout(
        _layout(
            "Calibration plane (coverage vs width)",
            xaxis={"title": "mean width"},
            yaxis={"title": "coverage", "range": [0, 1.05]},
        )
    )
    return fig


def cwc_series(report: dict[str, Any]) -> go.Figure | None:
    """Coverage-Width Criterion per horizon (lower is better).

    CWC folds coverage and width into one number, which is what makes it useful
    as a single verdict while the two panels above explain *why*.
    """
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    keep, vals = [], []
    for h in _ordered_horizons(buckets):
        v = _finite(_bucket_field(buckets, h, "coverage_width_criterion"))
        if v is not None:
            keep.append(h)
            vals.append(v)
    if not vals:
        return None
    fig = go.Figure(
        go.Bar(
            x=keep,
            y=vals,
            marker_color=_NOMINAL_REF,
            hovertemplate="%{x}<br>CWC %{y:.4f}<extra></extra>",
        )
    )
    fig.update_layout(_layout("Coverage-width criterion (lower is better)", yaxis={"title": "CWC"}))
    return fig


def winkler_series(report: dict[str, Any]) -> go.Figure | None:
    """Winkler / interval score per horizon.

    Drawn as a marker+line, not a bar: the Winkler score has no meaningful zero,
    so bars from zero would exaggerate differences by showing a baseline that
    does not exist.
    """
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    keep, vals = [], []
    for h in _ordered_horizons(buckets):
        v = _finite(_bucket_field(buckets, h, "winkler_score"))
        if v is not None:
            keep.append(h)
            vals.append(v)
    if not vals:
        return None
    fig = go.Figure(
        go.Scatter(
            x=keep,
            y=vals,
            mode="lines+markers",
            marker={"size": 10, "color": _MEASURED},
            hovertemplate="%{x}<br>winkler %{y:.4f}<extra></extra>",
        )
    )
    fig.update_layout(
        _layout(
            "Winkler interval score (no natural zero)",
            yaxis={"title": "score"},
        )
    )
    return fig


def size_stratified_coverage_chart(report: dict[str, Any]) -> go.Figure | None:
    """Coverage within interval-width strata (MAPIE's size-stratified coverage).

    Marginal coverage can look right while being badly wrong for narrow (easy)
    or wide (hard) predictions. A falling series here says the intervals are
    only honest for one kind of prediction.
    """
    ssc = report.get("size_stratified_coverage") or {}
    if not isinstance(ssc, dict) or not ssc:
        return None
    keep, vals = [], []
    for label, v in _sorted_dict(ssc):
        f = _finite(v)
        if f is not None:
            keep.append(str(label))
            vals.append(f)
    if not vals:
        return None
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=keep,
            y=vals,
            marker_color=_MEASURED,
            hovertemplate="%{x}<br>coverage %{y:.3f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=keep,
            y=[NOMINAL_COVERAGE] * len(keep),
            name="nominal",
            mode="lines",
            line={"color": _NOMINAL_REF, "dash": "dash"},
        )
    )
    fig.update_layout(
        _layout(
            "Coverage by interval width (size-stratified)",
            yaxis={"title": "coverage", "range": [0, 1.05]},
            legend={"orientation": "h", "y": -0.2},
        )
    )
    return fig


def hit_rate_series(report: dict[str, Any]) -> go.Figure | None:
    """Directional hit rate per horizon, against a coin-flip reference."""
    buckets = report.get("by_horizon") or {}
    if not isinstance(buckets, dict) or not buckets:
        return None
    keep, vals = [], []
    for h in _ordered_horizons(buckets):
        v = _finite(_bucket_field(buckets, h, "hit_rate"))
        if v is not None:
            keep.append(h)
            vals.append(v)
    if not vals:
        return None
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=keep,
            y=vals,
            marker_color=_MEASURED,
            name="hit rate",
            hovertemplate="%{x}<br>hit rate %{y:.3f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=keep,
            y=[0.5] * len(keep),
            name="coin flip",
            mode="lines",
            line={"color": _WARN, "dash": "dot"},
        )
    )
    fig.update_layout(
        _layout(
            "Directional hit rate",
            yaxis={"title": "hit rate", "range": [0, 1.05]},
            legend={"orientation": "h", "y": -0.2},
        )
    )
    return fig


# ---------------------------------------------------------------------------
# Cross-sectional family -- Qlib's score_ic / group_return equivalents
# ---------------------------------------------------------------------------


def _ic_block(
    report: dict[str, Any], horizon: str | None = None
) -> tuple[str, dict[str, Any]] | None:
    """Pick a usable ``cross_sectional`` block, preferring *horizon*.

    Each horizon has its own target date, so a cross-section must be built from
    one horizon at a time -- mixing them would compare forecasts due on
    different days.
    """
    cs = report.get("cross_sectional") or {}
    if not isinstance(cs, dict) or not cs:
        return None
    order = [horizon] if horizon else []
    order += [h for h in _ordered_horizons(cs) if h != horizon]
    for h in order:
        block = cs.get(h)
        if isinstance(block, dict) and _finite(block.get("mean_rank_ic")) is not None:
            return h, block
    return None


def rank_ic_series(report: dict[str, Any], horizon: str | None = None) -> go.Figure | None:
    """Rank IC over time for one cross-section (Qlib's ``score_ic_graph``).

    Requires several companies scored against the same target date. A single
    company cannot produce a cross-section, so this returns ``None`` rather than
    an empty axis -- the caller is expected to say why.
    """
    picked = _ic_block(report, horizon)
    if picked is None:
        return None
    h, block = picked
    by_date = block.get("rank_ic_by_date") or {}
    if not isinstance(by_date, dict) or not by_date:
        return None
    pairs = sorted((str(d), _finite(v)) for d, v in by_date.items())
    xs = [d for d, v in pairs if v is not None]
    ys = [v for _, v in pairs if v is not None]
    if not xs:
        return None

    fig = go.Figure(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines+markers",
            marker={"size": 7, "color": _MEASURED},
            hovertemplate="%{x}<br>rank IC %{y:.4f}<extra></extra>",
        )
    )
    fig.add_hline(y=0.0, line={"color": "#666", "width": 1})
    fig.update_layout(
        _layout(
            f"Cross-sectional rank IC ({h})",
            xaxis={"title": "target date", "rangebreaks": rangebreaks(xs)},
            yaxis={"title": "rank IC"},
        )
    )
    return fig


def quantile_spread(report: dict[str, Any], horizon: str | None = None) -> go.Figure | None:
    """Mean realised return per quantile bucket (Qlib's ``group_return``).

    A monotone rise from bottom to top bucket is the cross-sectional signal. The
    ``monotonic`` flag from the ledger is surfaced in the title so the picture
    and the verdict cannot disagree.
    """
    picked = _ic_block(report, horizon)
    if picked is None:
        return None
    h, block = picked
    spreads = block.get("quantile_spreads") or {}
    if not isinstance(spreads, dict) or not spreads:
        return None
    keep, vals = [], []
    # R491: sort the buckets NUMERICALLY. The docstring above and the sibling
    # `cumulative_group_returns` both order q1..qN by `_bucket_sort_key`, but
    # this chart did `sorted(..., key=lambda kv: str(kv[0]))`, so 12 buckets
    # rendered as **q1, q10, q11, q12, q2, q3 ... q9** -- the "monotone rise
    # from bottom to top bucket" the docstring describes was scrambled.
    for k, v in sorted(spreads.items(), key=lambda kv: _bucket_sort_key(kv[0])):
        f = _finite(v)
        if f is not None:
            keep.append(str(k))
            vals.append(f)
    if not vals:
        return None
    mono = block.get("monotonic")
    suffix = "" if mono is None else f" -- monotonic: {bool(mono)}"
    fig = go.Figure(
        go.Bar(
            x=keep,
            y=vals,
            marker_color=[_MEASURED if (mono in (None, True)) else _WARN] * len(keep),
            hovertemplate="bucket %{x}<br>mean realised %{y:.5f}<extra></extra>",
        )
    )
    fig.update_layout(
        _layout(
            f"Quantile spread ({h}){suffix}",
            yaxis={"title": "mean realised"},
        )
    )
    return fig


def _bucket_sort_key(name: str) -> tuple[int, str]:
    """Sort ``q1..qN`` numerically, so ``q10`` follows ``q2`` rather than ``q1``."""
    digits = "".join(ch for ch in str(name) if ch.isdigit())
    return (int(digits) if digits else 10**6, str(name))


def cumulative_group_returns(
    report: dict[str, Any], horizon: str | None = None
) -> go.Figure | None:
    """Cumulative mean realised return per quantile bucket, over time.

    Ported from Qlib's ``_group_return`` (`analysis_model_performance.py:22`), which builds a
    date x Group matrix and plots ``t_df.cumsum()``.

    **This needs the PER-DATE series**, which is exactly what O8 did not have: a pooled mean
    cannot be cumulated, because a running sum needs one value per period. So the chart returns
    ``None`` for an aggregate-only block (including any report written before
    ``quantile_spreads_by_date`` existed) rather than drawing a flat line that would imply
    "nothing changed over time".
    """
    picked = _ic_block(report, horizon)
    if picked is None:
        return None
    h, block = picked
    by_date = block.get("quantile_spreads_by_date") or {}
    if not isinstance(by_date, dict) or not by_date:
        return None

    bucket_keys: set[str] = set()
    for row in by_date.values():
        if isinstance(row, dict):
            bucket_keys.update(str(k) for k in row)
    if not bucket_keys:
        return None
    ordered = sorted(bucket_keys, key=_bucket_sort_key)

    dates = sorted(by_date)
    fig = go.Figure()
    for bucket in ordered:
        running = 0.0
        xs: list[str] = []
        cum: list[float] = []
        for d in dates:
            row = by_date.get(d) or {}
            v = _finite(row.get(bucket)) if isinstance(row, dict) else None
            if v is None:
                continue
            running += v
            cum.append(running)
            xs.append(d)
        if cum:
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=cum,
                    mode="lines",
                    name=bucket,
                )
            )
    if not fig.data:
        return None
    fig.update_layout(
        _layout(
            f"Cumulative group returns ({h})",
            xaxis={"title": "date", "type": "category"},
            yaxis={"title": "cumulative mean realised"},
        )
    )
    return fig


def group_spread_distribution(
    report: dict[str, Any], horizon: str | None = None
) -> go.Figure | None:
    """Distribution of the per-date ``long-short`` / ``long-average`` spreads.

    Ported from Qlib's second figure in ``_group_return``, which histograms
    ``t_df[["long-short", "long-average"]]``.

    The scalar ``long_short`` / ``long_average`` are the MEANS of these samples. The histogram
    shows whether the spread is consistent or comes from a few dates -- a distinction a single
    scalar cannot make, which is why Qlib plots the distribution beside it.
    """
    picked = _ic_block(report, horizon)
    if picked is None:
        return None
    h, block = picked
    ls = block.get("long_short_by_date") or {}
    la = block.get("long_average_by_date") or {}
    if not isinstance(ls, dict) and not isinstance(la, dict):
        return None

    fig = go.Figure()
    drew = False
    for label, series in (("long-short", ls), ("long-average", la)):
        if not isinstance(series, dict):
            continue
        vals = [v for v in (_finite(series.get(d)) for d in sorted(series)) if v is not None]
        if not vals:
            continue
        drew = True
        fig.add_trace(go.Histogram(x=vals, name=label, opacity=0.6))
    if not drew:
        return None
    fig.update_layout(
        _layout(
            f"Group spread distribution ({h})",
            barmode="overlay",
            xaxis={"title": "per-date spread"},
            yaxis={"title": "dates"},
        )
    )
    return fig


def coverage_history(history: list[dict[str, Any]]) -> go.Figure | None:
    """Coverage per horizon across successive scoring runs.

    The rest of this module shows the *current* calibration. This one shows
    whether it is improving or drifting, which is the only way to tell a fix
    from a coincidence -- and the reason ``snapshot()`` exists.
    """
    if not history:
        return None
    fig = go.Figure()
    added = False
    for h in _HORIZON_ORDER:
        xs, ys = [], []
        for entry in history:
            if not isinstance(entry, dict):
                continue
            v = _finite(((entry.get("by_horizon") or {}).get(h) or {}).get("coverage"))
            if v is None:
                continue
            xs.append(str(entry.get("generated_at", "")))
            ys.append(v)
        if xs:
            added = True
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ys,
                    mode="lines+markers",
                    name=h,
                    hovertemplate="%{x}<br>" + h + " %{y:.3f}<extra></extra>",
                )
            )
    if not added:
        return None
    fig.add_trace(
        go.Scatter(
            x=[str(history[0].get("generated_at", "")), str(history[-1].get("generated_at", ""))],
            y=[NOMINAL_COVERAGE, NOMINAL_COVERAGE],
            name="nominal",
            mode="lines",
            line={"color": _NOMINAL_REF, "dash": "dash"},
        )
    )
    fig.update_layout(
        _layout(
            "Coverage over successive scoring runs",
            yaxis={"title": "coverage", "range": [0, 1.05]},
            legend={"orientation": "h", "y": -0.2},
        )
    )
    return fig


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

# name -> (callable, human description). The description is shown in the UI and
# in the KeyError message, so an unknown name tells the caller what does exist.
CHART_FUNCTIONS: dict[str, tuple[Callable[..., go.Figure | None], str]] = {
    "coverage_vs_nominal": (
        coverage_vs_nominal,
        "Measured coverage per horizon against the 90% target",
    ),
    "coverage_width_scatter": (
        coverage_width_scatter,
        "Calibration plane: coverage against interval width",
    ),
    "width_by_horizon": (width_by_horizon, "Mean interval width per horizon"),
    "cwc_series": (cwc_series, "Coverage-width criterion per horizon (lower is better)"),
    "winkler_series": (winkler_series, "Winkler interval score per horizon"),
    "size_stratified_coverage": (
        size_stratified_coverage_chart,
        "Coverage within interval-width strata",
    ),
    "hit_rate_series": (hit_rate_series, "Directional hit rate per horizon"),
    "rank_ic_series": (rank_ic_series, "Cross-sectional rank IC over time"),
    "quantile_spread": (quantile_spread, "Mean realised return per quantile bucket"),
    # Qlib's two `_group_return` figures. Both need the PER-DATE series, so they render only
    # on reports written after `quantile_spreads_by_date` existed and are skipped (not
    # blanked) otherwise -- same contract as every chart here.
    "cumulative_group_returns": (
        cumulative_group_returns,
        "Cumulative mean realised return per quantile bucket over time",
    ),
    "group_spread_distribution": (
        group_spread_distribution,
        "Distribution of the per-date long-short / long-average spreads",
    ),
}

# Charts shown by default. ``coverage_history`` is deliberately absent: it needs
# a history argument rather than the report dict, so the dashboard supplies it
# separately when the snapshot file exists.
DEFAULT_CHARTS: tuple[str, ...] = (
    "coverage_vs_nominal",
    "coverage_width_scatter",
    "width_by_horizon",
    "cwc_series",
    "size_stratified_coverage",
    "hit_rate_series",
    "rank_ic_series",
    "quantile_spread",
    "cumulative_group_returns",
    "group_spread_distribution",
)


def build_charts(
    report: dict[str, Any] | None,
    names: list[str] | tuple[str, ...] | None = None,
) -> dict[str, go.Figure]:
    """Build the named charts, skipping any that have no data or fail.

    Returns ``{name: figure}`` for the charts that produced one. Missing entries
    are normal, not errors: the metrics file currently reports ``n_scored: 0``,
    so *every* chart is absent on a fresh checkout.

    A chart that raises is logged and skipped rather than propagating -- one bad
    series must not blank the whole Accuracy page. ``names`` containing an
    unknown key raises, because that is a programming error, not missing data.
    """
    if names is None:
        names = DEFAULT_CHARTS
    unknown = [n for n in names if n not in CHART_FUNCTIONS]
    if unknown:
        raise KeyError(f"unknown chart(s) {sorted(unknown)}; known: {sorted(CHART_FUNCTIONS)}")

    out: dict[str, go.Figure] = {}
    for name in names:
        fn, _desc = CHART_FUNCTIONS[name]
        try:
            fig = fn(report or {})
        except Exception as exc:  # never blank the page
            import logging

            logging.getLogger(__name__).warning(
                "chart %s failed to build: %s",
                name,
                exc,
            )
            continue
        if fig is not None:
            out[name] = fig
    return out
