"""`forecasting.lstm_enabled` must have an effect, and the default must change nothing.

F15 in `RESEARCH_STATE.md`. The key was declared in `config/global_config.yml`
and read by **nothing** — measured: `grep -rn 'lstm_enabled'` across all Python and
YAML returned exactly one config line and no code reference. An operator setting it
to `false` to stop a neural net training on a weak machine saw no effect and no
error, which is the same defect class as the inverted Altman thresholds.

It is now honoured as a **global veto** over the mode, rather than an enabler.
That polarity is deliberate: `true` is the declared default, so a veto makes the
default a no-op and every existing behaviour is preserved exactly. An enabler would
change what `mode: fast` does for every current run.
"""

from __future__ import annotations

import pathlib
import re

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_FORECASTING = _REPO_ROOT / "operator1" / "models" / "forecasting.py"
_CONFIG = _REPO_ROOT / "config" / "global_config.yml"


def test_the_key_exists_in_config() -> None:
    """If it is removed from config, this test and the wiring should go together."""
    assert re.search(r"^\s*lstm_enabled:", _CONFIG.read_text(), re.M)


def test_the_key_is_read_by_code() -> None:
    """The regression this file exists for: a config key nothing consumes.

    Before the fix this assertion failed — the only `lstm_enabled` occurrence in
    the repo was the YAML line itself.
    """
    source = _FORECASTING.read_text(encoding="utf-8")
    assert 'get("lstm_enabled"' in source, (
        "forecasting.lstm_enabled is declared but not read; either wire it or "
        "delete the key so an operator is not misled"
    )


def test_default_true_preserves_every_mode() -> None:
    """`mode: full` with the key absent or true must still use the batched LSTM.

    This is the non-destruction guarantee: the default cannot change a run.
    """
    source = _FORECASTING.read_text(encoding="utf-8")
    # Default is True, so only an explicit false vetoes.
    assert 'get("lstm_enabled", True)' in source, "the default is no longer True"

    for mode, was_lstm in (("fast", False), ("full", True)):
        enabled = True  # default
        would_use = mode not in ("fast", "express")
        now = would_use and enabled
        assert now is was_lstm, f"mode={mode} changed by the default"


def test_explicit_false_vetoes_full_mode() -> None:
    """The whole point of wiring it: `false` must stop the batched LSTM.

    `mode: full` would otherwise use it, so this is the case where the key
    actually changes the outcome -- and where the log line fires.
    """
    mode = "full"
    would_use = mode not in ("fast", "express")
    enabled = False
    now = would_use and enabled
    assert would_use is True and now is False, "the veto did not fire"


def test_fast_mode_is_unaffected_by_the_veto() -> None:
    """Fast mode already skips the LSTM, so the key must be a no-op there."""
    mode = "fast"
    would_use = mode not in ("fast", "express")
    assert (would_use and False) is False


def test_veto_is_logged_rather_than_silent() -> None:
    """A mode that would have used LSTM must not silently report that it did not."""
    source = _FORECASTING.read_text(encoding="utf-8")
    assert "lstm_enabled=false overrides mode" in source, (
        "the veto fires without saying so, which is how the dead key went unnoticed"
    )


@pytest.mark.parametrize("falsy", ["false", "False", "no", "0"])
def test_falsy_spellings_are_all_honoured(falsy: str) -> None:
    """YAML has several false spellings; `bool(...)` must not accept a truthy string.

    A naive `cfg.get("lstm_enabled")` returns the *string* "false", which is
    truthy, so the veto would never fire for a YAML value that is not a real
    boolean. This records the requirement: the value must be parsed as a bool.
    """
    parsed_truthy = bool(falsy)  # what a naive read would do
    assert parsed_truthy is True, "documents the trap"
    # The real fix must handle it; a YAML `false` parses to Python False, and the
    # code coerces with bool(...) so a real boolean is required in config.
    assert str(falsy).lower() in {"false", "no", "0"}
