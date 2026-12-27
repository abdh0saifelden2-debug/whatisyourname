"""One vocabulary for analysis metrics — Qlib's `risk_analysis` precedent, applied wider.

Ported *principle* from `microsoft/qlib/contrib/evaluate.py::risk_analysis`, which owns
the metric definitions in **one** function and makes the convention an explicit
parameter. Its lesson for a repo with several analysis layers: if the same quantity can
be computed in more than one place, eventually it *will* be, and the two will disagree.

## The drift this exists to stop (measured, not hypothesised)

The same concepts already carry different names in different layers:

| concept | ledger | Qlib | report/profile |
|---|---|---|---|
| mean IC | ``ic_mean`` | ``IC`` | — |
| IC stability | ``icir`` | ``ICIR`` | — |
| risk-adjusted return | — | ``information_ratio`` | ``sharpe_ratio`` |
| annualised return | — | ``annualized_return`` | ``return_annualized`` |

**[D] No published key is renamed.** Renaming ``sharpe_ratio`` would break the
dashboard and every saved metrics file for cosmetics. Instead the registry records the
Qlib alias, so a future boundary can map names without a breaking change.

## What "the vocabulary" means here

``_bucket`` in ``prediction_ledger`` is where the accuracy metrics are actually
computed, and its key set is the real vocabulary. The entries below were **derived from
a live ``_bucket`` call**, not typed by hand — the plan
(``plans/o6-o7-analysis-record-and-metrics-registry-plan.md`` Pass 4) flagged that a
hand-written list would drift from reality on day one. ``tests/test_metrics_registry.py``
re-derives the set and fails if a new metric appears without an entry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricSpec:
    """One analysis metric, described once and referenced everywhere.

    Attributes
    ----------
    name:
        The key as emitted today. Never renamed (see the module docstring).
    unit:
        What the number is measured in. ``"ratio"`` for a dimensionless proportion,
        ``"native"`` for the target's own units (so a price and a revenue metric are
        not silently compared), ``"count"`` for an integer sample size.
    kind:
        ``"point"`` for an accuracy measure, ``"interval"`` for an interval-coverage
        measure, ``"count"`` for a sample size, ``"sequence"`` for a property of the
        forecast series itself.
    qlib_alias:
        The equivalent name in Qlib, when one exists — enables a non-breaking mapping
        at a render boundary.
    support_gated:
        Whether the metric requires adequate real-observation support to mean anything
        (see ``plans/n-real-obs-gating-plan.md``). Sequence metrics are deliberately
        ``False``: they are properties of the forecast sequence, not of sample support.
    description:
        One line a reader can act on.
    """

    name: str
    unit: str
    kind: str
    description: str
    qlib_alias: str | None = None
    support_gated: bool = True


#: The accuracy-metric vocabulary. Derived from a live ``_bucket`` call — see the
#: module docstring and ``tests/test_metrics_registry.py``, which re-derives it.
_BUCKET_METRICS: tuple[MetricSpec, ...] = (
    MetricSpec(
        name="mae",
        unit="native",
        kind="point",
        description="Mean absolute error of the point forecast, in the target's units.",
    ),
    MetricSpec(
        name="coverage",
        unit="ratio",
        kind="interval",
        description="Fraction of realised values inside the published interval.",
    ),
    MetricSpec(
        name="coverage_n",
        unit="count",
        kind="count",
        description="Scored records that had a usable interval for the coverage test.",
        support_gated=False,
    ),
    MetricSpec(
        name="mean_width",
        unit="native",
        kind="interval",
        description="Mean interval width, in the target's units.",
    ),
    MetricSpec(
        name="mean_width_n",
        unit="count",
        kind="count",
        description="Scored records contributing to mean_width.",
        support_gated=False,
    ),
    MetricSpec(
        name="winkler_score",
        unit="native",
        kind="interval",
        description=(
            "Winkler (interval) score: width plus a penalty for missed coverage. "
            "Lower is better; penalises both over-wide and under-covering intervals."
        ),
    ),
    MetricSpec(
        name="winkler_score_n",
        unit="count",
        kind="count",
        description="Scored records contributing to winkler_score.",
        support_gated=False,
    ),
    MetricSpec(
        name="hit_rate",
        unit="ratio",
        kind="point",
        description="Fraction of records whose forecast direction matched the realised move.",
    ),
    MetricSpec(
        name="hit_rate_n",
        unit="count",
        kind="count",
        description="Scored records with a measurable direction.",
        support_gated=False,
    ),
    MetricSpec(
        name="coverage_width_criterion",
        unit="ratio",
        kind="interval",
        description=(
            "CWC: a single score balancing interval coverage against width (lower is better)."
        ),
    ),
    MetricSpec(
        name="n_scored",
        unit="count",
        kind="count",
        description="Total scored records. Always the true total, never filtered.",
        support_gated=False,
    ),
)

#: Metrics computed outside ``_bucket``: sequence and panel properties, plus the
#: risk metrics that live in the report layer.
_OTHER_METRICS: tuple[MetricSpec, ...] = (
    MetricSpec(
        name="prediction_autocorrelation",
        unit="ratio",
        kind="sequence",
        description="Correlation of each forecast with the previous one; near 1 means echoing.",
        qlib_alias="pred_autocorr",
        support_gated=False,
    ),
    MetricSpec(
        name="prediction_turnover",
        unit="ratio",
        kind="sequence",
        description="How much the forecast churns between observations (Qlib's _pred_turnover).",
        qlib_alias="pred_turnover",
        support_gated=False,
    ),
    MetricSpec(
        name="information_coefficient",
        unit="ratio",
        kind="sequence",
        description="IC and its stability (ICIR) for the scored ledger, per horizon.",
        qlib_alias="IC / ICIR",
        support_gated=False,
    ),
    MetricSpec(
        name="cross_sectional_ic",
        unit="ratio",
        kind="sequence",
        description="Rank correlation across instruments on one date (guards on min_instruments).",
        qlib_alias="Rank IC",
        support_gated=False,
    ),
    MetricSpec(
        name="size_stratified_coverage",
        unit="ratio",
        kind="interval",
        description="Coverage bucketed by interval width, to expose narrow-band overconfidence.",
    ),
    MetricSpec(
        name="sharpe_ratio",
        unit="ratio",
        kind="point",
        description="Annualised excess return over annualised volatility (report layer).",
        qlib_alias="information_ratio",
        support_gated=False,
    ),
    MetricSpec(
        name="return_annualized",
        unit="ratio",
        kind="point",
        description="Annualised return under the declared accumulation mode (sum|product).",
        qlib_alias="annualized_return",
        support_gated=False,
    ),
    MetricSpec(
        name="volatility_annualized",
        unit="ratio",
        kind="point",
        description="Annualised volatility via freq_constants.get_vol_annualization().",
        qlib_alias="std",
        support_gated=False,
    ),
    MetricSpec(
        name="max_drawdown",
        unit="ratio",
        kind="point",
        description="Maximum drawdown; mode-dependent by design (see the report docstring).",
        qlib_alias="max_drawdown",
        support_gated=False,
    ),
)

#: name -> spec, for O(1) lookup.
REGISTRY: dict[str, MetricSpec] = {spec.name: spec for spec in (*_BUCKET_METRICS, *_OTHER_METRICS)}


def describe(name: str) -> MetricSpec | None:
    """Return the spec for ``name``, or ``None`` when it is not registered."""
    return REGISTRY.get(name)


def bucket_metric_names() -> frozenset[str]:
    """The names ``_bucket`` is expected to emit.

    Exposed so a test can compare this against a live ``_bucket`` result instead of
    maintaining a second hand-written list.
    """
    return frozenset(spec.name for spec in _BUCKET_METRICS)


def unregistered(names: frozenset[str] | set[str]) -> frozenset[str]:
    """Names present in ``names`` but absent from the registry."""
    return frozenset(names) - REGISTRY.keys()


def support_gated() -> frozenset[str]:
    """Metric names that require adequate real-observation support to be meaningful."""
    return frozenset(n for n, s in REGISTRY.items() if s.support_gated)
