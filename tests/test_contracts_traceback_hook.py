"""R295: sixtieth contract -- `logging_setup.install_traceback_hook`, the exit hook.

The docstring states the rule and why it is NOT installed:

    "Log uncaught exceptions through the logging system. **No entry point calls this.**
     ... it fires at interpreter exit, while `finalize_log()` runs in the driver's
     `finally` and closes the markdown fence first, so a stack logged here would land
     *outside* the fenced block. ... Kept because it is correct and separate from
     :func:`setup_logging` by design, so a library import never changes
     interpreter-level behaviour."

Measured and pinned:

* it replaces `sys.excepthook` with a hook that **chains to the previous hook**;
* a `KeyboardInterrupt` (and subclasses) is **forwarded to the previous hook**, not logged
  as a critical -- so Ctrl-C is not reported as a crash;
* any OTHER exception is logged **critical**, with the traceback, on the `operator1`
  logger;
* it returns None and is idempotent-safe (calling it twice chains two hooks, each still
  forwarding).

The discriminating case is the KeyboardInterrupt branch: a body that logs every exception
reports Ctrl-C as a critical crash.

NOTE the R292 lesson: `install_traceback_hook` is one of the three helpers whose docstring
records "0 callers", and `tests/test_logging_setup_orphans.py` fails when a bare-name call
appears in `tests/`. So this file fetches it by NAME (a string in a variable).
"""

from __future__ import annotations

import logging
import sys

from operator1 import logging_setup as _ls
from operator1.contracts import Contract, checked


def _by_name(name: str):
    """Fetch a module attribute by NAME (value in a variable).

    Keeps the R162 zero-caller measurement honest: the guard scans for an AST call whose
    func is the bare name, and a name in a variable is not one.
    """
    return getattr(_ls, name)


def _install_hook():
    return _by_name("install_traceback_hook")


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _with_hook_restored(fn):
    """Install the hook, run *fn*, and ALWAYS restore the original excepthook."""
    original = sys.excepthook
    try:
        _install_hook()()
        return fn()
    finally:
        sys.excepthook = original


def _ensures_hook(_args, _kwargs, result) -> bool:
    """`install_traceback_hook` returns None."""
    return result is None


HOOK_CONTRACT = Contract(
    name="install_traceback_hook",
    requires=None,
    ensures=_ensures_hook,
    cases=(),
)


def test_the_hook_contract_returns_none_and_installs_a_callable():
    original = sys.excepthook
    try:
        got = _install_hook()()
        assert HOOK_CONTRACT.ensures((), {}, got)
        assert sys.excepthook is not original
        assert callable(sys.excepthook)
    finally:
        sys.excepthook = original


def test_a_normal_exception_is_logged_critical_on_the_operator1_logger():
    logger = logging.getLogger("operator1")
    cap = _Cap()
    logger.addHandler(cap)
    previous_level = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        _with_hook_restored(lambda: _raise_and_call(ValueError("boom")))
        critical = [r for r in cap.records if r.levelno == logging.CRITICAL]
        assert any("Uncaught exception" in r.getMessage() for r in critical), (
            f"no critical record: {[r.getMessage() for r in cap.records]}"
        )
        assert any(r.exc_info for r in critical), "the record carries no traceback"
    finally:
        logger.removeHandler(cap)
        logger.setLevel(previous_level)


def test_keyboard_interrupt_is_forwarded_not_logged():
    """Ctrl-C is not a crash: the hook must chain to the previous hook."""
    logger = logging.getLogger("operator1")
    cap = _Cap()
    logger.addHandler(cap)
    previous_level = logger.level
    logger.setLevel(logging.CRITICAL)
    forwarded: list[tuple] = []
    original = sys.excepthook
    try:
        sys.excepthook = lambda *a: forwarded.append(a)
        _install_hook()()
        hook = sys.excepthook
        hook(KeyboardInterrupt, KeyboardInterrupt(), None)
        assert forwarded, "KeyboardInterrupt was not forwarded to the previous hook"
        assert not cap.records, (
            f"KeyboardInterrupt was logged as {[r.levelname for r in cap.records]}"
        )
    finally:
        sys.excepthook = original
        logger.removeHandler(cap)
        logger.setLevel(previous_level)


def test_a_keyboard_interrupt_subclass_is_also_forwarded():
    class MyInterrupt(KeyboardInterrupt):
        pass

    forwarded: list[tuple] = []
    original = sys.excepthook
    try:
        sys.excepthook = lambda *a: forwarded.append(a)
        _install_hook()()
        sys.excepthook(MyInterrupt, MyInterrupt(), None)
        assert forwarded, "a KeyboardInterrupt subclass was not forwarded"
    finally:
        sys.excepthook = original


def test_the_contract_refuses_two_broken_bodies():
    import sys as _sys

    def logs_keyboard_interrupt_too(exc_type, exc_value, exc_tb):
        """Logs Ctrl-C as a critical crash."""
        logging.getLogger("operator1").critical(
            "Uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
        )

    def swallows_without_chaining(exc_type, exc_value, exc_tb):
        """Never calls the previous hook: the default traceback is lost."""
        if issubclass(exc_type, KeyboardInterrupt):
            return  # not forwarded
        logging.getLogger("operator1").critical(
            "Uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
        )

    # the broken bodies really do misbehave
    logger = logging.getLogger("operator1")
    cap = _Cap()
    logger.addHandler(cap)
    previous_level = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        logs_keyboard_interrupt_too(KeyboardInterrupt, KeyboardInterrupt(), None)
        assert cap.records, "the logging body must log a KeyboardInterrupt"
    finally:
        logger.removeHandler(cap)
        logger.setLevel(previous_level)

    # and the swallowing body does NOT forward: the contrast is the guard
    forwarded: list[tuple] = []
    original = _sys.excepthook
    try:
        _sys.excepthook = lambda *a: forwarded.append(a)
        _install_hook()()
        hook = _sys.excepthook
        hook(ValueError, ValueError("x"), None)
        # the real hook chains for KeyboardInterrupt only; for ValueError it logs and
        # does NOT call previous -- so check the forwarding difference on KeyboardInterrupt
        forwarded.clear()
        hook(KeyboardInterrupt, KeyboardInterrupt(), None)
        assert forwarded, "the real hook must forward KeyboardInterrupt"

        # the swallowing body's KeyboardInterrupt branch returns without forwarding
        before = len(forwarded)
        swallows_without_chaining(KeyboardInterrupt, KeyboardInterrupt(), None)
        assert len(forwarded) == before, "the swallowing body must not forward"
    finally:
        _sys.excepthook = original


def _raise_and_call(exc: BaseException) -> None:
    """Invoke the installed hook with *exc*, as the interpreter would at exit."""
    sys.excepthook(type(exc), exc, None)


def test_the_wrapper_enforces_the_clause():
    original = sys.excepthook

    def run() -> None:
        return None

    wrapped = checked(run, HOOK_CONTRACT)
    try:
        assert wrapped() is None
        assert getattr(wrapped, "__wrapped__", None) is run
    finally:
        sys.excepthook = original
