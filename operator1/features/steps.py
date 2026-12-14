"""The declared list of feature-compute steps, with measured properties.

Rung 2 of ``plans/qlib-structure-round3-plan.md``. The value is not the list —
it is that the list is **checkable against reality**: a test asserts the
registry's names equal every ``compute_*`` defined in this package, so a new step
that nobody registers fails CI. That is the ``return_5d`` class of defect closed
structurally: a name that exists but is not wired.

``readonly`` is **measured**, never declared. An earlier draft of the plan
assumed the frame-transformers were read-only. Measurement over a 300-row
fixture says otherwise: **7 of 14 mutate their input** and 7 do not. A wrong
``True`` would make :class:`~operator1.features.processor.FnStep` pass a copy and
discard the mutations — silent data loss, the exact failure mode this codebase
keeps finding. So the flags below come from that measurement, and
``tests/test_feature_steps.py`` re-runs it so a function that starts or stops
mutating cannot drift from its declaration.

Three steps need a second argument and are therefore registered with ``kwargs``
supplied by the caller (``options_signals`` needs a ticker, ``product_metrics``
a segment dict, ``six_proxies`` a profile). They are in the registry because they
**are** cache transformers; they are simply not runnable without that input.
"""

from __future__ import annotations

from typing import Any

from operator1.features import processor as proc

#: Steps that take the cache frame and nothing else, plus their measured
#: ``readonly`` flag. Grouped by whether they mutate, so the distinction is
#: visible rather than buried in a boolean per row.
_READONLY_STEPS: tuple[tuple[str, str], ...] = (
    ("compute_behavioral_signals", "operator1.features.behavioral_signals"),
    ("compute_complexity_signals", "operator1.features.complexity_signals"),
    ("compute_derived_variables", "operator1.features.derived_variables"),
    ("compute_feature_normalization", "operator1.features.feature_normalization"),
    ("compute_institutional_flow", "operator1.features.institutional_flow"),
    ("compute_operational_efficiency", "operator1.features.product_metrics"),
    ("compute_private_company_proxies", "operator1.features.private_company_proxies"),
)

#: Steps that write into the frame they are given. Passing them a copy would
#: discard the work entirely.
_MUTATING_STEPS: tuple[tuple[str, str], ...] = (
    ("compute_cross_asset_signals", "operator1.features.cross_asset_signals"),
    ("compute_event_calendar_features", "operator1.features.event_calendar"),
    ("compute_geographic_metrics", "operator1.features.product_metrics"),
    ("compute_macro_quadrant", "operator1.features.macro_quadrant"),
    ("compute_market_buying_power", "operator1.features.market_buying_power"),
    ("compute_news_sentiment", "operator1.features.news_sentiment"),
    ("compute_peer_ranking", "operator1.features.peer_ranking"),
)

#: Optional inputs whose ABSENCE silently degrades a step rather than raising.
#:
#: This is the other half of the measured 3/11 split. `required_args` covers the steps that
#: raise; these run, return a frame, and quietly skip real work because their parameter
#: defaults to None/empty. Measured by driving the pipeline without them:
#:
#:     compute_news_sentiment  -> "No symbol for sentiment -- skipping news fetch"
#:     compute_peer_ranking    -> "No linked entity caches available for peer ranking"
#:
#: Only inputs whose absence SKIPS work are listed. Defaulted parameters that merely change a
#: setting (`freq`, `window`, `years`, `inflation_target`) are not degradations and are omitted,
#: because listing them would make every run look degraded and the signal worthless.
_DEGRADES_WITHOUT: dict[str, tuple[str, ...]] = {
    "compute_news_sentiment": ("llm_client", "symbol", "market_id"),
    "compute_peer_ranking": ("linked_caches",),
    "compute_macro_quadrant": ("macro_data",),
    "compute_market_buying_power": ("macro_data",),
    "compute_institutional_flow": ("insider_transactions",),
    "compute_event_calendar_features": ("ticker", "filing_calendar_result"),
    "compute_geographic_metrics": ("geo_segments", "subsidiaries"),
    "compute_cross_asset_signals": ("sector",),
}

#: Cache transformers that need a second argument before they can run. Registered
#: so the registry stays complete; ``FnStep`` takes the value through ``kwargs``.
#: Steps that need a second argument, as ``(name, module_path, required_param)``.
#:
#: The third element is the sign inside the wrapped function, so the registry can DECLARE
#: what it needs instead of discovering it at call time. Measured: driving the 17 registered
#: steps through ``apply()`` gave 14 OK / 3 ``TypeError`` -- these three -- plus 11 that
#: "succeeded" with silently absent inputs
#: (``plans/rung3-adoption-measured-plan.md``).
_NEEDS_INPUT_STEPS: tuple[tuple[str, str, str], ...] = (
    ("compute_options_signals", "operator1.features.options_signals", "ticker"),
    ("compute_product_metrics", "operator1.features.product_metrics", "segment_data"),
    ("compute_six_proxies", "operator1.features.six_derived_proxies", "profile"),
)

#: Functions whose ``compute_*`` name exists but which are **not** cache
#: transformers: they take other inputs. Registered here as an explicit negative
#: list so "absent from the steps" is a decision, not an oversight.
NON_STEP_COMPUTATIONS: tuple[str, ...] = (
    "compute_linked_aggregates",
    "compute_product_weighted_conflict_exposure",
    "compute_relative_metrics",
    "compute_supply_chain_stress",
)


