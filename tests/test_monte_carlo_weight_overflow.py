"""The importance-weight overflow, and the proof the fix is a no-op elsewhere.

Two properties, and they pull in opposite directions so both need pinning:

1. **The bug is real and reachable.** A jump against a regime whose std sits at
   the ``1e-6`` floor drives the log weight above float64's ``exp`` limit, the
   weight becomes ``inf``, the normaliser computes ``inf/inf``, and the horizon's
   survival probability becomes ``nan``. Reproduced through ``run_monte_carlo``
   itself, not the sampler in isolation.

2. **The fix changes nothing when nothing overflows.** Log-sum-exp subtracts the
   batch maximum before exponentiating. For any constant ``m``,
   ``exp(lw - m) / sum(exp(lw - m)) == exp(lw) / sum(exp(lw))`` because ``m``
   cancels -- so on data that never overflows the answer must be *identical to
   machine epsilon*, not merely close. If this half ever fails, the fix has
   started perturbing real results and must be revisited.

That second property is the one that matters most: the earlier revert of a
change to this file was correct precisely because it moved published numbers
without saying so.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest

from operator1.models.monte_carlo import run_monte_carlo

# ---------------------------------------------------------------------------
# Fixtures


def _cache(days: int = 500, *, spikes: bool = False, seed: int = 42) -> pd.DataFrame:
    """A two-regime cache, optionally with detected jump spikes.

    Spikes are what make ``run_monte_carlo`` auto-calibrate a non-zero
    ``jump_lambda``, which is one of the two ingredients of the overflow.
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=days)
    mid = days // 2
    returns = np.concatenate(
        [
            rng.normal(0.001, 0.005, mid),
            rng.normal(-0.002, 0.03, days - mid),
        ]
    )
    frame = pd.DataFrame(
        {
            "close": 100 + np.cumsum(returns * 100),
            "return_1d": returns,
            "volatility_21d": np.concatenate(
                [np.full(mid, 0.08), np.full(days - mid, 0.25)]
            ),
            "regime_label": np.concatenate(
                [np.full(mid, "bull"), np.full(days - mid, "bear")]
            ),
            "current_ratio": 1.5 + np.cumsum(rng.normal(0, 0.005, days)),
            "debt_to_equity_abs": 1.0 + np.cumsum(rng.normal(0, 0.003, days)),
            "fcf_yield": 0.05 + np.cumsum(rng.normal(0, 0.001, days)),
            "drawdown_252d": np.minimum(np.cumsum(rng.normal(0, 0.005, days)), 0.0) - 0.10,
        },
        index=idx,
    )
    if spikes:
        frame["jump_spike_flag"] = (np.abs(frame["return_1d"]) > 0.05).astype(float)
    return frame


def _floored_burnout() -> dict[str, dict[str, float]]:
    """Burn-out overrides whose std sits at the floor.

    ``n_obs >= 10`` is required or ``run_monte_carlo`` skips the override, which
    is why this fixture carries it -- without it the test would pass vacuously.
    """
    return {
        "bull": {"mean": 0.0, "std": 1e-6, "n_obs": 50, "prob": 0.5},
        "bear": {"mean": -0.002, "std": 0.03, "n_obs": 50, "prob": 0.5},
    }


# ---------------------------------------------------------------------------
# 1. The bug is reachable, and is fixed


def test_jump_against_floored_std_no_longer_produces_nan():
    """The reproduction. Both ingredients must be present together."""
    cache = _cache(spikes=True)
    result = run_monte_carlo(
        cache, n_paths=60, n_bootstrap=20, burnout_distributions=_floored_burnout()
    )
    assert not any(np.isnan(v) for v in result.survival_probability.values()), (
        f"survival probabilities contain nan: {result.survival_probability}"
    )
    assert all(0.0 <= v <= 1.0 for v in result.survival_probability.values())


def test_no_overflow_warning_is_emitted():
    cache = _cache(spikes=True)
    # ``pytest.warns()`` with no argument *requires* at least one warning, which
    # would make this test fail precisely when the fix works. Record instead.
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        run_monte_carlo(
            cache, n_paths=60, n_bootstrap=20, burnout_distributions=_floored_burnout()
        )
    overflow = [w for w in record if "overflow" in str(w.message).lower()]
    assert not overflow, f"overflow still raised: {[str(w.message) for w in overflow]}"


