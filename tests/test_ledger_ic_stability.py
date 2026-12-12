"""IC and its stability, in the ledger where model predictions live.

Qlib's ``SigAnaRecord`` reports ``IC`` and ``ICIR = IC.mean() / IC.std()``
together, and the pairing is the whole point. A mean IC of +0.05 that is positive
every period is a usable edge; the same mean IC that swings between +0.4 and −0.3
is noise that happens to average out. Reporting the mean alone cannot tell them
apart.

We already compute ICIR for the *feature* layer in ``analysis/signal_ic.py``.
What was missing is the same measurement over the ledger -- which holds what the
models actually predicted and what actually happened.

The convention here is **time-series** IC (per date, forecast against realised),
which is deliberately different from the cross-sectional IC in the same module:
that one asks "did the model rank instruments on one day", this one asks "was the
forecast right repeatedly".
"""

from __future__ import annotations

import numpy as np

from operator1.monitoring.prediction_ledger import information_coefficient_stability


def _dated_rows(per_date_pairs: list[list[tuple[float, float]]], horizon: str = "1d") -> list[dict]:
    """Build ledger rows from per-date lists of (point, realised) pairs."""
    rows = []
    for d, pairs in enumerate(per_date_pairs):
        for v, (point, realised) in enumerate(pairs):
            rows.append(
                {
                    "variable": f"v{v}",
                    "as_of": f"2024-01-01+{d}",
                    "point": point,
                    "realised": realised,
                    "horizon": horizon,
                }
            )
    return rows


# ---------------------------------------------------------------------------
# The distinction the metric exists for


def test_a_steady_signal_has_high_icir():
    """Consistent positive correlation every period -> mean/std should be large."""
    rng = np.random.default_rng(0)
    per_date = []
    for _ in range(30):
        # Forecast is a noisy but consistent monotone function of realised.
        realised = rng.normal(0, 1, 5)
        order = np.argsort(realised)
        point = np.empty(5)
        point[order] = np.arange(5) + rng.normal(0, 0.3, 5)
        per_date.append(list(zip(point.tolist(), realised.tolist(), strict=True)))
    out = information_coefficient_stability(_dated_rows(per_date))
    assert out["1d"]["icir"] > 1.0, f"steady signal should be stable: {out}"
    assert out["1d"]["ic_mean"] > 0


def test_a_flipping_signal_has_low_icir():
    """Same magnitude of IC, alternating sign -> the ratio must collapse.

    This is the case a mean-IC-only report would call 'no edge' or 'an edge'
    depending on the luck of the ordering. ICIR shows it is noise either way.
    """
    per_date = []
    for d in range(30):
        realised = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
        # Alternate perfect positive and perfect negative correlation.
        point = realised if d % 2 == 0 else -realised
        per_date.append(list(zip(point.tolist(), realised.tolist(), strict=True)))
    out = information_coefficient_stability(_dated_rows(per_date))
    ic_mean = out["1d"]["ic_mean"]
    ic_std = out["1d"]["ic_std"]
    assert abs(ic_mean) < 0.1, f"the two directions should cancel: {ic_mean}"
    assert ic_std > 0.5, f"but the dispersion is large: {ic_std}"
    assert abs(out["1d"]["icir"]) < 0.3, f"so ICIR must be small: {out}"


def test_same_mean_ic_different_stability_is_distinguishable():
    """The exact comparison the metric exists to make."""
    rng = np.random.default_rng(1)

    steady = []
    for _ in range(30):
        realised = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
        steady.append(
            list(zip((realised + rng.normal(0, 0.1, 5)).tolist(), realised.tolist(), strict=True))
        )

    flipping = []
    for d in range(30):
        realised = np.array([-2.0, -1.0, 0.0, 1.0, 2.0])
        point = realised if d % 2 == 0 else -realised
        flipping.append(list(zip(point.tolist(), realised.tolist(), strict=True)))

    a = information_coefficient_stability(_dated_rows(steady))["1d"]
    b = information_coefficient_stability(_dated_rows(flipping))["1d"]
    assert a["icir"] > b["icir"], "the steady signal must score a higher ICIR"


# ---------------------------------------------------------------------------
# Guards and edges


def test_too_few_periods_is_nan_not_zero():
    per_date = [
        [(1.0, 2.0), (2.0, 3.0)],
        [(1.0, 2.0), (2.0, 1.0)],
    ]
    out = information_coefficient_stability(_dated_rows(per_date), min_obs=5)
    assert np.isnan(out["1d"]["icir"])
    assert np.isnan(out["1d"]["ic_mean"])
    assert out["1d"]["n_periods"] == 2


def test_zero_dispersion_does_not_produce_a_huge_ratio():
    """Dividing by a near-zero std would give an enormous ICIR. Report nan."""
    per_date = []
    for _ in range(10):
        # Perfectly correlated every time -> IC is exactly 1.0 every period.
        realised = np.array([1.0, 2.0, 3.0, 4.0])
        per_date.append(list(zip(realised.tolist(), realised.tolist(), strict=True)))
    out = information_coefficient_stability(_dated_rows(per_date))
    assert out["1d"]["ic_std"] < 1e-12
    assert np.isnan(out["1d"]["icir"]), "zero dispersion must be nan, not inf"


def test_dates_with_single_observation_are_skipped():
    """One point per date has no correlation to compute."""
    per_date = [[(1.0, 2.0)] for _ in range(20)]
    out = information_coefficient_stability(_dated_rows(per_date))
    assert out["1d"]["n_periods"] == 0


def test_horizons_are_reported_separately():
    per_date_1d = []
    per_date_5d = []
    for _ in range(10):
        per_date_1d.append([(1.0, 1.0), (2.0, 2.0), (3.0, 3.0)])
        per_date_5d.append([(1.0, 3.0), (2.0, 2.0), (3.0, 1.0)])
    rows = _dated_rows(per_date_1d, "1d") + _dated_rows(per_date_5d, "5d")
    out = information_coefficient_stability(rows)
    assert set(out) == {"1d", "5d"}
    assert out["1d"]["ic_mean"] > 0
    assert out["5d"]["ic_mean"] < 0


def test_empty_input_is_not_an_error():
    assert information_coefficient_stability([]) == {}


def test_non_finite_records_are_ignored():
    rows = _dated_rows([[(1.0, 1.0), (2.0, float("nan")), (3.0, 3.0)] for _ in range(10)])
    out = information_coefficient_stability(rows)
    # The nan realised drops that pair, leaving 2 usable points per date, which
    # is still enough for a correlation.
    assert out["1d"]["n_periods"] == 10


def test_summarise_surfaces_ic_and_icir():
    from operator1.monitoring.prediction_ledger import summarise

    rows = [
        {
            "variable": f"v{v}",
            "as_of": f"2024-01-{d + 1:02d}",
            "target_date": f"2024-02-{d + 1:02d}",
            "point": float(v),
            "realised": float(v) + 0.1,
            "lower": 0.0,
            "upper": 10.0,
            "horizon": "1d",
        }
        for d in range(10)
        for v in range(4)
    ]
    report = summarise(rows)
    assert "information_coefficient" in report
    assert "icir" in report["information_coefficient"]["1d"]


def test_both_new_metrics_never_report_zero_for_undefined():
    """0 reads as a measurement; nan reads as unknown. The distinction matters."""
    out = information_coefficient_stability(_dated_rows([[(1.0, 1.0)] for _ in range(3)]))
    assert out["1d"]["icir"] != 0.0
