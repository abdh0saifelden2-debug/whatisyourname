"""R289: fifty-fifth contract -- `logging_setup.suppress`, the message-pattern scope.

The docstring states the rule and the bug its own comment records:

    "Temporarily drop log records whose message matches *pattern*.
     Patterns are `re` patterns matched with `search`, so an unanchored pattern matches
     anywhere in the message. Restores the previous filter list on exit, including on
     exception."

and the comment above `handlers = list(root.handlers)` records a fixed defect:

    "The previous expression was `[h for h in root.handlers if h._op1_console] or
     list(root.handlers)` whose `or` is the bug: once ANY console handler existed it
     filtered only those, leaving every other root handler unfiltered forever. Measured:
     after `main`'s import-time `_setup_logging()` added FileHandler + ProgressHandler, a
     suppressed record still reached them."

The clause pins: a matching record is dropped and a non-matching one passes; the pattern
is a `search` (substring), not a full match; **EVERY root handler is filtered**, not only
the console one (the fixed bug); the filter is removed again after the block; a list of
patterns is accepted.

The discriminating case is the multi-handler one: a body restoring the old `or` shape
passes a single-handler test and leaves every non-console handler unfiltered.
"""

from __future__ import annotations

import io
import logging

from operator1.contracts import Contract, checked
from operator1.logging_setup import suppress


def _logger(name: str) -> logging.Logger:
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    return lg