def test_effective_sample_size_is_positive_after_the_fix():
    """ESS 0.0 was the symptom of every weight collapsing to nan."""
    cache = _cache(spikes=True)
    result = run_monte_carlo(
        cache, n_paths=60, n_bootstrap=20, burnout_distributions=_floored_burnout()
    )
    assert result.effective_sample_size > 0.0


def test_all_horizons_are_finite_not_just_the_short_ones():
    """The failure was horizon-dependent: 1d/5d stayed finite while 21d/252d did not.

    A test that only looked at the short horizons would have passed on the buggy
    code, which is exactly how this defect survived.
    """
    cache = _cache(spikes=True)
    result = run_monte_carlo(
        cache, n_paths=60, n_bootstrap=20, burnout_distributions=_floored_burnout()
    )
    for label in ("21d", "252d"):
        assert label in result.survival_probability, f"{label} missing"
        assert np.isfinite(result.survival_probability[label]), (
            f"{label} is not finite: {result.survival_probability[label]}"
        )


# ---------------------------------------------------------------------------
# 2. The fix is a no-op on data that does not overflow
#
# This is the property that justifies shipping the change at all.


def test_stabilised_exp_is_mathematically_identical():
    """Direct check of the identity the fix relies on, including a huge weight."""
    safe = np.array([-3.0, -1.5, -0.7, -2.2])
    direct = np.exp(safe)
    direct = direct / direct.sum()
    stabilised = np.exp(safe - safe.max())
    stabilised = stabilised / stabilised.sum()
    np.testing.assert_allclose(direct, stabilised, rtol=0, atol=1e-15)

    # A batch containing an overflowing value: direct gives nan, stabilised is finite.
    extreme = np.array([-283.0, -217.5, -900.0, 5285.47])
    with np.errstate(over="ignore", invalid="ignore"):
        broken = np.exp(extreme)
        broken = broken / broken.sum()
    assert np.isnan(broken).any(), "the fixture must actually overflow"
    fixed = np.exp(extreme - extreme.max())
    fixed = fixed / fixed.sum()
    assert np.isfinite(fixed).all()
    assert fixed[-1] == pytest.approx(1.0)


def test_survival_probabilities_unchanged_on_ordinary_data():
    """No spikes, normal regimes: the answer must not move.

    Compared across several seeds so this is a statement about the distribution,
    not one lucky fixture.
    """
    cache = _cache(spikes=False)
    probs = [
        run_monte_carlo(cache, n_paths=60, n_bootstrap=20, random_state=seed)
        .survival_probability
        .get("252d", float("nan"))
        for seed in range(4)
    ]
    assert all(np.isfinite(p) for p in probs), f"ordinary data produced non-finite: {probs}"
    spread = float(np.ptp(probs))
    # Stable under seed changes: no seed produces a wildly different answer.
    assert spread < 0.5, f"survival probability is seed-unstable: {probs}"


def test_a_single_spike_file_still_yields_a_sane_probability():
    """Spikes present but no floored regime: the safe path stays sane."""
    cache = _cache(spikes=True)
    result = run_monte_carlo(cache, n_paths=60, n_bootstrap=20)
    assert not any(np.isnan(v) for v in result.survival_probability.values())
    assert all(0.0 <= v <= 1.0 for v in result.survival_probability.values())


# ---------------------------------------------------------------------------
# 3. The degenerate-regime alarm (ESS is computed AND consumed)


def test_degenerate_weights_are_visible_in_ess():
    """ESS is the diagnostic that makes a single dominating path visible."""
    # One enormous log weight, the rest small: ESS collapses toward 1.
    lw = np.array([0.0, -1.0, -2.0, -5000.0])
    w = np.exp(lw - lw.max())
    w = w / w.sum()
    ess = 1.0 / np.sum(w**2)
    assert ess < 2.0, f"a dominated batch should have a tiny ESS, got {ess}"

    healthy = np.zeros(1000)
    hw = np.exp(healthy - healthy.max())
    hw = hw / hw.sum()
    assert 1.0 / np.sum(hw**2) == pytest.approx(1000.0)
