"""Record what code and environment produced a run.

## Why this module exists

On 2026-12-07 the point-in-time fix had already been implemented and shipped,
then lost when the local tree diverged. It was recovered only by diffing the
**Kaggle archive bundle** against local files -- archaeology, not engineering.

There was no in-repo answer to "what code produced this run?". Verified: nothing
under ``operator1/monitoring/`` recorded ``git`` state, ``sys.argv``, or any
environment at run start.

Qlib's ``MLflowRecorder.start_run()`` solves exactly this, and its comment states
the reason better than I could:

    Mlflow only log the commit id of the current repo. But usually, user will
    have a lot of uncommitted changes. So this tries to automatically to log
    them all.

That is our situation. The tree is dirty almost always, so a commit id alone
would be actively misleading -- it would point at a commit that does not contain
the code that ran.

## Design

* **Append-only JSONL**, matching :mod:`operator1.monitoring.prediction_ledger`
  and :mod:`operator1.model_run_log`. One short line appends atomically under
  POSIX ``O_APPEND``; a truncated tail costs at most one record.
* **Best-effort.** Every field is captured inside its own guard. A missing
  ``git`` binary, a detached HEAD, an unreadable directory -- none may abort a
  run. :func:`capture` never raises.
* **Stdlib only.** This runs at startup, before any data work, so it must not
  drag in pandas or numpy.
* **The diff is hashed, not stored.** A ``git diff`` can be megabytes and can
  contain secret-looking strings from config edits. A sha256 plus a byte count
  answers "is this the same code as that run?" without shipping source or
  growing the ledger without bound. The *file list* is stored, because that is
  what made the bundle-diff recovery possible.

## Secret handling

``env_subset`` uses an **allowlist**, never a denylist. A denylist
(``if "KEY" in name: skip``) fails the moment someone introduces
``GEMINI_API_KEY_V2``; an allowlist fails safe.

``argv`` is redacted because a human can put a key on the command line
(``--api-key xyz``). Two rules are applied: the token after any flag matching
``(?i)(key|token|secret|password|credential)`` is replaced, and any standalone
token that looks like a credential (32+ chars, no spaces, mixed case or digits)
is replaced. The record carries ``argv_redacted`` so a reader can tell.

Tests pin both properties; see ``tests/test_provenance.py``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from operator1.rust_extension import rust_extension

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1

# Where to write when no run directory is known. Prefer the per-run location:
# a run directory is already excluded from the Kaggle dataset, and it keeps the
# ledger naturally bounded by run count.
DEFAULT_PATH = Path("cache") / "run_provenance.jsonl"

# Environment keys worth recording. An allowlist, deliberately -- see module doc.
_ENV_ALLOW = (
    "OP1_RUN_STATE_DIR",
    "OP1_LOG_FILE",
    "OP1_KAGGLE",
    "OP1_UNSAFE_PICKLE",
    "PYTHONHASHSEED",
    "PYTHONPATH",
)

# Flags whose following token must be redacted from argv.
_SECRET_FLAG = re.compile(r"(?i)(key|token|secret|password|credential|passwd)")

_REDACTED = "<redacted>"

# Cap on stored `git status` lines. A dirty tree with a deleted venv can emit
# thousands; the first 200 identify the shape of the change.
_MAX_STATUS_LINES = 200

# Cap on `git diff` bytes we will hash. Beyond this we hash a prefix and say so.
_MAX_DIFF_BYTES = 8 * 1024 * 1024


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


def _run(cmd: list[str], *, timeout: float = 10.0) -> tuple[str, str]:
    """Run *cmd*, returning ``(stdout, error)``. Never raises.

    ``error`` is an empty string on success. A missing binary, a timeout, and a
    non-zero exit all become an error string rather than an exception, so the
    caller can record "git was unavailable" instead of losing the record.
    """
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return "", f"{cmd[0]} not found"
    except subprocess.TimeoutExpired:
        return "", f"{cmd[0]} timed out after {timeout}s"
    except OSError as exc:  # pragma: no cover -- exotic platform failures
        return "", f"{cmd[0]} failed: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        return "", f"{cmd[0]} exited {proc.returncode}: {detail[0] if detail else 'no stderr'}"
    return proc.stdout, ""


def _looks_like_secret(token: str) -> bool:
    """Heuristic for a standalone credential on the command line."""
    # R222: the Rust port is primary when installed; the body below is the
    # fallback and kept behaviourally identical.
    _rust = rust_extension()
    if _rust is not None:
        return _rust.looks_like_secret(token)

    if len(token) < 32 or " " in token:
        return False
    has_upper = any(c.isupper() for c in token)
    has_lower = any(c.islower() for c in token)
    has_digit = any(c.isdigit() for c in token)
    # A path or url of 32+ chars is common and not a credential.
    if token.startswith(("-", "/", ".")) or "://" in token:
        return False
    return (has_upper and has_lower) or has_digit


def _redact_argv(argv: list[str] | None) -> tuple[list[str], bool]:
    """Return ``(safe_argv, was_redacted)``."""
    _rust = rust_extension()
    if _rust is not None:
        out, redacted = _rust.redact_argv(argv)
        return list(out), redacted

    if not argv:
        return [], False
    out: list[str] = []
    redacted = False
    skip_next = False
    for token in argv:
        if skip_next:
            out.append(_REDACTED)
            redacted = True
            skip_next = False
            continue
        if token.startswith("-") and _SECRET_FLAG.search(token):
            # `--api-key=value` carries the value inline.
            if "=" in token:
                flag, _sep, _value = token.partition("=")
                out.append(f"{flag}={_REDACTED}")
                redacted = True
            else:
                out.append(token)
                skip_next = True
            continue
        if _looks_like_secret(token):
            out.append(_REDACTED)
            redacted = True
            continue
        out.append(token)
    return out, redacted


def _env_subset() -> dict[str, str]:
    """Only allowlisted keys. See the module docstring for why."""
    return {k: os.environ[k] for k in _ENV_ALLOW if k in os.environ}


def _git_facts() -> dict[str, Any]:
    """Commit, branch, dirty flag, file list, and a diff fingerprint."""
    facts: dict[str, Any] = {
        "git_commit": None,
        "git_branch": None,
        "git_dirty": None,
        "git_status": [],
        "git_status_truncated": False,
        "git_diff_sha256": None,
        "git_diff_bytes": None,
        "git_diff_truncated": False,
        "git_error": "",
    }

    commit, err = _run(["git", "rev-parse", "HEAD"])
    if err:
        # Not a repo, or no git: record it and stop trying. Everything else
        # would fail the same way.
        facts["git_error"] = err
        return facts
    facts["git_commit"] = commit.strip()

    branch, _ = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    facts["git_branch"] = branch.strip() or None

    status, status_err = _run(["git", "status", "--porcelain"])
    if status_err:
        facts["git_error"] = status_err
    else:
        lines = status.splitlines()
        facts["git_dirty"] = bool(lines)
        facts["git_status"] = lines[:_MAX_STATUS_LINES]
        facts["git_status_truncated"] = len(lines) > _MAX_STATUS_LINES

    # The diff body is fingerprint only -- see module docstring.
    diff, diff_err = _run(["git", "diff", "HEAD"], timeout=20.0)
    if diff_err:
        # `git diff HEAD` fails on a repo with no commits; not fatal.
        facts["git_error"] = facts["git_error"] or diff_err
    else:
        raw = diff.encode("utf-8", errors="replace")
        truncated = len(raw) > _MAX_DIFF_BYTES
        digest_src = raw[:_MAX_DIFF_BYTES] if truncated else raw
        facts["git_diff_sha256"] = hashlib.sha256(digest_src).hexdigest()
        facts["git_diff_bytes"] = len(raw)
        facts["git_diff_truncated"] = truncated

    return facts


def _package_versions() -> dict[str, str]:
    """Versions of our declared dependencies that are actually importable.

    Importing is deliberately avoided -- this runs before the pipeline and must
    not trigger heavy module initialisation. ``importlib.metadata`` reads the
    installed metadata without importing.
    """
    names = (
        "pandas",
        "numpy",
        "scipy",
        "scikit-learn",
        "statsmodels",
        "requests",
        "yfinance",
        "plotly",
        "torch",
    )
    found: dict[str, str] = {}
    try:
        from importlib.metadata import PackageNotFoundError, version
    except Exception:  # pragma: no cover
        return found
    for name in names:
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            # INTENTIONAL: an optional package that is not installed has no version to report; absence
            # is the recorded fact.
            continue
        except Exception:  # pragma: no cover
            # INTENTIONAL: defensive catch-all for the same version lookup.
            continue
    return found


def capture(
    *,
    run_id: str = "",
    argv: list[str] | None = None,
    extra: dict[str, Any] | None = None,
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Record what produced this run. Never raises.

    Parameters
    ----------
    run_id:
        Identifies the run. Usually the run-directory name.
    argv:
        Command line to record. Defaults to ``sys.argv``. Redacted.
    extra:
        Additional JSON-serialisable fields to merge in. Values that are not
        serialisable are replaced with their ``repr`` rather than dropped.
    path:
        Where to append. Defaults to :data:`DEFAULT_PATH`.

    Returns
    -------
    dict
        The record as written (also useful in tests). On any unexpected failure
        the returned record still has ``schema_version`` and a ``capture_error``
        so a caller can see that capture was attempted and why it failed.
    """
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "recorded_at": _utcnow(),
        "run_id": run_id,
    }

    # Each block is guarded independently: one unavailable fact must not cost
    # the others.
    try:
        safe_argv, was_redacted = _redact_argv(argv if argv is not None else sys.argv)
        record["argv"] = safe_argv
        record["argv_redacted"] = was_redacted
    except Exception as exc:  # pragma: no cover
        record["argv_error"] = f"{type(exc).__name__}: {exc}"

    try:
        record["cwd"] = str(Path.cwd())
    except Exception as exc:  # pragma: no cover
        record["cwd_error"] = f"{type(exc).__name__}: {exc}"

    try:
        record.update(_git_facts())
    except Exception as exc:  # pragma: no cover
        record["git_error"] = f"{type(exc).__name__}: {exc}"

    try:
        record["python_version"] = sys.version.split()[0]
        record["platform"] = platform.platform()
    except Exception as exc:  # pragma: no cover
        record["platform_error"] = f"{type(exc).__name__}: {exc}"

    try:
        record["env_subset"] = _env_subset()
    except Exception as exc:  # pragma: no cover
        record["env_error"] = f"{type(exc).__name__}: {exc}"

    try:
        record["package_versions"] = _package_versions()
    except Exception as exc:  # pragma: no cover
        record["package_error"] = f"{type(exc).__name__}: {exc}"

    if extra:
        for key, value in extra.items():
            try:
                json.dumps({key: value})
                record[key] = value
            except (TypeError, ValueError):
                record[key] = repr(value)

    try:
        _write(record, path)
    except Exception as exc:  # pragma: no cover -- disk full, permissions
        record["capture_error"] = f"{type(exc).__name__}: {exc}"
        logger.warning("Provenance capture could not be written: %s", exc)

    return record


