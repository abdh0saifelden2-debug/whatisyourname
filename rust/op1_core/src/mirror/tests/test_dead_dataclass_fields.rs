//! MIRROR of `tests/test_dead_dataclass_fields.py`.
//! Result fields that nothing consumes are a defect, not a curiosity (F15/F09/F24).
//! 
//! What this measures
//! ------------------
//! Across ~1500 annotated dataclass fields, a field-qualified sweep finds two populations:
//! 
//! * **unreferenced** -- declared but neither written nor read. A field with no writer reads as
//!   capability that does not exist.
//! * **write-only** -- written but never read. The F08 "computed then dropped" class: the code
//!   pays to compute a value (sometimes an expensive fit) and nothing consumes it. Clearest
//!   instance: ``RegimeDistribution.evt_*`` -- ``genpareto.fit()`` runs for every regime and the
//!   result is discarded.
//! 
//! ``AdaptiveModelParams`` frames it: its docstring said the fields let modules "use this as a
//! drop-in replacement" for their own constants, and measurement showed the consumers kept their
//! hardcoded values -- byte-equal to the dead defaults, so nothing ever moved.
//! 
//! Why a generated baseline and not a literal
//! ------------------------------------------
//! The baseline lives in ``dead_dataclass_fields_baseline.json`` beside this file and is produced
//! by the **same kernel that checks it**, so the two cannot disagree. While this test was being
//! written the set was maintained by hand three times and the hand-maintained literal drifted
//! every time (a splice dropped entries; a different kernel gave 148 vs 155). A generated
//! baseline cannot have that failure.
//! 
//! Regenerating is deliberate:
//! ``ALPHACODE_UPDATE_DEAD_FIELD_BASELINE=1 pytest tests/test_dead_dataclass_fields.py``
//! 
//! Why pin rather than fix
//! -----------------------
//! Making a write-only field live changes model inputs (sampling Monte-Carlo tails from the
//! fitted GPD; sizing positions from ``cdar_95``). Standing rules 6-8 require research, an
//! explicit donor comparison, a listing and a plan before a model changes, so the defect is
//! recorded and the fix is left to a plan.
//! 
//! How the field-reference scan can get this wrong (the method is the lesson)
//! ------------------------------------------------------------------------------
//! 1. Counting only attribute loads missed **constructor keyword arguments**:
//!    ``GraphRiskResult(overall_hhi=o_hhi)`` is a read; the first sweep called the field dead.
//! 2. Matching any string literal made test-function names count --
//!    ``test_apple_not_in_survival_most_days`` contains ``in_survival``, so the field looked live.
//! 3. A global name match cannot distinguish a dataclass field from an unrelated **function
//!    parameter** of the same name: ``lower_bound`` is both ``FusedPrediction.lower_bound`` and a
//!    parameter of ``_validate_interval``. Hence: only names unique to one dataclass are judged
//!    by name.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Python files to scan; `tests/` optionally EXCLUDED.
/// python: def _py_files(include_tests)
pub fn r__py_files() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::_py_files") }

/// Annotated dataclass fields as ``(relpath, class, field) -> line``.
/// python: def _declared()
pub fn r__declared() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::_declared") }

/// (names read by attribute load or keyword arg, names written by attribute store).
/// python: def _reading_evidence()
pub fn r__reading_evidence() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::_reading_evidence") }

/// The current measurement. This is the single kernel; the baseline comes from it.
/// python: def _compute()
pub fn r__compute() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::_compute") }

/// Load the generated baseline, creating it once if absent.
/// python: def _baseline()
pub fn r__baseline() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::_baseline") }

/// The unreferenced set must equal the generated baseline, in both directions.
/// python: def test_no_dataclass_field_is_unreferenced()
pub fn r_test_no_dataclass_field_is_unreferenced() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::test_no_dataclass_field_is_unreferenced") }

/// The F08 population is pinned, measured by the same kernel as the baseline.
/// python: def test_write_only_field_count_matches_the_baseline()
pub fn r_test_write_only_field_count_matches_the_baseline() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::test_write_only_field_count_matches_the_baseline") }

/// The kernel's own limitation, measured, so it cannot grow silently.
/// python: def test_the_shared_name_blind_spot_is_pinned_and_acknowledged()
pub fn r_test_the_shared_name_blind_spot_is_pinned_and_acknowledged() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::test_the_shared_name_blind_spot_is_pinned_and_acknowledged") }

/// Baseline entries must name fields that exist, so it cannot drift from the code.
/// python: def test_the_baseline_names_only_real_fields()
pub fn r_test_the_baseline_names_only_real_fields() -> pyo3::PyResult<()> { todo!("port tests/test_dead_dataclass_fields.py::test_the_baseline_names_only_real_fields") }

