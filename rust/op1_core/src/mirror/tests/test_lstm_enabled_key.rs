//! MIRROR of `tests/test_lstm_enabled_key.py`.
//! `forecasting.lstm_enabled` must have an effect, and the default must change nothing.
//! 
//! F15 in `RESEARCH_STATE.md`. The key was declared in `config/global_config.yml`
//! and read by **nothing** — measured: `grep -rn 'lstm_enabled'` across all Python and
//! YAML returned exactly one config line and no code reference. An operator setting it
//! to `false` to stop a neural net training on a weak machine saw no effect and no
//! error, which is the same defect class as the inverted Altman thresholds.
//! 
//! It is now honoured as a **global veto** over the mode, rather than an enabler.
//! That polarity is deliberate: `true` is the declared default, so a veto makes the
//! default a no-op and every existing behaviour is preserved exactly. An enabler would
//! change what `mode: fast` does for every current run.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// If it is removed from config, this test and the wiring should go together.
/// python: def test_the_key_exists_in_config()
pub fn r_test_the_key_exists_in_config() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_the_key_exists_in_config") }

/// The regression this file exists for: a config key nothing consumes.
/// python: def test_the_key_is_read_by_code()
pub fn r_test_the_key_is_read_by_code() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_the_key_is_read_by_code") }

/// `mode: full` with the key absent or true must still use the batched LSTM.
/// python: def test_default_true_preserves_every_mode()
pub fn r_test_default_true_preserves_every_mode() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_default_true_preserves_every_mode") }

/// The whole point of wiring it: `false` must stop the batched LSTM.
/// python: def test_explicit_false_vetoes_full_mode()
pub fn r_test_explicit_false_vetoes_full_mode() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_explicit_false_vetoes_full_mode") }

/// Fast mode already skips the LSTM, so the key must be a no-op there.
/// python: def test_fast_mode_is_unaffected_by_the_veto()
pub fn r_test_fast_mode_is_unaffected_by_the_veto() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_fast_mode_is_unaffected_by_the_veto") }

/// A mode that would have used LSTM must not silently report that it did not.
/// python: def test_veto_is_logged_rather_than_silent()
pub fn r_test_veto_is_logged_rather_than_silent() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_veto_is_logged_rather_than_silent") }

/// YAML has several false spellings; `bool(...)` must not accept a truthy string.
/// python: def test_falsy_spellings_are_all_honoured(falsy)
pub fn r_test_falsy_spellings_are_all_honoured() -> pyo3::PyResult<()> { todo!("port tests/test_lstm_enabled_key.py::test_falsy_spellings_are_all_honoured") }

