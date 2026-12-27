"""`ModelConfig` publishes nine regime-selected values; ONE of them reaches a model (R155).

Measured 2026-12-20 with an AST attribute scan over `operator1/`, `main.py`,
`dashboard.py`, `backtest_runner.py`, `run.py`: of the nine `ModelConfig` fields only
`mc_n_paths` has a consumer (`stage7_integration.py:67` ->
`run_scenario_engine(n_paths=...)`). The other eight are set per regime in
`_MODEL_CONFIGS`, interpolated by `get_soft_transition_config`, serialised into the
company profile, and read by nothing.

The defect was in the REPORT: `_build_unified_survival_system_section` rendered them as

    **Model Reconfiguration:**
    - Kalman noise: 5.0x process, 3.0x observation
    - NN lookback capped at 5 days
    - MC simulation: 30,000 paths, P99 stress

which tells an operator the pipeline reconfigured the Kalman filter and the neural
network. It did not: `fit_kalman` takes no noise argument at all, the particle filter's
`process_noise`/`observation_noise` are never overridden, and no stress percentile exists
in the Monte Carlo (`monte_carlo.py` computes p5/p95 only).

The fix: a measured `MODEL_CONFIG_CONSUMERS` table in the controller, a derived
`model_config_applied` block in the profile, and a report that separates what is in force
from what is only recorded. These tests pin all three, and fail on the reverted code.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

_REPO = pathlib.Path(__file__).resolve().parents[1]
_SCAN_ROOTS = ("operator1", "main.py", "dashboard.py", "backtest_runner.py", "run.py")
_CONTROLLER = "operator1/analysis/survival_regime_controller.py"


def _field_names() -> list[str]:
    from operator1.analysis.survival_regime_controller import _model_config_field_names

    return _model_config_field_names()


#: Every `.<attr>` access outside the controller, parsed ONCE per session.
#: Measured: parsing the tree per field cost 10.3s for 8 fields; one pass costs ~1.3s.
_ATTRIBUTE_INDEX: dict[str, list[str]] | None = None


def _attribute_index() -> dict[str, list[str]]:
    """Map attribute name -> every `.<attr>` access site outside the controller."""
    global _ATTRIBUTE_INDEX
    if _ATTRIBUTE_INDEX is not None:
        return _ATTRIBUTE_INDEX
    index: dict[str, list[str]] = {}
    for root in _SCAN_ROOTS:
        path = _REPO / root
        files = list(path.rglob("*.py")) if path.is_dir() else [path]
        for file in files:
            if file.name == "survival_regime_controller.py":
                continue
            # No try/except: a file that will not parse is a FAILURE of this scan,
            # not a file to skip. The gate compiles every file, so this cannot fire
            # on a healthy tree -- and if it does, the assertion below is wrong.
            tree = ast.parse(file.read_text(encoding="utf-8"))
            site = str(file.relative_to(_REPO))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute):
                    index.setdefault(node.attr, []).append(f"{site}:{node.lineno}")
    _ATTRIBUTE_INDEX = index
    return index


def _consumer_hits(field: str) -> list[str]:
    """Every `.<field>` attribute access outside the controller that DEFINES it."""
    return _attribute_index().get(field, [])


def test_the_report_no_longer_claims_a_reconfiguration_that_did_not_happen():
    """The four false claims must be gone from the rendered section."""
    from operator1.report.report_generator import _build_unified_survival_system_section

    text = _build_unified_survival_system_section(
        {
            "unified_survival_system": {
                "available": True,
                "current_regime": "extreme_survival",
                "is_survival": True,
                "regime_switches": 2,
                "model_config": {
                    "kalman_process_noise_mult": 5.0,
                    "kalman_obs_noise_mult": 3.0,
                    "nn_lookback_cap": 5,
                    "nn_lr_mult": 3.0,
                    "mc_n_paths": 30000,
                    "mc_stress_percentile": 0.99,
                },
                "model_config_applied": {
                    "fields": ["mc_n_paths"],
                    "unwired_fields": ["kalman_process_noise_multiplier"],
                },
            }
        }
    )
    for claim in ("Kalman noise", "NN lookback capped", "P99 stress"):
        assert claim not in text, f"the report still claims {claim!r}, which no model applies"


def test_the_report_names_the_unwired_values_as_recorded_not_applied():
    """The reader must be told the difference, in words."""
    from operator1.report.report_generator import _build_unified_survival_system_section

    text = _build_unified_survival_system_section(
        {
            "unified_survival_system": {
                "available": True,
                "current_regime": "extreme_survival",
                "is_survival": True,
                "model_config": {"mc_n_paths": 30000},
                "model_config_applied": {
                    "fields": ["mc_n_paths"],
                    "unwired_fields": ["a", "b", "c", "d", "e", "f", "g", "h"],
                },
            }
        }
    )
    assert "NOT applied" in text
    assert "8 of 9" in text, "the count of unwired fields must be stated, not implied"


def test_the_only_wired_field_is_still_reported_as_a_real_value():
    """The fix must not have silenced the one value that IS in force."""
    from operator1.report.report_generator import _build_unified_survival_system_section

    text = _build_unified_survival_system_section(
        {
            "unified_survival_system": {
                "available": True,
                "current_regime": "extreme_survival",
                "is_survival": True,
                "model_config": {"mc_n_paths": 30000},
                "model_config_applied": {
                    "fields": ["mc_n_paths"],
                    "unwired_fields": ["x"],
                },
            }
        }
    )
    assert "30,000 paths" in text, "mc_n_paths IS consumed and must still be reported"


def test_every_declared_consumer_is_a_real_one():
    """A field added to MODEL_CONFIG_CONSUMERS must have an attribute access somewhere.

    This is the falsifiable half: the table is a claim about the codebase, so the
    codebase is re-scanned. Adding an entry without wiring it fails here.
    """
    from operator1.analysis.survival_regime_controller import MODEL_CONFIG_CONSUMERS

    for field in MODEL_CONFIG_CONSUMERS:
        hits = _consumer_hits(field)
        assert hits, f"{field} is declared consumed but has no reader outside the controller"


def test_every_wired_field_is_declared_as_wired():
    """The OTHER direction of the declare-then-verify contract.

    `test_every_declared_consumer_is_a_real_one` checks "declared -> has a reader".
    This checks "has a reader -> declared". Without it a field wired tomorrow would
    silently stay listed as unwired (and the report would keep telling the operator
    it is not applied), so the two directions together make `MODEL_CONFIG_CONSUMERS`
    a contract rather than a note.
    """
    from operator1.analysis.survival_regime_controller import MODEL_CONFIG_CONSUMERS

    for field in _field_names():
        if field in MODEL_CONFIG_CONSUMERS:
            continue
        hits = _consumer_hits(field)
        assert not hits, (
            f"{field} HAS a reader ({hits[:3]}) but is declared unwired: add it to "
            "MODEL_CONFIG_CONSUMERS with its consumer so the report stops saying it is "
            "not applied"
        )


def test_the_unwired_set_is_exactly_what_was_measured():
    """Pin the measured count so a new field cannot silently join the wired side."""
    from operator1.analysis.survival_regime_controller import MODEL_CONFIG_CONSUMERS

    fields = _field_names()
    assert len(fields) == 9, f"ModelConfig now has {len(fields)} fields; re-measure R155"
    unwired = sorted(set(fields) - set(MODEL_CONFIG_CONSUMERS))
    assert len(unwired) == 8, f"expected 8 unwired fields, got {len(unwired)}: {unwired}"
    assert set(MODEL_CONFIG_CONSUMERS) == {"mc_n_paths"}


def test_the_profile_carries_the_derived_applied_block():
    """`to_profile_dict` must expose the applied/unwired split the report reads."""
    from operator1.analysis.survival_regime_controller import (
        MODEL_CONFIG_CONSUMERS,
        _model_config_field_names,
    )

    source = (_REPO / _CONTROLLER).read_text(encoding="utf-8")
    assert '"model_config_applied"' in source
    assert "unwired_fields" in source
    # derived, not hand-listed: the field list comes from the dataclass
    assert "_model_config_field_names()" in source
    assert set(_model_config_field_names()) - set(MODEL_CONFIG_CONSUMERS)


@pytest.mark.parametrize("field", ["mc_stress_percentile", "mc_regime_filter"])
def test_the_monte_carlo_fields_are_unwired_and_stay_that_way(field: str) -> None:
    """Two of the eight have names that read as if they were wired; record the truth.

    `mc_stress_percentile` is 0.99 in the two survival regimes and is printed as
    "P99 stress", but `monte_carlo.py` computes p5/p95 only and `run_scenario_engine`
    takes no percentile argument. `mc_regime_filter` is "crisis" in two regimes and is
    read nowhere at all.
    """
    from operator1.analysis.survival_regime_controller import MODEL_CONFIG_CONSUMERS

    assert field not in MODEL_CONFIG_CONSUMERS
    assert not _consumer_hits(field), f"{field} now HAS a reader: re-measure and wire it"


# ---------------------------------------------------------------------------
# R156: the same defect class in the module's declared "five dimensions".
# ---------------------------------------------------------------------------

_DEAD_ACCESSORS = (
    "get_regime",
    "get_active_variables",
    "get_priority_variables",
    "is_variable_frozen",
    "should_forecast_horizon",
    "bound_forecast",
)


def test_the_six_declared_accessors_are_still_unreferenced():
    """R156 measured six accessors with ZERO references. Pin it, don't hide it.

    This is a RECORDED finding, not a fix: wiring any of them changes model
    output (rules 6-8). The test exists so that wiring one shows up here as a
    failure to re-measure, and so nobody mistakes them for a working API.
    """
    for name in _DEAD_ACCESSORS:
        assert not _consumer_hits(name), (
            f"{name} now has a caller: re-measure R156 and delete it from this list"
        )


def test_horizon_compression_is_reported_but_not_applied():
    """The aggregator uses the FIXED horizon table, not the regime's subset."""
    from operator1.analysis.survival_regime_controller import get_active_horizons
    from operator1.models.forecasting import HORIZONS

    compressed = get_active_horizons("extreme_survival")
    assert set(compressed) == {"1d", "5d"}, "the controller does compress the set"
    assert set(HORIZONS) == {"1d", "5d", "21d", "252d"}, (
        "the aggregator's table is fixed and still has all four horizons -- "
        "that is why the compression never reaches a prediction"
    )


def test_correlation_switching_is_report_only():
    """The two override builders have no caller outside the controller itself."""
    for name in ("get_crisis_correlation_override", "get_copula_type_override"):
        assert not _consumer_hits(name), f"{name} now has an external caller: re-measure R156"
