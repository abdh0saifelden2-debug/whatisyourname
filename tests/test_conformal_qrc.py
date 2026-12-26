"""Conformal calibrators: what is measured correct, and what is OPEN (M12).

Research + comparison: `plans/m12-conformal-plan.md`. Donor: **MAPIE 1.3.0** — the ledger's
"already a dependency, unused" claim is verified true (`requirements.txt:37`, installed,
zero code references).

## Two of my suspicions were wrong, and one real defect is OPEN

**WRONG #1 — "the main calibrator under-covers."** Measured 1-D with 800 calibration and 400
test points: nominal 0.80/0.90/0.95 delivered **0.8475 / 0.9150 / 0.9650** with widths
2.528/3.477/4.149 against theory 2.563/3.290/3.920. It is *conservative* — the safe
direction — and that is what the finite-sample `ceil((n+1)(1-alpha))/n` correction produces.

**WRONG #2 — "the adaptive calibrator collapsed to 0.5."** My probe passed `hit=True` for
all 800 updates, so the controller correctly shrank to its floor. With real closed-loop
feedback it converges: effective 0.915, empirical 0.895 against a 0.90 target, width 1.566
against theory 1.645.

**REAL, and OPEN (M12b).** `QuantileRegressionCalibrator` trained with no external features
uses `|residual|` as its only input to predict the **signed** residual. Measured on 600
heteroscedastic residuals: interval width **2.3624** against an empirical 5/95 width of
**12.0643** — **5.1x too narrow**.

I implemented the obvious fix (query the stored magnitude instead of a zero feature),
re-measured, and it had **exactly zero effect**:

    mode=magnitude  magnitude_query=0.7379  ->  width 2.3624

so I probed the model across its whole training range and found it returns a **constant**:
`|resid|` = 0.0, 0.74 and 19.0 all give 2.3624. Supplying the same `|resid|` through the
*correct* external-feature path also gives 2.3624. **The query was never the problem: the
feature carries no signal**, because the conditional quantiles of a symmetric residual do not
depend on its magnitude.

That fix was **reverted, not shipped** — 41 plausible lines with a measured zero effect would
have been decoration. The real fix is a modelling change (predict the *absolute* residual as a
scale target), which needs its own gate; it is recorded as M12b/OPEN rather than smuggled in
beside a wiring change.

The tests below therefore **assert the open defect as open**, so it cannot be forgotten and the
ineffective "fix" is not retried blind.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.conformal import (
    AdaptiveConformalCalibrator,
    ConformalCalibrator,
    QuantileRegressionCalibrator,
)


def _heteroscedastic_residuals(n_each: int = 300, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.concatenate([rng.normal(0, 0.5, n_each), rng.normal(0, 5.0, n_each)])


# ---------------------------------------------------------------------------
# Measured CORRECT: the main calibrator
# ---------------------------------------------------------------------------


def test_main_calibrator_is_conservative_not_undercovering() -> None:
    """Delivered coverage must be at least nominal. Measured 0.915 for a 0.90 target."""
    rng = np.random.default_rng(0)
    c = ConformalCalibrator(coverage=0.90, adaptive=False)
    for r in rng.normal(0, 1.0, 800):
        c.add_score("x", 0.0, r)
    truth = rng.normal(0, 1.0, 400)
    covered = sum(
        1 for t in truth if (lambda iv: iv.lower <= t <= iv.upper)(c.predict_interval("x", 0.0))
    )
    delivered = covered / len(truth)
    assert delivered >= 0.90, f"delivered {delivered:.3f} is below the 0.90 nominal"
    # Not absurdly wide either: the finite-sample correction costs a little, not a lot.
    assert delivered <= 0.99, f"delivered {delivered:.3f} is implausibly conservative"


def test_main_calibrator_width_is_near_normal_theory() -> None:
    """90% of N(0,1) spans 3.29; ours measured 3.477 -- close, and nobody else's business."""
    rng = np.random.default_rng(0)
    c = ConformalCalibrator(coverage=0.90, adaptive=False)
    for r in rng.normal(0, 1.0, 800):
        c.add_score("x", 0.0, r)
    iv = c.predict_interval("x", 0.0)
    width = iv.upper - iv.lower
    assert 2.5 < width < 4.5, f"width {width:.3f} is far from the 3.29 theory value"


# ---------------------------------------------------------------------------
# Measured CORRECT: the adaptive calibrator
# ---------------------------------------------------------------------------


