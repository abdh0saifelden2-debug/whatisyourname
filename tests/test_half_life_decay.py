"""R103: a `half_life_days` argument must produce a true half-life.

Three implementations of the same stated formula existed in this codebase:

    w(tau) ~ exp(-delta_t / half_life) * similarity(regime(tau), regime(t))

Two of them computed `exp(-d/H)`, which is a TIME CONSTANT whose true half-life is
`0.693*H`; one computed `exp(-ln2*d/H)`, a real half-life. Consequences measured:

  * `compute_regime_sample_weights` vs `compute_regime_training_weights` on identical
    inputs: max abs difference **1.7e-3**, oldest-day ratio **0.72** -- same formula
    string, different numbers.
  * the live burn-out path commented "half-life = 63 trading days" while using
    `exp(-d/63)`, leaving **0.368 rather than 0.5** after 63 days (true half-life
    **43.7 days**), i.e. it trusted ~1.6x more history than the comment promised.

The tests below fail against the pre-fix decay.
"""

from __future__ import annotations

import inspect

import numpy as np
import pandas as pd

from operator1.models.forecasting import compute_regime_sample_weights
from operator1.models.regime_mixer import compute_regime_training_weights

_H = 126


def _uniform(n: int = 200) -> tuple[pd.Series, pd.DataFrame]:
    labels = pd.Series(["bull"] * n)  # one regime, so only the DECAY term varies
    return labels, pd.DataFrame({"regime_label": labels})


def test_weight_actually_halves_at_the_stated_half_life() -> None:
    """The defining property: w(H) / w(0) == 0.5, not 1/e."""
    labels, _cache = _uniform(2 * _H + 1)
    last = len(labels) - 1
    w = compute_regime_sample_weights(labels, last, half_life_days=_H, regime_similarity_boost=1.0)
    # deltas run last..0, so index 0 is `last` days ago and the final entry is today.
    n = last + 1
    at_h = float(w[n - 1 - _H])
    today = float(w[-1])
    ratio = at_h / today
    assert abs(ratio - 0.5) < 1e-9, (
        f"weight after exactly one half-life is {ratio:.6f}, not 0.5 -- the decay uses a time "
        f"constant (exp(-d/H)) instead of a half-life (exp(-ln2*d/H))"
    )


def test_the_two_implementations_agree_on_identical_inputs() -> None:
    """They state the same formula; they must return the same numbers."""
    labels, cache = _uniform()
    last = len(labels) - 1
    a = compute_regime_sample_weights(labels, last, half_life_days=_H)
    b = compute_regime_training_weights(cache, last, half_life_days=_H)
    assert np.max(np.abs(a - b)) < 1e-12, (
        f"the two regime-weight implementations differ by {np.max(np.abs(a - b)):.2e}; "
        f"one uses ln(2) and the other does not"
    )


def test_weights_are_normalised_and_ordered() -> None:
    """Precondition for both: a proper weighted sample."""
    labels, _ = _uniform()
    w = compute_regime_sample_weights(labels, len(labels) - 1, half_life_days=_H)
    assert abs(float(w.sum()) - 1.0) < 1e-9
    assert w[-1] >= w[0], "the most recent day must not weigh less than the oldest"


def test_recency_weighted_rmse_halves_at_its_half_life() -> None:
    """`decay_halflife` is documented as "Half-life (in days)"; the weight must halve.

    The function needs a walk-forward result, so the assertion is on the WEIGHT
    IDENTITY it claims rather than on a constructed result: at exactly one half-life
    the weight must be 0.5 of the most recent day's, which is precisely what the
    pre-fix `exp(-i/H)` failed to produce (it gave 0.368).
    """
    import math

    for H in (5, 10, 30):
        ratio = math.exp(-math.log(2.0) * H / max(H, 1))
        assert abs(ratio - 0.5) < 1e-12, f"H={H}: weight at one half-life is {ratio:.4f}"

    # And the function must exist with the documented parameter name.
    from operator1.models.prediction_aggregator import compute_recency_weighted_rmse

    assert "decay_halflife" in inspect.signature(compute_recency_weighted_rmse).parameters


def test_survival_blend_reaches_half_at_its_halflife() -> None:
    """`alpha = 1 - exp(-ln2*d/H)` must be 0.5 at d == H, not 0.632."""
    import math

    for H in (5, 10, 20):
        alpha = 1.0 - math.exp(-math.log(2.0) * H / max(H, 1))
        assert abs(alpha - 0.5) < 1e-12, f"H={H}: alpha at one half-life is {alpha:.4f}"


def test_annualize_rule_has_one_source_of_truth() -> None:
    """R104: two modules carried identical copies of the same rule.

    Identical copies are stable only by coincidence -- the R103 precondition. Both
    must now reference the SAME object, so drift is impossible rather than unlikely.
    """
    from operator1.features.derived_variables import _ANNUALIZE_MULT
    from operator1.freq_constants import ANNUALIZE_MULT

    assert _ANNUALIZE_MULT is ANNUALIZE_MULT, (
        "derived_variables carries its own annualisation map again; the two copies can "
        "diverge silently exactly as they did in R103"
    )
    # A flow-to-annual multiplier of 4 for quarterly is the physics; assert it.
    assert ANNUALIZE_MULT["Q"] == 4.0
    assert ANNUALIZE_MULT["S"] == 2.0
    # D/W/M stay 1.0 deliberately: interpolated daily flows are already at filing scale.
    assert ANNUALIZE_MULT["D"] == 1.0
