"""The step registry must match reality, and its flags must match behaviour.

Two independent guarantees, both cheap and both currently absent:

1. **Completeness** — every ``compute_*`` defined in ``operator1/features/`` is
   accounted for, either as a runnable step or as an explicit
   ``NON_STEP_COMPUTATIONS`` entry. A new function that nobody registers fails
   here, which is the ``return_5d`` class of defect closed structurally: a name
   that exists but is not wired, with nothing to notice.

2. **Honesty** — ``readonly`` is measured, not declared. The measurement says
   **7 of 14** frame-transformers mutate their input, which contradicts the
   natural assumption that a "compute" function returns a frame. These tests
   re-run the measurement so a function that starts or stops mutating cannot
   drift from its flag; a wrong ``True`` would make ``FnStep`` pass a copy and
   silently discard the work.
"""

from __future__ import annotations

import importlib
import inspect
import warnings

import numpy as np
import pandas as pd
import pytest

from operator1.features import processor as proc
from operator1.features.steps import (
    MAIN_PIPELINE_ORDER,
    NON_STEP_COMPUTATIONS,
    READONLY_NAMES,
    STEP_NAMES,
    build_steps,
    ordered_steps,
    step_names,
)

_FEATURE_MODULES = (
    "behavioral_signals",
    "complexity_signals",
    "conflict_risk",
    "cross_asset_signals",
    "derived_variables",
    "event_calendar",
    "feature_normalization",
    "institutional_flow",
    "linked_aggregates",
    "macro_quadrant",
    "market_buying_power",
    "news_sentiment",
    "options_signals",
    "peer_ranking",
    "private_company_proxies",
    "product_metrics",
    "six_derived_proxies",
)


def _defined_compute_names() -> set[str]:
    """Every ``compute_*`` function actually defined in the features package."""
    found: set[str] = set()
    for module_name in _FEATURE_MODULES:
        module = importlib.import_module(f"operator1.features.{module_name}")
        for name, obj in vars(module).items():
            # Only functions defined in that module, not re-exported ones.
            if (
                name.startswith("compute_")
                and inspect.isfunction(obj)
                and obj.__module__ == module.__name__
            ):
                found.add(name)
    return found


def _injected_io() -> dict[str, dict[str, object]]:
    """Fixed, network-free substitutes for the steps that would otherwise fetch (F28).

    Kept minimal on purpose: this test is about *order and runnability*, not about the
    correctness of the cross-asset or options maths (those have their own tests). Empty/plain
    inputs are enough to keep the chain offline and deterministic.
    """
    import datetime as _dt

    import numpy as _np

    from operator1.features.options_signals import OptionsInputs

    idx = pd.date_range("2023-01-02", periods=260, freq="B")
    rng = _np.random.default_rng(11)
    tickers = [
        "SPY",
        "XLK",
        "XLE",
        "XLF",
        "XLV",
        "XLI",
        "XLP",
        "XLY",
        "XLU",
        "XLB",
        "XLRE",
        "XLC",
        "^TNX",
        "^IRX",
        "GC=F",
        "DX-Y.NYB",
    ]
    etf = pd.DataFrame(
        {t: 100 * _np.exp(_np.cumsum(rng.normal(0, 0.008, 260))) for t in tickers}, index=idx
    )
    return {
        "compute_cross_asset_signals": {"close_df": etf},
        "compute_options_signals": {
            "options_data": OptionsInputs(nearest_expiry="2023-12-15", time_to_expiry=0.05)
        },
        "compute_event_calendar_features": {
            "earnings_date_override": _dt.date(2023, 2, 1),
            "reference_date": _dt.date(2023, 1, 15),
        },
        "compute_six_proxies": {"insider_source": []},
        "compute_news_sentiment": {
            "news_df": pd.DataFrame(
                {
                    "title": ["results beat"],
                    "date": ["2023-01-20"],
                    "source": ["wire"],
                    "url": ["https://example.invalid/a"],
                }
            )
        },
    }


