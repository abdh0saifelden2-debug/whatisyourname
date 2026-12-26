//! MIRROR of `tests/test_freq_context_restore.py`.
//! The freq_constants thread-local must be restored after a per-frequency run (R154).
//! 
//! `run_single_frequency_pipeline` calls `set_freq(freq)` so downstream models read the
//! right constants, but **nothing restored it**. Measured consequence: a `--stage 7.4.1`
//! run executes the annual leg in the MAIN thread and leaves the context at "A"; `main.py`
//! then continues to Step 7, where `profile_builder` calls `get_periods_per_year()` with no
//! argument and computes `years = trading_days / periods_per_year` — 3.0 years became
//! **14.54** (252 -> 52) in the simulation, and `get_vol_annualization()` would scale
//! volatility by sqrt(1) instead of sqrt(252).
//! 
//! The stage-2 thread-pool path was accidentally safe (each worker has its own
//! thread-local), so only the main-thread paths leaked.
//! 
//! Fixed with a `@_restores_frequency` decorator that saves `get_freq()` and restores it in a
//! `finally`, so both the normal return and the early-return (empty cache) restore, and
//! nesting is preserved (a caller that had deliberately set a frequency gets it back).
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The three members `_run_7_4_single_freq` reads. Nothing else is touched.
pub struct _StubState {
    // TODO: fields from the Python implementation
}

impl _StubState {
    /// python: def __init__(self, resampled)
    pub fn r___init__(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.__init__") }
    /// python: def load_mf_cache(self, freq)
    pub fn r_load_mf_cache(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.load_mf_cache") }
    /// python: def load_mf_frequencies(self)
    pub fn r_load_mf_frequencies(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.load_mf_frequencies") }
    /// python: def load_mf_context(self, freq)
    pub fn r_load_mf_context(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.load_mf_context") }
    /// python: def save_mf_result(self, freq, result)
    pub fn r_save_mf_result(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.save_mf_result") }
    /// python: def save_mf_context(self, freq, context)
    pub fn r_save_mf_context(&self) -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_StubState.save_mf_context") }
}

/// python: def _empty_resampled(freq)
pub fn r__empty_resampled() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_empty_resampled") }

/// Leave the shared thread-local as we found it (one owner: freq_constants).
/// python: def _restore_freq()
pub fn r__restore_freq() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::_restore_freq") }

/// The invariant: after the call, the context is what it was before.
/// python: def test_the_runner_restores_the_previous_frequency()
pub fn r_test_the_runner_restores_the_previous_frequency() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_the_runner_restores_the_previous_frequency") }

/// The decorator must not have removed the set — only added a restore.
/// python: def test_the_runner_still_sets_the_frequency_while_it_runs()
pub fn r_test_the_runner_still_sets_the_frequency_while_it_runs() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_the_runner_still_sets_the_frequency_while_it_runs") }

/// A caller that had set a non-default frequency gets THAT back, not 'D'.
/// python: def test_nesting_is_preserved()
pub fn r_test_nesting_is_preserved() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_nesting_is_preserved") }

/// profile_builder's no-arg reader must see the real frequency, not the leak.
/// python: def test_a_measured_reader_uses_the_restored_value()
pub fn r_test_a_measured_reader_uses_the_restored_value() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_a_measured_reader_uses_the_restored_value") }

/// The documented consequence: a `--stage 7.4.1` run leaves the context at "A".
/// python: def test_stage_7_4_1_does_not_leak_the_frequency_into_main(monkeypatch)
pub fn r_test_stage_7_4_1_does_not_leak_the_frequency_into_main() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_stage_7_4_1_does_not_leak_the_frequency_into_main") }

/// The end-to-end number: 756 trading days is 3.0 years, never 14.54.
/// python: def test_the_year_count_after_the_annual_leg_is_not_multiplied_by_five()
pub fn r_test_the_year_count_after_the_annual_leg_is_not_multiplied_by_five() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_the_year_count_after_the_annual_leg_is_not_multiplied_by_five") }

/// python: def test_use_freq_restores_on_normal_exit()
pub fn r_test_use_freq_restores_on_normal_exit() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_use_freq_restores_on_normal_exit") }

/// A raised step must not leave the frequency behind.
/// python: def test_use_freq_restores_on_exception()
pub fn r_test_use_freq_restores_on_exception() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_use_freq_restores_on_exception") }

/// `restore_freq` restores whatever the body set -- it does not take a frequency.
/// python: def test_restore_freq_is_the_primitive_use_freq_is_built_on()
pub fn r_test_restore_freq_is_the_primitive_use_freq_is_built_on() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_restore_freq_is_the_primitive_use_freq_is_built_on") }

/// One implementation of save/restore: it must live in freq_constants.
/// python: def test_the_decorator_uses_the_owned_primitive_not_its_own_copy()
pub fn r_test_the_decorator_uses_the_owned_primitive_not_its_own_copy() -> pyo3::PyResult<()> { todo!("port tests/test_freq_context_restore.py::test_the_decorator_uses_the_owned_primitive_not_its_own_copy") }