def _load(module_path: str, name: str) -> Any:
    """Import *name* from *module_path* lazily.

    Lazy so that importing this registry does not drag in 17 feature modules --
    several of which read config or import optional dependencies at module scope.
    """
    import importlib

    return getattr(importlib.import_module(module_path), name)


def build_steps(**overrides: Any) -> dict[str, proc.FnStep]:
    """Return ``{step_name: FnStep}`` for every cache-transforming step.

    *overrides* supplies the second argument for the three steps that need one,
    keyed by step name. The value is forwarded **positionally**, matching each
    wrapped function's own signature, so a caller writes
    ``build_steps(**{"compute_options_signals": "AAPL"})``. A step whose required
    input is absent is still present in the mapping; calling it raises the same
    ``TypeError`` the bare function would, which is honest.
    """
    steps: dict[str, proc.FnStep] = {}

    for name, module_path in _READONLY_STEPS:
        steps[name] = proc.FnStep(
            fn=_load(module_path, name),
            name=name,
            is_readonly=True,
            kwargs={},
        )

    for name, module_path in _MUTATING_STEPS:
        steps[name] = proc.FnStep(
            fn=_load(module_path, name),
            name=name,
            is_readonly=False,
            kwargs={},
            # Declared because absence does not raise -- it silently skips real work. Measured
            # by running the pipeline without them: `compute_news_sentiment` printed "No symbol
            # for sentiment -- skipping news fetch", `compute_peer_ranking` printed "No linked
            # entity caches available". A green run could not tell those from "computed".
            degrades_without=_DEGRADES_WITHOUT.get(name, ()),
        )

    for name, module_path, required_param in _NEEDS_INPUT_STEPS:
        steps[name] = proc.FnStep(
            fn=_load(module_path, name),
            name=name,
            is_readonly=False,
            kwargs={},
            # DECLARE the requirement. Without this the registry asserts "cache only" for a
            # step that raises TypeError without it, and `apply()` cannot tell the
            # difference between "runnable" and "about to fail".
            required_args=(required_param,),
        )

    for name, value in overrides.items():
        if name in steps:
            # Positional: every second argument these steps need is positional in
            # the wrapped function's own signature (``compute_options_signals(
            # cache, ticker)``), so forwarding it as a keyword would only work for
            # the ones whose parameter happens to be named. A tuple keeps the call
            # faithful to the function it wraps.
            #
            # ``FnStep.missing_required`` counts positional extras against the leading
            # required parameter names, so a step supplied this way is runnable again.
            steps[name].extra_args = (value,)
        else:  # pragma: no cover - a typo should be loud
            raise KeyError(f"unknown step override: {name}")

    return steps


#: Every registered step name, in definition order.
STEP_NAMES: tuple[str, ...] = tuple(
    entry[0] for entry in (*_READONLY_STEPS, *_MUTATING_STEPS, *_NEEDS_INPUT_STEPS)
)

#: Names declared read-only, for tests and for callers that want to avoid a copy.
READONLY_NAMES: tuple[str, ...] = tuple(name for name, _ in _READONLY_STEPS)


def step_names() -> set[str]:
    """Set form of :data:`STEP_NAMES`, for set comparison against reality."""
    return set(STEP_NAMES)


#: The order ``main.py`` actually applies these steps, extracted from its call
#: sites by AST and pinned by a test. Order is **semantic**: ``derived_variables``
#: must precede the modules that read the columns it adds, and
#: ``feature_normalization`` must precede everything that consumes a ``_zscore_``
#: column. A set of steps is not a pipeline; this tuple is the pipeline.
MAIN_PIPELINE_ORDER: tuple[str, ...] = (
    "compute_cross_asset_signals",
    "compute_options_signals",
    "compute_macro_quadrant",
    "compute_market_buying_power",
    "compute_six_proxies",
    "compute_event_calendar_features",
    "compute_derived_variables",
    "compute_private_company_proxies",
    "compute_institutional_flow",
    "compute_peer_ranking",
    "compute_news_sentiment",
    "compute_product_metrics",
    "compute_geographic_metrics",
    "compute_operational_efficiency",
    "compute_behavioral_signals",
    "compute_complexity_signals",
    "compute_feature_normalization",
)


def ordered_steps(**overrides: Any) -> list[proc.FnStep]:
    """Return the steps in :data:`MAIN_PIPELINE_ORDER`, ready for ``run_steps``.

    This is the structure the round-3 plan asks for, without touching a call
    site: a caller can iterate the pipeline and introspect each step's declared
    ``readonly`` and ``is_for_infer`` before running anything. Adopting it at the
    real call sites is a separate, later change, gated on byte-identical output.

    Steps in :data:`MAIN_PIPELINE_ORDER` must all be in :data:`STEP_NAMES`; a
    test enforces that, so the order cannot reference a step that was renamed.
    """
    steps = build_steps(**overrides)
    missing = [name for name in MAIN_PIPELINE_ORDER if name not in steps]
    if missing:  # pragma: no cover - guarded by a test
        raise KeyError(f"pipeline order names unregistered steps: {missing}")
    return [steps[name] for name in MAIN_PIPELINE_ORDER]
