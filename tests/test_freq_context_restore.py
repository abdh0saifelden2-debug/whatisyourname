"""The freq_constants thread-local must be restored after a per-frequency run (R154).

`run_single_frequency_pipeline` calls `set_freq(freq)` so downstream models read the
right constants, but **nothing restored it**. Measured consequence: a `--stage 7.4.1`
run executes the annual leg in the MAIN thread and leaves the context at "A"; `main.py`
then continues to Step 7, where `profile_builder` calls `get_periods_per_year()` with no
argument and computes `years = trading_days / periods_per_year` — 3.0 years became
**14.54** (252 -> 52) in the simulation, and `get_vol_annualization()` would scale
volatility by sqrt(1) instead of sqrt(252).

The stage-2 thread-pool path was accidentally safe (each worker has its own
thread-local), so only the main-thread paths leaked.

Fixed with a `@_restores_frequency` decorator that saves `get_freq()` and restores it in a
`finally`, so both the normal return and the early-return (empty cache) restore, and
nesting is preserved (a caller that had deliberately set a frequency gets it back).
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1 import freq_constants as fc
from operator1.steps import multi_frequency_runner as mfr


def _empty_resampled(freq: str):
    return mfr.ResampledCache(
        frequency=freq,
        label="annual",
        lookback_years=1,
        cache=pd.DataFrame(),
        n_periods=0,
        is_partial_last_period=False,
        original_daily_rows=0,
        resampled_rows=0,
        data_source="raw_filings",
    )


@pytest.fixture(autouse=True)
def _restore_freq():
    """Leave the shared thread-local as we found it (one owner: freq_constants)."""
    with fc.restore_freq():
        yield


def test_the_runner_restores_the_previous_frequency():
    """The invariant: after the call, the context is what it was before."""
    fc.set_freq("D")
    mfr.run_single_frequency_pipeline(resampled=_empty_resampled("A"))
    assert fc.get_freq() == "D", (
        "the frequency context leaked — a later no-arg reader would scale by 1/252"
    )


def test_the_runner_still_sets_the_frequency_while_it_runs():
    """The decorator must not have removed the set — only added a restore."""
    fc.set_freq("D")
    seen = {}

    @mfr._restores_frequency
    def probe():
        fc.set_freq("A")
        seen["inside"] = fc.get_freq()

    probe()
    assert seen["inside"] == "A", "the frequency was not set inside the call"
    assert fc.get_freq() == "D", "the previous frequency was not restored"


def test_nesting_is_preserved():
    """A caller that had set a non-default frequency gets THAT back, not 'D'."""
    fc.set_freq("Q")

    @mfr._restores_frequency
    def inner():
        fc.set_freq("A")

    inner()
    assert fc.get_freq() == "Q"


def test_a_measured_reader_uses_the_restored_value():
    """profile_builder's no-arg reader must see the real frequency, not the leak."""
    from operator1.report.profile_builder import get_periods_per_year

    fc.set_freq("D")
    mfr.run_single_frequency_pipeline(resampled=_empty_resampled("A"))
    assert get_periods_per_year() == 252, (
        f"periods_per_year() = {get_periods_per_year()} — the leaked frequency changed it"
    )


# ---------------------------------------------------------------------------
# The REAL leak path: Stage 7.4.1 runs the annual leg in the MAIN thread.
# ---------------------------------------------------------------------------


class _StubState:
    """The three members `_run_7_4_single_freq` reads. Nothing else is touched."""

    def __init__(self, resampled):
        self._resampled = resampled
        self.market_id = "us_edgar"
        self.company = "TEST"
        self.saved = []

    def load_mf_cache(self, freq):
        return self._resampled

    def load_mf_frequencies(self):
        return ["A"]

    def load_mf_context(self, freq):
        return None

    def save_mf_result(self, freq, result):
        self.saved.append(("result", freq))

    def save_mf_context(self, freq, context):
        self.saved.append(("context", freq))


def test_stage_7_4_1_does_not_leak_the_frequency_into_main(monkeypatch):
    """The documented consequence: a `--stage 7.4.1` run leaves the context at "A".

    This drives the REAL stage-7 entry point (`_run_7_4_single_freq`) rather than
    the runner directly, so the leak is checked where it actually happened.
    """
    from operator1.stages import stage7_integration

    monkeypatch.setattr(stage7_integration, "_get_mf_secrets", dict)
    fc.set_freq("D")
    state = _StubState(_empty_resampled("A"))

    stage7_integration._run_7_4_single_freq(state, "A")

    assert fc.get_freq() == "D", (
        "stage 7.4.1 leaked the annual frequency into the main thread; Step 7's "
        f"profile_builder would read periods_per_year()={fc.get_periods_per_year()}"
    )


def test_the_year_count_after_the_annual_leg_is_not_multiplied_by_five():
    """The end-to-end number: 756 trading days is 3.0 years, never 14.54."""
    from operator1.report.profile_builder import get_periods_per_year

    fc.set_freq("D")
    mfr.run_single_frequency_pipeline(resampled=_empty_resampled("A"))

    years = 756 / float(get_periods_per_year())
    assert years == pytest.approx(3.0), (
        f"756 trading days became {years:.2f} years; the leak divides by 52 not 252"
    )


# ---------------------------------------------------------------------------
# The scoped API lives with the state it scopes (R154 / Qlib "one declaration").
# ---------------------------------------------------------------------------


def test_use_freq_restores_on_normal_exit():
    fc.set_freq("D")
    with fc.use_freq("A"):
        assert fc.get_freq() == "A"
    assert fc.get_freq() == "D"


def test_use_freq_restores_on_exception():
    """A raised step must not leave the frequency behind."""
    fc.set_freq("D")
    # `pytest.raises`, not try/except: the exception must be ASSERTED, not swallowed.
    with pytest.raises(ValueError, match="boom"), fc.use_freq("A"):
        assert fc.get_freq() == "A"
        raise ValueError("boom")
    assert fc.get_freq() == "D"


def test_restore_freq_is_the_primitive_use_freq_is_built_on():
    """`restore_freq` restores whatever the body set -- it does not take a frequency."""
    fc.set_freq("Q")
    with fc.restore_freq():
        fc.set_freq("M")
        assert fc.get_freq() == "M"
    assert fc.get_freq() == "Q"


def test_the_decorator_uses_the_owned_primitive_not_its_own_copy():
    """One implementation of save/restore: it must live in freq_constants."""
    import inspect

    from operator1.steps import multi_frequency_runner as m

    source = inspect.getsource(m._restores_frequency)
    assert "restore_freq" in source, (
        "the runner reimplements save/restore instead of using freq_constants.restore_freq"
    )
    assert "set_freq(previous)" not in source
