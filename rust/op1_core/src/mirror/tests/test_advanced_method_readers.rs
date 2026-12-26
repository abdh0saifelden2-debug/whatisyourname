//! MIRROR of `tests/test_advanced_method_readers.py`.
//! R38: 12 advanced-method outputs were computed, stored, and read by NOTHING.
//! 
//! The defect
//! ----------
//! `run_advanced_methods` calls 21 helpers (all 21 called — none is dead code) and returns an
//! `AdvancedMethodsResult`, which `engine.py` serialises with `asdict()` into `hf["advanced"]`. So
//! every field REACHES the profile. But a per-field sweep for either read form — attribute
//! (`.moat`) or dict key (`adv.get("moat")` / `adv["moat"]`) — found **12 of 27** fields with no
//! reader anywhere outside `advanced_methods.py`:
//! 
//!     accruals_rank, balance_sheet_velocity, capital_allocation, credit_migration,
//!     earnings_persistence, equity_duration, factor_exposure, fama_french_alpha,
//!     insider_alignment, merton_term_structure, moat, piotroski_n_available
//! 
//! This is the F08 "computed then dropped" class at its largest scale in this repository. The
//! methods are not stubs: measured on the committed real data, `_compute_moat_score` returns
//! `moat_score=53.6 (pricing_power, stable)` and `_compute_capital_allocation_quality` returns
//! `capital_allocation_score=75.9`. The plans declare exactly these as intended outputs
//! (`plans/hf-analysis-expert-method-upgrade-plan.md`, methods 5.2/3.2/7.1/7.2/8.2), so the reader
//! is the missing half of a documented intention, not an embellishment.
//! 
//! One field is different: `fama_french_alpha` is assigned a hardcoded `None` with the comment
//! "stub -- needs external factor data". That is an unimplemented intention, not a lost
//! computation, and this file asserts the difference rather than treating them alike.
//! 
//! Why the guard could not see the fix
//! ----------------------------------
//! `tests/test_dead_dataclass_fields.py` detects reads through `ast.Attribute` loads and keyword
//! args. The profile is a **dict**, so its readers are string keys — invisible to that detector.
//! The consequence is not cosmetic: it over-reports (8 fields listed write-only ARE read, e.g.
//! `capital_cycle` via `adv.get("capital_cycle")`) and it would have refused to notice the readers
//! added here, because they are dict-key reads. `test_the_guard_detects_dict_key_reads` pins the
//! gap; the guard itself is extended separately.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _render(advanced)
pub fn r__render() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::_render") }

/// python: def test_every_wired_output_renders()
pub fn r_test_every_wired_output_renders() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_every_wired_output_renders") }

/// Not merely present — the value must survive the round trip into the report.
/// python: def test_the_rendered_numbers_are_the_computed_ones()
pub fn r_test_the_rendered_numbers_are_the_computed_ones() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_the_rendered_numbers_are_the_computed_ones") }

/// An absent input must render nothing, not a row of zeros.
/// python: def test_a_missing_method_prints_no_default_row()
pub fn r_test_a_missing_method_prints_no_default_row() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_a_missing_method_prints_no_default_row") }

/// python: def test_no_advanced_data_does_not_add_the_subsection()
pub fn r_test_no_advanced_data_does_not_add_the_subsection() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_no_advanced_data_does_not_add_the_subsection") }

/// `fama_french_alpha` is hardcoded None (needs external factor data).
/// python: def test_fama_french_alpha_is_not_rendered_because_it_is_a_stub()
pub fn r_test_fama_french_alpha_is_not_rendered_because_it_is_a_stub() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_fama_french_alpha_is_not_rendered_because_it_is_a_stub") }

/// Reproduce the guard's detector so the gap can be demonstrated rather than described.
/// python: def _reading_evidence_only_attribute_loads(src)
pub fn r__reading_evidence_only_attribute_loads() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::_reading_evidence_only_attribute_loads") }

/// Documents WHY the dead-field guard cannot see this fix — measured, not asserted.
/// python: def test_the_guard_detects_attribute_reads_but_not_dict_keys()
pub fn r_test_the_guard_detects_attribute_reads_but_not_dict_keys() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_the_guard_detects_attribute_reads_but_not_dict_keys") }

/// Confirms the blind spot applies to the actual readers added here.
/// python: def test_the_real_report_reads_are_dict_key_reads()
pub fn r_test_the_real_report_reads_are_dict_key_reads() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_the_real_report_reads_are_dict_key_reads") }

/// Each reader must be a real dict-key read of `_adv`, not a variable named similarly.
/// python: def test_each_wired_field_appears_as_a_dict_key_read(field)
pub fn r_test_each_wired_field_appears_as_a_dict_key_read() -> pyo3::PyResult<()> { todo!("port tests/test_advanced_method_readers.py::test_each_wired_field_appears_as_a_dict_key_read") }

