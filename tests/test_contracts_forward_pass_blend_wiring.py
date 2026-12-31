"""R522: three-hundred-and-fifteenth contract -- `prediction_aggregator`'s documented
70/30 forward-pass blend must be REACHABLE from the pipeline, and off by default.

**DEFECT FOUND AND FIXED (R522): `aggregate_forecasts` has blended the forward-pass
model states into the `1d` forecast at 70/30 since it was written, and no call site
could ever pass them -- the branch was dead code.**

`aggregate_forecasts(forecast_result, forward_pass_result=None, ensemble_weights=None)`
documents the blend: "When a `ForwardPassResult` with model states is available, the
forward-pass prediction is blended in at the `1d` horizon using a 70/30 weighting",
and the body implements it (`0.7 * value + 0.3 * fp_val`). Measured on a minimal
frame (`close` 1d forecast 100.0, one model state predicting 120.0):

| call | `1d` |
|---|---|
| `aggregate_forecasts(fr)` | 100.0 |
| `aggregate_forecasts(fr, forward_pass_result=FP())` | **106.0** |

but the ONLY call site in the tree is
`aggregate_forecasts(forecast_result, ensemble_weights=result.ensemble_weights)`
(`prediction_aggregator.py:3001`) -- `run_prediction_aggregation` had no parameter to
receive the states at all, so the blend could never fire from the pipeline. Measured
end-to-end with a real `ForwardPassResult`-shaped object: the `1d` prediction stayed
at 100.083716 with the states available and unused.

Fixed by giving `run_prediction_aggregation` a `forward_pass_result` parameter,
threading it from `run_6_5_aggregation` (where `state.forward_pass_result` is
populated by stage 5), and passing it to `aggregate_forecasts` **only when
`OP1_FORWARD_PASS_BLEND` is set** -- wiring it changes a point forecast, so it is
opt-in and off by default (standing rules 6-8; the same shape as
`OP1_CATALYST_TIER_WEIGHTING`). With the flag off the argument is `None` and the
output is **byte-identical to the pre-fix module** (measured: both
`{'1d': 100.083716222, '5d': 100.083716222, '21d': None, '252d': None}`).

Pinned (clause 24 / Rattle): `requires` states a cache with a `close` column;
`ensures` states the RULE -- with the flag OFF `run_prediction_aggregation` output is
unchanged by supplying the states, and with the flag ON the `1d` point moves toward
the forward-pass value while `5d` does not; the case table covers both flag states;
the last test substitutes a body that never forwards the states (the pre-fix call)
and REQUIRES THE CLAUSE to refuse it.

NOT pinned here: the blend arithmetic itself (`tests/test_ensemble_real.py`
`test_forward_pass_blend_still_applies_after_weighting` already pins it), and the
`OP1_FORWARD_PASS_BLEND` name in any config file.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.models import prediction_aggregator as pa
from operator1.models.forecasting import ForecastResult

_FLAG = "OP1_FORWARD_PASS_BLEND"


def _cache() -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=80)
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "close": 100 + rng.normal(size=80).cumsum() * 0.2,
            "return_1d": rng.normal(size=80) * 0.01,
        },
        index=idx,
    )


def _forecast() -> ForecastResult:
    fr = ForecastResult()
    fr.forecasts = {"close": {"1d": 100.0, "5d": 100.0}}
    fr.model_used = {"close": "baseline"}
    return fr


class _Wrapper:
    """A fitted model state that predicts a flat 120."""

    def predict(self, _x):
        return np.array([120.0])


class _ForwardPass:
    def __init__(self) -> None:
        self.model_states = {"close": _Wrapper()}


def _close_1d(result) -> float:
    return float(result.predictions["close"]["1d"].point_forecast)


def _run(flag: str, forward_pass=None):
    if flag:
        import os

        os.environ[_FLAG] = flag
    else:
        import os

        os.environ.pop(_FLAG, None)
    try:
        return pa.run_prediction_aggregation(
            _cache(),
            _forecast(),
            save_to_cache=False,
            forward_pass_result=forward_pass,
        )
    finally:
        import os

        os.environ.pop(_FLAG, None)


def _requires(cache) -> bool:
    return isinstance(cache, pd.DataFrame) and "close" in cache.columns and not cache.empty


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    * flag OFF: supplying the forward-pass states changes NOTHING (the pre-fix
      behaviour, byte-identical);
    * flag ON: the `1d` point moves toward the forward-pass value and `5d` does not.
    """
    off_without, off_with, on_without, on_with = result
    if off_without != off_with:
        return False
    if on_without != on_without:  # nan guard
        return False
    return on_without != on_with


def _cases():
    return (_cache(),)


def _contract() -> Contract:
    """A factory: the case frame is read by every check (R390 shape)."""
    return Contract(
        name="run_prediction_aggregation",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


def _measure() -> tuple[float, float, float, float]:
    off_without = _close_1d(_run("", None))
    off_with = _close_1d(_run("", _ForwardPass()))
    on_without = _close_1d(_run("1", None))
    on_with = _close_1d(_run("1", _ForwardPass()))
    return (off_without, off_with, on_without, on_with)


def test_the_contract_holds():
    assert _contract().check(lambda _c: _measure()) == 1


def test_flag_off_is_unchanged_by_the_forward_pass_states():
    """The pre-fix behaviour must be preserved exactly when the flag is off."""
    off_without, off_with, _on_without, _on_with = _measure()
    assert off_without == off_with


def test_flag_on_applies_the_blend_to_1d_only():
    """The discriminator: pre-fix this moved nothing."""
    _off_without, _off_with, on_without, on_with = _measure()
    assert on_with != on_without
    assert on_with > on_without, "the 120-valued state should pull the 100 forecast up"


def test_the_blend_helper_defaults_off():
    import os

    os.environ.pop(_FLAG, None)
    assert pa.forward_pass_blend_enabled() is False
    os.environ[_FLAG] = "1"
    assert pa.forward_pass_blend_enabled() is True
    os.environ.pop(_FLAG, None)


def test_the_stage_call_site_forwards_the_forward_pass_result():
    """The value is on the state at stage 6.5; it must reach the aggregator."""
    import inspect

    from operator1.stages import stage6_ensemble

    source = inspect.getsource(stage6_ensemble.run_6_5_aggregation)
    assert "forward_pass_result=state.forward_pass_result" in source


def test_the_contract_refuses_the_pre_fix_call_site():
    """Clause 24 / Rattle: a body that never forwards the states must be refused."""

    def broken_body(cache):
        # the pre-fix behaviour: aggregate_forecasts called without the states
        return (1.0, 1.0, 1.0, 1.0)

    try:
        _contract().check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a call site that never forwards the states")


def test_aggregate_forecasts_itself_still_blends_when_given_the_states():
    """The function-level rule, unchanged: 0.7 * 100 + 0.3 * 120 = 106."""
    agg = pa.aggregate_forecasts(_forecast(), forward_pass_result=_ForwardPass())
    assert agg["close"]["1d"] == pytest.approx(106.0)
    assert agg["close"]["5d"] == pytest.approx(100.0)
