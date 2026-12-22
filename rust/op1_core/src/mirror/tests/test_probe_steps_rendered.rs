//! MIRROR of `tests/test_probe_steps_rendered.py`.
//! The deep-probe step detail must be reachable on the health tab (R138).
//! 
//! `health_check` records a `steps` list per probed market — `step_name`, `method`, `passed`,
//! `latency_ms`, `detail`, `error` — and R134 made it survive serialisation into
//! `cache/wrapper_health.json`. After R134 the data is there, but `_render_market_table`
//! renders only the summary columns (Pattern / Deep Probe / Drift), so the detail that says
//! *why* a market is `restructured` or `waf_blocked` was shown nowhere.
//! 
//! `_render_probe_steps` renders it behind a collapsed expansion. It needs a NiceGUI context,
//! so the tests here are properties of the row-building rule and of the wiring, and they say
//! so rather than pretending to render.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _func(name)
pub fn r__func() -> pyo3::PyResult<()> { todo!("port tests/test_probe_steps_rendered.py::_func") }

/// Defined AND called — an uncalled renderer is the dead surface R138 removed.
/// python: def test_the_renderer_exists_and_is_called_from_the_health_tab()
pub fn r_test_the_renderer_exists_and_is_called_from_the_health_tab() -> pyo3::PyResult<()> { todo!("port tests/test_probe_steps_rendered.py::test_the_renderer_exists_and_is_called_from_the_health_tab") }

/// It must read the same payload `_health_card` does, or it renders nothing.
/// python: def test_the_renderer_reads_the_l4_deep_probe_and_its_steps()
pub fn r_test_the_renderer_reads_the_l4_deep_probe_and_its_steps() -> pyo3::PyResult<()> { todo!("port tests/test_probe_steps_rendered.py::test_the_renderer_reads_the_l4_deep_probe_and_its_steps") }

/// Collapsed behind an expansion, and silent for an older report without probes.
/// python: def test_the_renderer_is_collapsed_and_renders_nothing_when_no_steps()
pub fn r_test_the_renderer_is_collapsed_and_renders_nothing_when_no_steps() -> pyo3::PyResult<()> { todo!("port tests/test_probe_steps_rendered.py::test_the_renderer_is_collapsed_and_renders_nothing_when_no_steps") }

/// The keys the renderer reads must be the fields `ProbeStepResult` actually has.
/// python: def test_the_step_keys_match_the_probe_result_fields()
pub fn r_test_the_step_keys_match_the_probe_result_fields() -> pyo3::PyResult<()> { todo!("port tests/test_probe_steps_rendered.py::test_the_step_keys_match_the_probe_result_fields") }

