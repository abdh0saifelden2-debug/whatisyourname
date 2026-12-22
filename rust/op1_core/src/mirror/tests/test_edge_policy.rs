//! MIRROR of `tests/test_edge_policy.py`.
//! The interpolator's out-of-range policy is now declared, not implied.
//! 
//! tf-quant-finance's ``math/interpolation/linear/linear_interpolation.py`` takes
//! ``left_slope`` and ``right_slope``, which make the out-of-range behaviour a
//! **declared argument** instead of a consequence of whatever fill the
//! implementation happens to end with.
//! 
//! Here the policy used to be unstated. Four separate sites in the interpolator ended
//! in ``.ffill().bfill()``. That *is* flat/hold extrapolation, and it is the only
//! policy safe for a point-in-time cache -- but nothing said so, and nothing stopped
//! a later edit from changing it. Extrapolating a trend backwards past the first
//! filing would place a value on a day the market could not have known it, which is
//! the exact look-ahead the rest of this codebase works to prevent.
//! 
//! ``ExtrapolationType`` names the two policies the pipeline needs. A trend/slope
//! option is deliberately absent: it is easy to add and wrong here.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _gapped()
pub fn r__gapped() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::_gapped") }

/// HOLD must be byte-identical to the `.ffill().bfill()` it replaced.
/// python: def test_hold_equals_the_previous_implicit_behaviour()
pub fn r_test_hold_equals_the_previous_implicit_behaviour() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_hold_equals_the_previous_implicit_behaviour") }

/// python: def test_hold_fills_both_edges_flat()
pub fn r_test_hold_fills_both_edges_flat() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_hold_fills_both_edges_flat") }

/// python: def test_none_leaves_gaps_as_nan()
pub fn r_test_none_leaves_gaps_as_nan() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_none_leaves_gaps_as_nan") }

/// NONE means 'do not invent values', not 'fill the middle only'.
/// python: def test_none_does_not_fill_an_interior_gap()
pub fn r_test_none_does_not_fill_an_interior_gap() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_none_does_not_fill_an_interior_gap") }

/// python: def test_a_series_with_no_gaps_is_unchanged_by_either_policy()
pub fn r_test_a_series_with_no_gaps_is_unchanged_by_either_policy() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_a_series_with_no_gaps_is_unchanged_by_either_policy") }

/// Config or logs may carry these; renaming would be a silent break.
/// python: def test_the_enum_values_are_stable_strings()
pub fn r_test_the_enum_values_are_stable_strings() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_the_enum_values_are_stable_strings") }

/// python: def test_all_nan_series_is_handled()
pub fn r_test_all_nan_series_is_handled() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_all_nan_series_is_handled") }

/// python: def _interpolated()
pub fn r__interpolated() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::_interpolated") }

/// A balance-sheet value must not be invented beyond the filings.
/// python: def test_stock_variable_is_held_at_the_edges()
pub fn r_test_stock_variable_is_held_at_the_edges() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_stock_variable_is_held_at_the_edges") }

/// python: def test_stock_variable_hits_its_reported_value_at_the_filing()
pub fn r_test_stock_variable_hits_its_reported_value_at_the_filing() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_stock_variable_hits_its_reported_value_at_the_filing") }

/// Revenue is a period total, so it is spread across the period.
/// python: def test_flow_variable_is_distributed_not_held()
pub fn r_test_flow_variable_is_distributed_not_held() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_flow_variable_is_distributed_not_held") }

/// python: def test_the_interpolated_frame_has_no_gaps_under_hold()
pub fn r_test_the_interpolated_frame_has_no_gaps_under_hold() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_the_interpolated_frame_has_no_gaps_under_hold") }

/// python: def test_edge_policy_applies_at_every_target_frequency(freq)
pub fn r_test_edge_policy_applies_at_every_target_frequency() -> pyo3::PyResult<()> { todo!("port tests/test_edge_policy.py::test_edge_policy_applies_at_every_target_frequency") }

