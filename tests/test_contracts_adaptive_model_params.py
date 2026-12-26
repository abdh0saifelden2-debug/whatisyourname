"""R337: hundred-and-second contract -- `adaptive_model_params`' two split/spread rules,
and the two corrections the code already records (R144 and R145).

The module docstring states the approach ("Replaces fixed model hyperparameters with
data-derived values using established statistical and control-theory methods"), and the
two functions state their formulas with the corrections in-line:

    compute_adaptive_split:  test_frac = c / sqrt(n_eff), clamped to [0.10, 0.30]
                             -> train fraction in [0.70, 0.90]
    compute_bootstrap_spread: sigma_robust = IQR / 1.349  (R144: `1.35 * IQR` was
                             wrong by 1.82x);  spread = sigma_robust * 1.645 / 2.0

Measured and pinned:

* `compute_adaptive_split`: the returned fraction is always in **[0.70, 0.90]**, the
  **clamp** holds at both ends (`n_eff <= 4` -> 0.70; `n_eff = 2000` -> 0.90), the
  **per-model constant** decides the middle (`tree` c=3.0: n=200 -> **0.788**, n=400 ->
  **0.85**; `lstm` c=3.5: n=200 -> 0.753, n=400 -> 0.825), and an **unknown model type
  uses c=2.5** (n=200 -> 0.823). The R145 note in the docstring says 0.85 is reached at
  n=400, not 200 -- measured, and the test pins it;
* `compute_bootstrap_spread`: **fewer than 2 models falls back to `|value| * default`**
  (`{}` -> 0.0, `{a: 100}` -> 10.0, with `default_spread_pct=0.2` -> 20.0); NaN values
  are skipped (a NaN plus one value falls back to the default, all-NaN -> 0.0); the IQR
  path uses **`IQR / 1.349`** and `* 1.645 / 2.0` (measured 6.097 for `[90, 100, 110]`,
  equal to the formula); and the result is **floored at `|mean| * 0.001`** (identical
  models -> 0.1).

**The discriminating case is the IQR conversion.** A body that multiplied by 1.35 (the
R144 defect) still returns a positive half-width of the right type and would **overstate
every prediction interval by 1.82x**; and a body that omitted the `[0.70, 0.90]` clamp
would return a train fraction below 0.70 for a small sample. The clauses pin both.

NOT pinned here: the other fifteen calibrators (Kish ESS, PID gains, copula contagion,
Amihud participation, Garman-Klass, MC paths, conformal width, Hurst, ...), each of which
reads its own inputs and has its own ledger rows (R144/R145/R148).
"""

from __future__ import annotations

import math

import numpy as np

from operator1.analysis.adaptive_model_params import (
    _SPLIT_C,
    compute_adaptive_split,
    compute_bootstrap_spread,
)
from operator1.contracts import Contract, ContractViolation


def _ensures_split(args, _kwargs, result) -> bool:
    n_eff = args[0]
    model_type = args[1] if len(args) > 1 else "tree"
    if not isinstance(result, float):
        return False
    # THE RULE: the train fraction lives in [0.70, 0.90]
    if not (0.70 - 1e-9 <= result <= 0.90 + 1e-9):
        return False
    c = _SPLIT_C.get(model_type, 2.5)
    test_frac = max(0.10, min(0.30, c / math.sqrt(max(n_eff, 4))))
    return abs(result - round(1.0 - test_frac, 3)) < 1e-9


def _ensures_spread(args, _kwargs, result) -> bool:
    predictions = args[0]
    default_pct = args[1] if len(args) > 1 else 0.10
    if not isinstance(result, float):
        return False
    vals = [v for v in (predictions or {}).values() if not math.isnan(v)]
    if len(vals) < 2:
        if not predictions:
            return result == 0.0
        if not vals:
            return result == 0.0
        return abs(result - abs(vals[0]) * default_pct) < 1e-9
    arr = np.array(vals)
    iqr = float(np.percentile(arr, 75)) - float(np.percentile(arr, 25))
    # THE RULE (R144): sigma = IQR / 1.349, NOT 1.35 * IQR
    spread = (iqr / 1.349) * 1.645 / 2.0
    return abs(result - max(spread, abs(float(np.mean(arr))) * 0.001)) < 1e-9