def _write(record: dict[str, Any], path: Path | str | None) -> Path:
    """Append *record* as one JSON line. Returns the path written."""
    target = Path(path) if path is not None else DEFAULT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True, default=str)
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return target


def read_records(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Read every record back. Skips unparseable lines rather than failing.

    A truncated tail (process killed mid-write) costs at most one record; the
    rest stay readable.
    """
    target = Path(path) if path is not None else DEFAULT_PATH
    if not target.exists():
        return []
    out: list[dict[str, Any]] = []
    raw = target.read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(raw, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            # A malformed JSONL record is SKIPPED -- real data loss in a record
            # reader, so the line number is named for inspection.
            logger.debug(
                "provenance: skipping malformed JSONL record at line %d: %s",
                lineno,
                exc,
            )
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def render(records: list[dict[str, Any]]) -> str:
    """A compact human-readable table, newest last."""
    if not records:
        return "no provenance records"
    rows = []
    for r in records:
        commit = (r.get("git_commit") or "?")[:8]
        branch = r.get("git_branch") or "?"
        dirty = "dirty" if r.get("git_dirty") else ("clean" if r.get("git_dirty") is False else "?")
        files = len(r.get("git_status") or [])
        rows.append(
            f"{r.get('recorded_at', '?')[:19]}  {r.get('run_id') or '-':<24} "
            f"{commit}  {branch:<28} {dirty:<6} {files} file(s)"
        )
    return "\n".join(rows)
