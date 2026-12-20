"""The fitted GPD is finally read — and as an analytic tail, not as replacement draws (R17/F32).

What was wrong
--------------
`genpareto.fit()` ran for every regime and its result was stored in
`RegimeDistribution.evt_{xi,scale,threshold,fitted}` and **read by nothing**: 4 declarations,
4 writes, 0 reads, measured repo-wide. The fit site's own comment said the purpose was "more
accurate crisis probability estimation".

What the plan got wrong, and the measurement that caught it
-----------------------------------------------------------
`plans/evt-tail-wiring-plan.md` PART 2 proposed replacing sub-threshold *draws* with GPD draws.
That was implemented as an experiment **before** touching production and refuted:

| sampler | P(r<−0.05) | P(r<−0.07) | mean abs quantile error |
|---|---|---|---|
| student-t (current) | 0.00787 | 0.00199 | 0.007390 |
| replace draws with GPD draws | 0.00971 | 0.00228 | **0.009601 — worse** |
| empirical truth | 0.00476 | 0.00119 | 0 |

Replacing draws is worse because the *count* of tail draws still comes from the too-heavy body.
McNeil-Frey's actual use of the fit is **analytic**::

    P(r < x) = p_exc * (1 + xi*(thr - x)/scale)^(-1/xi)      for x < thr

and that is 5.4x closer to the empirical tail than the fitted student-t, which overstates the
crisis probability by 44-73%.

`_reference_tail_probability` below is that hand-written formula kept as the oracle: the
implementation is checked against the definition, not against a remembered constant.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import RegimeDistribution, _regime_is_bounded


def _fit_gpd(ret: np.ndarray) -> dict[str, float]:
    """Fit the POT model the way `run_monte_carlo` does, and return its inputs."""
    from scipy.stats import genpareto

    thr = float(np.percentile(ret, 5))
    exc = thr - ret[ret < thr]
    xi, _loc, scale = genpareto.fit(exc, floc=0)
    return {
        "xi": float(xi),
        "scale": float(scale),
        "threshold": thr,
        "rate": float((ret < thr).mean()),
    }


def _reference_tail_probability(p: dict[str, float], x: float) -> float:
    """McNeil & Frey (2000) POT tail probability — the definition, written out."""
    xi, scale, thr, rate = p["xi"], p["scale"], p["threshold"], p["rate"]
    if x >= thr:
        return float("nan")
    base = 1.0 + xi * (thr - x) / scale
    if base <= 0:
        return 0.0
    if abs(xi) < 1e-8:
        return rate * float(np.exp(-(thr - x) / scale))
    return rate * base ** (-1.0 / xi)


def _contaminated() -> np.ndarray:
    """A regime whose tail is heavier than a fitted student-t assumes."""
    rng = np.random.default_rng(0)
    return np.concatenate([rng.normal(-0.0005, 0.012, 800), -np.abs(rng.normal(0, 0.05, 40))])


def _fitted(ret: np.ndarray) -> RegimeDistribution:
    p = _fit_gpd(ret)
    return RegimeDistribution(
        evt_fitted=True,
        evt_xi=p["xi"],
        evt_scale=p["scale"],
        evt_threshold=p["threshold"],
        evt_exceedance_rate=p["rate"],
    )


# ---------------------------------------------------------------------------
# 1. the value is finally read, and it is the right value
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("x", [-0.04, -0.05, -0.06, -0.07, -0.09])
def test_tail_probability_matches_the_definition(x: float) -> None:
    """The implementation must equal the hand-written McNeil-Frey formula.

    Falsified by any change to the algebra (sign error, wrong exponent, dropped rate).
    """
    ret = _contaminated()
    p = _fit_gpd(ret)
    d = _fitted(ret)
    assert d.tail_probability(x) == pytest.approx(_reference_tail_probability(p, x), rel=1e-9)


def test_tail_probability_beats_the_fitted_student_t() -> None:
    """The whole justification: this form must be CLOSER to the empirical tail than student-t.

    If it were not, reading the fit would be decoration and the honest move would be to delete
    the fit rather than wire it.
    """
    from scipy.stats import t as t_dist

    ret = _contaminated()
    d = _fitted(ret)
    df, mu, sd = 5.0, float(ret.mean()), float(ret.std())

    levels = [-0.04, -0.05, -0.06, -0.07, -0.09]
    gpd_err = np.mean([abs(d.tail_probability(x) - float((ret <= x).mean())) for x in levels])
    t_err = np.mean(
        [abs(float(t_dist.cdf(x, df, loc=mu, scale=sd)) - float((ret <= x).mean())) for x in levels]
    )

    assert gpd_err < t_err, f"GPD error {gpd_err:.6f} is not better than student-t {t_err:.6f}"
    assert t_err / gpd_err > 2.0, (
        f"only {t_err / gpd_err:.1f}x better; the measurement recorded 5.4x, so either the fit "
        "or the fixture has changed"
    )


def test_replacement_draws_would_have_been_worse() -> None:
    """Pin the refutation: the draws approach the plan proposed is WORSE than student-t.

    Kept as a test so nobody re-proposes it. If this ever flips, the decision deserves redoing
    on fresh measurements rather than on this record.
    """
    from scipy.stats import genpareto
    from scipy.stats import t as t_dist

    ret = _contaminated()
    p = _fit_gpd(ret)
    df, mu, sd = 5.0, float(ret.mean()), float(ret.std())
    levels = [0.01, 0.005, 0.001]
    truth = np.quantile(ret, levels)
    n = 200_000

    base = t_dist.rvs(df, loc=mu, scale=sd, size=n, random_state=np.random.default_rng(2))
    replaced = base.copy()
    mask = replaced < p["threshold"]
    replaced[mask] = p["threshold"] - genpareto.rvs(
        p["xi"],
        loc=0,
        scale=p["scale"],
        size=int(mask.sum()),
        random_state=np.random.default_rng(3),
    )

    base_err = np.abs(np.quantile(base, levels) - truth).mean()
    repl_err = np.abs(np.quantile(replaced, levels) - truth).mean()
    assert repl_err > base_err, (
        "replacing draws is no longer worse than student-t; the PART 0.9 measurement that "
        "redirected this work would need revisiting"
    )


# ---------------------------------------------------------------------------
# 2. the three answers are distinguishable: not fitted / bounded / real value
# ---------------------------------------------------------------------------


def test_not_fitted_returns_none_not_zero() -> None:
    """`None` means "no fit", and must not be confused with a probability of zero.

    A zero would read as "the tail is impossible"; `None` reads as "unknown", which is true.
    """
    d = RegimeDistribution()
    assert d.evt_fitted is False
    assert d.tail_probability(-0.10) is None


def test_above_the_threshold_returns_none() -> None:
    """At or above the threshold the GPD carries no information about the body."""
    ret = _contaminated()
    d = _fitted(ret)
    assert d.tail_probability(d.evt_threshold) is None
    assert d.tail_probability(d.evt_threshold + 0.01) is None


def test_a_bounded_tail_returns_zero_where_its_support_has_ended() -> None:
    """With xi<0 the loss support ends at ``thr + scale/xi``; beyond that the probability is 0.

    Measured on the real daily cache: both fitted regimes had xi<0, and their support boundary
    (-0.0156 for `low_return`) sits BELOW its threshold (-0.0121) — so P(r < -5%) is exactly 0
    because the fit says that loss cannot happen, not because the fit is missing. That is why a
    zero must be distinguishable from "not fitted".

    Two corrections this test itself needed, recorded because they are the trap:
    the boundary is ``thr + scale/xi``, **not** ``thr - scale/xi`` (I had the sign wrong, and
    the wrong formula put the boundary above the threshold and made the fixture look invalid);
    and ``x >= thr`` returns ``None`` *before* the support check, so a point above the
    threshold is never a zero regardless of where the support ends.
    """
    xi, scale, thr = -0.7786, 0.002785, -0.012060
    assert xi < 0, "this fixture is for the bounded case"
    d = RegimeDistribution(
        evt_fitted=True,
        evt_xi=xi,
        evt_scale=scale,
        evt_threshold=thr,
        evt_exceedance_rate=0.0528,
    )
    bound = thr + scale / xi  # base = 0 here; below it the fitted loss cannot reach
    assert bound < thr, "a bounded GPD's support must end below its (negative) threshold"

    # beyond the support, and below the threshold -> a real zero
    assert d.tail_probability(bound - 0.001) == 0.0
    assert d.tail_probability(-0.05) == 0.0
    # inside the support, below the threshold -> a real positive number
    inside = d.tail_probability((bound + thr) / 2)
    assert inside is not None and inside > 0.0
    # at the threshold -> None: the GPD says nothing about the body
    assert d.tail_probability(thr) is None
    # a second bounded fit, different parameters, same three-way behaviour
    wide = RegimeDistribution(
        evt_fitted=True,
        evt_xi=-0.5,
        evt_scale=0.005,
        evt_threshold=-0.02,
        evt_exceedance_rate=0.05,
    )
    wbound = wide.evt_threshold + wide.evt_scale / wide.evt_xi  # = -0.03
    assert wide.tail_probability(wbound - 0.001) == 0.0
    w_inside = wide.tail_probability(-0.025)
    assert w_inside is not None and w_inside > 0.0


def test_regime_is_bounded_flags_the_xi_sign() -> None:
    """The bounded/unbounded distinction is what makes a 0.0 readable."""
    from operator1.models.monte_carlo import MonteCarloResult

    r = MonteCarloResult()
    r.regime_distributions["bnd"] = RegimeDistribution(
        evt_fitted=True, evt_xi=-0.5, evt_scale=0.01, evt_threshold=-0.02, evt_exceedance_rate=0.05
    )
    r.regime_distributions["hv"] = RegimeDistribution(
        evt_fitted=True, evt_xi=0.2, evt_scale=0.01, evt_threshold=-0.02, evt_exceedance_rate=0.05
    )
    r.regime_distributions["unfit"] = RegimeDistribution()
    assert _regime_is_bounded(r, "bnd") is True
    assert _regime_is_bounded(r, "hv") is False
    assert _regime_is_bounded(r, "unfit") is False


def test_the_exponential_limit_is_handled() -> None:
    """xi -> 0 is the exponential tail; the formula divides by xi, so it needs its own branch."""
    d = RegimeDistribution(
        evt_fitted=True, evt_xi=0.0, evt_scale=0.01, evt_threshold=-0.03, evt_exceedance_rate=0.05
    )
    got = d.tail_probability(-0.05)
    assert got is not None and got > 0
    # `(thr - x) / scale` = (-0.03 - (-0.05)) / 0.01 = +2, so `rate * exp(-2)`; my first version
    # of this expectation wrote the difference the wrong way round and asserted 0.369.
    expected = 0.05 * float(np.exp(-(d.evt_threshold - (-0.05)) / d.evt_scale))
    assert got == pytest.approx(expected)


def test_degenerate_scale_returns_none() -> None:
    """A non-positive scale cannot define a distribution; the caller must be told, not given a number."""
    d = RegimeDistribution(
        evt_fitted=True, evt_xi=0.1, evt_scale=0.0, evt_threshold=-0.03, evt_exceedance_rate=0.05
    )
    assert d.tail_probability(-0.05) is None