_SPLIT_NS = (4, 10, 100, 200, 400, 2000, 10000)
_SPLIT_CASES = [
    *((n, model) for n in _SPLIT_NS for model in ("tree", "lstm")),
    (200, "nope"),
    (0, "tree"),
    (-5, "tree"),
]
_SPREAD_CASES = (
    ({},),
    ({"a": 100.0},),
    ({"a": 100.0}, 0.2),
    ({"a": 100.0, "b": 100.0},),
    ({"a": 90.0, "b": 100.0, "c": 110.0},),
    ({"a": float("nan"), "b": 100.0},),
    ({"a": float("nan"), "b": float("nan")},),
)

SPLIT_CONTRACT = Contract(
    name="compute_adaptive_split", requires=None, ensures=_ensures_split, cases=_SPLIT_CASES
)
SPREAD_CONTRACT = Contract(
    name="compute_bootstrap_spread", requires=None, ensures=_ensures_spread, cases=_SPREAD_CASES
)


def test_the_two_contracts_hold():
    assert SPLIT_CONTRACT.check(compute_adaptive_split) == len(_SPLIT_CASES)
    assert SPREAD_CONTRACT.check(compute_bootstrap_spread) == len(_SPREAD_CASES)


def test_the_split_fraction_stays_in_the_documented_band():
    for n in (0, 4, 10, 100, 200, 400, 2000, 10000):
        got = compute_adaptive_split(n, "tree")
        assert 0.70 <= got <= 0.90, (n, got)


def test_the_split_reaches_eighty_five_percent_at_four_hundred_not_two_hundred():
    """R145's correction: 0.85 is reached at n_eff = 400, not 200."""
    assert compute_adaptive_split(200, "tree") == 0.788
    assert compute_adaptive_split(400, "tree") == 0.85
    assert compute_adaptive_split(2000, "tree") == 0.90
    assert compute_adaptive_split(4, "tree") == 0.70


def test_the_split_uses_the_per_model_constant_and_a_default_for_unknown():
    assert compute_adaptive_split(200, "lstm") == 0.753
    assert compute_adaptive_split(200, "nope") == 0.823


def test_the_spread_falls_back_to_the_default_with_fewer_than_two_models():
    assert compute_bootstrap_spread({}) == 0.0
    assert compute_bootstrap_spread({"a": 100.0}) == 10.0
    assert compute_bootstrap_spread({"a": 100.0}, 0.2) == 20.0
    assert compute_bootstrap_spread({"a": float("nan"), "b": 100.0}) == 10.0
    assert compute_bootstrap_spread({"a": float("nan"), "b": float("nan")}) == 0.0


def test_the_spread_divides_the_iqr_by_one_point_three_four_nine():
    """R144's correction: sigma = IQR / 1.349, not 1.35 * IQR (a 1.82x error)."""
    got = compute_bootstrap_spread({"a": 90.0, "b": 100.0, "c": 110.0})
    iqr = float(np.percentile([90.0, 100.0, 110.0], 75)) - float(
        np.percentile([90.0, 100.0, 110.0], 25)
    )
    assert abs(got - (iqr / 1.349) * 1.645 / 2.0) < 1e-9, got
    wrong = (1.35 * iqr) * 1.645 / 2.0
    assert abs(got - wrong) > 1.0, "the spread matches the R144 defect"


def test_the_spread_is_floored_at_one_tenth_of_a_percent_of_the_mean():
    assert compute_bootstrap_spread({"a": 100.0, "b": 100.0}) == 0.1


def test_the_contract_refuses_a_body_that_multiplies_the_iqr_by_one_point_three_five():
    def r144_body(model_predictions: dict[str, float], default_spread_pct: float = 0.10) -> float:
        """The pre-R144 body: `1.35 * IQR` called one sigma."""
        vals = [v for v in model_predictions.values() if not math.isnan(v)]
        if len(vals) < 2:
            return abs(vals[0]) * default_spread_pct if vals else 0.0
        arr = np.array(vals)
        iqr = float(np.percentile(arr, 75)) - float(np.percentile(arr, 25))
        sigma = 1.35 * iqr
        return max(sigma * 1.645 / 2.0, abs(float(np.mean(arr))) * 0.001)

    frame = {"a": 90.0, "b": 100.0, "c": 110.0}
    try:
        SPREAD_CONTRACT.check(r144_body)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 1.35x body.
        pass
    else:
        raise AssertionError("the clause accepted the 1.82x-wide IQR conversion")
    assert not _ensures_spread((frame,), {}, r144_body(frame)), (
        "the clause accepted the R144 defect"
    )
