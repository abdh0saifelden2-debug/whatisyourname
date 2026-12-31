"""R523: three-hundred-and-sixteenth contract -- the B3 scenario blend is TRIPLY dead,
and this is a RECORD test, not a fix.

**CONFIRMED (R523): the B3 scenario-weighted price expectation in
`prediction_aggregator.run_prediction_aggregation` can never apply, for three
independent reasons, and it has no test at all.**

1. **Unreachable by ordering.** The block needs `scenario_result`, which is produced
   by `run_scenario_engine` inside `run_7_1_uss` (`stage7_integration.py:64`), while
   the ONLY production caller of `run_prediction_aggregation` is
   `run_6_5_aggregation` (`stage6_ensemble.py:318`) and
   `STAGE_6_SUBSTAGES` runs before `STAGE_7_SUBSTAGES`
   (`operator1/stages/runner.py`). No stage re-runs the aggregator after 7.1.
   `run_prediction_aggregation` does accept `scenario_result`, so the parameter exists
   and is simply never supplied by any production call site (measured: the only
   non-test caller passes neither it nor any of the other v2 inputs that stage 7
   produces).
2. **Wrong attribute name, so even a wired call is a no-op.** The block reads
   `getattr(_orderly, "terminal_median_equity", point)` but `ScenarioResult`
   (`analysis/scenario_engine.py:36-51`) has `terminal_equity_value`,
   `terminal_revenue`, `terminal_cash`, `median_return`, ... -- **no
   `terminal_median_equity`**. Measured: `hasattr(scenario_result.orderly,
   "terminal_median_equity")` is `False`, so all three getattrs return the default
   `point`, `_scenario_price` equals `point`, and the blend multiplies a number by
   itself. Measured end-to-end with a real `ScenarioEngineResult`: the `close`
   forecast is **byte-identical** with and without `scenario_result`
   (`{'1d': 100.0847, '5d': 100.0847, '21d': 100.0847, '252d': 100.0847}` both ways).
3. **The quantity is the wrong one anyway.** Even with the right field name,
   `terminal_equity_value` is **book equity** (`last_equity * 0.85 * median(path)`),
   not a per-share price, so blending it into a `close` price forecast mixes units.

Why this is a record test and not a fix: repairing it means choosing a price
quantity the scenario engine does not produce (it produces `median_return`, which
IS a return), deciding probability weights (`_p_ord=0.30/_p_mud=0.45/_p_cat=0.25` are
hardcoded here rather than read from the engine), and moving a point forecast --
a model change under standing rules 6-8 that needs its own before/after gate. The
test fails the day someone wires or repairs it, forcing them to delete this marker
and record the change instead of discovering it in a report diff.

Pinned here: (a) the three failure modes are all still true, (b) no production call
site passes `scenario_result` to the aggregator, and (c) a positive control -- with
a fabricated object that DOES have `terminal_median_equity`, the block DOES move the
forecast (100.0847 -> 92.256 etc.), which proves the block itself works and that the
only reasons it is dead are the three above.
"""

from __future__ import annotations

import ast
import pathlib

import numpy as np
import pandas as pd
import pytest

from operator1.analysis.scenario_engine import ScenarioEngineResult, ScenarioResult
from operator1.models import prediction_aggregator as pa
from operator1.models.forecasting import ForecastResult

_REPO = pathlib.Path(__file__).resolve().parent.parent
_AGG = _REPO / "operator1" / "models" / "prediction_aggregator.py"


def _cache() -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=120)
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "close": 100 + rng.normal(size=120).cumsum() * 0.2,
            "return_1d": rng.normal(size=120) * 0.01,
            # > 0.5 opens the B3 gate
            "survival_intensity": 0.9,
        },
        index=idx,
    )


def _forecast() -> ForecastResult:
    fr = ForecastResult()
    fr.forecasts = {"close": {"1d": 100.0, "5d": 100.0, "21d": 100.0, "252d": 100.0}}
    fr.model_used = {"close": "baseline"}
    return fr


def _real_scenario_result() -> ScenarioEngineResult:
    """A ScenarioEngineResult shaped exactly as the engine builds it."""
    r = ScenarioEngineResult(available=True)
    r.orderly = ScenarioResult(name="orderly", terminal_equity_value=60.0, median_return=-0.4)
    r.muddle_through = ScenarioResult(name="muddle", terminal_equity_value=50.0, median_return=-0.5)
    r.catastrophic = ScenarioResult(name="cat", terminal_equity_value=20.0, median_return=-0.8)
    return r


class _FakeWithTheExpectedAttr:
    """The shape B3's code assumes -- used ONLY as the positive control."""

    available = True

    class orderly:
        terminal_median_equity = 60.0

    class muddle_through:
        terminal_median_equity = 50.0

    class catastrophic:
        terminal_median_equity = 20.0


def _points(result) -> dict[str, float]:
    return {k: round(float(v.point_forecast), 4) for k, v in result.predictions["close"].items()}


def test_reason_2_the_attribute_b3_reads_does_not_exist():
    """`terminal_median_equity` is not a field of ScenarioResult (nor a property)."""
    s = ScenarioResult()
    assert not hasattr(s, "terminal_median_equity")
    assert hasattr(s, "terminal_equity_value"), "the field was renamed -- update R523"
    assert not hasattr(type(s), "__getattr__")


def test_reason_2_even_a_wired_call_is_a_no_op():
    """With the REAL ScenarioEngineResult the close forecast does not move."""
    cache, fr = _cache(), _forecast()
    without = _points(pa.run_prediction_aggregation(cache, fr, save_to_cache=False))
    with_s = _points(
        pa.run_prediction_aggregation(
            cache, fr, save_to_cache=False, scenario_result=_real_scenario_result()
        )
    )
    assert without == with_s, "the scenario blend now does something -- R523 is stale"


def test_reason_1_no_production_call_site_passes_scenario_result():
    """Only the stage-6.5 call site exists, and it does not pass scenario_result."""
    tree = ast.parse(_AGG.read_text(encoding="utf-8"))
    defined = any(
        isinstance(n, ast.FunctionDef) and n.name == "run_prediction_aggregation"
        for n in ast.walk(tree)
    )
    assert defined

    calls: list[tuple[str, int]] = []
    for py in _REPO.rglob("*.py"):
        if any(part in py.parts for part in (".git", ".venv", "cache", "__pycache__", "tests")):
            continue
        try:
            other = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        # INTENTIONAL: repo-wide scan -- an unreadable file is excluded, not failed.
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(other):
            if isinstance(node, ast.Call):
                nm = ast.unparse(node.func).rsplit(".", 1)[-1]
                if nm == "run_prediction_aggregation":
                    passed = {k.arg for k in node.keywords if k.arg}
                    if "scenario_result" in passed:
                        calls.append((str(py), node.lineno))
    if calls:
        pytest.fail(
            "a production call site now passes scenario_result to run_prediction_aggregation "
            f"({calls}). That is the wiring R523 records as absent -- repair the attribute name "
            "and the units first, then delete this marker and record the change."
        )


def test_positive_control_the_block_works_when_the_attribute_exists():
    """Proves the block is dead ONLY because of the three reasons above."""
    cache, fr = _cache(), _forecast()
    without = _points(pa.run_prediction_aggregation(cache, fr, save_to_cache=False))
    with_fake = _points(
        pa.run_prediction_aggregation(
            cache, fr, save_to_cache=False, scenario_result=_FakeWithTheExpectedAttr()
        )
    )
    assert with_fake != without, "the B3 block is dead even with the expected attribute shape"
    assert with_fake["1d"] < without["1d"], "the 60/50/20 weighted expectation should pull down"
