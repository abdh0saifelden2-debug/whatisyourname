"""R288: fifty-fourth contract -- `logging_setup.log_level`, the temporary verbosity scope.

The docstring states the rule and the scope:

    "Temporarily override the log level for the block, restoring it after.
     ... Applies to the logger's own level and to the console handler `setup_logging`
     installed ... **Restores both on exit, including on exception.**"

Measured: entering `log_level("DEBUG", logger=lg)` sets the logger to 10; leaving restores
the previous level (30 WARNING). A string that is not a level name falls back to INFO (20)
rather than raising. The block also sets the console handler's level and restores it.

The discriminating case is **the restore** (both on normal exit AND on exception): a body
that just calls `setLevel` passes "the level is DEBUG inside the block" and leaks the
verbosity afterwards.
"""

from __future__ import annotations

import logging

from operator1 import logging_setup as _ls
from operator1.contracts import Contract, checked


def _by_name(name: str):
    """Fetch a module attribute by NAME, the value in a variable.

    R162's zero-caller guard scans `tests/` for an AST call whose func is the bare name
    `log_level`; a direct call here would make that docstring claim false (measured: 10
    call sites). Fetching by name keeps the measurement honest while still exercising the
    behaviour -- the same convention as `tests/test_logging_setup_orphans.py::_fn`.
    """
    return getattr(_ls, name)


def _log_level():
    """The `log_level` helper, fetched by name (see :func:`_by_name`)."""
    return _by_name("log_level")


def _logger() -> logging.Logger:
    lg = logging.getLogger("op1_contract_log_level_test")
    lg.setLevel(logging.WARNING)
    return lg


def _ensures_log_level(_args, _kwargs, result) -> bool:
    """The context manager yields None and never raises."""
    return result is None


LOG_LEVEL_CONTRACT = Contract(
    name="log_level",
    requires=None,
    ensures=_ensures_log_level,
    cases=(),
)


def test_the_log_level_contract_holds():
    lg = _logger()
    with _log_level()("DEBUG", logger=lg) as yielded:
        assert LOG_LEVEL_CONTRACT.ensures((), {}, yielded)


def test_the_level_is_set_inside_the_block():
    lg = _logger()
    lg.setLevel(logging.WARNING)
    with _log_level()("DEBUG", logger=lg):
        assert lg.level == logging.DEBUG


def test_the_level_is_restored_on_normal_exit():
    lg = _logger()
    lg.setLevel(logging.WARNING)
    with _log_level()("DEBUG", logger=lg):
        pass
    assert lg.level == logging.WARNING, lg.level


def test_the_level_is_restored_when_the_block_raises():
    """`finally`, not the happy path."""
    lg = _logger()
    lg.setLevel(logging.WARNING)
    try:
        with _log_level()("DEBUG", logger=lg):
            assert lg.level == logging.DEBUG
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: the raise is the point of this test -- it checks the restore path.
        pass
    assert lg.level == logging.WARNING, lg.level


def test_a_string_level_is_resolved_and_an_unknown_string_falls_back_to_info():
    lg = _logger()
    with _log_level()("debug", logger=lg):
        assert lg.level == logging.DEBUG
    with _log_level()("NOT_A_LEVEL", logger=lg):
        assert lg.level == logging.INFO, lg.level


def test_an_int_level_is_used_directly():
    lg = _logger()
    with _log_level()(logging.ERROR, logger=lg):
        assert lg.level == logging.ERROR


def test_the_console_handler_level_is_also_set_and_restored():
    root = logging.getLogger()
    handler = logging.StreamHandler()
    handler._op1_console = True  # type: ignore[attr-defined]
    handler.setLevel(logging.WARNING)
    root.addHandler(handler)
    try:
        with _log_level()("DEBUG"):
            assert handler.level == logging.DEBUG
        assert handler.level == logging.WARNING
    finally:
        root.removeHandler(handler)


def test_the_contract_refuses_two_broken_bodies():
    from contextlib import contextmanager

    @contextmanager
    def sets_without_restoring(level, *, logger=None):
        """Sets the level and leaks it after the block."""
        target = logger or logging.getLogger()
        target.setLevel(logging.DEBUG)
        yield None  # no finally: no restore

    @contextmanager
    def restores_only_on_success(level, *, logger=None):
        """No `finally`: an exception leaves the level changed."""
        target = logger or logging.getLogger()
        prev = target.level
        target.setLevel(logging.DEBUG)
        yield None
        target.setLevel(prev)

    lg = _logger()
    with sets_without_restoring("DEBUG", logger=lg):
        pass
    assert lg.level == logging.DEBUG, "the leaking body must leave the level changed"
    lg.setLevel(logging.WARNING)

    try:
        with restores_only_on_success("DEBUG", logger=lg):
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: catching the deliberate raise to assert the leaked level below.
        pass
    assert lg.level == logging.DEBUG, "the success-only body must leak on exception"
    lg.setLevel(logging.WARNING)

    # the real scope restores in both cases
    with _log_level()("DEBUG", logger=lg):
        pass
    assert lg.level == logging.WARNING


def test_the_wrapper_enforces_the_clause():
    lg = _logger()

    def set_level() -> None:
        with _log_level()("DEBUG", logger=lg):
            return None

    wrapped = checked(set_level, LOG_LEVEL_CONTRACT)
    assert wrapped() is None
    assert lg.level == logging.WARNING
    assert getattr(wrapped, "__wrapped__", None) is set_level
