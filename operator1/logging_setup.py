"""Single logging configuration for the whole project.

Before this module the pipeline configured logging in 13 places across 9 files,
in three different formats. Because every entry point called
``logging.basicConfig`` itself, the log format depended on *which script you
launched* -- ``run_full_backtest_part4.py`` and ``health_check.py`` produced
differently-shaped lines from the same pipeline.

Everything now goes through :func:`setup_logging`, which reads the level from
``config/global_config.yml`` (``log_level``) and applies one of three named
styles. The styles are named rather than free-form so the formats stay
consistent; callers pick a style, not a format string.

Why changing the format is safe here: nothing parses formatted log output.

* ``operator1.monitoring.stage_events.ProgressHandler`` reads
  ``record.getMessage()`` -- the raw message with ``%``-args applied, before any
  formatter runs -- so it is independent of the format string.
* ``operator1.monitoring.kaggle_runner._parse_log_line`` uses ``re.search()``
  rather than ``re.match()``, so it tolerates any prefix.
* ``operator1.monitoring.run_control`` captures raw stdout to a file and never
  parses it.

``install_traceback_hook`` is optional and separately callable for entry points
that want uncaught exceptions formatted and captured.
"""

from __future__ import annotations

import logging
import sys
from typing import TextIO

# The three formats in use before this module existed, preserved verbatim so
# callers keep their current output rather than being silently restyled.
STYLES: dict[str, dict[str, str | None]] = {
    # Default for the pipeline and the backtest runners.
    "default": {
        "format": "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        "datefmt": "%H:%M:%S",
    },
    # Compact form used by the standalone CLI commands (health_check,
    # score_runs) where the timestamp is noise.
    "compact": {
        "format": "%(levelname)s %(name)s: %(message)s",
        "datefmt": None,
    },
}

DEFAULT_STYLE = "default"


def _level_from_config(default: int = logging.INFO) -> int:
    """Read ``log_level`` from global_config.yml, falling back to *default*.

    A missing or unrecognised value must not break startup, so this never
    raises; it returns the default and lets the caller log normally.
    """
    try:
        from operator1.config_loader import load_config

        raw = load_config("global_config").get("log_level")
    except Exception:
        return default
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    level = logging.getLevelName(str(raw).strip().upper())
    return level if isinstance(level, int) else default


def setup_logging(
    *,
    level: int | str | None = None,
    style: str = DEFAULT_STYLE,
    stream: TextIO | None = None,
    force: bool = False,
) -> logging.Logger:
    """Configure the root logger once and return it.

    Idempotent: calling twice does not duplicate handlers. Pass ``force=True``
    to replace handlers that something else already installed.

    Parameters
    ----------
    level:
        Explicit level. When omitted, ``log_level`` from global_config.yml is
        used (defaulting to INFO).
    style:
        One of :data:`STYLES`. An unknown name falls back to ``"default"``
        rather than raising, because logging must never be the reason a run
        fails.
    stream:
        Destination for the console handler. Defaults to stdout, which keeps
        output visible when a launcher redirects stdout+stderr together.
    force:
        Remove existing handlers first.
    """
    root = logging.getLogger()

    if force:
        # Remove only the handler this module installs. A caller may have added
        # its own handlers (main.py attaches a markdown file handler for the
        # pipeline run log); deleting those would silently stop that output.
        for handler in list(root.handlers):
            if getattr(handler, "_op1_console", False):
                root.removeHandler(handler)
                root._op1_configured = False  # type: ignore[attr-defined]

    # Already configured by an earlier call in this process -> leave it alone.
    if getattr(root, "_op1_configured", False):
        return root

    if isinstance(level, str):
        resolved = logging.getLevelName(level.strip().upper())
        resolved = resolved if isinstance(resolved, int) else logging.INFO
    elif isinstance(level, int):
        resolved = level
    else:
        resolved = _level_from_config()

    spec = STYLES.get(style, STYLES[DEFAULT_STYLE])
    formatter = logging.Formatter(
        str(spec["format"]), datefmt=spec["datefmt"] or None  # type: ignore[arg-type]
    )

    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setLevel(resolved)
    handler.setFormatter(formatter)
    # Tag it so a later force=True can replace this handler without touching
    # handlers owned by the caller.
    handler._op1_console = True  # type: ignore[attr-defined]

    root.setLevel(resolved)
    root.addHandler(handler)
    root._op1_configured = True  # type: ignore[attr-defined]

    return root


def install_traceback_hook() -> None:
    """Log uncaught exceptions through the logging system.

    Kept separate from :func:`setup_logging` so a library import never changes
    interpreter-level behaviour. Entry points call it explicitly.
    """
    previous = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb):  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc_value, exc_tb)
            return
        logging.getLogger("operator1").critical(
            "Uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
        )
        previous(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook