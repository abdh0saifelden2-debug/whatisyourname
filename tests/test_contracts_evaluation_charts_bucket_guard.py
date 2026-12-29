"""R503: two-hundred-and-ninety-seventh contract -- `operator1.monitoring.
evaluation_charts`: every per-horizon chart against a malformed bucket.

**DEFECT FOUND AND FIXED (R503): six charts raised `AttributeError` on a bucket
that is not a dict.**

Each per-horizon chart read

    (buckets.get(h) or {}).get(field)

which guards a MISSING bucket but not a bucket that is present and not a dict.
Measured with `{"by_horizon": {"1d": "oops"}}`:

| chart | pre-fix |
|---|---|
| `coverage_vs_nominal` | `AttributeError: 'str' object has no attribute 'get'` |
| `coverage_width_scatter` | `AttributeError` |
| `width_by_horizon` | `AttributeError` |
| `cwc_series` | `AttributeError` |
| `winkler_series` | `AttributeError` |
| `hit_rate_series` | `AttributeError` |

`size_stratified_coverage`, `rank_ic_series`, `quantile_spread`,
`cumulative_group_returns` and `group_spread_distribution` already returned
`None`. The report is read with `json.loads` off disk (`dashboard.py:2009`), so
a hand-edited or older-format file is reachable, and `build_charts` catches the
per-chart exception — the page does not blank, but each affected chart silently
disappears.

Fixed with one shared `_bucket_field(buckets, horizon, field)` accessor used at
all seven sites (the six charts plus `coverage_width_scatter`'s second access),
so the sites cannot drift apart.

Measured and pinned:

* **every** chart in `CHART_FUNCTIONS` returns a figure or `None` on the
  malformed report — none raises;
* the well-formed report still builds: `winkler_series` x `['1d', '5d']`,
  y `[1.5, 2.5]`; `width_by_horizon`, `hit_rate_series` and
  `coverage_width_scatter` produce figures;
* a missing bucket, a NaN score and an empty `by_horizon` still return `None`;
* `_bucket_field` returns `None` for a non-dict bucket, `None` for a missing
  bucket, and the field value for a good one.

**Discriminating case:** `winkler_series({"by_horizon": {"1d": "oops"}})` must
not raise (pre-fix it raised `AttributeError`).

NOT pinned here: the plotly layout and the horizon ordering (`_ordered_horizons`,
covered elsewhere).
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract
from operator1.monitoring import evaluation_charts as ec

_BAD = {"by_horizon": {"1d": "oops"}}
_GOOD = {
    "by_horizon": {
        "1d": {
            "winkler_score": 1.5,
            "mean_width": 0.2,
            "coverage": 0.9,
            "coverage_n": 10,
            "hit_rate": 0.6,
            "coverage_width_criterion": 0.7,
        },
        "5d": {
            "winkler_score": 2.5,
            "mean_width": 0.3,
            "coverage": 0.8,
            "coverage_n": 10,
            "hit_rate": 0.55,
            "coverage_width_criterion": 0.6,
        },
    }
}
_EMPTY = {"by_horizon": {}}
_MISSING = {}
_NAN = {"by_horizon": {"1d": {"winkler_score": float("nan")}}}


def _safe(fn, report) -> bool:
    """True when the chart returns a figure or None -- it must never raise."""
    try:
        out = fn(report)
    except Exception:
        return False
    return out is None or hasattr(out, "data")


#: the five report shapes every chart must survive
_REPORTS = (_BAD, _GOOD, _EMPTY, _MISSING, _NAN)

#: one contract per chart, with the REPORTS as the cases (a case is the single
#: positional argument `fn(report)`).
_CHART_CONTRACTS = {
    name: Contract(
        name=name,
        requires=None,
        ensures=lambda _args, _kwargs, result: result is None or hasattr(result, "data"),
        cases=_REPORTS,
    )
    for name in ec.CHART_FUNCTIONS
}


def test_the_chart_contract_holds():
    """Every chart survives five report shapes, malformed included."""
    checked = 0
    for name, (fn, _desc) in ec.CHART_FUNCTIONS.items():
        n = _CHART_CONTRACTS[name].check(fn)
        assert n == len(_REPORTS), f"{name} skipped cases: {n}"
        checked += n
    assert checked == len(ec.CHART_FUNCTIONS) * len(_REPORTS)


def test_no_chart_raises_on_a_malformed_bucket():
    """The discriminator: six charts raised AttributeError before the fix."""
    for name, (fn, _desc) in ec.CHART_FUNCTIONS.items():
        try:
            out = fn(_BAD)
        except Exception as exc:
            raise AssertionError(f"{name} raised {type(exc).__name__}: {exc}") from exc
        assert out is None or hasattr(out, "data")


def test_the_well_formed_report_still_builds():
    fig = ec.winkler_series(_GOOD)
    assert fig is not None
    assert list(fig.data[0].x) == ["1d", "5d"]
    assert list(fig.data[0].y) == [1.5, 2.5]
    assert ec.width_by_horizon(_GOOD) is not None
    assert ec.hit_rate_series(_GOOD) is not None
    assert ec.coverage_width_scatter(_GOOD) is not None


def test_the_empty_shapes_return_none():
    for report in (_EMPTY, _MISSING, _NAN):
        assert ec.winkler_series(report) is None


def test_the_shared_accessor():
    buckets = {"1d": {"winkler_score": 1.5}, "5d": "oops"}
    assert ec._bucket_field(buckets, "1d", "winkler_score") == 1.5
    assert ec._bucket_field(buckets, "5d", "winkler_score") is None
    assert ec._bucket_field(buckets, "99d", "winkler_score") is None
    assert ec._bucket_field(pd.DataFrame(), "1d", "winkler_score") is None


def test_the_contract_refuses_the_unguarded_bucket_access():
    """The pre-fix expression: `(buckets.get(h) or {}).get(field)`."""

    def unguarded(report) -> None:
        buckets = report.get("by_horizon") or {}
        for h in buckets:
            _ = (buckets.get(h) or {}).get("winkler_score")

    try:
        unguarded(_BAD)
    except AttributeError as exc:
        # INTENTIONAL: this is the measured pre-fix defect.
        assert "has no attribute 'get'" in str(exc)
    else:
        raise AssertionError("the pre-fix access should have raised on a non-dict bucket")

    # the fixed accessor does not raise on the same input
    assert ec._bucket_field(_BAD["by_horizon"], "1d", "winkler_score") is None
    with_value = {"1d": {"winkler_score": 1.5}}
    assert ec._bucket_field(with_value, "1d", "winkler_score") == 1.5
    # the contract still holds for the real chart
    assert _CHART_CONTRACTS["winkler_series"].check(ec.winkler_series) == len(_REPORTS)