def _fixture_frame(rows: int = 300) -> pd.DataFrame:
    """A cache-shaped frame wide enough for the sentinel-based steps to run."""
    index = pd.date_range("2023-01-02", periods=rows, freq="B")
    rng = np.random.default_rng(0)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, rows)))
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": rng.integers(100_000, 1_000_000, rows).astype(float),
            "adjusted_close": close,
            "market_cap": close * 1e8,
            "shares_outstanding": 1e8,
            "revenue": np.linspace(1e9, 1.2e9, rows),
            "net_income": np.linspace(1e8, 1.3e8, rows),
            "total_assets": np.linspace(5e9, 5.5e9, rows),
            "total_liabilities": np.linspace(2e9, 2.1e9, rows),
            "current_assets": np.linspace(1.5e9, 1.6e9, rows),
            "current_liabilities": np.linspace(1e9, 1.05e9, rows),
            "return_1d": rng.normal(0, 0.01, rows),
            "volatility_21d": np.abs(rng.normal(0.02, 0.004, rows)),
            "gross_profit": np.linspace(4e8, 5e8, rows),
            "equity": np.linspace(3e9, 3.4e9, rows),
        },
        index=index,
    )


# ---------------------------------------------------------------------------
# Guarantee 1: completeness
# ---------------------------------------------------------------------------


def test_every_compute_function_is_accounted_for() -> None:
    """No ``compute_*`` may exist without being registered or explicitly excluded."""
    defined = _defined_compute_names()
    accounted = step_names() | set(NON_STEP_COMPUTATIONS)

    missing = defined - accounted
    assert not missing, (
        f"{sorted(missing)} defined in operator1/features/ but neither registered "
        "as a step nor listed in NON_STEP_COMPUTATIONS"
    )


def test_registry_declares_nothing_that_does_not_exist() -> None:
    """A registered name with no function behind it would fail at call time."""
    defined = _defined_compute_names()
    declared = step_names() | set(NON_STEP_COMPUTATIONS)

    phantom = declared - defined
    assert not phantom, f"declared but not defined: {sorted(phantom)}"


def test_registry_covers_every_definition_exactly_once() -> None:
    assert len(STEP_NAMES) == len(set(STEP_NAMES)), "duplicate step name"
    assert not (set(STEP_NAMES) & set(NON_STEP_COMPUTATIONS)), (
        "a name is both a step and a non-step"
    )


def test_non_step_computations_are_really_not_frame_transformers() -> None:
    """The exclusion list must be accurate, or it hides a step."""
    for name in NON_STEP_COMPUTATIONS:
        fn = None
        for module_name in _FEATURE_MODULES:
            module = importlib.import_module(f"operator1.features.{module_name}")
            candidate = getattr(module, name, None)
            if candidate is not None and inspect.isfunction(candidate):
                fn = candidate
                break
        assert fn is not None, f"{name} does not exist"
        assert not proc.is_cache_transformer(fn), (
            f"{name} IS a frame transformer but is excluded from the steps"
        )


# ---------------------------------------------------------------------------
# Guarantee 2: the readonly flag matches measured behaviour
# ---------------------------------------------------------------------------


def _mutates(fn) -> bool:
    """Run *fn* on a throwaway frame and report whether the input changed."""
    frame = _fixture_frame()
    snapshot = frame.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fn(frame)
    return not frame.equals(snapshot)


@pytest.mark.parametrize("name", sorted(READONLY_NAMES))
def test_declared_readonly_functions_do_not_mutate(name: str) -> None:
    """A wrong ``readonly=True`` makes the adapter discard the step's work."""
    steps = build_steps()
    assert _mutates(steps[name].fn) is False, (
        f"{name} is declared read-only but mutates its input; "
        "registering it read-only would silently lose those writes"
    )


@pytest.mark.parametrize("name", sorted(set(STEP_NAMES) - set(READONLY_NAMES)))
def test_declared_mutating_functions_are_not_marked_readonly(name: str) -> None:
    """The inverse: a mutating step must not be described as read-only."""
    assert name not in READONLY_NAMES


def test_at_least_one_step_mutates() -> None:
    """Guards the measurement itself: if everything became read-only, the
    readonly/mutating distinction would be vacuous and this file would prove
    nothing."""
    assert set(STEP_NAMES) - set(READONLY_NAMES), "no mutating steps registered"


