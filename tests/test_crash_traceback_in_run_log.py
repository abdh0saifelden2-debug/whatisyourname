"""An uncaught crash must leave its stack in the DURABLE run log (R129).

`cache/pipeline_run.md` is the file `main.py::_finalize_log` tells the user
"Log saved to". Measured before this guard: after a crash it contained

    INFO    | operator1.main | run outcome: ValueError: boom in pipeline
    ```
    **Log saved to:** pipeline_run.md

— the message, **zero** `Traceback` lines. The stack went to stderr via the
re-raise and nowhere else, so the artifact a user reads after a failed run
could not say WHERE it failed.

Two mechanisms, both measured:

1. The `except BaseException` in `main.py`'s `__main__` block recorded only
   `f"{type(exc).__name__}: {exc}"` and re-raised, so Python's default
   excepthook printed the traceback outside the logging system.
2. `operator1.logging_setup.install_traceback_hook` exists for exactly this
   job — its docstring says "Entry points call it explicitly" — and **no entry
   point calls it**. Even if one did, `_finalize_log()` runs in the `finally`
   and closes the markdown fence *before* the exception leaves the frame, so
   the hook (which fires at interpreter exit) would append after the fence.

The fix logs with `exc_info=` inside the `except`, which is the only placement
that lands the stack inside the fenced block. These tests reproduce the whole
shape in a subprocess so they measure the artifact, not the source.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import textwrap

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Mirrors main.py's `__main__` block: setup_logging + a FileHandler on a markdown
#: log, an `except BaseException` that records `type: message`, a `finally` that
#: writes the closing fence, and a re-raise.
_DRIVER = textwrap.dedent(
    """
    import logging, pathlib, sys
    from operator1.logging_setup import setup_logging

    md = pathlib.Path(sys.argv[1])
    root = setup_logging(level=logging.INFO, force=True)
    # R130 ordering: the header first, then the handler in APPEND mode. Writing the
    # header after a `mode="w"` FileHandler existed truncated the same inode and let
    # the first record overwrite it.
    md.write_text("# Run Log\\n\\n```\\n", encoding="utf-8")
    fh = logging.FileHandler(md, mode="a", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("%(levelname)s | %(name)s | %(message)s"))
    root.addHandler(fh)
    log = logging.getLogger("operator1.main")

    try:
        raise ValueError("boom in pipeline")
    except BaseException as exc:
        log.error("Uncaught exception", exc_info=exc)
        raise
    finally:
        with open(md, "a", encoding="utf-8") as fh2:
            fh2.write("```\\n")
        fh.flush()
    """
)


def _run(tmp_path: pathlib.Path) -> str:
    md = tmp_path / "pipeline_run.md"
    driver = tmp_path / "driver.py"
    driver.write_text(_DRIVER, encoding="utf-8")
    # The child is a script in tmp_path, so its own directory is on sys.path and the repo
    # is NOT -- `cwd=` alone does not add it. Put the repo on PYTHONPATH explicitly, and
    # check the exit status: a child that fails to import silently creates no file, which
    # is how this test passed locally (PYTHONPATH set by the caller) and failed on CI.
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_REPO_ROOT), env.get("PYTHONPATH", "")]))
    completed = subprocess.run(
        [sys.executable, str(driver), str(md)],
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        env=env,
    )
    assert "ValueError: boom in pipeline" in completed.stderr, (
        f"the driver did not reach its crash (rc={completed.returncode}): {completed.stderr[-400:]}"
    )
    assert md.exists(), f"the driver created no log: {completed.stderr[-400:]}"
    return md.read_text(encoding="utf-8")


def _run_pre(tmp_path: pathlib.Path, driver: pathlib.Path, md: pathlib.Path) -> str:
    """Run a driver that already exists. Same PYTHONPATH care as :func:`_run`.

    Ledger R168: the child is a script in tmp_path, so the repo is NOT on its sys.path
    and `cwd=` does not add it. Without PYTHONPATH the child dies on import, creates no
    file, and the test only fails where the caller had not already exported it -- which
    is exactly how this passed locally and failed on CI.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_REPO_ROOT), env.get("PYTHONPATH", "")]))
    completed = subprocess.run(
        [sys.executable, str(driver), str(md)],
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
        env=env,
    )
    assert "ValueError: boom in pipeline" in completed.stderr, (
        f"the driver did not reach its crash (rc={completed.returncode}): {completed.stderr[-400:]}"
    )
    assert md.exists(), f"the driver created no log: {completed.stderr[-400:]}"
    return md.read_text(encoding="utf-8")


