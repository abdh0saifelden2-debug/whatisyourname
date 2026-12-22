//! MIRROR of `tests/test_substage_isolation.py`.
//! HF sub-stage isolation: a non-critical failure must not block the sub-stages after it.
//! 
//! Why this file exists
//! --------------------
//! `plans/hf-sub-stage-split-plan.md` lists, as an explicit acceptance item:
//! 
//!     - [ ] Test: 7.5.2 failure doesn't block 7.5.3/7.5.4
//! 
//! That item had no test. The RUNNER behaviour it describes IS implemented — `runner.py` continues
//! past a failed sub-stage when it is not in `_CRITICAL_SUBSTAGES` and re-raises when it is — and
//! these tests verify it. A behaviour with no test is a behaviour that can regress silently.
//! 
//! **What these tests do NOT establish, and must not be read as establishing.** The plan's item 189
//! ("split `run_hedge_fund_analysis()` into 4 functions") was NOT done: an AST call scan shows
//! `run_7_5_3_hf_multi_freq` and `run_7_5_4_hf_fusion` perform **no compute work** (reads and log
//! lines only), and their own comments say the work "is already called inside
//! `run_hedge_fund_analysis()` … This sub-stage exists for timeout isolation". So the HF sub-stages
//! are **observational wrappers**, and injecting a failure into 7.5.3/7.5.4 exercises a code path
//! that in production cannot fail from doing work. The gating is real and worth pinning; the
//! *independence of the underlying computation* is not something these tests can demonstrate, and
//! the plan file records that distinction rather than letting this file imply it.
//! 
//! The tests drive the REAL `run_stages` with the REAL registry, substituting only the sub-stage
//! *functions* it calls, so the gating logic under test is the production one rather than a
//! re-implementation of it. That distinction matters: `tests/test_mp_denoising_applicability.py`
//! held a guard test that re-implemented its own arithmetic and could not fail.
//! 
//! Design of the evidence
//! ----------------------
//! * `7.5.1` (HF base) IS critical — its failure must still abort, or the split would have made the
//!   core HF output optional.
//! * `7.5.2`/`7.5.3`/`7.5.4` are NOT critical — a failure in one must leave the others running.
//! * The ordering claim is checked by recording the call order, not by assuming it.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _registry_substages()
pub fn r__registry_substages() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::_registry_substages") }

/// Run the real `run_stages` for 7.5.1-7.5.4 with synthetic bodies.
/// python: def _run_with_synthetic_functions(monkeypatch, failing, calls)
pub fn r__run_with_synthetic_functions() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::_run_with_synthetic_functions") }

/// The plan's acceptance item, stated exactly.
/// python: def test_a_7_5_2_failure_does_not_block_7_5_3_or_7_5_4(monkeypatch)
pub fn r_test_a_7_5_2_failure_does_not_block_7_5_3_or_7_5_4() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_a_7_5_2_failure_does_not_block_7_5_3_or_7_5_4") }

/// Each of 7.5.2/7.5.3/7.5.4 must be survivable, not just 7.5.2.
/// python: def test_every_non_critical_sub_stage_is_individually_tolerant(monkeypatch)
pub fn r_test_every_non_critical_sub_stage_is_individually_tolerant() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_every_non_critical_sub_stage_is_individually_tolerant") }

/// Worst case: every optional HF sub-stage fails and the run still completes.
/// python: def test_all_three_optional_sub_stages_failing_still_reaches_the_end(monkeypatch)
pub fn r_test_all_three_optional_sub_stages_failing_still_reaches_the_end() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_all_three_optional_sub_stages_failing_still_reaches_the_end") }

/// 7.5.1 is the HF base (scorecard + position signal), so its failure must NOT be tolerated.
/// python: def test_the_critical_hf_sub_stage_still_aborts(monkeypatch)
pub fn r_test_the_critical_hf_sub_stage_still_aborts() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_the_critical_hf_sub_stage_still_aborts") }

/// Pin the classification, so a sub-stage cannot silently change criticality.
/// python: def test_the_critical_set_matches_the_plan_s_intent()
pub fn r_test_the_critical_set_matches_the_plan_s_intent() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_the_critical_set_matches_the_plan_s_intent") }

/// The split exists only if all four are in the registry and each calls its own function.
/// python: def test_the_four_hf_sub_stages_are_each_registered(monkeypatch)
pub fn r_test_the_four_hf_sub_stages_are_each_registered() -> pyo3::PyResult<()> { todo!("port tests/test_substage_isolation.py::test_the_four_hf_sub_stages_are_each_registered") }

