//! MIRROR of `tests/test_errors_root.py`.
//! One error root, no duplicate names — the arrangement Qlib has and we did not (D6).
//! 
//! Measured before this existed
//! ----------------------------
//! `operator1/` defined **19 distinct error classes across 21 definitions**, all subclassing bare
//! `Exception`, and two names were defined **twice with different signatures**:
//! 
//! * `VerificationError` — `types.py` takes `(source, detail)`; `steps/verify_identifiers.py`
//!   takes nothing. `except VerificationError` caught different things depending on import order.
//! * `MissingArtifactError` — defined in both `monitoring/analysis_record.py` and
//!   `report/run_manifest.py`.
//! 
//! Qlib's arrangement (`qlib/utils/exceptions.py`) is one root plus named children. This test is
//! the arrangement made checkable, in both directions:
//! 
//! * a package error that does **not** descend from `Operator1Error` fails (it is invisible to a
//!   caller who catches the package's own failures);
//! * a class **name** defined in two modules fails (the F05 duplicate-registry class).
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// ``{class_name: [(relpath, lineno, base_names), ...]}`` for every error class.
/// python: def _error_classes()
pub fn r__error_classes() -> pyo3::PyResult<()> { todo!("port tests/test_errors_root.py::_error_classes") }

/// Two classes with one name is the duplicate-registry defect, in the error layer.
/// python: def test_no_error_class_name_is_defined_twice()
pub fn r_test_no_error_class_name_is_defined_twice() -> pyo3::PyResult<()> { todo!("port tests/test_errors_root.py::test_no_error_class_name_is_defined_twice") }

/// A package error outside the root is invisible to `except Operator1Error`.
/// python: def test_every_package_error_descends_from_the_root()
pub fn r_test_every_package_error_descends_from_the_root() -> pyo3::PyResult<()> { todo!("port tests/test_errors_root.py::test_every_package_error_descends_from_the_root") }

/// `subsystem` must be a class attribute, so a monitor groups failures without parsing text.
/// python: def test_the_root_groups_by_subsystem_attribute()
pub fn r_test_the_root_groups_by_subsystem_attribute() -> pyo3::PyResult<()> { todo!("port tests/test_errors_root.py::test_the_root_groups_by_subsystem_attribute") }

/// The arrangement's whole purpose: one `except` for the package's own failures.
/// python: def test_catching_the_root_catches_the_family()
pub fn r_test_catching_the_root_catches_the_family() -> pyo3::PyResult<()> { todo!("port tests/test_errors_root.py::test_catching_the_root_catches_the_family") }

