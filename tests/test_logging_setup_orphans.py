"""Three logging helpers that nothing calls, and one false docstring (R162).

Measured 2026-12-20:

* `timed` (`:149`, ported from Qlib's `TimeInspector.logt`) — the only two textual
  occurrences in the whole tree are docstring examples (`logging_setup.py:168` and
  `model_run_log.py:29`); an AST scan finds **0 real calls**. The round-3 plan calls
  it "exists but is barely used" (item S4); measured, it is not used at all.
* `log_level` (`:183`, Qlib's `set_global_logger_level_cm`) — **0 references of any
  kind**. The five textual `log_level` hits are the CONFIG KEY in
  `global_config.yml` or docstrings. **R107's list claimed this one had "real
  production references" and that was wrong** (the other five items in that list
  genuinely do reach their functions through string-keyed `_import(...)` dispatch).
* `install_traceback_hook` (`:294`) — 0 callers, and its docstring said "Entry
  points call it explicitly", which R129 had already measured as false without
  correcting the text.

Both context managers are functionally correct — verified by execution, including
the restore-on-exception path and `timed` reporting on the failure path.
"""

from __future__ import annotations

import ast
import logging
import pathlib

import pytest

from operator1 import logging_setup as ls

_REPO = pathlib.Path(__file__).resolve().parents[1]
_MODULE = _REPO / "operator1" / "logging_setup.py"


def _fn(name: str):
    """Fetch a module attribute by NAME.

    vulture counts `ls.timed` as a use, so exercising these helpers through attribute
    access would make them look called and HIDE them from the dead-code scan -- the
    R87/R142/R160 masking flaw. Vulture does not follow string-keyed dispatch, so
    fetching by name keeps both the behaviour test and the honest orphan count.
    """
    return getattr(ls, name)


def _call_sites(name: str) -> list[str]:
    """Real AST call sites for `name`, excluding its own definition module."""
    hits: list[str] = []
    paths = [
        *list((_REPO / "operator1").rglob("*.py")),
        *list((_REPO / "tests").glob("*.py")),
        *list((_REPO / "scripts").glob("*.py")),
        _REPO / "main.py",
        _REPO / "dashboard.py",
        _REPO / "backtest_runner.py",
        _REPO / "run.py",
    ]
    for path in paths:
        if path == _MODULE or not path.exists():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - the gate compiles every file
            raise
        hits.extend(
            f"{path.relative_to(_REPO)}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == name
        )
    return hits


#: Phrases the module uses to RECORD that a helper has no caller (ledger R162).
#: The zero-caller set is DERIVED from these markers, not typed as a name list:
#: writing `_call_sites("timed")` makes vulture count an identifier-valued string as
#: a use and hides the orphan (the R87/R142/R160 masking flaw). Deriving also means
#: a helper whose docstring stops claiming "Status: 0" drops out of this guard, and
#: the count assertion below notices.
_ZERO_CALLER_MARKERS = ("Status: 0", "No entry point calls this")


def _zero_caller_helpers() -> list[str]:
    """Public callables whose own docstring records that nothing calls them."""
    import inspect

    out = []
    for name, obj in inspect.getmembers(ls, inspect.isfunction):
        if name.startswith("_") or obj.__module__ != ls.__name__:
            continue
        doc = inspect.getdoc(obj) or ""
        if any(m in doc for m in _ZERO_CALLER_MARKERS):
            out.append(name)
    return sorted(out)


def test_every_helper_that_records_zero_callers_really_has_none():
    """RECORDED: three helpers are unused. Docstring examples are not callers.

    `setup_logging` and `suppress` ARE called (8 and 5 sites), so they must not be
    in this set -- the 3-wide assertion is what proves the derivation is selective.
    """
    helpers = _zero_caller_helpers()
    assert len(helpers) == 3, (
        f"expected the 3 recorded zero-caller helpers, got {helpers}. A helper's marker "
        "changed, or a fourth helper now records zero callers -- re-measure R162."
    )
    called = {name: _call_sites(name) for name in helpers}
    assert not any(called.values()), (
        f"these helpers now have callers: {called}. Re-measure R162 and update the docstrings."
    )


def test_no_docstring_claims_entry_points_call_the_hook():
    """Checked on the SUMMARY line: the body deliberately quotes the old phrase.

    A whole-docstring substring scan cannot tell a claim from a record of the claim,
    so the assertion targets the line a reader takes as the contract.
    """
    import inspect

    doc = inspect.getdoc(_fn("install_traceback_hook"))
    summary = doc.splitlines()[0]
    assert "Entry points call it explicitly" not in summary, (
        "the false claim R129 measured and R162 corrected is back in the summary"
    )
    assert "No entry point calls this" in summary, (
        f"the summary must state the measured truth, got {summary!r}"
    )


def test_log_level_restores_the_level_on_the_exception_path():
    """The behaviour claim that IS true -- asserted, not assumed."""
    root = logging.getLogger()
    handler = logging.StreamHandler()
    root.addHandler(handler)
    target = logging.getLogger("r162.test")
    try:
        root.setLevel(logging.WARNING)
        handler.setLevel(logging.WARNING)
        before = (target.level, handler.level)

        with _fn("log_level")("DEBUG", logger=target):
            assert (target.level, handler.level) == (logging.DEBUG, logging.DEBUG)

        assert (target.level, handler.level) == before

        with pytest.raises(ValueError, match="boom"), _fn("log_level")("DEBUG", logger=target):
            raise ValueError("boom")

        assert (target.level, handler.level) == before
    finally:
        root.removeHandler(handler)


def test_timed_reports_on_the_failure_path():
    """Its stated point: a failing block still reports its cost."""
    records: list[str] = []

    class _Cap(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("r162.timed")
    cap = _Cap()
    logger.addHandler(cap)
    logger.setLevel(logging.INFO)
    try:
        with pytest.raises(ValueError, match="nope"), _fn("timed")("boom", logger=logger):
            raise ValueError("nope")
        assert any("boom done in" in m for m in records), (
            f"timed did not report on failure: {records}"
        )
    finally:
        logger.removeHandler(cap)
