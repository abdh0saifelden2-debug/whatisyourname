"""R115: two welcome-screen buttons had `on_click=lambda: None` — pure no-ops.

`Start New Analysis` and `Configure API Keys` did nothing at all. The targets already
existed: the `New Analysis` tab and the Settings tab whose `render_config()` IS the
API-keys screen (it lists GEMINI/ANTHROPIC/OPENROUTER/EDGAR/COMPANIES_HOUSE/JQUANTS/
DART/FRED). Fixed by passing the tab bar into `render_home(tabs=...)` and calling
`tabs.set_value(<tab name>)` — verified against NiceGUI 4.0's API: `Tab(name=...)` is
what `ui.tabs` holds as its value and `set_value` accepts `Tab | TabPanel | str`.
"""

from __future__ import annotations

import pathlib
import re

_SRC = pathlib.Path("dashboard.py")


def test_no_welcome_screen_button_is_a_noop() -> None:
    """A button whose handler is `lambda: None` is the lazy-skip shape."""
    src = _SRC.read_text(encoding="utf-8")
    offenders = re.findall(r'ui\.button\(\s*"([^"]+)"[^)]*on_click=lambda: None', src)
    assert not offenders, f"these dashboard buttons still do nothing: {offenders}"


def test_the_two_buttons_target_the_tabs_that_exist() -> None:
    """`set_value` is given the tab NAME, so that name must be a real ui.tab()."""
    src = _SRC.read_text(encoding="utf-8")
    names = set(re.findall(r'ui\.tab\("([^"]+)"', src))
    for target in ("New Analysis", "Settings"):
        assert target in names, f"{target!r} is not a real tab; the button would select nothing"
    assert 'tabs.set_value("New Analysis")' in src
    assert 'tabs.set_value("Settings")' in src


def test_render_home_receives_the_tab_bar() -> None:
    """`tabs` is local to create_main_layout; the call site must pass it in."""
    src = _SRC.read_text(encoding="utf-8")
    assert "render_home(tabs=tabs)" in src, (
        "render_home is called without the tab bar, so its buttons cannot switch tabs"
    )
    assert "def render_home(tabs=None)" in src
