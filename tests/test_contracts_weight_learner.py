"""R393: hundred-and-sixty-fifth to hundred-and-sixty-ninth contracts -- the read-side of
`forecasting.ExponentialGradientWeightLearner`, the online learner that produces the
per-regime ensemble weights and the Monte Carlo distributions.

Five accessors, each with a clause the docstring states:

**165 -- `_get_weights`** ("Get or initialize uniform weight vector for a regime").
Measured: an unseen regime is seeded **uniform** -- `1.0 / n_models` per model, summing
to exactly 1.0 -- the keys are `model_names` in **sorted** order, and **the same dict is
returned on every call** (it is initialised once, not re-created; the caller receives the
live vector).

**166 -- `get_regime_weights`** ("Return learned per-regime weight vectors"). Measured:
it returns **copies** -- mutating the returned nested dict does not touch the learner's
state -- and does so for every regime it has seen (`{}` before any update).

**167 -- `get_regime_distributions`** ("Return per-regime distribution parameters for a
specific variable... Filters stored actuals to the target variable only, preventing scale
contamination"). Measured: a regime with **fewer than 5** matching observations gets the
documented default `{"mean": 0.0, "std": 0.01, "n_obs": <count>}` (3 updates ->
`n_obs 3`, and a *different* variable name gets `n_obs 0`), the default target is
`return_1d`, and the std carries a **`max(std, 1e-6)` floor** so a degenerate regime
never publishes a zero spread. **The discriminating rule is the variable filter**: the
docstring says the filter exists so that `cash_and_equivalents ~30B` cannot mix with
`return_1d ~0.001` -- a body that ignored the filter would return the same distribution
for every variable name, which the clause refuses.

**168 -- `is_converged`** ("Check if weights have stabilized (mean delta below
threshold)"). Measured: it **requires at least `window` deltas** before answering at all
(4 deltas with the default `window=20` gives False even with `threshold=1e9`), it answers
**True** once the window is satisfied and the mean is below the threshold, and it answers
**False** when the mean is at or above it. **The discriminating case is the length
guard**: a body that skipped it would report convergence from the first step and stop the
burn-out early.

**169 -- `weight_stability`** ("Mean weight delta over the last 20 steps (lower = more
stable)"). Measured: an empty history is the sentinel **1.0** (not 0.0 -- "no evidence"
must not read as "perfectly stable"), and with deltas present it is the mean of the last
`min(20, len)` -- the last **20**, not all of them.

**Falsification** (against the real module, bytecode cleared): drop the variable filter,
drop the `is_converged` length guard, and return the internal dict from
`get_regime_weights` -> the corresponding tests fail.

Deliberately NOT pinned: `update` itself (it mixes the learning rate, the per-model
error and the weight clamping in one body -- a separate contract), `run_burnout` and
`run_forward_pass`.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.forecasting import ExponentialGradientWeightLearner

_NAMES = ["a", "b", "c"]


def _fresh(trained: bool = False) -> ExponentialGradientWeightLearner:
    learner = ExponentialGradientWeightLearner(list(_NAMES))
    if trained:
        for _ in range(3):
            learner.update("calm", {"a": 1.0, "b": 2.0, "c": 3.0}, 2.0, variable="return_1d")
    return learner


# ---------------------------------------------------------------- 165


def _ensures_get_weights(regime: str):
    def ensures(args, _kwargs, result) -> bool:
        if not isinstance(result, dict):
            return False
        # THE RULE: one weight per model name, in sorted order
        if list(result) != sorted(_NAMES):
            return False
        # THE RULE: an unseen regime is seeded uniform, summing to exactly 1.0
        expected = 1.0 / len(_NAMES)
        if any(abs(v - expected) > 1e-12 for v in result.values()):
            return False
        return abs(sum(result.values()) - 1.0) < 1e-12

    return ensures


_GET_WEIGHTS_CASES = (("calm",), (""))
GET_WEIGHTS_CONTRACT = Contract(
    name="_get_weights",
    requires=None,
    ensures=_ensures_get_weights("calm"),
    cases=_GET_WEIGHTS_CASES,
)


# ---------------------------------------------------------------- 166


def _ensures_get_regime_weights(learner):
    """Clause for a BOUND method: `check` calls `fn(*args)`, so the learner has to come
    from a per-learner factory rather than from a case tuple."""

    def ensures(args, _kwargs, result) -> bool:
        if not isinstance(result, dict):
            return False
        # THE RULE: every regime the learner has seen is reported
        if set(result) != set(learner._regime_weights):
            return False
        # THE RULE: nested copies, so a caller cannot mutate the learner's state
        return all(v is not learner._regime_weights[k] for k, v in result.items())

    return ensures


_EMPTY_CASES = ((),)


def regime_weights_contract(learner: ExponentialGradientWeightLearner) -> Contract:
    return Contract(
        name="get_regime_weights",
        requires=None,
        ensures=_ensures_get_regime_weights(learner),
        cases=_EMPTY_CASES,
    )


# ---------------------------------------------------------------- 167


def _ensures_get_distributions(learner):
    """Clause for the bound accessor: the variable comes from the case's args."""

    def ensures(args, _kwargs, result) -> bool:
        if not isinstance(result, dict):
            return False
        for regime, dist in result.items():
            if set(dist) != {"mean", "std", "n_obs"}:
                return False
            matches = [
                e
                for e in learner._regime_weighted_returns.get(regime, [])
                if isinstance(e, dict) and e.get("variable") == args[0]
            ]
            # THE RULE: fewer than five matching observations is the default, reported
            if dist["n_obs"] != len(matches):
                return False
            if len(matches) < 5:
                if dist["mean"] != 0.0 or dist["std"] != 0.01:
                    return False
                continue
            arr = np.array([e["actual"] for e in matches])
            if dist["mean"] != float(np.mean(arr)):
                return False
            # THE RULE: the std is floored at 1e-6 so a degenerate regime never publishes 0
            if dist["std"] != float(max(np.std(arr, ddof=1), 1e-6)):
                return False
        return True

    return ensures


