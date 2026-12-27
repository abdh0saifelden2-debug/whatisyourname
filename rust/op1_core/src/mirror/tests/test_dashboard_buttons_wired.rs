//! MIRROR of `tests/test_dashboard_buttons_wired.py`.
//! R115: two welcome-screen buttons had `on_click=lambda: None` — pure no-ops.
//! 
//! `Start New Analysis` and `Configure API Keys` did nothing at all. The targets already
//! existed: the `New Analysis` tab and the Settings tab whose `render_config()` IS the
//! API-keys screen (it lists GEMINI/ANTHROPIC/OPENROUTER/EDGAR/COMPANIES_HOUSE/JQUANTS/
//! DART/FRED). Fixed by passing the tab bar into `render_home(tabs=...)` and calling
//! `tabs.set_value(<tab name>)` — verified against NiceGUI 4.0's API: `Tab(name=...)` is
//! what `ui.tabs` holds as its value and `set_value` accepts `Tab | TabPanel | str`.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A button whose handler is `lambda: None` is the lazy-skip shape.
/// python: def test_no_welcome_screen_button_is_a_noop()
pub fn r_test_no_welcome_screen_button_is_a_noop() -> pyo3::PyResult<()> { todo!("port tests/test_dashboard_buttons_wired.py::test_no_welcome_screen_button_is_a_noop") }

/// `set_value` is given the tab NAME, so that name must be a real ui.tab().
/// python: def test_the_two_buttons_target_the_tabs_that_exist()
pub fn r_test_the_two_buttons_target_the_tabs_that_exist() -> pyo3::PyResult<()> { todo!("port tests/test_dashboard_buttons_wired.py::test_the_two_buttons_target_the_tabs_that_exist") }

/// `tabs` is local to create_main_layout; the call site must pass it in.
/// python: def test_render_home_receives_the_tab_bar()
pub fn r_test_render_home_receives_the_tab_bar() -> pyo3::PyResult<()> { todo!("port tests/test_dashboard_buttons_wired.py::test_render_home_receives_the_tab_bar") }