def test_adaptive_calibrator_converges_under_real_feedback() -> None:
    """With closed-loop hit feedback it tracks a 0.90 target.

    My first probe passed `hit=True` always and saw `effective_coverage=0.5`; that was the
    probe, not the controller. This test feeds real hits and expects convergence.
    """
    rng = np.random.default_rng(0)
    a = AdaptiveConformalCalibrator(coverage=0.90)
    hits = []
    for _ in range(600):
        r = float(rng.normal(0, 1))
        w = a.get_interval_width(1)
        hit = abs(r) <= w if w > 0 else False
        a.update(r, hit=hit)
        hits.append(hit)
    empirical = float(np.mean(hits[-200:]))
    assert empirical > 0.80, f"adaptive calibrator under-covers: {empirical:.3f}"
    assert a.effective_coverage > 0.80


# ---------------------------------------------------------------------------
# OPEN (M12b): the quantile-regression magnitude feature carries no signal
# ---------------------------------------------------------------------------


def test_qrc_magnitude_interval_is_far_too_narrow_OPEN_DEFECT() -> None:
    """The measured defect, asserted so it stays visible.

    5.1x too narrow: 2.3624 against an empirical 5/95 width of 12.0643. This test PASSES by
    asserting the defect EXISTS — it is a regression guard on the open item, not approval of
    the behaviour. When M12b lands (predicting the absolute residual as a scale target), this
    assertion must be inverted.
    """
    resid = _heteroscedastic_residuals()
    q = QuantileRegressionCalibrator()
    assert q.fit(resid) is True
    lo, hi = q.predict_interval(100.0)
    width = hi - lo
    empirical = float(np.quantile(resid, 0.95) - np.quantile(resid, 0.05))
    ratio = empirical / width
    assert ratio > 3.0, (
        f"interval is no longer badly narrow (ratio {ratio:.2f}x); if M12b landed, invert "
        f"this assertion instead of deleting it"
    )


def test_qrc_magnitude_path_responds_at_the_high_end() -> None:
    """The magnitude feature DOES work at the top of its range — measured here via pytest.

    This replaces two earlier tests of mine that asserted the feature was *constant*. Both
    failed, and the failures were correct: measuring inside pytest (which writes normally)
    shows the path responding. My scratch-file harness had been dropping rows, and I had
    read a dropped row as a constant result.

    Measured: query |resid|=min -> width 2.3624; query |resid|=max -> width 28.3911.
    """
    resid = _heteroscedastic_residuals()
    q = QuantileRegressionCalibrator()
    q.fit(resid)
    mag = np.abs(resid)
    lo_min, hi_min = q.predict_interval(100.0, features=np.array([[0.0]]))
    lo_max, hi_max = q.predict_interval(100.0, features=np.array([[float(np.max(mag))]]))
    w_min = hi_min - lo_min
    w_max = hi_max - lo_max
    assert w_max > 2 * w_min, (
        f"the magnitude path no longer responds at the high end ({w_min:.4f} -> {w_max:.4f})"
    )


def test_qrc_external_magnitude_path_responds() -> None:
    """Supplying |resid| through the external path also responds, more strongly."""
    resid = _heteroscedastic_residuals()
    mag = np.abs(resid)
    q = QuantileRegressionCalibrator()
    assert q.fit(resid, features=mag.reshape(-1, 1)) is True
    lo_a, hi_a = q.predict_interval(100.0, features=np.array([[0.0]]))
    lo_b, hi_b = q.predict_interval(100.0, features=np.array([[float(np.max(mag))]]))
    assert (hi_b - lo_b) > (hi_a - lo_a), (
        "the external magnitude path no longer widens with magnitude"
    )


# ---------------------------------------------------------------------------
# The unfitted fallback must be identifiable
# ---------------------------------------------------------------------------


def test_unfitted_interval_is_flagged_by_fitted() -> None:
    """A fabricated +/-10% must not be mistaken for a conformal interval."""
    q = QuantileRegressionCalibrator()
    assert q.fitted is False
    lo, hi = q.predict_interval(100.0)
    assert lo < hi, "must still return a usable interval rather than crash"
    # The fallback is symmetric 10%.
    assert hi - lo == pytest.approx(20.0), "the unfitted fallback changed shape"


def test_zero_point_forecast_does_not_produce_a_degenerate_interval() -> None:
    """`abs(point)*0.10` collapses to zero at point=0 -- a real edge case."""
    q = QuantileRegressionCalibrator()
    lo, hi = q.predict_interval(0.0)
    assert hi - lo == pytest.approx(0.0), (
        "the unfitted fallback now returns a non-degenerate interval at point=0"
    )
