"""Resample prep must be idempotent: it is called from two stages.

`run_7_4_0_resample_prep` is invoked from Stage 2.0 (`run_2_0_resample_prep`, the
frequency-first path) and from Stage 7.4 (`run_7_4_multi_frequency`, the
backward-compatible path). Both write the same state. There was no guard, so a run
touching both rebuilt every frequency cache twice from identical inputs --
measured, two back-to-back calls produced 5 resample operations each.

The guard keys on which frequencies were **actually saved**, not on the requested
frequency list. That distinction is the whole bug:

* A frequency is appended to the list *before* its cache is built.
* The build is then skipped when fewer than 3 periods are available
  (``n_periods < 3``) -- which is normal for an annual cache built from a short
  window.

So the list can advertise a frequency with no cache on disk. A first version of
this guard compared against the list and therefore *never* fired: the counts could
not match. The completion marker records what was written, and the guard checks
those files still exist.

The tests here are behavioural -- they count actual resample operations -- because
a source-level check would not have caught the list-versus-saved mistake.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import pytest

import operator1.steps.cache_handler as ch
from operator1.pipeline_state import PipelineState
from operator1.stages.stage7_integration import run_7_4_0_resample_prep


def _state(tmp_path) -> PipelineState:
    idx = pd.bdate_range("2022-01-03", periods=300)
    rng = np.random.default_rng(0)
    state = PipelineState()
    state.output_dir = str(tmp_path)
    state.market_id = "us_sec_edgar"
    state.company = "TEST"
    state.cache = pd.DataFrame(
        {
            "open": 100 + rng.normal(size=300).cumsum(),
            "high": 101 + rng.normal(size=300).cumsum(),
            "low": 99 + rng.normal(size=300).cumsum(),
            "close": 100 + rng.normal(size=300).cumsum(),
            "volume": rng.integers(100_000, 1_000_000, 300).astype(float),
        },
        index=idx,
    )
    state.income_df = pd.DataFrame()
    state.balance_df = pd.DataFrame()
    state.cashflow_df = pd.DataFrame()
    state.quotes_df = state.cache.reset_index(names="date")
    return state


class _Counter:
    """Counts real resample operations by wrapping the module function."""

    def __init__(self):
        self.n = 0
        self._orig = ch.resample_cache_to_frequency

    def __enter__(self):
        outer = self

        def spy(*args, **kwargs):
            outer.n += 1
            return outer._orig(*args, **kwargs)

        ch.resample_cache_to_frequency = spy
        return self

    def __exit__(self, *exc):
        ch.resample_cache_to_frequency = self._orig
        return False


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


def test_second_call_does_not_rebuild(tmp_path):
    """The property the guard exists for."""
    state = _state(tmp_path)
    with _Counter() as counter:
        run_7_4_0_resample_prep(state)
        first = counter.n
        assert first > 0, "the first call did no work; the fixture proves nothing"

        run_7_4_0_resample_prep(state)
        second = counter.n

    assert second == first, (
        f"the second call rebuilt the caches: {first} -> {second} resample operations"
    )


def test_a_completion_marker_is_written(tmp_path):
    state = _state(tmp_path)
    run_7_4_0_resample_prep(state)
    marker = state._mf_dir() / "_prep_complete.json"
    assert marker.exists(), "no completion marker was written"


def test_the_marker_lists_only_frequencies_that_were_saved(tmp_path):
    """The list-versus-saved distinction: every name in the marker has a file."""
    import json

    state = _state(tmp_path)
    run_7_4_0_resample_prep(state)
    marker = state._mf_dir() / "_prep_complete.json"
    saved = json.loads(marker.read_text(encoding="utf-8")).get("saved", [])
    assert saved, "the marker recorded no frequencies"
    for freq in saved:
        assert (state._mf_dir() / f"{freq}_cache.parquet").exists(), (
            f"marker claims {freq} was saved but the parquet is missing"
        )


def test_deleting_a_cache_forces_a_rebuild(tmp_path):
    """Positive control: the guard must not skip work that is genuinely missing.

    If the guard only looked at a marker file and never at the data it describes,
    a deleted cache would be silently skipped and downstream stages would find
    nothing.
    """
    state = _state(tmp_path)
    run_7_4_0_resample_prep(state)

    marker = state._mf_dir() / "_prep_complete.json"
    import json

    saved = json.loads(marker.read_text(encoding="utf-8")).get("saved", [])
    assert saved
    (state._mf_dir() / f"{saved[0]}_cache.parquet").unlink()

    with _Counter() as counter:
        run_7_4_0_resample_prep(state)
    assert counter.n > 0, "a missing cache must trigger a rebuild, not a skip"


def test_a_fresh_state_directory_runs_the_work(tmp_path):
    """Negative control: nothing to skip on the first pass."""
    state = _state(tmp_path)
    with _Counter() as counter:
        run_7_4_0_resample_prep(state)
    assert counter.n > 0