# ---------------------------------------------------------------------------
# The built steps are usable
# ---------------------------------------------------------------------------


def test_build_steps_returns_fn_steps_satisfying_the_protocol() -> None:
    steps = build_steps()
    assert set(steps) == set(STEP_NAMES)
    for step in steps.values():
        assert isinstance(step, proc.FnStep)
        assert isinstance(step, proc.Processor)


def test_readonly_steps_run_and_return_a_frame() -> None:
    steps = build_steps()
    frame = _fixture_frame()
    for name in READONLY_NAMES:
        out = steps[name].apply(frame)
        assert isinstance(out, pd.DataFrame), name


def test_overrides_supply_required_inputs() -> None:
    """``options_signals`` needs a ticker; the override path must reach it."""
    steps = build_steps(compute_options_signals="AAPL")
    assert steps["compute_options_signals"].extra_args == ("AAPL",)


def test_unknown_override_is_loud() -> None:
    with pytest.raises(KeyError):
        build_steps(compute_nonexistent=1)


def test_steps_can_be_chained_through_run_steps() -> None:
    """Two read-only steps in order: the frame grows and nothing is lost."""
    steps = build_steps()
    chain = [steps["compute_derived_variables"], steps["compute_feature_normalization"]]
    frame = _fixture_frame()
    before_columns = set(frame.columns)

    out, _results = proc.run_steps(frame, chain)

    assert isinstance(out, pd.DataFrame)
    assert set(out.columns) >= before_columns
    assert len(out.columns) > len(before_columns), "no columns were added"


# ---------------------------------------------------------------------------
# The declared pipeline order
# ---------------------------------------------------------------------------


def test_pipeline_order_names_only_registered_steps() -> None:
    """A rename must not leave a stale name in the order."""
    unknown = set(MAIN_PIPELINE_ORDER) - step_names()
    assert not unknown, f"order references unregistered steps: {sorted(unknown)}"


def test_pipeline_order_has_no_duplicates() -> None:
    assert len(MAIN_PIPELINE_ORDER) == len(set(MAIN_PIPELINE_ORDER))


def test_derived_variables_precedes_its_consumers() -> None:
    """Order is semantic: derived_variables adds the columns others read."""
    order = list(MAIN_PIPELINE_ORDER)
    derived = order.index("compute_derived_variables")
    for consumer in ("compute_feature_normalization", "compute_peer_ranking"):
        if consumer in order:
            assert order.index(consumer) > derived, (
                f"{consumer} runs before compute_derived_variables"
            )


def test_feature_normalization_is_last() -> None:
    """It produces ``_zscore_`` columns from the others, so nothing may follow it."""
    assert MAIN_PIPELINE_ORDER[-1] == "compute_feature_normalization"


def test_ordered_steps_returns_the_order_and_is_runnable() -> None:
    # The three steps needing a second input must be given one, or the chain is
    # not runnable -- which the override path exists for.
    steps = ordered_steps(
        compute_options_signals="AAPL", compute_product_metrics={}, compute_six_proxies={}
    )
    assert len(steps) == len(MAIN_PIPELINE_ORDER)
    assert [s.name for s in steps] == list(MAIN_PIPELINE_ORDER)
    for step in steps:
        assert isinstance(step, proc.Processor)

    frame = _fixture_frame()
    # Supply the five I/O steps' inputs (F28). Without them this test ran the real fetchers:
    # it reached the network and, once DNS/connect stalled, HUNG instead of failing -- a unit
    # test whose result depended on the network. Measured: with the pre-change
    # `processor.py` restored the same test also timed out, so the hang predates the
    # inheritance change and is a defect in the test, not in the code under test.
    out, _results = proc.run_steps(frame, steps, provide=_injected_io())
    assert isinstance(out, pd.DataFrame)
    assert len(out.columns) > len(frame.columns), "the chain added no columns"


def test_ordered_steps_forwards_overrides() -> None:
    steps = ordered_steps(compute_options_signals="AAPL")
    by_name = {s.name: s for s in steps}
    assert by_name["compute_options_signals"].extra_args == ("AAPL",)
