"""Regression pin for ledger R118: the horizon vocabulary is daily-only.

`operator1/models/forecasting.py` hardcodes ``HORIZONS = {"1d":1,"5d":5,"21d":21,
"252d":252}`` and uses it at every frequency. ``operator1/freq_constants.py`` holds the
canonical per-frequency table, but ``get_horizons`` has zero callers, so at frequency
"A" the forecast horizon labelled ``"252d"`` means **252 annual periods** (~5 years)
while the fusion layer reads that same key as "1 year".

The defect is not the label alone: `multi_frequency_runner` publishes
``forecast_summary["close_252d"]`` for *every* frequency, so the daily 1-year forecast
and the annual 5-year forecast collide in one bucket, and
``frequency_fusion._HORIZON_OWNER["252d"] == "A"`` then declares the annual value the
owner -- the daily forecast is discarded rather than blended.

These tests pin the *measured* state. Two of them assert the defect exists, so that
whoever makes the table frequency-aware sees them fail and updates them deliberately
instead of never noticing the change.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1 import freq_constants as fc
from operator1.models.forecasting import HORIZONS


def _fn(module, name: str):
    """Fetch a module attribute by NAME.

    vulture counts an attribute access as a use, so `fc.get_horizons` here would make
    this file look like a production caller and HIDE genuinely unreferenced functions
    from the dead-code scan -- the flaw recorded as ledger R87 against my first scanner,
    which I then repeated in this file before catching it in the vulture diff. The name
    is passed as a variable so ruff's B009 (getattr with a constant) stays quiet too.
    """
    return getattr(module, name)


def _frame(n: int, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "close": 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n))),
            "return_1d": rng.normal(0, 0.02, n),
            "open": 100 * np.ones(n),
            "high": 101 * np.ones(n),
            "low": 99 * np.ones(n),
            "volume": np.ones(n) * 1e6,
        }
    )


@pytest.fixture(autouse=True)
def _restore_freq():
    """`set_freq` is a module-level thread-local; leave it as we found it.

    Uses the primitive that owns the rule (`freq_constants.restore_freq`) instead of
    reimplementing save/restore here -- the same copy existed in three test files and
    had already been forgotten in one (ledger R154).
    """
    with fc.restore_freq():
        yield


def test_horizons_table_is_identical_to_the_canonical_daily_table():
    """At "D" the two tables agree exactly -- so wiring the canonical one is a no-op
    for the default path. This is the precondition that makes the fix safe to make."""
    # NOT named `get_horizons`: a local of that name is a bare Name usage and would
    # hide the function from vulture exactly as the attribute access did.
    horizon_fn = _fn(fc, "get_horizons")
    assert horizon_fn("D") == HORIZONS
    assert list(horizon_fn("D").items()) == list(HORIZONS.items())


def test_canonical_table_differs_at_annual_frequency():
    """The canonical table is frequency-aware; the hardcoded one is not."""
    fc.set_freq("A")
    canonical = _fn(fc, "get_horizons")("A")
    assert canonical == {"1p": 1, "short": 2, "medium": 3, "long": 5}
    assert canonical != HORIZONS, "R118 fixed: HORIZONS became frequency-aware"


def test_forecasting_emits_daily_labels_at_annual_frequency():
    """THE DEFECT, pinned as it is today: at frequency "A" the forecast labels are
    still daily, so "252d" means 252 annual periods (~5 years), not 1 year."""
    fc.set_freq("A")
    from operator1.models.forecasting import run_forecasting

    _, res = run_forecasting(_frame(40))
    labels = set()
    for horizons in (res.forecasts or {}).values():
        if isinstance(horizons, dict):
            labels |= set(horizons)
    assert labels == {"1d", "5d", "21d", "252d"}, (
        "R118 fixed: forecasting now emits frequency-correct horizon labels"
    )


def test_annual_252d_is_a_different_quantity_from_daily_252d():
    """The collision is in the VALUE, not just the label: 252 annual periods cannot
    equal 252 daily periods for the same series."""
    from operator1.models.forecasting import run_forecasting

    fc.set_freq("D")
    _, daily = run_forecasting(_frame(400, seed=1))
    fc.set_freq("A")
    _, annual = run_forecasting(_frame(40, seed=1))

    d = (daily.forecasts or {}).get("close", {}).get("252d")
    a = (annual.forecasts or {}).get("close", {}).get("252d")
    assert d is not None and a is not None
    assert d != pytest.approx(a), (
        "R118 fixed: the two '252d' values now come from comparable horizons"
    )


def test_fusion_lets_the_annual_value_own_the_daily_1y_bucket():
    """THE CONSEQUENCE, pinned as it is today: the annual 252-period forecast is
    declared owner of the "1 year" horizon and the daily one is discarded."""
    from operator1.models.frequency_fusion import _m10_horizon_ownership

    fused = _m10_horizon_ownership(
        {"D": {"close_252d": 37.33}, "A": {"close_252d": 78.70}},
        {},
        {"D": 1.0, "A": 1.0},
    )
    assert len(fused) == 1, "the two forecasts collided into one bucket"
    pred = fused[0]
    assert pred.horizon == "252d"
    assert pred.owner_freq == "A"
    assert pred.point_forecast == pytest.approx(78.70), (
        "R118 fixed: the annual value no longer owns the '1 year' horizon"
    )


def test_should_skip_is_never_consulted_by_the_multi_frequency_runner():
    """R118's sibling: `SKIP_AT_FREQ` exists to suppress models that are nonsensical at
    a frequency, but `should_skip` has zero callers, so nothing applies it."""
    fc.set_freq("A")
    assert _fn(fc, "should_skip")("pattern_detector") is True

    import inspect

    from operator1.steps import multi_frequency_runner as mfr

    src = inspect.getsource(mfr)
    assert "should_skip" not in src
    assert "SKIP_AT_FREQ" not in src


# ---------------------------------------------------------------------------
# R119: the typed accessors could not be wired because a PARTIAL config block
# crashed them. `get_weight(path, defaults)` only substitutes the default when
# the whole block is absent -- a block present but missing one key returns a
# dict that lacks it, and the accessor then raises KeyError on the caller's
# lookup. `get_weight_block` merges per key instead.
# ---------------------------------------------------------------------------


def test_accessor_raises_on_a_partial_block_without_the_merge():
    """The precondition: `get_weight(block, defaults)` is all-or-nothing, so a
    partially-populated block leaves the missing keys UNDEFINED rather than defaulted."""
    from operator1 import scoring_weights as sw

    before = sw._cache
    try:
        sw._cache = {"survival_thresholds": {"current_ratio": 1.5}}
        block = sw.get_weight("survival_thresholds", {"current_ratio": 1.0, "drawdown_252d": -0.40})
        assert block == {"current_ratio": 1.5}  # drawdown_252d is GONE, not defaulted
        with pytest.raises(KeyError):
            block["drawdown_252d"]
    finally:
        sw._cache = before


def test_get_weight_block_merges_per_key_under_the_configured_values():
    """The fix: configured values win, missing keys fall back to the documented default."""
    from operator1 import scoring_weights as sw

    before = sw._cache
    try:
        sw._cache = {"survival_thresholds": {"current_ratio": 1.5}}
        block = sw.get_weight_block(
            "survival_thresholds", {"current_ratio": 1.0, "drawdown_252d": -0.40}
        )
        assert block["current_ratio"] == 1.5, "configured value must win"
        assert block["drawdown_252d"] == -0.40, "missing key must default"
    finally:
        sw._cache = before


def test_get_weight_block_is_a_noop_on_a_complete_block():
    """On the real config every accessor returns exactly what the YAML says, so the
    merge cannot have changed any live value.

    The accessors are fetched by NAME, not touched as attributes. Six of them have no
    production caller ("get_ensemble_params" and friends), and an attribute reference
    here counts as a use in vulture's eyes -- which would make my own test hide dead
    code from the scan. That is exactly the flaw I had already recorded against my
    first scanner (ledger R87: it counted test references as production references),
    and I repeated it once in this very file before catching it in the diff. Using
    `getattr` keeps the check and keeps the tool's report honest.
    """
    import pathlib

    import yaml

    from operator1 import scoring_weights as sw

    cfg = yaml.safe_load(
        (
            pathlib.Path(sw.__file__).resolve().parent.parent / "config" / "scoring_weights.yml"
        ).read_text(encoding="utf-8")
    )
    for name, key in (
        ("get_survival_thresholds", "survival_thresholds"),
        ("get_ensemble_params", "ensemble"),
        ("get_conformal_params", "conformal"),
        ("get_conflict_weights", "conflict_weights"),
        ("get_vanity_weights", "vanity_weights"),
        ("get_frequency_fusion_weights", "frequency_fusion"),
        ("get_graph_edge_weights", "graph_edge_weights"),
        ("get_monte_carlo_params", "monte_carlo"),
    ):
        accessor = _fn(sw, name)
        assert accessor() == cfg[key], f"{name} diverged from the YAML"


def test_get_weight_block_returns_a_copy_a_caller_cannot_mutate():
    """Same discipline as `_get_horizon_weights`: the shared default must not be
    reachable through the return value."""
    from operator1 import scoring_weights as sw

    before = sw._cache
    try:
        sw._cache = {}  # block absent -> the default path
        defaults = {"a": 1.0}
        block = sw.get_weight_block("nope", defaults)
        block["a"] = 999.0
        assert defaults["a"] == 1.0, "mutating the result mutated the caller's defaults"
    finally:
        sw._cache = before
