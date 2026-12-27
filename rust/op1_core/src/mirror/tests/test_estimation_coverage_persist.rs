//! MIRROR of `tests/test_estimation_coverage_persist.py`.
//! main.py duplicated the coverage writer and dropped three computed fields (R179).
//! 
//! `run_estimation` returns an `EstimationCoverage` and `main.py` used to write
//! `estimation_coverage.json` with an **inline 2-key dict** (`coverage_before`,
//! `coverage_after`), duplicating the body of `save_estimation_coverage`
//! (`estimator.py:1208`) which uses `coverage.to_dict()`.
//! 
//! Measured divergence:
//! 
//!     to_dict()            -> 5 keys: pass1_fills, pass2_estimates, coverage_before,
//!                             coverage_after (rounded to 4dp), coverage_per_tier
//!     main.py inline copy  -> 2 keys, unrounded
//! 
//! The file on disk had exactly the 2 keys, so `pass1_fills`, `pass2_estimates` and
//! `coverage_per_tier` were computed and then dropped at the serialisation boundary.
//! 
//! The reader exists: `profile_builder.py` loads that path into the profile's REQUIRED
//! `estimation` section, so the report printed its "two-pass estimation" sentence with no
//! numbers behind it.
//! 
//! Fixed by calling the canonical helper from `main.py` (passing `output_path=` to keep
//! the `--output-dir` path). These tests pin both halves.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The 5 keys `to_dict()` produces must reach the file.
/// python: def test_the_canonical_helper_writes_every_computed_field(tmp_path)
pub fn r_test_the_canonical_helper_writes_every_computed_field() -> pyo3::PyResult<()> { todo!("port tests/test_estimation_coverage_persist.py::test_the_canonical_helper_writes_every_computed_field") }

/// No inline dict: the serialisation rule has ONE implementation.
/// python: def test_main_delegates_to_the_canonical_helper()
pub fn r_test_main_delegates_to_the_canonical_helper() -> pyo3::PyResult<()> { todo!("port tests/test_estimation_coverage_persist.py::test_main_delegates_to_the_canonical_helper") }

/// The specific duplicate shape: a dict literal with the two coverage keys.
/// python: def test_main_has_no_inline_coverage_before_dict()
pub fn r_test_main_has_no_inline_coverage_before_dict() -> pyo3::PyResult<()> { todo!("port tests/test_estimation_coverage_persist.py::test_main_has_no_inline_coverage_before_dict") }

/// main.py passes `--output-dir`; the helper must accept it (it does, via output_path).
/// python: def test_the_helper_still_takes_an_output_path_override()
pub fn r_test_the_helper_still_takes_an_output_path_override() -> pyo3::PyResult<()> { todo!("port tests/test_estimation_coverage_persist.py::test_the_helper_still_takes_an_output_path_override") }

