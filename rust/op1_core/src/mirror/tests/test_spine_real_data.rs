//! MIRROR of `tests/test_spine_real_data.py`.
//! The spine against REAL data: byte-identical to the hand-written path (rung 4's gate).
//! 
//! Why this test exists
//! --------------------
//! Rung 4 (moving `main.py`'s 18 step call sites onto `run_steps`) was deferred for several turns
//! on the claim that it "needs a full pipeline run against real data, which no local cache
//! supports". That claim was **wrong** — re-measured, the repo has a real 502-row x 354-column
//! daily cache at
//! ``cache/kaggle/AbduK5_operator1-ca-sedar-aapl/cache/AAPL_2024-12-31/mf/D_cache.parquet``.
//! 
//! With it, the gate can finally be answered the way it should be: run the same steps through
//! (a) the hand-written try/except shape `main.py` uses today and (b) the spine, and require the
//! resulting frames to be **exactly** equal.
//! 
//! What it proves
//! --------------
//! `run_steps(..., tolerate=PIPELINE_TOLERATED)` is behaviourally **inert** with respect to the
//! frame: same columns, same values, byte-for-byte, on production-shaped data. So the spine can
//! replace the hand-written sites without changing what the pipeline computes — which is the only
//! prerequisite rung 4 was waiting on.
//! 
//! What it does NOT prove
//! ----------------------
//! The five I/O steps (`cross_asset_signals`, `options_signals`, `event_calendar`,
//! `six_proxies`, `news_sentiment`) are excluded: they would fetch, and a test must not. Their
//! frame behaviour is covered by the offline injection gate in `test_rung3_adoption_blockers.py`.
//! 
//! The cache is committed under `cache/kaggle/`, so this test needs no network and no fixture
//! invention. If it is ever removed, the test skips with a reason rather than silently passing —
//! a skip that hides a gate is the hole rule 9 forbids.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _real_cache()
pub fn r__real_cache() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::_real_cache") }

/// python: def _frame_only_order()
pub fn r__frame_only_order() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::_frame_only_order") }

/// Guard the fixture: a 14-row monthly cache would make this gate vacuous.
/// python: def test_the_real_cache_is_big_enough_to_be_meaningful()
pub fn r_test_the_real_cache_is_big_enough_to_be_meaningful() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::test_the_real_cache_is_big_enough_to_be_meaningful") }

/// rung 4's gate, answered on real data instead of deferred.
/// python: def test_spine_is_byte_identical_to_the_handwritten_path_on_real_data()
pub fn r_test_spine_is_byte_identical_to_the_handwritten_path_on_real_data() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::test_spine_is_byte_identical_to_the_handwritten_path_on_real_data") }

/// With every declared input supplied, nothing may be silently degraded.
/// python: def test_a_full_run_on_real_data_reports_no_failure_and_no_degradation()
pub fn r_test_a_full_run_on_real_data_reports_no_failure_and_no_degradation() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::test_a_full_run_on_real_data_reports_no_failure_and_no_degradation") }

/// The inverse: withhold one declared input and the run must SAY it degraded.
/// python: def test_the_monitor_reports_degradation_when_an_input_is_withheld()
pub fn r_test_the_monitor_reports_degradation_when_an_input_is_withheld() -> pyo3::PyResult<()> { todo!("port tests/test_spine_real_data.py::test_the_monitor_reports_degradation_when_an_input_is_withheld") }

