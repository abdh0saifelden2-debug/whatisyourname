//! MIRROR of `tests/test_vanity_sga_factor.py`.
//! R112: `sga_bloat_factor` was documented, accepted, and never used.
//! 
//! `compute_vanity_percentage(df, sga_bloat_factor=1.2)` documented the parameter as
//! "Multiplier above industry median SGA ratio", and `_sga_bloat_v2` -- the only thing
//! that could apply it -- took no such argument and used a hardcoded `-1.0` excess. A
//! caller passing 1.2 got exactly the 1.0 behaviour: the R79/R80 computed-then-dropped
//! class in a parameter position.
//! 
//! Production takes the FALLBACK branch (no `industry_median_sga_ratio` column is ever
//! produced -- grep finds no writer), so threading the documented default changes no
//! published number today; it only makes the argument mean what its docstring says.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _df(with_median)
pub fn r__df() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sga_factor.py::_df") }

/// Pre-fix `_sga_bloat_v2` took only `df`, so the argument had nowhere to go.
/// python: def test_the_helper_accepts_the_factor_the_caller_has_been_passing()
pub fn r_test_the_helper_accepts_the_factor_the_caller_has_been_passing() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sga_factor.py::test_the_helper_accepts_the_factor_the_caller_has_been_passing") }

/// With the median present, 1.2 must score 0 where 1.0 scored positive.
/// python: def test_a_higher_factor_requires_more_excess_before_scoring()
pub fn r_test_a_higher_factor_requires_more_excess_before_scoring() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sga_factor.py::test_a_higher_factor_requires_more_excess_before_scoring") }

/// No median column is ever produced, so today's numbers must not move.
/// python: def test_the_production_branch_is_unchanged_by_threading_the_default()
pub fn r_test_the_production_branch_is_unchanged_by_threading_the_default() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sga_factor.py::test_the_production_branch_is_unchanged_by_threading_the_default") }

/// compute_vanity_percentage's documented argument must reach the helper.
/// python: def test_the_public_entry_point_forwards_it()
pub fn r_test_the_public_entry_point_forwards_it() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sga_factor.py::test_the_public_entry_point_forwards_it") }

