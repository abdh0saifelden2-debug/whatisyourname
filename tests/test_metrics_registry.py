"""The metric registry must match what the code actually computes (O6).

Donor principle: `microsoft/qlib/contrib/evaluate.py::risk_analysis` owns the metric
definitions in one function and makes the convention a parameter, so the same quantity
cannot be computed two different ways in two places.

**The failure this guards against is a hand-written list.** The plan
(`plans/o6-o7-analysis-record-and-metrics-registry-plan.md` Pass 4) flagged it: a
registry typed by hand would drift from reality on day one. So the tests here
**derive** the vocabulary from a live `prediction_ledger._bucket` call and fail when a
metric appears that the registry does not describe.
"""

from __future__ import annotations

from operator1.monitoring import metrics_registry as mr
from operator1.monitoring.prediction_ledger import _bucket


def _rows() -> list[dict]:
    return [
        {
            "variable": "close",
            "horizon": "1d",
            "point": 100.0,
            "realised": 101.0,
            "lower": 99.0,
            "upper": 103.0,
            "as_of": "2024-01-01",
            "model_used": "kalman",
            "n_real_obs": 500,
            "n_rows": 504,
            "n_real_obs_method": "ohlcv",
        },
        {
            "variable": "revenue",
            "horizon": "5d",
            "point": 1.0e9,
            "realised": 1.1e9,
            "lower": 9.0e8,
            "upper": 1.2e9,
            "as_of": "2024-01-02",
            "model_used": "tree",
            "n_real_obs": 6,
            "n_rows": 400,
            "n_real_obs_method": "filings",
        },
    ]


def live_bucket_names() -> frozenset[str]:
    """The real vocabulary, taken from an actual `_bucket` result."""
    return frozenset(_bucket(_rows()).keys())


# ---------------------------------------------------------------------------
# Derived, not typed
# ---------------------------------------------------------------------------


def test_every_live_bucket_metric_is_registered() -> None:
    """A metric the code emits but the registry does not describe is a silent gap.

    This is the test that keeps the registry honest. It fails the moment `_bucket`
    gains a key without a spec -- which is the only way the vocabulary can drift.
    """
    live = live_bucket_names()
    missing = sorted(mr.unregistered(live))
    assert not missing, (
        f"_bucket emits {len(missing)} metric(s) with no registry entry: {missing}. "
        "Add a MetricSpec rather than leaving the vocabulary undescribed."
    )


def test_registry_bucket_set_matches_reality_both_ways() -> None:
    """And the reverse: the registry must not claim metrics `_bucket` never returns."""
    declared = mr.bucket_metric_names()
    live = live_bucket_names()
    extra = sorted(declared - live)
    assert not extra, (
        f"the registry declares bucket metrics that _bucket does not emit: {extra}. "
        "Either the metric was removed (drop the spec) or the name changed (update it)."
    )


def test_the_measured_vocabulary_is_what_we_expect() -> None:
    """Pin the measured set, so a change is visible rather than absorbed.

    Recorded from the live call at the time of writing: 11 keys. If this fails, the
    metric set genuinely changed and the registry above should be updated deliberately.
    """
    expected = {
        "coverage",
        "coverage_n",
        "coverage_width_criterion",
        "hit_rate",
        "hit_rate_n",
        "mae",
        "mean_width",
        "mean_width_n",
        "n_scored",
        "winkler_score",
        "winkler_score_n",
    }
    assert live_bucket_names() == expected


# ---------------------------------------------------------------------------
# Spec quality
# ---------------------------------------------------------------------------


def test_every_spec_is_fully_described() -> None:
    """A spec with an empty unit or description is not a description."""
    for name, spec in mr.REGISTRY.items():
        assert spec.name == name
        assert spec.unit in {"ratio", "native", "count"}, f"{name}: odd unit {spec.unit!r}"
        assert spec.kind in {"point", "interval", "count", "sequence"}, f"{name}: {spec.kind!r}"
        assert spec.description.strip(), f"{name} has no description"


def test_units_are_not_silently_comparable() -> None:
    """`mae` is in the target's units; `coverage` is a ratio. Mixing them is a bug.

    This is the M3/M4 lesson generalised: a number used in the wrong units has caused
    two of the model defects found in this repo, so the registry records units
    explicitly rather than leaving them implied by a name.
    """
    assert mr.REGISTRY["mae"].unit == "native"
    assert mr.REGISTRY["coverage"].unit == "ratio"
    assert mr.REGISTRY["n_scored"].unit == "count"


def test_counts_are_never_support_gated() -> None:
    """A sample-size count must always be reported, or accounting becomes lossy."""
    for spec in mr.REGISTRY.values():
        if spec.kind == "count":
            assert spec.support_gated is False, f"{spec.name} is a count but is gated"


def test_sequence_metrics_are_not_support_gated() -> None:
    """Matches `plans/n-real-obs-gating-plan.md` R3, which lists them explicitly.

    A sequence metric is a property of the forecast series, not of how many real
    filings back it; gating it would make it undefined exactly where it is useful.
    """
    for spec in mr.REGISTRY.values():
        if spec.kind == "sequence":
            assert spec.support_gated is False, f"{spec.name} is a sequence metric but is gated"
    for name in (
        "prediction_autocorrelation",
        "prediction_turnover",
        "information_coefficient",
        "cross_sectional_ic",
    ):
        assert mr.REGISTRY[name].support_gated is False


def test_qlib_aliases_are_recorded_without_renaming() -> None:
    """The drift is documented, not erased.

    No published key is renamed (that would break the dashboard and saved metrics files
    for cosmetics), so the mapping lives here instead.
    """
    assert mr.REGISTRY["sharpe_ratio"].qlib_alias == "information_ratio"
    assert mr.REGISTRY["return_annualized"].qlib_alias == "annualized_return"
    assert mr.REGISTRY["information_coefficient"].qlib_alias == "IC / ICIR"
    assert mr.REGISTRY["prediction_turnover"].qlib_alias == "pred_turnover"


def test_describe_is_a_lookup_not_a_fabrication() -> None:
    assert mr.describe("mae") is mr.REGISTRY["mae"]
    assert mr.describe("no_such_metric") is None


def test_support_gated_set_excludes_the_measured_counts() -> None:
    gated = mr.support_gated()
    assert "mae" in gated
    assert "winkler_score" in gated
    assert "n_scored" not in gated
    assert "prediction_turnover" not in gated
