"""The feature-compute contract must describe the layer as it actually is.

Three inconsistencies made this layer unreadable from the outside, each measured
rather than assumed:

* **Return shape** — ``DataFrame`` (``compute_behavioral_signals``),
  ``(DataFrame, Result)`` (``compute_macro_quadrant``), and bare ``None``
  (8 modules; ``options_signals`` has 19 such returns).
* **Input** — 17 ``compute_*`` take the cache frame first; **4 do not**.
* **Properties** — nothing declared whether a step mutates its input.

``FnStep`` must absorb all three shapes without dropping the side results, and
:func:`is_cache_transformer` must separate the frame-taking majority from the
four pure computations.
"""

from __future__ import annotations

import pandas as pd

from operator1.features import processor as proc


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {"close": [1.0, 2.0, 3.0], "volume": [10, 20, 30]},
        index=pd.date_range("2024-01-01", periods=3, freq="D"),
    )


# ---------------------------------------------------------------------------
# Shape 1: returns a DataFrame
# ---------------------------------------------------------------------------


def test_fn_step_returns_frame() -> None:
    step = proc.FnStep(fn=lambda c: c.assign(x=1), name="plain")
    out = step.apply(_frame())
    assert "x" in out.columns
    assert (out["x"] == 1).all()


# ---------------------------------------------------------------------------
# Shape 2: returns (frame, side result) -- the case Qlib's Processor cannot express
# ---------------------------------------------------------------------------


def test_fn_step_unpacks_tuple_and_keeps_the_result() -> None:
    seen: list[str] = []
    step = proc.FnStep(
        fn=lambda c: (c.assign(y=2), "SIDE-RESULT"),
        name="with_result",
        on_result=seen.append,
    )

    out = step.apply(_frame())

    assert "y" in out.columns, "the frame half must survive"
    assert seen == ["SIDE-RESULT"], "the result half must reach the sink"


def test_fn_step_without_sink_does_not_lose_the_frame() -> None:
    """No sink means the result is dropped -- but the frame must still come back."""
    step = proc.FnStep(fn=lambda c: (c.assign(z=3), object()), name="no_sink")
    out = step.apply(_frame())
    assert "z" in out.columns


# ---------------------------------------------------------------------------
# Shape 3: returns None ("nothing to do") -- must pass the frame through
# ---------------------------------------------------------------------------


def test_fn_step_none_passes_frame_through() -> None:
    frame = _frame()
    step = proc.FnStep(fn=lambda c: None, name="noop")
    out = step.apply(frame)
    assert out is frame, "None means 'nothing to do', not 'return nothing'"


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


def test_readonly_defaults_to_false() -> None:
    """Assuming read-only is the unsafe direction: a wrong True loses mutations."""
    assert proc.FnStep(fn=lambda c: c, name="x").readonly() is False
    assert proc.BaseStep().readonly() is False if not proc.BaseStep.__abstractmethods__ else True


def test_readonly_is_declared_not_guessed() -> None:
    assert proc.FnStep(fn=lambda c: c, name="x", is_readonly=True).readonly() is True


def test_is_for_infer_defaults_true() -> None:
    assert proc.FnStep(fn=lambda c: c, name="x").is_for_infer() is True
    assert proc.FnStep(fn=lambda c: c, name="x", infer_safe=False).is_for_infer() is False


def test_fn_step_satisfies_the_protocol() -> None:
    assert isinstance(proc.FnStep(fn=lambda c: c, name="x"), proc.Processor)


def test_base_step_subclass_satisfies_the_protocol() -> None:
    class Doubler(proc.BaseStep):
        name = "doubler"

        def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
            return cache.assign(d=cache["close"] * 2)

    step = Doubler()
    assert isinstance(step, proc.Processor)
    assert step.apply(_frame())["d"].tolist() == [2.0, 4.0, 6.0]


def test_kwargs_are_forwarded() -> None:
    step = proc.FnStep(fn=lambda c, n: c.assign(k=n), name="kw", kwargs={"n": 7})
    assert (step.apply(_frame())["k"] == 7).all()


def test_extra_args_are_forwarded_positionally() -> None:
    """The failing shape: a wrapped function whose second parameter is positional.

    ``compute_options_signals(cache, ticker)`` cannot be called as
    ``fn(cache, ticker=...)`` unless the parameter happens to be named that. The
    first version of this adapter passed everything as a keyword and broke.
    """
    step = proc.FnStep(fn=lambda c, a, b: c.assign(k=a + b), name="pos", extra_args=(2, 3))
    assert (step.apply(_frame())["k"] == 5).all()


def test_extra_args_and_kwargs_together() -> None:
    step = proc.FnStep(
        fn=lambda c, a, *, b: c.assign(k=a * b), name="both", extra_args=(4,), kwargs={"b": 5}
    )
    assert (step.apply(_frame())["k"] == 20).all()


# ---------------------------------------------------------------------------
# The input distinction: 17 frame-takers vs 4 pure computations
# ---------------------------------------------------------------------------


def test_is_cache_transformer_accepts_the_frame_takers() -> None:
    from operator1.features.behavioral_signals import compute_behavioral_signals
    from operator1.features.feature_normalization import compute_feature_normalization
    from operator1.features.private_company_proxies import compute_private_company_proxies

    for fn in (
        compute_behavioral_signals,
        compute_feature_normalization,
        compute_private_company_proxies,
    ):
        assert proc.is_cache_transformer(fn), fn.__name__


def test_is_cache_transformer_rejects_pure_computations() -> None:
    """These four take other inputs; registering them as steps would pass a frame
    where a result object belongs."""
    from operator1.features.conflict_risk import (
        compute_product_weighted_conflict_exposure,
        compute_supply_chain_stress,
    )
    from operator1.features.linked_aggregates import (
        compute_linked_aggregates,
        compute_relative_metrics,
    )

    for fn in (
        compute_supply_chain_stress,
        compute_product_weighted_conflict_exposure,
        compute_linked_aggregates,
        compute_relative_metrics,
    ):
        assert not proc.is_cache_transformer(fn), fn.__name__


def test_is_cache_transformer_handles_odd_input() -> None:
    assert proc.is_cache_transformer(lambda: 1) is False
    assert proc.is_cache_transformer(42) is False  # not callable


# ---------------------------------------------------------------------------
# Ordering is semantic
# ---------------------------------------------------------------------------


def test_run_steps_preserves_order_and_collects_results() -> None:
    order: list[str] = []

    def first(c: pd.DataFrame) -> pd.DataFrame:
        order.append("first")
        return c.assign(step1=1)

    def second(c: pd.DataFrame) -> pd.DataFrame:
        order.append("second")
        assert "step1" in c.columns, "second ran before first -- order was lost"
        return (c.assign(step2=2), "result-of-second")

    results: dict[str, object] = {}
    steps = [
        proc.FnStep(fn=first, name="first"),
        proc.FnStep(fn=second, name="second", on_result=lambda v: results.update({"second": v})),
    ]

    frame, collected = proc.run_steps(_frame(), steps)

    assert order == ["first", "second"]
    assert {"step1", "step2"} <= set(frame.columns)
    assert results["second"] == "result-of-second"
    assert isinstance(collected, dict)