_DIST_CASES = (("return_1d",), ("revenue",), ("",))


def dist_contract(learner: ExponentialGradientWeightLearner, variable: str) -> Contract:
    return Contract(
        name="get_regime_distributions",
        requires=None,
        ensures=_ensures_get_distributions(learner),
        cases=_DIST_CASES,
    )


# ---------------------------------------------------------------- 168


def _ensures_is_converged(learner):
    """Clause for the bound method: threshold and window arrive in the case's args."""

    def ensures(args, _kwargs, result) -> bool:
        if not isinstance(result, bool):
            return False
        threshold = args[0] if len(args) > 0 else 0.005
        window = args[1] if len(args) > 1 else 20
        deltas = learner._weight_deltas
        # THE RULE: fewer deltas than the window is not evidence of anything
        if len(deltas) < window:
            return result is False
        # THE RULE: otherwise it is exactly the mean of the last `window` deltas < threshold
        return result == (float(np.mean(deltas[-window:])) < threshold)

    return ensures


# (threshold, window) cases: a huge threshold makes the guard the ONLY thing that can
# say False, so a body without the length guard is caught.
_CONVERGED_CASES = ((0.005, 20), (1e9, 20), (1e9, 2), (0.0, 2))


def converged_contract(learner: ExponentialGradientWeightLearner) -> Contract:
    return Contract(
        name="is_converged",
        requires=None,
        ensures=_ensures_is_converged(learner),
        cases=_CONVERGED_CASES,
    )


# ---------------------------------------------------------------- 169


def _ensures_stability(learner):
    def ensures(args, _kwargs, result) -> bool:
        if not isinstance(result, float):
            return False
        deltas = learner._weight_deltas
        # THE RULE: no history is the 1.0 sentinel, not 0.0
        if not deltas:
            return result == 1.0
        # THE RULE: the mean over the last min(20, len) deltas
        window = min(20, len(deltas))
        return result == float(np.mean(deltas[-window:]))

    return ensures


def stability_contract(learner: ExponentialGradientWeightLearner) -> Contract:
    return Contract(
        name="weight_stability",
        requires=None,
        ensures=_ensures_stability(learner),
        cases=_EMPTY_CASES,
    )


def test_the_five_accessor_contracts_hold():
    assert GET_WEIGHTS_CONTRACT.check(_fresh()._get_weights) == len(_GET_WEIGHTS_CASES)
    for learner in (_fresh(), _fresh(trained=True)):
        assert regime_weights_contract(learner).check(learner.get_regime_weights) == len(
            _EMPTY_CASES
        )
        assert converged_contract(learner).check(learner.is_converged) == len(_CONVERGED_CASES)
        for variable in ("return_1d", "revenue", ""):
            assert dist_contract(learner, variable).check(learner.get_regime_distributions) == len(
                _DIST_CASES
            )
        assert _ensures_stability(learner)((), {}, learner.weight_stability)


