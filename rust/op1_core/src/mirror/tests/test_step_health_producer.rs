//! MIRROR of `tests/test_step_health_producer.py`.
//! R34: the step-health chain had a consumer and no producer.
//! 
//! The defect
//! ----------
//! R30 wired the monitoring arrangement *consumer-first*:
//! 
//!     RunManifest.step_health  ->  step_health_summary()  ->  build_run_summary(...)
//!         ->  the `## Step health` markdown section
//! 
//! and threaded a ``step_health=`` keyword through ``_report_run_outcome``. Measured at fix time:
//! that function has exactly **one** production caller (``main.py``'s ``__main__`` block) and it
//! passed **three positional arguments** -- never ``step_health``. So ``manifest.step_health`` was
//! always ``{}`` and every real run printed *"Not recorded"*.
//! 
//! Compounding it: ``run_steps`` has **zero** production callers. ``main()`` calls the 17 pipeline
//! steps by hand at 17 sequential sites (order measured to be exactly ``MAIN_PIPELINE_ORDER``), so
//! no ``StepMonitor`` was ever constructed either. The arrangement's stated purpose -- a failure
//! that is *seen*, named and actionable -- was unreachable in production, while the report actively
//! announced that nothing was recorded.
//! 
//! The fix, and why it is shaped this way
//! --------------------------------------
//! ``SiteRecorder`` collects outcomes from the sites that already decide them. It is deliberately
//! NOT a ``StepMonitor`` subclass: a ``StepMonitor`` is driven by the spine, whereas these sites
//! report only what they know. Both produce the same ``as_dict()`` shape, so the reporter cannot
//! tell them apart -- which is the property asserted by a test, because a second shape is how a
//! "one policy" claim quietly becomes two.
//! 
//! What this file holds still
//! --------------------------
//! 1. The recorder's shape is interchangeable with ``StepMonitor`` (so the consumer needs no branch).
//! 2. The recorder cannot raise, even given nonsense -- an accounting hook that can break the run it
//!    reports on is worse than no hook.
//! 3. Tolerated classification comes from the DECLARED set, not from the site's opinion (the
//!    18-hand-written-decisions defect the arrangement exists to remove).
//! 4. The real chain renders a real value: recorder -> manifest -> summary -> markdown.
//! 5. Every pipeline step is recorded exactly once when the sites run -- including the failure.
//! 
//! Deliberately not asserted: that ``main()`` was executed end to end (it needs network/LLM access).
//! The chain is exercised from the recorder outwards, and the *call* wiring is checked structurally.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def test_as_dict_matches_StepMonitor_exactly()
pub fn r_test_as_dict_matches_StepMonitor_exactly() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_as_dict_matches_StepMonitor_exactly") }

/// python: def test_the_counts_are_the_same_ones_the_report_reads()
pub fn r_test_the_counts_are_the_same_ones_the_report_reads() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_the_counts_are_the_same_ones_the_report_reads") }

/// Nonsense values must not propagate. A wrong KEYWORD is a programming error and may raise
/// python: def test_record_survives_hostile_VALUES()
pub fn r_test_record_survives_hostile_VALUES() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_record_survives_hostile_VALUES") }

/// python: def test_a_recorder_with_no_tolerated_set_still_records()
pub fn r_test_a_recorder_with_no_tolerated_set_still_records() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_a_recorder_with_no_tolerated_set_still_records") }

/// Tolerated -> DEBUG; not tolerated -> WARNING. The same rule the spine applies.
/// python: def test_failures_are_logged_at_the_declared_level(caplog)
pub fn r_test_failures_are_logged_at_the_declared_level() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_failures_are_logged_at_the_declared_level") }

/// python: def test_tolerated_classification_follows_the_declared_set()
pub fn r_test_tolerated_classification_follows_the_declared_set() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_tolerated_classification_follows_the_declared_set") }

/// python: def test_a_successful_step_is_never_marked_tolerated()
pub fn r_test_a_successful_step_is_never_marked_tolerated() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_a_successful_step_is_never_marked_tolerated") }

/// If this ever diverges, "tolerated" would mean something the pipeline does not do.
/// python: def test_the_declared_set_is_the_pipeline_order()
pub fn r_test_the_declared_set_is_the_pipeline_order() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_the_declared_set_is_the_pipeline_order") }

/// recorder -> manifest -> build_run_summary -> markdown. The R34 gap, closed.
/// python: def test_the_full_chain_renders_the_failure(tmp_path)
pub fn r_test_the_full_chain_renders_the_failure() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_the_full_chain_renders_the_failure") }

/// The old behaviour must remain for a run that genuinely has no records -- silence would
/// python: def test_an_unfed_manifest_still_says_so()
pub fn r_test_an_unfed_manifest_still_says_so() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_an_unfed_manifest_still_says_so") }

/// python: def _main_tree()
pub fn r__main_tree() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::_main_tree") }

/// Each of the 17 steps must have BOTH a success and a failure record at its site.
/// python: def test_every_declared_pipeline_step_reports_its_outcome_in_main()
pub fn r_test_every_declared_pipeline_step_reports_its_outcome_in_main() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_every_declared_pipeline_step_reports_its_outcome_in_main") }

/// The precise R34 defect: the call existed but never passed the argument.
/// python: def test_the_reporter_is_actually_given_the_step_health()
pub fn r_test_the_reporter_is_actually_given_the_step_health() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_the_reporter_is_actually_given_the_step_health") }

/// A success record nested inside an `if` reports the BRANCH, not the step.
/// python: def test_success_records_are_not_buried_in_a_conditional()
pub fn r_test_success_records_are_not_buried_in_a_conditional() -> pyo3::PyResult<()> { todo!("port tests/test_step_health_producer.py::test_success_records_are_not_buried_in_a_conditional") }

