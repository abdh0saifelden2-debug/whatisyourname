//! MIRROR of `tests/test_holder_fallback.py`.
//! R110: one MarketScreener holders fallback, not sixteen copies.
//! 
//! Sixteen wrappers each carried a byte-identical 20-line block in `get_holders()`
//! (hash `fa68e8296b` x16), while their surrounding `get_holders` bodies were 16
//! distinct implementations -- so the per-market logic is genuinely per-market and only
//! the FALLBACK was copied. Measured with `ast.unparse` + sha1 before extraction.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The original guard was `if not holders:` -- the helper must keep it.
/// python: def test_non_empty_holders_pass_through_untouched()
pub fn r_test_non_empty_holders_pass_through_untouched() -> pyo3::PyResult<()> { todo!("port tests/test_holder_fallback.py::test_non_empty_holders_pass_through_untouched") }

/// With no network the fallback must degrade to the same empty list.
/// python: def test_empty_holders_still_returns_a_list()
pub fn r_test_empty_holders_still_returns_a_list() -> pyo3::PyResult<()> { todo!("port tests/test_holder_fallback.py::test_empty_holders_still_returns_a_list") }

/// The original block read `profile.json` for the name; keep that.
/// python: def test_the_company_name_comes_from_the_profile_cache_when_available()
pub fn r_test_the_company_name_comes_from_the_profile_cache_when_available() -> pyo3::PyResult<()> { todo!("port tests/test_holder_fallback.py::test_the_company_name_comes_from_the_profile_cache_when_available") }

/// The guard: a private copy re-appearing is what this extraction prevents.
/// python: def test_no_wrapper_carries_its_own_copy_of_the_fallback()
pub fn r_test_no_wrapper_carries_its_own_copy_of_the_fallback() -> pyo3::PyResult<()> { todo!("port tests/test_holder_fallback.py::test_no_wrapper_carries_its_own_copy_of_the_fallback") }