def test_an_unseen_regime_is_seeded_uniform_and_returned_live():
    learner = ExponentialGradientWeightLearner(list(_NAMES))
    weights = learner._get_weights("calm")
    assert list(weights) == ["a", "b", "c"], "sorted model names"
    assert all(abs(v - 1.0 / 3) < 1e-12 for v in weights.values())
    assert abs(sum(weights.values()) - 1.0) < 1e-12
    assert learner._get_weights("calm") is weights, "initialised once, not re-created"


def test_get_regime_weights_returns_copies():
    learner = _fresh(trained=True)
    returned = learner.get_regime_weights()
    assert set(returned) == {"calm"}
    returned["calm"]["a"] = 99.0
    assert learner.get_regime_weights()["calm"]["a"] != 99.0, (
        "the learner's state must be untouchable"
    )
    assert ExponentialGradientWeightLearner(list(_NAMES)).get_regime_weights() == {}


def test_get_regime_distributions_filters_by_variable():
    """The discriminating rule: 30B balance-sheet actuals must not mix with 0.001 returns."""
    learner = _fresh(trained=True)
    target = learner.get_regime_distributions("return_1d")
    other = learner.get_regime_distributions("revenue")
    assert target["calm"]["n_obs"] == 3
    assert other["calm"]["n_obs"] == 0, "the filter really counts only the matching variable"
    assert target["calm"] == {"mean": 0.0, "std": 0.01, "n_obs": 3}, "below five -> the default"
    assert learner.get_regime_distributions()["calm"]["n_obs"] == 3, "default target is return_1d"
    assert learner.get_regime_distributions("")["calm"]["n_obs"] == 0


def test_is_converged_needs_a_full_window_before_answering():
    """The discriminating rule: no convergence verdict without `window` deltas."""
    learner = _fresh(trained=True)
    assert len(learner._weight_deltas) == 3 < 20
    assert learner.is_converged(threshold=1e9) is False, "3 deltas cannot satisfy window=20"
    assert learner.is_converged(threshold=1e9, window=2) is True
    assert learner.is_converged(threshold=0.0, window=2) is False


def test_weight_stability_is_the_last_twenty_mean_and_sentinels_at_one():
    """The discriminating rule: an empty history is 1.0, never 0.0."""
    fresh = _fresh()
    assert fresh.weight_stability == 1.0, "no evidence must not read as perfectly stable"
    learner = _fresh(trained=True)
    deltas = learner._weight_deltas
    assert learner.weight_stability == float(np.mean(deltas[-min(20, len(deltas)) :]))


def test_the_contracts_refuse_the_three_broken_shapes():
    class Unfiltered(ExponentialGradientWeightLearner):
        def get_regime_distributions(self, variable: str = "return_1d"):
            """The broken shape: the variable filter dropped."""
            out: dict[str, dict[str, float]] = {}
            for regime, entries in self._regime_weighted_returns.items():
                out[regime] = {"mean": 0.0, "std": 0.01, "n_obs": len(entries)}
            return out

        def is_converged(self, threshold: float = 0.005, window: int = 20) -> bool:
            """The broken shape: the length guard dropped."""
            return float(np.mean(self._weight_deltas)) < threshold

        def get_regime_weights(self) -> dict[str, dict[str, float]]:
            """The broken shape: the internal dict handed out."""
            return self._regime_weights

    broken = Unfiltered(list(_NAMES))
    for _ in range(3):
        broken.update("calm", {"a": 1.0, "b": 2.0, "c": 3.0}, 2.0, variable="return_1d")

    # the filter is gone: a different variable name still reports 3 observations
    assert broken.get_regime_distributions("revenue")["calm"]["n_obs"] == 3
    assert broken.is_converged(threshold=1e9) is True, "no window guard"
    assert broken.get_regime_weights() is broken._regime_weights

    for contract, check_fn in (
        (dist_contract(broken, "revenue"), broken.get_regime_distributions),
        (converged_contract(broken), broken.is_converged),
        (regime_weights_contract(broken), broken.get_regime_weights),
    ):
        try:
            contract.check(check_fn)
        except (ContractViolation, TypeError):
            # INTENTIONAL: each clause must refuse its broken shape.
            pass
        else:
            raise AssertionError(f"the clause accepted the broken body for {contract.name}")
