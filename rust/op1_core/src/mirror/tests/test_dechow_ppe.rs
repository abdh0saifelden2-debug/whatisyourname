//! MIRROR of `tests/test_dechow_ppe.py`.
//! R81: the Dechow soft-assets ratio must subtract PP&E (Dechow et al. 2011, Table 7).
//! 
//! Falsifiable: the pre-fix code computed (TA - cash)/TA and ignored ppe_net entirely,
//! which overstated `soft` and -- through the +1.979 coefficient -- biased F toward
//! flagging misstatement. Each test below fails against that code.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _frames(ppe)
pub fn r__frames() -> pyo3::PyResult<()> { todo!("port tests/test_dechow_ppe.py::_frames") }

/// With PP&E present, F must be exactly 1.979 * 0.4 LOWER than without any PP&E term.
/// python: def test_ppe_is_subtracted_from_soft_assets()
pub fn r_test_ppe_is_subtracted_from_soft_assets() -> pyo3::PyResult<()> { todo!("port tests/test_dechow_ppe.py::test_ppe_is_subtracted_from_soft_assets") }

/// No ppe_net column must degrade to the (TA - cash) form, not raise.
/// python: def test_absent_ppe_does_not_crash_and_is_not_silently_zeroed()
pub fn r_test_absent_ppe_does_not_crash_and_is_not_silently_zeroed() -> pyo3::PyResult<()> { todo!("port tests/test_dechow_ppe.py::test_absent_ppe_does_not_crash_and_is_not_silently_zeroed") }

