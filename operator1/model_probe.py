"""Probe individual models as calculators, standalone or in the pipeline.

Every model in ``operator1.models`` should be reusable in two ways:

1. **Standalone ("calculator")** -- call it directly on an input you build, and
   read a result back. No pipeline state, no hidden globals.
2. **In the pipeline** -- the stages call the same entry point on the enriched
   cache.

This module makes the first mode reliable. The problem it solves: a model that
is stochastic by construction (the particle filter draws noise) returns slightly
different values on every call, so a test cannot tell "the model changed" from
"the dice changed". ``probe()`` fixes that by seeding deterministically, and
``is_seed_sensitive()`` tells you which models need that treatment.

Usage
-----
    from operator1.model_probe import probe, oracle, is_seed_sensitive

    # Same inputs -> same outputs, always. Safe to assert on.
    r1 = probe("fit_ets", close)
    r2 = probe("fit_ets", close)
    assert oracle(r1) == oracle(r2)

    # Sample different possibilities from a stochastic model.
    a = probe("fit_particle_filter", close, seed=1)
    b = probe("fit_particle_filter", close, seed=2)

    # Which models actually vary with the seed?
    is_seed_sensitive("fit_particle_filter")   # -> True
    is_seed_sensitive("fit_ets")               # -> False

``SEED_SENSITIVE`` records what was measured on this codebase, not what was
assumed. It was established by running each model twice with an identical seed
(must match) and again with a different seed (may differ). A model listed as
sensitive may still be agreeably stable on easy inputs -- sensitivity is a
property of the estimator, not a guarantee of visible spread.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from operator1.registry import Component, Registry

__all__ = [
    "DEFAULT_SEED",
    "EXPECTED_MODEL_NAME",
    "SEED_SENSITIVE",
    "STATEFUL",
    "is_seed_sensitive",
    "model_inputs",
    "oracle",
    "probe",
    "seeded",
    "used_fallback",
]

# Chosen once so "same seed" is a fixed, documented promise rather than a
# number that drifts between files.
DEFAULT_SEED = 1234

# Models whose output depends on random draws, measured by running each twice
# with a fixed seed (identical) then with a different seed (differs).
#   fit_particle_filter -- draws process noise every step (see random_state).
# Everything else in the probeable set was verified deterministic: same inputs
# gave bit-identical output regardless of the global seed.
SEED_SENSITIVE: frozenset[str] = frozenset(
    {
        "fit_particle_filter",  # draws process noise at every step
        # Both torch models seed torch.manual_seed(random_state), so the trained
        # weights -- and therefore the forecast -- depend on the seed. Their
        # tree/linear fallback is seed-sensitive too (random_state), so this
        # holds whether or not torch is present.
        "fit_lstm",
        "fit_transformer",
    }
)


@contextmanager
def seeded(seed: int = DEFAULT_SEED) -> Iterator[None]:
    """Seed NumPy and stdlib RNGs for the duration of the block.

    Restores the previous global RNG state on exit, so a test that seeds does
    not change what any later test sees.
    """
    np_state = np.random.get_state()
    py_state = random.getstate()
    try:
        np.random.seed(seed)
        random.seed(seed)
        yield
    finally:
        np.random.set_state(np_state)
        random.setstate(py_state)


def is_seed_sensitive(name: str) -> bool:
    """Whether ``name`` is known to draw random numbers.

    Recorded from measurement, not assumption. Unknown names return *False*
    (treat as deterministic) -- callers that need certainty should compare two
    probes with different seeds themselves.
    """
    return name in SEED_SENSITIVE


def _series(n: int = 160, seed: int = 42) -> np.ndarray:
    """A plain price series, suitable for any series-taking model."""
    rng = np.random.RandomState(seed)
    return 100.0 + np.cumsum(rng.randn(n) * 0.5)


def _cache(n: int = 200, seed: int = 42) -> pd.DataFrame:
    """A daily cache with the columns the cache-taking models expect."""
    rng = np.random.RandomState(seed)
    close = _series(n, seed)
    ret = np.diff(close, prepend=close[0]) / close
    return pd.DataFrame(
        {
            "close": close,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "volume": rng.uniform(1e6, 1e7, n),
            "return_1d": ret,
            "volatility_21d": pd.Series(ret).rolling(21).std().bfill().values,
            "gross_margin": rng.uniform(0.3, 0.8, n),
            "net_margin": rng.uniform(0.05, 0.3, n),
            "operating_margin": rng.uniform(0.1, 0.4, n),
            "current_ratio": rng.uniform(0.8, 2.5, n),
            "debt_to_equity_abs": rng.uniform(0.5, 3.0, n),
            "fcf_yield": rng.uniform(-0.02, 0.08, n),
            "drawdown_252d": rng.uniform(-0.3, 0.0, n),
            "revenue": rng.uniform(5e9, 1e11, n),
            "net_income": rng.uniform(1e9, 3e10, n),
            "total_assets": rng.uniform(1e10, 4e11, n),
            "total_liabilities": rng.uniform(5e9, 3e11, n),
            "total_equity": rng.uniform(5e9, 1e11, n),
            "cash_and_equivalents": rng.uniform(1e9, 5e10, n),
            "total_debt": rng.uniform(1e9, 1e11, n),
            "operating_cash_flow": rng.uniform(1e9, 3e10, n),
            "interest_expense": rng.uniform(1e7, 1e9, n),
            "ebit": rng.uniform(1e9, 3e10, n),
            "ebitda": rng.uniform(2e9, 4e10, n),
            "shares_outstanding": np.full(n, 15e9),
            "market_cap": close * 15e9,
            "pe_ratio_calc": rng.uniform(15, 35, n),
        },
        index=pd.bdate_range("2023-01-02", periods=n),
    ).rename_axis("date")


def model_inputs(name: str) -> Any:
    """The standalone input this model expects, for probing one on its own.

    Series-taking models get a price series; cache-taking models get a daily
    cache; models that build their own fixtures (constants, fixed holder lists,
    fixed forecast dicts) get ``None``. Raises ``KeyError`` -- with close matches
    suggested -- for a name this module does not know, rather than silently
    returning something unusable.
    """
    component = MODELS.get(name)
    if component.input_kind == "series":
        return _series()
    if component.input_kind == "cache":
        return _cache()
    # "none": the adapter constructs its own inputs.
    return None


# ---------------------------------------------------------------------------
# Component registry
#
# One record per model. This replaced six parallel dictionaries
# (_SERIES_MODELS / _CACHE_MODELS / _NO_INPUT_MODELS / SLOW / STATEFUL /
# EXPECTED_MODEL_NAME) plus a 149-line `if name == ...` dispatch. Adding a model
# is now one `MODELS.register(...)` call.
#
# Each `call` is an adapter: it imports lazily -- so importing this module stays
# cheap and does not drag in torch -- and performs whatever pre-processing the
# probe needs (fit_garch wants returns, select_features_mrmr wants a column
# list, compute_ownership_contagion wants holder fixtures).
#
# See operator1/registry.py for why registration is a code reference rather than
# Qlib's "module.ClassName" string.
# ---------------------------------------------------------------------------

MODELS = Registry()


def _series_kwargs(kwargs: dict[str, Any]) -> int:
    """The shared ``n_forecast`` default for series models."""
    return kwargs.get("n_forecast", 21)


MODELS.register(
    Component(
        name="fit_ets",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_ets")(
            data, n_forecast=_series_kwargs(kw)
        ),
        input_kind="series",
        description="Holt-Winters ETS on a price series",
    )
)
MODELS.register(
    Component(
        name="fit_baseline",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_baseline")(
            data, n_forecast=_series_kwargs(kw)
        ),
        input_kind="series",
        description="Random-walk / drift baseline",
    )
)
MODELS.register(
    Component(
        name="fit_kalman",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_kalman")(
            data, n_forecast=_series_kwargs(kw)
        ),
        input_kind="series",
        description="Kalman-filter state-space forecast",
    )
)
MODELS.register(
    Component(
        name="fit_particle_filter",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_particle_filter")(
            data, n_forecast=_series_kwargs(kw), random_state=kw.get("seed")
        ),
        input_kind="series",
        description="Particle filter forecast (draws process noise)",
    )
)
MODELS.register(
    Component(
        name="fit_garch",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_garch")(
            # GARCH models variance, so the adapter converts prices to returns.
            np.diff(data, prepend=data[0]) / data,
            n_forecast=_series_kwargs(kw),
        ),
        input_kind="series",
        description="GARCH volatility forecast (fed returns)",
    )
)
MODELS.register(
    Component(
        name="fit_lstm",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_lstm")(
            data,
            n_forecast=_series_kwargs(kw),
            epochs=kw.get("epochs", 5),
            random_state=kw.get("seed", DEFAULT_SEED),
        ),
        input_kind="series",
        slow=True,
        expected_model_name="lstm",
        description="LSTM sequence model",
    )
)
MODELS.register(
    Component(
        name="fit_transformer",
        call=lambda data, **kw: _import("operator1.models.forecasting", "fit_transformer")(
            data,
            n_forecast=_series_kwargs(kw),
            # random_state must be forwarded. Without it the model keeps its
            # default 42, so every probe of it is byte-identical and it looks
            # deterministic even though it seeds torch.manual_seed -- exactly
            # what the seed-sensitivity check first reported as an anomaly.
            random_state=kw.get("seed", DEFAULT_SEED),
        ),
        input_kind="series",
        slow=True,
        expected_model_name="transformer",
        description="Transformer sequence model",
    )
)

MODELS.register(
    Component(
        name="run_monte_carlo",
        call=lambda data, **kw: _import("operator1.models.monte_carlo", "run_monte_carlo")(
            data, n_paths=kw.get("n_paths", 1500)
        ),
        input_kind="cache",
        slow=True,
        description="Regime-aware Monte Carlo survival simulation",
    )
)
MODELS.register(
    Component(
        name="run_copula_analysis",
        call=lambda data, **kw: _import("operator1.models.copula", "run_copula_analysis")(
            data, ["close", "return_1d", "revenue", "net_income"]
        ),
        input_kind="cache",
        description="Gaussian/Clayton copula dependence analysis",
    )
)
MODELS.register(
    Component(
        name="run_cycle_decomposition",
        call=lambda data, **kw: _import(
            "operator1.models.cycle_decomposition", "run_cycle_decomposition"
        )(data, "close"),
        input_kind="cache",
        description="Spectral/FFT cycle decomposition",
    )
)
MODELS.register(
    Component(
        name="find_historical_analogs",
        call=lambda data, **kw: _import("operator1.models.dtw_analogs", "find_historical_analogs")(
            data, ["close", "return_1d"]
        ),
        input_kind="cache",
        description="DTW historical analog search",
    )
)
MODELS.register(
    Component(
        name="run_sensitivity_analysis",
        call=lambda data, **kw: _import("operator1.models.sensitivity", "run_sensitivity_analysis")(
            data, ["close", "revenue"], {}
        ),
        input_kind="cache",
        slow=True,
        description="Sobol-style sensitivity analysis",
    )
)
MODELS.register(
    Component(
        name="detect_regimes_and_breaks",
        call=lambda data, **kw: _import(
            "operator1.models.regime_detector", "detect_regimes_and_breaks"
        )(data),
        input_kind="cache",
        description="HMM/GMM regime + PELT break detection",
    )
)
MODELS.register(
    Component(
        name="compute_financial_health",
        call=lambda data, **kw: _import(
            "operator1.models.financial_health", "compute_financial_health"
        )(data, {}, "daily", "Technology"),
        input_kind="cache",
        description="Composite financial-health score",
    )
)
MODELS.register(
    Component(
        name="detect_patterns",
        call=lambda data, **kw: _import("operator1.models.pattern_detector", "detect_patterns")(
            data
        ),
        input_kind="cache",
        description="Candlestick / chart pattern detection",
    )
)
MODELS.register(
    Component(
        name="select_features_mrmr",
        call=lambda data, **kw: _import(
            "operator1.models.feature_selector", "select_features_mrmr"
        )(
            data,
            "return_1d",
            # The adapter picks a column list that exists in this cache.
            [
                c
                for c in (
                    "close",
                    "revenue",
                    "net_income",
                    "total_debt",
                    "ebit",
                    "gross_margin",
                )
                if c in data.columns
            ],
        ),
        input_kind="cache",
        description="mRMR feature selection",
    )
)
MODELS.register(
    Component(
        name="predict_ohlc_series",
        call=lambda data, **kw: _import("operator1.models.ohlc_predictor", "predict_ohlc_series")(
            data
        ),
        input_kind="cache",
        description="OHLC candle prediction",
    )
)
MODELS.register(
    Component(
        name="analyze_competitive_dynamics",
        call=lambda data, **kw: _import(
            "operator1.models.game_theory", "analyze_competitive_dynamics"
        )(data, {"peer_a": data.copy()}, "target"),
        input_kind="cache",
        description="Game-theoretic competitive dynamics",
    )
)
MODELS.register(
    Component(
        name="compute_dual_regimes",
        call=lambda data, **kw: _import("operator1.models.regime_mixer", "compute_dual_regimes")(
            data
        ),
        input_kind="cache",
        description="Dual-regime classification",
    )
)
MODELS.register(
    Component(
        name="compute_ownership_contagion",
        call=lambda data, **kw: _import(
            "operator1.models.ownership_contagion", "compute_ownership_contagion"
        )(
            [{"name": "Fund A", "pct": 0.08}, {"name": "Fund B", "pct": 0.05}],
            {"peer_a": [{"name": "Fund A", "pct": 0.07}]},
            data,
            0.6,
            0.3,
        ),
        input_kind="cache",
        description="Ownership contagion / crowding",
    )
)
MODELS.register(
    Component(
        name="compute_shap_explanations",
        call=lambda data, **kw: _import(
            "operator1.models.explainability", "compute_shap_explanations"
        )(data, {"close": 100.0}),
        input_kind="cache",
        description="SHAP feature attributions",
    )
)

MODELS.register(
    Component(
        name="compute_pid_adjustment",
        call=lambda data, **kw: _pid_component(),
        input_kind="none",
        # A PID controller accumulates its integral term. Feeding one bank the
        # same error repeatedly deliberately ramps the multiplier (measured:
        # 1.12, 1.14, 1.16, 1.18, 1.20). A fresh bank per call keeps the probe
        # itself deterministic; a caller reusing a long-lived bank should expect
        # convergence, not noise.
        stateful=True,
        description="PID controller adjustment (stateful bank per call)",
    )
)
MODELS.register(
    Component(
        name="compute_graph_risk_metrics",
        call=lambda data, **kw: _graph_risk_component(),
        input_kind="none",
        description="Graph-risk metrics from a fixed relationship set",
    )
)
MODELS.register(
    Component(
        name="reconcile_temporal_forecasts",
        call=lambda data, **kw: _import(
            "operator1.models.hierarchical_reconciliation",
            "reconcile_temporal_forecasts",
        )(
            {"close": {"1d": 100.0, "5d": 101.0, "21d": 103.0, "252d": 110.0}},
            {"close": [0.5, -0.2, 0.1, 0.3]},
        ),
        input_kind="none",
        description="Temporal hierarchy reconciliation",
    )
)
MODELS.register(
    Component(
        name="compute_regime_consensus",
        call=lambda data, **kw: _import(
            "operator1.models.frequency_fusion", "compute_regime_consensus"
        )(
            {
                "daily": {"regime": "bull", "confidence": 0.7},
                "weekly": {"regime": "bull", "confidence": 0.6},
            },
            {"daily": "up", "weekly": "up"},
        ),
        input_kind="none",
        description="Cross-frequency regime consensus",
    )
)
MODELS.register(
    Component(
        name="fuse_survival_probabilities",
        call=lambda data, **kw: _import(
            "operator1.models.frequency_fusion", "fuse_survival_probabilities"
        )(
            {
                "daily": {"survival_252d": 0.80},
                "weekly": {"survival_252d": 0.75},
            },
            (0.8, 0.6, 0.9),
        ),
        input_kind="none",
        description="Fuse survival probabilities across frequencies",
    )
)


def _import(module: str, attribute: str) -> Any:
    """Import *attribute* from *module* lazily.

    Kept as a helper so each adapter stays a one-liner and the import cost of
    this module is unchanged: torch and the other heavy dependencies are only
    touched when a probe actually runs that model.
    """
    import importlib

    return getattr(importlib.import_module(module), attribute)


def _pid_component() -> Any:
    """The PID probe: a fresh controller bank per call (see ``stateful``)."""
    from operator1.models.pid_controller import PIDController, compute_pid_adjustment

    bank = {v: PIDController(variable=v) for v in ("close", "revenue")}
    return compute_pid_adjustment(bank, {"close": 0.2, "revenue": -0.1})


def _graph_risk_component() -> Any:
    """The graph-risk probe: a fixed relationship fixture."""
    from operator1.models.graph_risk import compute_graph_risk_metrics

    relationships = {
        "subsidiaries": [{"isin": "B", "name": "b", "relationship": "subsidiary", "weight": 0.6}],
        "suppliers": [{"isin": "C", "name": "c", "relationship": "supplier", "weight": 0.3}],
    }
    return compute_graph_risk_metrics("TARGET", relationships)


# ---------------------------------------------------------------------------
# Backward-compatible views, derived from the registry
#
# These names are imported by tests/test_model_probe.py and by the CLI. They are
# *derived* rather than independent so there is still exactly one source of
# truth: adding a model to MODELS updates every one of them.
# ---------------------------------------------------------------------------

_SERIES_MODELS: frozenset[str] = frozenset(MODELS.names(kind="series"))
_CACHE_MODELS: frozenset[str] = frozenset(MODELS.names(kind="cache"))
_NO_INPUT_MODELS: frozenset[str] = frozenset(MODELS.names(kind="none"))

#: Models that take minutes rather than seconds. A scheduling hint for the CLI,
#: never an exclusion list -- they run fine wherever their dependencies exist.
SLOW: frozenset[str] = frozenset(c.name for c in MODELS if c.slow)

#: Models that carry state between calls, so "same input twice -> same output"
#: holds only when the caller starts from a fresh object.
STATEFUL: frozenset[str] = frozenset(c.name for c in MODELS if c.stateful)

#: The ``model_name`` each implementation reports when it genuinely runs. A probe
#: can only tell "the real model ran" from "it silently degraded" by comparing
#: against this.
EXPECTED_MODEL_NAME: dict[str, str] = {
    c.name: c.expected_model_name for c in MODELS if c.expected_model_name
}


def _dispatch(name: str, data: Any, **kwargs: Any) -> Any:
    """Invoke the registered adapter for *name*."""
    return MODELS.get(name).call(data, **kwargs)


def probe(name: str, data: Any = None, *, seed: int = DEFAULT_SEED, **kwargs: Any) -> Any:
    """Run one model standalone, reproducibly.

    Parameters
    ----------
    name:
        Registry name (see :data:`SEED_SENSITIVE`).
    data:
        Input to use. ``None`` builds the standard input for this model via
        :func:`model_inputs`.
    seed:
        Seeds the global RNGs *and* is passed to models that take a seed.
        Same seed -> same result; different seeds sample different scenarios.

    Returns
    -------
    Whatever the model returns, unchanged. Use :func:`oracle` to compare two
    results without depending on their concrete type.
    """
    if data is None:
        data = model_inputs(name)
    with seeded(seed):
        return _dispatch(name, data, seed=seed, **kwargs)


def oracle(result: Any) -> str:
    """A stable, comparable fingerprint of any model result.

    Models return several shapes -- ``(ndarray, ModelMetrics)`` tuples,
    ``ForecastResult`` objects, dataclasses, DataFrames. Comparing those with
    ``==`` is unreliable (identity, NaNs, array semantics). This reduces any of
    them to a string that two equivalent results share and any numeric change
    breaks, so a test can assert equality without knowing the return type.
    """
    import hashlib
    import json

    def _column_cells(frame: Any) -> list[Any]:
        """Per-column fingerprints that survive mixed dtypes.

        Some models return a cache with both float and string columns (regime
        labels sit beside prices). A single ``to_numpy(dtype=float)`` raises on
        that, so numeric and non-numeric columns are handled separately.
        """
        out: list[Any] = []
        for col in frame.columns:
            series = frame[col]
            if pd.api.types.is_numeric_dtype(series):
                values = np.round(series.to_numpy(dtype=float).ravel()[:64], 10).tolist()
                out.append([str(col), "num", values])
            else:
                values = [str(v)[:40] for v in series.astype(str).to_numpy().ravel()[:64]]
                out.append([str(col), "obj", values])
        return out

    def normalise(obj: Any, depth: int = 0) -> Any:
        if depth > 6:
            return "..."
        if isinstance(obj, pd.DataFrame):
            return ["df", _column_cells(obj)]
        if isinstance(obj, pd.Series):
            return ["series", str(obj.name), _column_cells(obj.to_frame())]
        if isinstance(obj, np.ndarray):
            if obj.dtype.kind in "biufc":
                return ["arr", np.round(obj.ravel()[:64].astype(float), 10).tolist()]
            return ["arr", [str(v)[:40] for v in obj.ravel()[:64]]]
        if isinstance(obj, (np.floating, np.integer)):
            return float(obj)
        if isinstance(obj, (int, float, str, bool)) or obj is None:
            return obj
        if isinstance(obj, dict):
            return {
                str(k): normalise(v, depth + 1)
                for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))
            }
        if isinstance(obj, (list, tuple)):
            return [normalise(v, depth + 1) for v in obj]
        fields = getattr(obj, "__dataclass_fields__", None)
        if fields:
            return {k: normalise(getattr(obj, k), depth + 1) for k in sorted(fields)}
        if hasattr(obj, "__dict__"):
            return {
                k: normalise(v, depth + 1)
                for k, v in sorted(vars(obj).items())
                if not k.startswith("_")
            }
        return str(obj)[:80]

    payload = json.dumps(normalise(result), default=str, sort_keys=True, allow_nan=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def used_fallback(result: Any, expected_name: str | None = None) -> str:
    """Did this result come from a fallback rather than the real model?

    Both torch models silently degrade to a tree/linear estimator when torch is
    missing, and return a normal-looking ForecastResult. Reporting that as "ok"
    would be a false pass -- the model was never exercised. This inspects the
    result's metrics for the fallback marker and returns a short reason, or an
    empty string when the real model ran.
    """

    def _is_metrics(obj: Any) -> bool:
        return hasattr(obj, "model_name") or hasattr(obj, "error")

    metrics = getattr(result, "metrics", None)
    if metrics is None and isinstance(result, tuple):
        # fit_lstm returns (forecasts, ModelMetrics); pick the element that
        # actually carries metrics, not the first non-sequence one.
        metrics = next((x for x in result if _is_metrics(x)), None)
    if metrics is None and _is_metrics(result):
        metrics = result
    metrics = metrics if isinstance(metrics, (list, tuple)) else [metrics]
    expected = EXPECTED_MODEL_NAME.get(expected_name or "")
    for m in metrics:
        name = str(getattr(m, "model_name", "") or "")
        if expected and name and name != expected and "fallback" not in name.lower():
            return f"expected model_name {expected!r}, got {name!r}"[:120]
        err = str(getattr(m, "error", "") or "")
        # Two signals only, both from the metrics:
        #   - a model_name that is not the expected one (or names itself a
        #     fallback), which is how fit_lstm's switch to "gradient_boosting"
        #     and fit_transformer's "transformer_fallback" show up
        #   - an error that names a missing dependency
        # Neither the log text nor ModelMetrics.fitted is used. fitted defaults
        # to False and only three call sites set it True; a live Kaggle run
        # showed that reading it marked eight healthy models as skipped.
        if "fallback" in name.lower():
            return name[:120]
        if "requires torch" in err.lower() or "not installed" in err.lower():
            return err[:120]
    return ""


def _run_registry_cli(argv: list[str] | None = None) -> int:
    """Run every registered model and report a machine-readable verdict.

    Purpose: some models cannot run on the laptop at all (no torch) or are too
    slow for it (Sobol, genetic optimiser). Kaggle has the dependencies and the
    CPU, so this CLI is what makes the registry meaningful there -- it exercises
    every model wherever it can actually execute, and writes a JSON report the
    local machine can read back.

    Exit code 0 when every model that was attempted succeeded.
    """
    import argparse
    import json
    import platform
    import sys
    import time

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", default="model_probe_report.json", help="where to write the JSON report"
    )
    parser.add_argument("--only", nargs="*", help="subset of model names")
    parser.add_argument(
        "--skip-slow", action="store_true", help="omit the models known to take minutes"
    )
    args = parser.parse_args(argv)

    names = sorted(_SERIES_MODELS | _CACHE_MODELS | _NO_INPUT_MODELS)
    if args.only:
        names = [n for n in names if n in set(args.only)]
    if args.skip_slow:
        names = [n for n in names if n not in SLOW]

    try:
        import importlib.util as _ilu

        have_torch = _ilu.find_spec("torch") is not None
    except Exception:
        have_torch = False

    # Self-fingerprint: proves which copy of this file actually executed. A
    # stale container or dataset mount produced a run whose traceback pointed at
    # line numbers from the previous version, and nothing in the output made
    # that visible.
    import hashlib

    _self = Path(__file__).read_bytes()
    self_fingerprint = hashlib.sha256(_self).hexdigest()[:16]
    print(
        f"model_probe self-fingerprint: {self_fingerprint} ({len(_self.splitlines())} lines)",
        flush=True,
    )

    report = {
        "self_fingerprint": self_fingerprint,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "torch_available": have_torch,
        "registry_size": len(names),
        "results": [],
    }

    failures = 0
    for name in names:
        started = time.time()
        entry: dict[str, Any] = {
            "model": name,
            "seed_sensitive": name in SEED_SENSITIVE,
            "stateful": name in STATEFUL,
        }
        try:
            first = oracle(probe(name, seed=DEFAULT_SEED))
            second = oracle(probe(name, seed=DEFAULT_SEED))
            other = oracle(probe(name, seed=DEFAULT_SEED + 1))
            fallback = used_fallback(probe(name, seed=DEFAULT_SEED), expected_name=name)
            entry.update(
                # "skipped" is deliberately distinct from "ok": a model that
                # fell back (no torch) was never exercised, and counting it as a
                # pass is how a gap stays hidden.
                status="skipped" if fallback else "ok",
                fallback_reason=fallback,
                reproducible=(first == second),
                seed_sensitive=(first != other),
                agrees_with_record=((first != other) == (name in SEED_SENSITIVE)),
            )
        except Exception as exc:
            entry.update(status="fail", error=f"{type(exc).__name__}: {exc}"[:200])
            failures += 1
        entry["seconds"] = round(time.time() - started, 2)
        # Also record it structurally, so a probe run on Kaggle leaves a
        # queryable table rather than only console lines. Best-effort: the
        # probe must not fail because a write did.
        try:
            from operator1.model_run_log import record_run

            record_run(
                model=name,
                ok=entry.get("status") == "ok",
                seconds=entry["seconds"],
                error=str(entry.get("error") or entry.get("fallback_reason") or ""),
                metrics={"reproducible": float(bool(entry.get("reproducible")))},
                run_id="model_probe",
            )
        except Exception as _rl_exc:  # never break the probe on a log write
            print(f"  (model run log unavailable: {_rl_exc})", flush=True)
        report["results"].append(entry)
        marker = {"ok": "ok  ", "fail": "FAIL", "skipped": "SKIP"}[entry["status"]]
        print(
            f"[{marker}] {name:28} {entry['seconds']:>7.2f}s "
            f"{entry.get('error') or entry.get('fallback_reason', '')}",
            flush=True,
        )

    report["failures"] = failures
    report["ok"] = sum(1 for r in report["results"] if r["status"] == "ok")
    report["skipped_by_dependency"] = [
        r["model"] for r in report["results"] if r["status"] == "skipped"
    ]
    # The output directory may not exist yet (on Kaggle the report path is
    # /kaggle/working/cache/..., which nothing creates before the registry runs).
    # Without this the whole run ends in FileNotFoundError *after* every model
    # has already succeeded, which is the most wasteful possible failure.
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(
        f"\nwrote {args.out}: {len(names)} models, {failures} failure(s), "
        f"torch={'yes' if have_torch else 'no'}",
        flush=True,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_run_registry_cli())
