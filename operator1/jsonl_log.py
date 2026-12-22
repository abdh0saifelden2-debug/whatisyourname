"""Append-only JSON lines with one durability rule.

Both the prediction ledger and the model-run log were written to the same
policy independently: a best-effort append, an atomic replace for rewrites, and
the rule that a torn final line costs exactly one record rather than the file.
Two implementations of one durability rule can disagree, so this module is that
rule in one place.

Deliberately *not* shared here:

* ``SCHEMA_VERSION`` — each log's version tracks its own record shape, so a
  ledger change must not force a run-log bump.
* any ``summarise()`` — the two logs summarise different things (per-horizon
  accuracy vs per-model timing), so sharing a name would be a lie.

Everything here is extracted from working code, not rewritten: the bodies come
from ``monitoring/prediction_ledger.py`` and ``model_run_log.py``.
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from operator1.rust_extension import rust_extension

logger = logging.getLogger(__name__)


def utcnow() -> str:
    """Current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def json_safe(value: Any) -> Any:
    """Replace non-finite floats with ``None`` so the output is real JSON.

    ``json.dumps`` writes bare ``NaN``/``Infinity`` by default. Python's
    ``json.load`` and ``jq`` accept those tokens, but they are **not** JSON: a
    browser's ``JSON.parse()`` throws, and so does any strict parser. Both logs
    carry "nan when the sample is too small" values by design, so without this
    the files are silently invalid for every consumer except Python.

    ``None`` is the honest encoding of "not enough data to compute this": it is
    distinguishable from a real ``0`` and survives a round trip through any JSON
    reader.

    Extracted verbatim from ``monitoring/prediction_ledger.py``, which had the
    only correct implementation; ``model_run_log.py`` was writing bare ``NaN``
    because it used ``default=str`` alone. Measured::

        json.dumps({"v": float("nan")}, default=str)  ->  '{"v": NaN}'   (invalid)
        json.dumps(json_safe({"v": float("nan")}))    ->  '{"v": null}'  (valid)
    """
    # R221: the Rust port is primary when the extension is installed; the body
    # below is the fallback and is kept behaviourally identical.
    _rust = rust_extension()
    if _rust is not None:
        return _rust.json_safe(value)

    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def append_jsonl(entry: dict[str, Any], path: Path | str, *, strict: bool = False) -> bool:
    """Append one record. Returns True when it was written.

    A single short line under POSIX ``O_APPEND`` is atomic, so a crash mid-write
    cannot corrupt an earlier record. Never raises: a write failure must not be
    able to abort a run that otherwise succeeded -- the same rule both logs
    already followed.

    ``strict`` decides how non-finite floats are encoded, and the choice belongs
    to the *call site* because the two artifacts have genuinely different
    consumers:

    * ``strict=True``  -- pass through :func:`json_safe`, so ``nan`` becomes
      ``null`` and the file is valid JSON for a strict parser. Required for
      anything a browser reads (the dashboard parses ``prediction_metrics.json``
      with ``JSON.parse``, which rejects a bare ``NaN`` token).
    * ``strict=False`` -- default; ``json.dumps`` writes a bare ``NaN``, which
      only Python's own reader accepts. Correct for Python-only artifacts, where
      ``nan`` must stay distinguishable from ``None``/``0``; the model-run log's
      own test asserts exactly that, and it has no JavaScript consumer.

    Measured::

        json.dumps({"v": float("nan")}, default=str)  ->  '{"v": NaN}'   (Python-only)
        json.dumps(json_safe({"v": float("nan")}))    ->  '{"v": null}'  (strict JSON)
    """
    target = Path(path)
    payload = json_safe(entry) if strict else entry
    line = json.dumps(payload, default=str, ensure_ascii=False)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        return True
    except OSError as exc:
        logger.warning("could not append to %s: %s", target, exc)
        return False


def read_jsonl(path: Path | str) -> list[dict[str, Any]]:
    """Read every record, skipping a torn final line.

    A crash mid-append can leave a partial line. Skipping just that line matters
    because the alternative -- aborting the read -- would lose every record
    before it, and these files are append-only so nothing rewrites them.
    """
    target = Path(path)
    if not target.exists():
        return []

    out: list[dict[str, Any]] = []
    skipped = 0
    try:
        with open(target, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                if isinstance(record, dict):
                    out.append(record)
    except OSError as exc:
        logger.warning("could not read %s: %s", target, exc)
        return out

    if skipped:
        logger.warning("%s: skipped %d unreadable line(s)", target, skipped)
    return out


def atomic_write_jsonl(
    records: Iterable[dict[str, Any]], path: Path | str, *, strict: bool = False
) -> int:
    """Replace a JSONL file atomically, returning the count written.

    Writes to ``<path>.tmp``, flushes, ``fsync``s and only then ``os.replace``s,
    so a power loss leaves either the old file or the new one -- never a
    truncated mixture. The fsync-before-replace ordering is taken from the
    strictest existing caller (the prediction ledger), because the point of
    sharing this is that the ordering stops being a per-module decision.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    tmp = target.with_suffix(target.suffix + ".tmp")
    written = 0
    with open(tmp, "w", encoding="utf-8") as handle:
        for record in records or []:
            payload = json_safe(record) if strict else record
            handle.write(json.dumps(payload, default=str, ensure_ascii=False) + "\n")
            written += 1
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(tmp, target)
    return written
