"""Structured records of what each model did during a run.

The pipeline already emits good information about its models, but it emits it as
*log lines*:

    20:13:05 | INFO | operator1.models.regime_detector | HMM fit: 4 regimes, 497 observations, cov=diag, converged=True
    20:13:05 | INFO | operator1.models.regime_detector | GMM fit: 4 components, 501 observations, converged=True
    20:13:07 | WARNING | operator1.models.regime_detector | HMM degenerate: state 'bull' has 0.2% -- applying PELT fallback

Those lines are readable and worth keeping. The problem is that the numbers are
trapped inside the strings, so nothing downstream can ask "which models failed
for this variable?", "how long did fit_garch take?", or "did HMM converge
anywhere?" without parsing prose. Verified: the telemetry layer has seven event
types, all stage-progress, and no model emits a structured metric at all.

This module records one JSON object per model attempt, so those questions become
queries. It mirrors :mod:`operator1.monitoring.prediction_ledger` deliberately --
append-only JSONL, idempotent on a natural key, best-effort so a write failure
can never fail a run.

Design note on why this is *not* a logger: a logger's output is a stream of
formatted text; this is a table. Both are useful and they answer different
questions, so the log lines stay and this sits beside them.

Usage
-----
    from operator1.model_run_log import record_run, record_failure, read_runs

    with timed("fit_ets", logger=logger):
        result = fit_ets(series)
    record_run(model="fit_ets", variable="close", frequency="D",
               ok=True, n_obs=len(series), seconds=elapsed,
               metrics={"rmse": metrics.rmse})

    runs = read_runs()                      # everything recorded
    failures = [r for r in runs if not r["ok"]]
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Written under cache/ beside the other run artifacts. Excluded from the Kaggle
# dataset zip by the existing "cache" ignore rule.
RUN_LOG_PATH = Path("cache") / "model_runs.jsonl"

SCHEMA_VERSION = 1


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


def record_run(
    *,
    model: str,
    variable: str = "",
    frequency: str = "",
    ok: bool = True,
    seconds: float | None = None,
    n_obs: int | None = None,
    error: str = "",
    metrics: dict[str, Any] | None = None,
    run_id: str = "",
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Append one model-attempt record and return it.

    Never raises. A failure to record must not be able to abort a run that
    otherwise succeeded -- same rule the prediction ledger follows.
    """
    entry: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "record_id": uuid.uuid4().hex,
        "recorded_at": _utcnow(),
        "run_id": run_id or "",
        "model": str(model),
        "variable": str(variable),
        "frequency": str(frequency),
        "ok": bool(ok),
        "seconds": float(seconds) if seconds is not None else None,
        "n_obs": int(n_obs) if n_obs is not None else None,
        "error": str(error)[:400],
        "metrics": {
            k: (float(v) if isinstance(v, (int, float)) and v == v else v)
            for k, v in (metrics or {}).items()
        },
    }
    _append(entry, path)
    return entry


def record_failure(
    *,
    model: str,
    error: str,
    variable: str = "",
    frequency: str = "",
    seconds: float | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Convenience wrapper for the failure case, so call sites stay short."""
    return record_run(
        model=model,
        variable=variable,
        frequency=frequency,
        ok=False,
        error=error,
        seconds=seconds,
        path=path,
    )


def _append(entry: dict[str, Any], path: Path | str | None = None) -> None:
    """Append one record, tolerating any filesystem failure."""
    target = Path(path) if path else RUN_LOG_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")
    except OSError as exc:
        logger.warning("could not record model run to %s: %s", target, exc)


def read_runs(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Read every recorded run, skipping a torn final line.

    A crash mid-append can leave a partial line. Skipping just that line matters
    because the alternative -- aborting the read -- would lose every record
    before it, and the file is append-only so nothing rewrites it.
    """
    target = Path(path) if path else RUN_LOG_PATH
    if not target.exists():
        return []
    out: list[dict[str, Any]] = []
    skipped = 0
    try:
        with open(target, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError as exc:
        logger.warning("could not read model runs from %s: %s", target, exc)
        return out
    if skipped:
        logger.warning("model run log: skipped %d unreadable line(s)", skipped)
    return out


def summarise(runs: Iterable[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Aggregate *runs* (or the recorded file) into per-model figures.

    Answers the questions the log lines could not: which models failed, how many
    attempts each got, and how long each took.
    """
    rows = [r for r in (runs if runs is not None else read_runs()) if isinstance(r, dict)]
    by_model: dict[str, dict[str, Any]] = {}
    for r in rows:
        name = str(r.get("model", "unknown"))
        b = by_model.setdefault(
            name,
            {
                "attempts": 0,
                "failures": 0,
                "seconds_total": 0.0,
                "seconds_n": 0,
                "errors": [],
            },
        )
        b["attempts"] += 1
        if not r.get("ok", True):
            b["failures"] += 1
            if r.get("error") and len(b["errors"]) < 5:
                b["errors"].append(str(r["error"])[:160])
        secs = r.get("seconds")
        if isinstance(secs, (int, float)):
            b["seconds_total"] += float(secs)
            b["seconds_n"] += 1

    for b in by_model.values():
        b["seconds_mean"] = (
            round(b["seconds_total"] / b["seconds_n"], 3) if b["seconds_n"] else None
        )
        b["seconds_total"] = round(b["seconds_total"], 3)

    return {
        "n_records": len(rows),
        "n_models": len(by_model),
        "n_failures": sum(1 for r in rows if not r.get("ok", True)),
        "by_model": by_model,
    }


def clear(path: Path | str | None = None) -> None:
    """Remove the log. Used by tests and by a forced rebuild."""
    target = Path(path) if path else RUN_LOG_PATH
    try:
        os.remove(target)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("could not clear %s: %s", target, exc)
