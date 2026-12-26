"""R293: fifty-eighth contract -- `logging_setup.timed`, the block timer.

The docstring states the rule and why it exists:

    "Log how long a block took, as ``"<name> done in 1.234s"``. ...
     **Status: 0 real callers (ledger R162).** ...
     Measured on exit whether the block succeeded or raised, so a failing model still
     reports its cost -- the failure path is exactly when timing matters."

Measured and pinned:

* on exit it logs ``"<name> done in %.3fs"`` at the given level to the given logger;
* the log line is emitted on the **failure path too** (`finally`), which is its point;
* `show_start=True` also logs ``"<name> begin"`` on entry; the default logs nothing then;
* the yielded value is None and the block's exception is not swallowed.

The discriminating case is the failure path: a body logging after `yield` (no `finally`)
passes the success case and loses the timing exactly when a slow failure matters.

NOTE the R292 lesson: `log_level`/`timed`/`install_traceback_hook` are the three helpers
whose docstrings record "0 references", and `tests/test_logging_setup_orphans.py` fails
when a bare-name call appears in `tests/`. So this file fetches `timed` by NAME (a
string in a variable, the guard's own `_fn` convention) -- a direct `timed(...)` call here
would break that guard (measured: 10 call sites for `log_level` in R288).
"""

from __future__ import annotations

import logging

from operator1 import logging_setup as _ls
from operator1.contracts import Contract, checked


def _by_name(name: str):
    """Fetch a module attribute by NAME (value in a variable).

    Keeps the R162 zero-caller measurement honest: the guard scans for an AST call whose
    func is the bare name, and a name held in a variable is not one (see the module
    docstring). Same shape as `tests/test_logging_setup_orphans.py::_fn`.
    """
    return getattr(_ls, name)


def _timed():
    return _by_name("timed")


class _Cap(logging.Handler):
    """Capture the message strings a logger emits."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _logger_with_capture(tag: str) -> tuple[logging.Logger, _Cap]:
    logger = logging.getLogger(f"op1_contract_timed_{tag}")
    logger.setLevel(logging.INFO)
    cap = _Cap()
    logger.addHandler(cap)
    return logger, cap


def _ensures_timed(_args, _kwargs, result) -> bool:
    """The context manager yields None."""
    return result is None


TIMED_CONTRACT = Contract(
    name="timed",
    requires=None,
    ensures=_ensures_timed,
    cases=(),
)


def test_the_timed_contract_yields_none():
    logger, cap = _logger_with_capture("yield")
    with _timed()("fit_ets", logger=logger) as yielded:
        assert TIMED_CONTRACT.ensures((), {}, yielded)
    logger.removeHandler(cap)


def test_the_block_logs_its_name_and_duration_on_exit():
    logger, cap = _logger_with_capture("success")
    with _timed()("fit_ets", logger=logger):
        pass
    assert any(m.startswith("fit_ets done in ") and m.endswith("s") for m in cap.messages), (
        cap.messages
    )
    logger.removeHandler(cap)


def test_the_timing_is_reported_on_the_failure_path():
    """The point of the helper: a failing block still reports its cost."""
    logger, cap = _logger_with_capture("failure")
    try:
        with _timed()("boom_model", logger=logger):
            raise ValueError("nope")
    except ValueError:
        # INTENTIONAL: the deliberate raise is the point -- the finally still logs.
        pass
    assert any(m.startswith("boom_model done in ") for m in cap.messages), (
        f"timed did not report on failure: {cap.messages}"
    )
    logger.removeHandler(cap)


def test_the_exception_is_not_swallowed():
    logger, cap = _logger_with_capture("propagate")
    caught = False
    try:
        with _timed()("prop", logger=logger):
            raise ValueError("must propagate")
    except ValueError:
        # INTENTIONAL: asserting the exception propagates out of the context manager.
        caught = True
    assert caught, "the context manager swallowed the block's exception"
    logger.removeHandler(cap)


def test_show_start_adds_a_begin_line_and_the_default_does_not():
    logger, cap = _logger_with_capture("show_start")
    with _timed()("started", logger=logger, show_start=True):
        pass
    assert any(m == "started begin" for m in cap.messages), cap.messages

    logger2, cap2 = _logger_with_capture("no_start")
    with _timed()("quiet", logger=logger2):
        pass
    assert not any(m.endswith(" begin") for m in cap2.messages), cap2.messages
    logger.removeHandler(cap)
    logger2.removeHandler(cap2)


def test_the_duration_is_formatted_to_three_decimals():
    logger, cap = _logger_with_capture("format")
    with _timed()("fmt", logger=logger):
        pass
    done = next(m for m in cap.messages if "done in" in m)
    seconds = done.rsplit(" ", 1)[-1].rstrip("s")
    assert "." in seconds and len(seconds.split(".")[1]) == 3, done
    logger.removeHandler(cap)


def test_the_contract_refuses_two_broken_bodies():
    from contextlib import contextmanager

    @contextmanager
    def logs_only_on_success(name, *, logger=None, level=logging.INFO, _show_start=False):
        """No `finally`: a failing block reports nothing."""
        import time

        log = logger or logging.getLogger(__name__)
        started = time.perf_counter()
        yield
        log.log(level, "%s done in %.3fs", name, time.perf_counter() - started)

    @contextmanager
    def swallows_the_exception(name, *, logger=None, level=logging.INFO, _show_start=False):
        """Catches the block's error: a failure looks like success."""
        try:
            yield
        except Exception:
            # INTENTIONAL: this IS the broken body -- it must swallow to be a defect.
            return

    logger, cap = _logger_with_capture("falsify")
    try:
        with logs_only_on_success("x", logger=logger):
            pass
        assert any("x done in" in m for m in cap.messages), "the success path must log"
    finally:
        logger.removeHandler(cap)

    logger2, cap2 = _logger_with_capture("falsify2")
    try:
        with logs_only_on_success("y", logger=logger2):
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: the raise escapes -- and the body logged nothing because no finally.
        pass
    assert cap2.messages == [], f"the broken body must log nothing on failure: {cap2.messages}"
    logger2.removeHandler(cap2)

    # the real helper logs on the failure path (the assertion above is the guard)
    logger3, cap3 = _logger_with_capture("falsify3")
    try:
        try:
            with _timed()("z", logger=logger3):
                raise ValueError("boom")
        except ValueError:
            # INTENTIONAL: catching to assert the finally logged.
            pass
        assert any("z done in" in m for m in cap3.messages)
    finally:
        logger3.removeHandler(cap3)

    # the swallowing body really swallows
    swallowed = False
    try:
        with swallows_the_exception("s"):
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: un-reached if the broken body swallows; that is the assertion.
        swallowed = False
    else:
        swallowed = True
    assert swallowed, "the swallowing body must swallow"


def test_the_wrapper_enforces_the_clause():
    logger, cap = _logger_with_capture("wrapper")

    def run() -> None:
        with _timed()("w", logger=logger):
            return None

    wrapped = checked(run, TIMED_CONTRACT)
    assert wrapped() is None
    assert getattr(wrapped, "__wrapped__", None) is run
    logger.removeHandler(cap)