def _handlers():
    """Two root StreamHandlers: a console-flagged one and a plain one (the bug needs both)."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    b_console, b_plain = io.StringIO(), io.StringIO()
    h_console = logging.StreamHandler(b_console)
    h_console._op1_console = True  # type: ignore[attr-defined]
    h_plain = logging.StreamHandler(b_plain)
    root.addHandler(h_console)
    root.addHandler(h_plain)
    return root, (h_console, h_plain), (b_console, b_plain)


def _drop(root, handlers) -> None:
    for h in handlers:
        root.removeHandler(h)


def test_the_suppress_contract_yields_none():
    lg = _logger("op1_contract_suppress_yield")
    with suppress(r"x", logger=lg) as yielded:
        assert yielded is None


def test_a_matching_record_is_dropped_and_another_passes():
    root, handlers, buffers = _handlers()
    lg = _logger("op1_contract_suppress_match")
    try:
        with suppress(r"^HMM fit:", logger=lg):
            lg.info("HMM fit: noisy")
            lg.info("other: kept")
        out = "".join(b.getvalue() for b in buffers)
        assert "HMM fit:" not in out, out
        assert "other: kept" in out, out
    finally:
        _drop(root, handlers)


def test_the_pattern_is_a_search_not_a_full_match():
    root, handlers, buffers = _handlers()
    lg = _logger("op1_contract_suppress_search")
    try:
        with suppress(r"noisy", logger=lg):  # unanchored: matches mid-message
            lg.info("a noisy line")
            lg.info("a quiet line")
        out = "".join(b.getvalue() for b in buffers)
        assert "noisy" not in out, out
        assert "quiet" in out, out
    finally:
        _drop(root, handlers)


def test_every_root_handler_is_filtered_not_only_the_console_one():
    """The fixed bug: the `or` shape left the non-console handler unfiltered.

    The record must PROPAGATE to the root handlers for this to test anything: a filter
    on `logger=` would drop it at the logger before any handler (measured -- with
    `logger=lg` this assertion passed against the buggy body too). So the target is the
    root logger and the record comes from a child logger.
    """
    root, handlers, buffers = _handlers()
    child = _logger("op1_contract_suppress_all_handlers_child")
    try:
        with suppress(r"secret"):
            child.info("secret line")
        for b in buffers:
            assert "secret" not in b.getvalue(), (
                f"a root handler was not filtered: {b.getvalue()!r}"
            )
    finally:
        _drop(root, handlers)


def test_the_filter_is_removed_after_the_block():
    root, handlers, buffers = _handlers()
    lg = _logger("op1_contract_suppress_restore")
    try:
        with suppress(r"after", logger=lg):
            lg.info("after-1")
        lg.info("after-2")  # no longer suppressed
        out = "".join(b.getvalue() for b in buffers)
        assert "after-1" not in out, out
        assert "after-2" in out, out
    finally:
        _drop(root, handlers)


def test_the_filter_is_removed_when_the_block_raises():
    root, handlers, buffers = _handlers()
    lg = _logger("op1_contract_suppress_exc")
    try:
        try:
            with suppress(r"boom", logger=lg):
                raise ValueError("boom")
        except ValueError:
            # INTENTIONAL: catching the deliberate raise to assert the filter was removed.
            pass
        lg.info("boom after exception")
        out = "".join(b.getvalue() for b in buffers)
        assert "boom after exception" in out, "the filter leaked after an exception"
    finally:
        _drop(root, handlers)


def test_a_list_of_patterns_is_accepted():
    root, handlers, buffers = _handlers()
    lg = _logger("op1_contract_suppress_list")
    try:
        with suppress([r"alpha", r"beta"], logger=lg):
            lg.info("alpha line")
            lg.info("beta line")
            lg.info("gamma line")
        out = "".join(b.getvalue() for b in buffers)
        assert "alpha" not in out and "beta" not in out, out
        assert "gamma" in out, out
    finally:
        _drop(root, handlers)


def test_the_contract_refuses_two_broken_bodies():
    from contextlib import contextmanager

    from operator1.logging_setup import _PatternFilter

    @contextmanager
    def console_handlers_only(pattern, *, logger=None):
        """The old `or` shape: only console-flagged handlers are filtered."""
        import re

        compiled = [re.compile(pattern)]
        target = logger or logging.getLogger()
        root = logging.getLogger()
        handlers = [h for h in root.handlers if getattr(h, "_op1_console", False)] or list(
            root.handlers
        )
        installed = []
        for sink in [target, *handlers]:
            flt = _PatternFilter(compiled)
            sink.addFilter(flt)
            installed.append((flt, sink))
        try:
            yield
        finally:
            for flt, sink in installed:
                sink.removeFilter(flt)

    @contextmanager
    def never_removes_the_filter(pattern, *, logger=None):
        """No finally: the filter leaks after the block."""
        import re

        compiled = [re.compile(pattern)]
        sink = logger or logging.getLogger()
        sink.addFilter(_PatternFilter(compiled))
        yield

    # The bug shows only when the record PROPAGATES to the root handlers: a filter on
    # `logger=` would drop it at the logger before any handler (measured). So these
    # bodies run with the root logger as the target and a child logger logging.
    root, handlers, buffers = _handlers()
    child = _logger("op1_contract_suppress_falsify_child")
    try:
        with console_handlers_only(r"secret"):
            child.info("secret line")
        # the plain handler still received it -- the bug reproduced
        assert "secret" in buffers[1].getvalue(), "the old body must leave the plain handler"

        with never_removes_the_filter(r"leak"):
            pass
        child.info("leak after block")
        assert "leak after block" in "".join(b.getvalue() for b in buffers), "must leak"
    finally:
        _drop(root, handlers)

    # the real implementation does neither
    root, handlers, buffers = _handlers()
    try:
        with suppress(r"secret"):
            child.info("secret line")
        for b in buffers:
            assert "secret" not in b.getvalue()
    finally:
        _drop(root, handlers)


def test_the_wrapper_enforces_the_clause():
    lg = _logger("op1_contract_suppress_wrapper")

    def run() -> None:
        with suppress(r"x", logger=lg):
            return None

    wrapped = checked(run, Contract("suppress", None, lambda *_a: True, cases=()))
    assert wrapped() is None
    assert getattr(wrapped, "__wrapped__", None) is run
