//! MIRROR of `tests/test_survival_triage_gap.py`.
//! The survival triage was computed and ignored -- **now enforced (F09)**.
//! 
//! STATUS: the `frozen` half of this gap is CLOSED. The tier-3 "reduced model
//! subset" half remains OPEN. Both are recorded below, because conflating them
//! would overstate what was fixed.
//! 
//! --------------------------------------------------------------------------------
//! PART 1 -- what was true when the gap was found (historical record, kept)
//! --------------------------------------------------------------------------------
//! 
//! `operator1/analysis/survival_regime_controller.py` carried this comment at line 70:
//! 
//!     # TODO: Tier 3 in company_survival and extreme_survival should enforce
//!     # "reduced" model subset (Kalman + baseline only, skip LSTM/transformer/tree)
//!     # per the architecture spec.  Currently all models run for Tier 3 "active".
//! 
//! Reviewing it properly produced a sharper statement than the TODO makes, and
//! corrected two of my own wrong guesses along the way:
//! 
//! * I first claimed `SurvivalRegimeController` is never constructed. **Wrong** --
//!   `main.py:1750` calls `SurvivalRegimeController.from_cache(cache)`, and
//!   `from_cache` really does build the triage
//!   (`controller.triage = triage_variables(...)`). A grep for `ClassName(` missed it
//!   because the classmethod is the entry point.
//! * I then claimed `triage_variables` has no consumers. **Wrong in the same way** --
//!   it is called from `from_cache`.
//! 
//! What was actually true, measured:
//! 
//!     get_active_variables     call sites: 0
//!     get_priority_variables   call sites: 0
//!     is_variable_frozen       call sites: 0
//!     get_frozen_variables     call sites: 2  -- both are len(...) inside a log line
//!                                                (main.py:1765, backtest_runner.py:1894)
//! 
//! So the triage *classification* ran, was stored on the controller, and reached
//! exactly one place: a log message reporting how many variables were frozen. Nothing
//! acted on "frozen". A variable the controller classified as frozen (`frozen` =
//! "carry forward last value") was still forecast by every model, because no consumer
//! asked.
//! 
//! Consequences, stated rather than assumed (all three have since been addressed):
//! 
//! 1. **The triage had no effect on compute cost.** Its stated purpose is "allocate
//!    computational resources" (its own docstring), and it allocated none.
//! 2. **`_TRIAGE_TABLE` could not be validated.** Because nothing consumed the result,
//!    no test could show the table's effect, and an entry changing from "active" to
//!    "frozen" moved only a log number.
//! 3. **The log line was misleading in a specific way.** `frozen=24 vars` read as
//!    "24 variables were not computed"; the truth was "24 variables were classified
//!    frozen and then computed anyway".
//! 
//! This is the same defect class as `SegmentPlan` and `n_real_obs`: a mechanism built
//! correctly, wired far enough to look used, and consumed by nothing that changes
//! behaviour.
//! 
//! --------------------------------------------------------------------------------
//! PART 2 -- how it was closed, and what is still open
//! --------------------------------------------------------------------------------
//! 
//! **CLOSED (frozen).** `plans/f09-frozen-variable-enforcement-plan.md`. The design
//! did *not* need a new modelling decision: the repo had already written down what
//! frozen means, in `get_frozen_variables`' own docstring -- *"Return variables that
//! should carry forward last value."* `run_forecasting` now reads the triage through a
//! `survival_controller` parameter, carries each frozen variable forward with
//! `fit_baseline(method="last")`, and skips the cascade for it. The gate is opt-in via
//! `forecasting.survival_triage` (default `"off"`), so the default path is
//! byte-identical -- asserted in `tests/test_frozen_enforcement.py`.
//! 
//! The claims in PART 1 that this closed, each now asserted rather than asserted-about:
//! - (1) frozen variables are no longer fitted at all;
//! - (2) `_TRIAGE_TABLE` is now observable -- `test_frozen_enforcement.py` asserts the
//!   exact six tier4/tier5 names, so a table edit changes a test outcome;
//! - (3) the count is joined by `frozen_enforced` and `n_frozen_carried_forward`, so
//!   "classified" and "actually skipped" are distinguishable.
//! 
//! **STILL OPEN (tier 3 reduced subset).** In `company_survival` and
//! `extreme_survival`, tier 3 remains `"active"`, so it runs the full cascade, where
//! the architecture spec calls for Kalman + baseline only. Enforcing `frozen` does not
//! cover this: tier 3 is not frozen, it is active with a narrower model set. That
//! needs a per-tier model restriction and its own before/after gate, and the
//! controller comment now says so explicitly.
//! 
//! The tests below are split along that same line: enforcement is asserted for the
//! frozen half, and the *remaining* gap is asserted to still be recorded, so neither
//! half can be silently overstated.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Count attribute call sites per method name across *paths*.
/// python: def _methods_called_in(paths)
pub fn r__methods_called_in() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::_methods_called_in") }

/// python: def _production_files()
pub fn r__production_files() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::_production_files") }

/// Correcting my own first claim: it IS constructed, via a classmethod.
/// python: def test_the_controller_is_actually_constructed()
pub fn r_test_the_controller_is_actually_constructed() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::test_the_controller_is_actually_constructed") }

/// The classification is computed and stored, not merely declared.
/// python: def test_from_cache_builds_the_triage()
pub fn r_test_from_cache_builds_the_triage() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::test_from_cache_builds_the_triage") }

/// The gap that F09 closed: `frozen` used to reach a log line and nothing else.
/// python: def test_frozen_variables_are_now_acted_on_not_only_counted()
pub fn r_test_frozen_variables_are_now_acted_on_not_only_counted() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::test_frozen_variables_are_now_acted_on_not_only_counted") }

/// The *remaining* half of the gap, still true.
/// python: def test_no_consumer_acts_on_the_active_or_priority_lists()
pub fn r_test_no_consumer_acts_on_the_active_or_priority_lists() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::test_no_consumer_acts_on_the_active_or_priority_lists") }

/// The open half must not be silently dropped, and not silently 'closed' either.
/// python: def test_the_tier3_reduced_subset_gap_is_still_recorded()
pub fn r_test_the_tier3_reduced_subset_gap_is_still_recorded() -> pyo3::PyResult<()> { todo!("port tests/test_survival_triage_gap.py::test_the_tier3_reduced_subset_gap_is_still_recorded") }