def test_the_crash_stack_reaches_the_durable_log(tmp_path: pathlib.Path) -> None:
    """The property: a crashed run's log file contains the traceback."""
    content = _run(tmp_path)
    assert "Traceback (most recent call last)" in content, (
        "the durable run log has no stack for an uncaught crash"
    )
    assert "ValueError: boom in pipeline" in content


def test_the_stack_lands_inside_the_fenced_block(tmp_path: pathlib.Path) -> None:
    """Not just present — the fenced markdown code block must contain it.

    If the log line arrived after the closing ``` the file renders as prose
    instead of a code block, which is how the artifact is meant to be read.
    """
    content = _run(tmp_path)
    fences = content.split("```")
    assert len(fences) >= 3, "expected an opening and a closing fence"
    inside = fences[1]
    assert "Traceback (most recent call last)" in inside, (
        "the traceback landed outside the fenced code block"
    )


def test_the_repro_without_exc_info_loses_the_stack(tmp_path: pathlib.Path) -> None:
    """Proves the test can fail: the pre-fix shape has no stack.

    This is the R12 discipline — a guard that cannot fail is a hole. The same
    driver with `exc_info=` removed must produce a log with zero tracebacks.
    """
    md = tmp_path / "pre.md"
    driver = tmp_path / "pre_driver.py"
    driver.write_text(_DRIVER.replace(", exc_info=exc", ""), encoding="utf-8")
    content = _run_pre(tmp_path, driver, md)
    assert "Traceback (most recent call last)" not in content, (
        "the pre-fix shape unexpectedly kept the stack; the guard proves nothing"
    )
    assert "Uncaught exception" in content, "the message itself must still be logged"


def test_main_logs_the_crash_with_exc_info() -> None:
    """The source check, as a backstop to the executed one above.

    Executing main.py's real `__main__` block needs a pipeline run, so the
    executed tests above use a faithful driver. This one asserts the real site
    carries the call, so a driver that drifts from main.py cannot mask a
    regression here.
    """
    src = (_REPO_ROOT / "main.py").read_text(encoding="utf-8")
    assert "exc_info=_exc" in src, (
        "main.py's top-level BaseException handler no longer logs with exc_info"
    )


def test_the_real_setup_logging_keeps_the_markdown_header(tmp_path: pathlib.Path) -> None:
    """R130: the header must survive the first log record.

    Before the fix, `_setup_logging` created `FileHandler(mode="w")` (stream at
    position 0) and then re-opened the same file with `open(..., "w")` to write
    the header — so the first record overwrote it. Measured on the real
    function: the file had no `# Operator 1 -- Pipeline Run Log`, no
    `**Started:**` and no opening fence, which made `_finalize_log`'s "```" an
    unmatched closing fence. Runs the real function; does not grep the source.
    """
    import logging
    import sys

    from main import _setup_logging

    saved = sys.argv
    sys.argv = ["main.py", "--help"]  # _setup_logging does not parse argv, but be safe
    try:
        import main as M

        M._LOG_DIR = tmp_path
        M._LOG_FILE = tmp_path / "pipeline_run.md"
        logging.getLogger().handlers.clear()
        _setup_logging()
        logging.getLogger("operator1.main").info("a record")
        for h in logging.getLogger().handlers:
            h.flush()
    finally:
        sys.argv = saved

    text = (tmp_path / "pipeline_run.md").read_text(encoding="utf-8")
    assert "# Operator 1 -- Pipeline Run Log" in text, "the header was overwritten"
    assert text.count("```") == 1, "expected the opening fence only, before finalize"
    assert "a record" in text
