"""R296: sixty-first contract -- `logging_setup.setup_logging`, the one-time root setup.

The docstring states every rule and why it matters:

    "Configure the root logger once and return it.
     **Idempotent**: calling twice does not duplicate handlers. Pass ``force=True`` to
     replace handlers that something else already installed.
     style: One of STYLES. An unknown name falls back to `"default"` rather than raising,
     because logging must never be the reason a run fails."

And the comment on `force` adds a narrower promise:

    "Remove only the handler this module installs. A caller may have added its own
     handlers (main.py attaches a markdown file handler) -- deleting those would silently
     stop that output."

Measured and pinned:

* a second call with no `force` **does not duplicate** handlers and does not change the
  level;
* the console handler is **tagged `_op1_console = True`**; `force=True` removes ONLY
  tagged handlers, leaving a caller's own handler in place;
* an unknown `style` falls back to the default rather than raising;
* it returns the **root logger**;
* an explicit int level is used; a string level resolves.

The discriminating case is the `force` narrowness: a body doing `root.handlers.clear()`
passes "handlers were replaced" and silently drops the caller's markdown handler.
"""

from __future__ import annotations

import io
import logging

from operator1.contracts import Contract, checked
from operator1.logging_setup import DEFAULT_STYLE, STYLES, setup_logging


def _reset_root() -> logging.Logger:
    """Forget any earlier configuration so the test starts clean."""
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_op1_console", False):
            root.removeHandler(h)
    if hasattr(root, "_op1_configured"):
        delattr(root, "_op1_configured")
    return root


def _ensures_setup(_args, _kwargs, result) -> bool:
    root = logging.getLogger()
    if result is not root:
        return False  # it returns the ROOT logger
    # exactly one console handler is installed after a fresh setup
    console = [h for h in root.handlers if getattr(h, "_op1_console", False)]
    return len(console) == 1


SETUP_CONTRACT = Contract(
    name="setup_logging",
    requires=None,
    ensures=_ensures_setup,
    cases=(),
)


def test_the_setup_contract_holds():
    _reset_root()
    got = setup_logging(level=logging.WARNING, stream=io.StringIO())
    assert SETUP_CONTRACT.ensures((), {}, got)


def test_a_second_call_does_not_duplicate_handlers():
    _reset_root()
    setup_logging(level=logging.WARNING, stream=io.StringIO())
    n1 = len([h for h in logging.getLogger().handlers if getattr(h, "_op1_console", False)])
    setup_logging(level=logging.DEBUG, stream=io.StringIO())
    n2 = len([h for h in logging.getLogger().handlers if getattr(h, "_op1_console", False)])
    assert n1 == n2 == 1, (n1, n2)
    # and the level is NOT changed by the second call (it is already configured)
    assert logging.getLogger().level == logging.WARNING


def test_the_handler_is_tagged_and_force_removes_only_tagged_handlers():
    _reset_root()
    root = logging.getLogger()
    caller_handler = logging.StreamHandler(io.StringIO())
    root.addHandler(caller_handler)
    try:
        setup_logging(level="WARNING", stream=io.StringIO())
        console = [h for h in root.handlers if getattr(h, "_op1_console", False)]
        assert len(console) == 1 and console[0]._op1_console is True  # type: ignore[attr-defined]
        # force=True must NOT take the caller's handler
        setup_logging(level="WARNING", stream=io.StringIO(), force=True)
        assert caller_handler in root.handlers, (
            "force=True removed a handler this module did not install"
        )
    finally:
        if caller_handler in root.handlers:
            root.removeHandler(caller_handler)
        _reset_root()


def test_an_unknown_style_falls_back_rather_than_raising():
    _reset_root()
    assert "no_such_style" not in STYLES
    setup_logging(level="WARNING", style="no_such_style", stream=io.StringIO())
    console = [h for h in logging.getLogger().handlers if getattr(h, "_op1_console", False)]
    assert len(console) == 1, "an unknown style must fall back, not fail"
    assert DEFAULT_STYLE in STYLES


def test_an_explicit_int_level_is_used_and_a_string_resolves():
    _reset_root()
    setup_logging(level=logging.ERROR, stream=io.StringIO())
    assert logging.getLogger().level == logging.ERROR
    _reset_root()
    setup_logging(level="DEBUG", stream=io.StringIO())
    assert logging.getLogger().level == logging.DEBUG
    _reset_root()


def test_it_returns_the_root_logger():
    _reset_root()
    assert setup_logging(level="INFO", stream=io.StringIO()) is logging.getLogger()
    _reset_root()


def test_the_contract_refuses_two_broken_bodies():
    def clears_every_handler(**_kwargs):
        """`root.handlers.clear()`: drops a caller's own handler too."""
        root = logging.getLogger()
        root.handlers.clear()
        root.addHandler(logging.StreamHandler(io.StringIO()))
        return root

    def returns_a_child_logger(**_kwargs):
        """Returns a child logger, not the root."""
        return logging.getLogger("not_the_root")

    # `setup_logging` is keyword-only and the Contract has NO cases, so `check()` calls
    # the body ZERO times (measured: it accepted the broken body). The clause is applied
    # to the RESULT directly instead.
    for broken in (clears_every_handler, returns_a_child_logger):
        _reset_root()
        got = broken(level="WARNING")
        assert SETUP_CONTRACT.ensures((), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )
    _reset_root()


def test_the_wrapper_enforces_the_clause():
    _reset_root()

    def run() -> logging.Logger:
        return setup_logging(level="WARNING", stream=io.StringIO())

    wrapped = checked(run, SETUP_CONTRACT)
    got = wrapped()
    assert got is logging.getLogger()
    assert getattr(wrapped, "__wrapped__", None) is run
    _reset_root()
