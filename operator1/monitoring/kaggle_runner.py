"""Push one Operator 1 analysis to Kaggle and monitor it to completion.

The dashboard cannot run the full pipeline on a weak laptop, so "Kaggle
mode" packages the checkout as a private dataset, pushes a small script
kernel that runs ``main.py`` there, and then *stays alive polling Kaggle*
until the kernel finishes.  While it polls it emits ``kaggle_status``
heartbeats (so the dashboard shows the remote run as live) and exactly one
terminal event -- ``run_done`` or ``run_failed``.  The kernel log is fetched
once at completion and printed to this process's stdout (captured in the run
log), so the dashboard's log pane shows the full remote output at the end.

If the local poller dies (dashboard closed, laptop slept) the kernel keeps
running on Kaggle; re-running with ``--resume`` re-attaches to it without
re-pushing.

Usage (normally started by :mod:`operator1.monitoring.run_control`)::

    python -m operator1.monitoring.kaggle_runner --job cache/kaggle/job.json
    python -m operator1.monitoring.kaggle_runner --resume

The job file is written by the dashboard and contains the exact ``main.py``
arguments.  Keeping them in JSON avoids a second copy of the CLI parser and
keeps secrets out of the process title.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import zipfile
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from operator1.monitoring import stage_events as telemetry

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
KAGGLE_DIR = Path("cache") / "kaggle"
DATASET_SLUG = "operator1-src"
DATASET_TITLE = "Operator 1 source"
KERNEL_TIMEOUT_S = 60 * 60 * 8

# How often to ask Kaggle for the kernel status while monitoring a run.  This
# must stay well under the dashboard's 60s heartbeat-warning threshold so a
# live run never looks stale.
_POLL_INTERVAL_S = 10
# Consecutive status-query failures tolerated before giving up.  A brief
# network blip must not abort a multi-hour run.
_MAX_POLL_FAILURES = 12
# Map Kaggle's KernelWorkerStatus to a short human label for the monitor.
_KAGGLE_STATUS_LABEL = {
    "QUEUED": "Queued on Kaggle...",
    "NEW_SCRIPT": "Queued on Kaggle...",
    "RUNNING": "Running on Kaggle...",
    "COMPLETE": "Kernel finished",
    "ERROR": "Kernel errored",
    "CANCEL_REQUESTED": "Cancellation requested",
    "CANCEL_ACKNOWLEDGED": "Cancelled",
}

_COPY_DIRS = ("operator1", "config", "requirements")
# main.py is the entry point: without it the kernel stages nothing and exits
# with code 2 before secrets, install, or main.py. requirements-kaggle.txt is the
# image-aware install set (see that file). Both must travel.
_COPY_FILES = ("main.py", "requirements.txt", "requirements-kaggle.txt", "README.md")
# The dashboard's own keys travel with the private dataset (see
# _write_key_files) so a run never depends on Kaggle's secrets sidecar, which
# is only reachable when a secret is attached to the exact kernel version that
# executes -- something an API push cannot arrange.
SECRETS_FILE = "kaggle.env"
_IGNORE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "cache",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "whatisyourname-main",
    "Pipeline runs",
    "tests",
    "plans",
    "notebooks",
}
_IGNORE_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp"}

# Files that must never leave the laptop. This module is the orchestrator: it
# holds kernels_push / dataset_create_*, which is exactly the capability a remote
# run must not have. Shipping it would put "start a new Kaggle run" code inside
# the code Kaggle executes. Nothing on Kaggle imports it -- the kernel script
# calls main.py or model_probe directly -- so excluding it costs nothing.
_NEVER_SHIP = (
    "operator1/monitoring/kaggle_runner.py",
    # The pytest orchestrator holds the same push capability, so it is excluded
    # from every bundle for the same reason: the code Kaggle executes must not be
    # able to start another Kaggle run.
    "operator1/monitoring/kaggle_tests.py",
    # The push guard calls ``api.kernels_push`` — it is host-side policy only, and
    # nothing the kernel executes imports it. Shipping it would trip the
    # push-capability guard below (as it did the first time this was added).
    "operator1/monitoring/kaggle_push_guard.py",
    # Registry is host-side instrumentation; the kernel never reads it.
    "operator1/monitoring/kaggle_registry.py",
)


def _is_ignored(rel: Path) -> bool:
    """Should this repo-relative path be left out of the bundle?

    Matching must be done on the path *relative to the repo root*, never on the
    absolute path. An absolute path contains the checkout directory's own name;
    when that name happens to appear in ``_IGNORE_DIRS`` every path under the
    repo matches and the bundle ships nothing. Relative paths never contain the
    root, so a *nested* directory with an ignored name is still skipped -- which
    is the actual intent of the entry.
    """
    if rel.as_posix() in _NEVER_SHIP:
        return True
    if any(part in _IGNORE_DIRS for part in rel.parts):
        return True
    return rel.suffix in _IGNORE_SUFFIXES


def _slug(value: str, limit: int = 40) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (out or "run")[:limit].strip("-") or "run"


def _emit_stage(index: int, total: int, label: str) -> None:
    telemetry.emit(
        "substage_start",
        stage="Kaggle",
        index=index,
        total=total,
        label=label,
    )


def _emit_done(index: int, total: int, label: str) -> None:
    telemetry.emit("substage_done", stage="Kaggle", index=index, total=total, label=label)


# Artifacts a finished kernel may publish into the dashboard's cache/.
# Allowlisted on purpose: a blanket copy would let a run overwrite the
# dashboard's own state (dashboard_state.json, run_state/, analysis_history).
_PUBLISH_ALLOW = (
    "company_profile.json",
    "estimation_coverage.json",
    "data_quality_report.json",
    # Scored-prediction metrics. Without these the Accuracy page has nothing to
    # read from a Kaggle run, so the charts would be blank locally even after the
    # remote run scored outcomes.
    # The append-only prediction ledger is the input that scoring reads. Without
    # it a completed run's predictions cannot be scored at all, so the Accuracy
    # page has no source data -- which is exactly what happened on the first
    # end-to-end run: the ledger was written to /kaggle/working/cache and then
    # dropped by this allowlist.
    "prediction_ledger.jsonl",
    "prediction_metrics.json",
    "prediction_metrics.md",
    "prediction_metrics_history.jsonl",
    "report",
)


def _publish_artifacts(artifacts_dir: Path, target: Path = Path("cache")) -> list[str]:
    """Copy a finished kernel's outputs into the dashboard's cache directory.

    The kernel runs ``main.py --output-dir /kaggle/working/cache``, so the
    outputs land in a ``cache/`` subdirectory of the pulled-back artifact tree
    (verified against a real run: ``<artifacts>/cache/company_profile.json``).
    Both the artifact root and that ``cache/`` subdirectory are therefore
    searched -- a root-only check silently publishes nothing, which is how this
    looked like a working feature until a live run was inspected.

    Returns the names copied, for logging and the run record.
    """
    # Newest wins; the kernel's own cache/ comes first because that is where
    # main.py writes, with the artifact root as a fallback for older runs whose
    # output layout differed.
    search_dirs = [artifacts_dir / "cache", artifacts_dir]

    published: list[str] = []
    for name in _PUBLISH_ALLOW:
        src = next((d / name for d in search_dirs if (d / name).exists()), None)
        if src is None:
            continue
        dst = target / name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        published.append(name)

    if published:
        KAGGLE_DIR.mkdir(parents=True, exist_ok=True)
        (KAGGLE_DIR / "last_published.json").write_text(
            json.dumps(
                {
                    "at": datetime.now().astimezone().isoformat(),
                    "from": str(artifacts_dir),
                    "files": published,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return published


def repo_fingerprint() -> str:
    """SHA-256 of the repo source tree (dirs in _COPY_DIRS, files in _COPY_FILES).

    Hashes each file's contents as well as its path, so editing a file changes
    the fingerprint. Ignore-matching is done on the repo-relative path -- see
    :func:`_is_ignored` for why the absolute path cannot be used.
    """
    import hashlib

    digest = hashlib.sha256()
    for d in _COPY_DIRS:
        for p in sorted((REPO_ROOT / d).rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(REPO_ROOT)
            if _is_ignored(rel):
                continue
            digest.update(str(rel).encode())
            digest.update(p.read_bytes())
    for f in _COPY_FILES:
        p = REPO_ROOT / f
        if p.is_file():
            digest.update(f.encode())
            digest.update(p.read_bytes())
    return digest.hexdigest()


# Credentials that must not travel to Kaggle by default: the kernel already
# runs *as* the Kaggle account, so KAGGLE_USERNAME/KAGGLE_KEY are only useful if
# a wrapper downloads a Kaggle-hosted dataset from inside the run. The one place
# that happens is br_cvm_wrapper (Brazil), which pulls a mirror dataset -- and
# only that market is allowed to carry them. Shipping them everywhere would put
# the account's own credentials into a dataset for no benefit.
_SELF_CREDENTIALS = frozenset({"KAGGLE_USERNAME", "KAGGLE_KEY"})

# Markets whose wrapper legitimately needs Kaggle credentials at run time.
_MARKETS_NEEDING_SELF_CREDENTIALS = frozenset({"br_cvm"})


def _write_key_files(dataset_dir: Path, market: str = "") -> list[str]:
    """Write ``kaggle.env`` into *dataset_dir* with the keys the run needs.

    KAGGLE_USERNAME / KAGGLE_KEY are withheld unless *market* actually uses a
    Kaggle-hosted dataset (see ``_MARKETS_NEEDING_SELF_CREDENTIALS``).
    """
    from operator1.secrets_loader import load_secrets

    allow_self = market.strip().lower() in _MARKETS_NEEDING_SELF_CREDENTIALS
    keys = load_secrets()
    lines = []
    names = []
    withheld = []
    for name, value in keys.items():
        if not value:
            continue
        if name in _SELF_CREDENTIALS and not allow_self:
            withheld.append(name)
            continue
        lines.append(f"{name}={value}")
        names.append(name)
    if names:
        (dataset_dir / SECRETS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if withheld:
        # This module reports through stdout (see _poll_kernel), not a logger.
        print(
            "Not shipping "
            + ", ".join(sorted(withheld))
            + f" to Kaggle: the kernel already runs as that account and market "
            f"{market or '(none)'!r} does not download a Kaggle dataset",
            flush=True,
        )
    return names


def required_secret_names(market: str, main_args: list[str]) -> list[str]:
    """Return the secret names *main.py* will need for *market* and *args*."""
    from operator1.secrets_loader import _LLM_KEYS, _MARKET_KEYS

    provider = ""
    for i, arg in enumerate(main_args):
        if arg == "--llm-provider" and i + 1 < len(main_args):
            provider = main_args[i + 1]
            break

    # Get market-specific keys
    keys = list(_MARKET_KEYS.get(market, []))

    # Handle LLM keys
    llm_key = None
    if "any_llm" in keys:
        keys.remove("any_llm")
        if provider:
            # Specific provider requested - only that key
            provider_key_map = {
                "gemini": "GEMINI_API_KEY",
                "claude": "ANTHROPIC_API_KEY",
                "openrouter": "OPENROUTER_API_KEY",
            }
            if provider.lower() in provider_key_map:
                llm_key = provider_key_map[provider.lower()]
            else:
                # Unknown provider - include all LLM keys as fallback
                keys.extend(_LLM_KEYS)
        else:
            # No provider specified - need at least one, include all
            keys.extend(_LLM_KEYS)

    # Prepend LLM key if specific provider was requested
    if llm_key:
        keys.insert(0, llm_key)

    # Deduplicate while preserving order
    seen = set()
    result = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            result.append(k)
    return result


def kernel_fingerprint(
    main_args: list[str], secret_names: list[str], *, probe_mode: bool = False
) -> str:
    """Hash of the kernel script + required secrets + args.

    Stored in last_push.json so a kernel is only re-pushed when one of these
    changes.  Secret *value* edits never appear here (only names), and the
    dataset is keyed separately by repo_fingerprint, so a secret change never
    re-uploads the dataset.
    """
    import hashlib

    script = _kernel_script(main_args, secret_names, probe_mode=probe_mode)
    digest = hashlib.sha256()
    digest.update(script.encode("utf-8"))
    digest.update(b"\0")
    digest.update(json.dumps(sorted(secret_names)).encode("utf-8"))
    digest.update(b"\0")
    digest.update(json.dumps(main_args).encode("utf-8"))
    digest.update(b"\0")
    digest.update(b"probe" if probe_mode else b"pipeline")
    return digest.hexdigest()


def _kernel_script(
    main_args: list[str],
    secret_names: list[str] | None = None,
    *,
    probe_mode: bool = False,
) -> str:
    args_json = json.dumps(main_args)
    secrets_json = json.dumps(sorted(secret_names or []))
    script = '''"""Kaggle kernel generated by Operator 1's dashboard."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import zipfile

# Secrets are attached in the Kaggle UI (the API cannot set them) and injected
# as environment variables.  Multi-key is supported: a base name may be
# provided as NAME, as numbered NAME_1..NAME_9, or as a comma-separated list in
# a single secret -- load_secrets() merges all of these.
REQUIRED_SECRETS = SECRETS_JSON_PLACEHOLDER

# Kaggle mounts datasets somewhere under /kaggle/input.  The exact directory
# name is not guaranteed to equal the dataset slug, so search the whole tree
# for the source instead of assuming one path.
INPUT_ROOT = pathlib.Path("/kaggle/input")
WORK = pathlib.Path("/kaggle/working/operator1")
LOG_FILE = "/kaggle/working/operator1/kernel_run.log"


def _check_secrets() -> int:
    # Keys ship inside the private dataset as ``kaggle.env`` rather than via
    # Kaggle's secrets sidecar: the sidecar is only reachable when a secret is
    # attached to the exact kernel version that runs, which an API push cannot
    # arrange.  A file in the dataset survives every push and needs no UI step.
    loaded = {}
    for _p in sorted(INPUT_ROOT.rglob("kaggle.env")):
        try:
            for _line in _p.read_text(encoding="utf-8").splitlines():
                _line = _line.strip()
                if not _line or _line.startswith("#") or "=" not in _line:
                    continue
                _k, _, _v = _line.partition("=")
                _k = _k.strip()
                _v = _v.strip().strip('"').strip("'")
                if _k and _v and _k not in loaded:
                    loaded[_k] = _v
        except Exception as _e:
            print(f"could not read {_p}: {type(_e).__name__}: {_e}", flush=True)
    if loaded:
        os.environ.update(loaded)
        print("Loaded keys from dataset: " + ", ".join(sorted(loaded)), flush=True)
    else:
        print("No kaggle.env found under /kaggle/input", flush=True)
    missing = [n for n in REQUIRED_SECRETS if not (os.environ.get(n) or "").strip()]
    if missing:
        for name in missing:
            print(
                f"MISSING SECRET: {name}  (expected in the dataset's "
                f"kaggle.env; multi-key: {name}_1..9 or comma-separated)",
                flush=True,
            )
        return 3
    print("Secrets present: " + ", ".join(REQUIRED_SECRETS), flush=True)
    return 0


def _find_source_dir():
    # 1) Any directory that directly contains main.py.
    for main_py in INPUT_ROOT.rglob("main.py"):
        return main_py.parent
    # 2) Any zip that unpacks to a tree containing main.py.
    for zip_path in INPUT_ROOT.rglob("*.zip"):
        try:
            with zipfile.ZipFile(zip_path) as archive:
                if any(n.endswith("main.py") for n in archive.namelist()):
                    return zip_path
        except Exception:
            continue
    return None


def _stage_source() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    found = _find_source_dir()
    if found is None:
        print("Source not found under /kaggle/input. Mounted tree:", flush=True)
        for p in sorted(INPUT_ROOT.rglob("*")):
            print("  ", p, flush=True)
        return 2
    # At this point the source directory exists and we know kaggle.env is there
    # (the runner waited for it host-side).  The copytree below is destructive,
    # so we only proceed after confirming the mount is stable.
    if found.is_dir():
        for item in found.iterdir():
            dest = WORK / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)
    else:
        with zipfile.ZipFile(found) as archive:
            archive.extractall(WORK)
    return 0


def main() -> int:
    rc = _stage_source()
    if rc != 0:
        return rc
    os.chdir(WORK)

    rc = _check_secrets()
    if rc != 0:
        return rc

    # Install only what the image does not already provide. requirements-kaggle.txt
    # is unpinned on purpose: the image (Python 3.13, Colab base) owns numpy,
    # pandas, scipy, sklearn and torch, and reinstalling the laptop's 3.12 pins
    # over them is the classic ABI break. See that file's header for the sources.
    print("Installing Operator 1 extras (image already provides numpy/pandas/torch)", flush=True)
    req_kaggle = pathlib.Path("requirements-kaggle.txt")
    if req_kaggle.exists():
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q",
             "--timeout", "300", "--retries", "3", "--no-input", "-r", str(req_kaggle)],
            check=False,
        )
    else:
        # Fallback for an older bundle that predates requirements-kaggle.txt.
        # The staged files carry laptop pins, so this may fight the image; it is
        # a compatibility path, not the intended one.
        for _stage in ("requirements/stage1-core.txt", "requirements/stage2-ml.txt",
                       "requirements/stage4-wrappers.txt"):
            if pathlib.Path(_stage).exists():
                subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q",
                     "--timeout", "300", "--retries", "3", "-r", _stage],
                    check=False,
                )

    # Verify the install instead of assuming it worked. A missing *optional* is
    # fine and degrades one feature; a missing core package means the run cannot
    # do anything, and failing loudly here turns a silent 40-minute no-op into an
    # exit code the local poller can report.
    import importlib.util as _ilu
    _CORE = ["numpy", "pandas", "scipy", "sklearn"]
    _missing = [m for m in _CORE if _ilu.find_spec(m) is None]
    if _missing:
        print("FATAL: core packages missing after install: " + ", ".join(_missing), flush=True)
        return 4
    print("Core imports OK: " + ", ".join(_CORE), flush=True)

    # Two things can run here. Normally main.py, the pipeline. With PROBE_MODE
    # set, model_probe instead -- which exercises every registered model
    # individually. That is the point of Kaggle for this repo: fit_lstm and
    # fit_transformer need torch, and Sobol/GA are too slow locally, so the
    # registry can only be completed on hardware that has the dependencies.
    if PROBE_MODE_PLACEHOLDER:
        command = [
            sys.executable, "-m", "operator1.model_probe",
            "--out", "/kaggle/working/cache/model_probe_report.json",
        ]
    else:
        command = [
            sys.executable, "main.py",
            *ARGS_JSON_PLACEHOLDER,
            "--output-dir", "/kaggle/working/cache",
        ]
    print("RUN:", " ".join(command), flush=True)

    # Stream output line-by-line to both stdout (Kaggle UI) and shared log file
    pathlib.Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(LOG_FILE).touch()
    with open(LOG_FILE, "a", buffering=1) as lf:
        proc = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        for line in proc.stdout:
            print(line, end="", flush=True)
            lf.write(line)
        proc.wait()
        returncode = proc.returncode

    print(f"main.py exited with {returncode}", flush=True)
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())
'''
    # Replace placeholders
    script = script.replace("SECRETS_JSON_PLACEHOLDER", secrets_json)
    script = script.replace("ARGS_JSON_PLACEHOLDER", args_json)
    script = script.replace("PROBE_MODE_PLACEHOLDER", "True" if probe_mode else "False")
    return script


def _write_dataset_metadata(folder: Path, username: str) -> None:
    metadata = {
        "title": DATASET_TITLE,
        "id": f"{username}/{DATASET_SLUG}",
        "licenses": [{"name": "CC0-1.0"}],
        "description": (
            "Private source snapshot for the Operator 1 dashboard. "
            "Contains source code and credentials for a single run."
        ),
    }
    (folder / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def build_repo_zip(dest: Path) -> None:
    """Create a zip of the repo source tree for the private dataset.

    Raises ``RuntimeError`` if the result has no ``main.py``. A bundle without
    the entry point cannot run, and the failure is otherwise silent: the kernel
    finds no source, exits with code 2, and the only visible symptom is a run
    that produces no artifacts.
    """
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for d in _COPY_DIRS:
            base = REPO_ROOT / d
            for p in base.rglob("*"):
                if not p.is_file():
                    continue
                arc = p.relative_to(REPO_ROOT)
                if not _is_ignored(arc):
                    z.write(p, arc)
        for f in _COPY_FILES:
            p = REPO_ROOT / f
            if p.is_file():
                z.write(p, f)

        members = z.namelist()
        if not any(n == "main.py" or n.endswith("/main.py") for n in members):
            raise RuntimeError(
                "Refusing to upload a source dataset with no main.py. "
                f"{len(members)} file(s) resolved from "
                f"_COPY_DIRS={_COPY_DIRS} _COPY_FILES={_COPY_FILES}. "
                "The kernel would stage nothing and exit 2."
            )

        # Hard guard: the uploaded code must not be able to start another Kaggle
        # run. Checked by scanning what was actually written, so re-adding a
        # push-capable file (or a second orchestrator) fails here instead of
        # silently shipping the capability to the remote box.
        _PUSH_APIS = ("kernels_push", "dataset_create_new", "dataset_create_version")
        offenders = []
        for name in members:
            if not name.endswith(".py"):
                continue
            body = z.read(name).decode("utf-8", "replace")
            hits = [api for api in _PUSH_APIS if api in body]
            if hits:
                offenders.append(f"{name} ({', '.join(hits)})")
        if offenders:
            raise RuntimeError(
                "Refusing to upload code that can start a new Kaggle run: "
                + "; ".join(offenders)
                + ". Add it to _NEVER_SHIP -- the remote run must not be able to "
                "push kernels or create datasets."
            )


def _write_kernel_metadata(
    folder: Path,
    username: str,
    kernel_slug: str,
    main_args: list[str],
    secret_names: list[str] | None = None,
    *,
    probe_mode: bool = False,
) -> None:
    metadata = {
        "id": f"{username}/{kernel_slug}",
        "title": kernel_slug.replace("-", " "),
        "code_file": "run.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": False,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": [f"{username}/{DATASET_SLUG}"],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (folder / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (folder / "run.py").write_text(
        _kernel_script(main_args, secret_names, probe_mode=probe_mode), encoding="utf-8"
    )


def _credentials() -> tuple[str, str]:
    username = (os.environ.get("KAGGLE_USERNAME") or "").strip()
    key = (os.environ.get("KAGGLE_KEY") or "").strip()
    if username and key:
        return username, key

    config = Path.home() / ".kaggle" / "kaggle.json"
    if config.exists():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not read {config}: {exc}") from exc
        username = str(data.get("username") or "").strip()
        key = str(data.get("key") or "").strip()
        if username and key:
            return username, key
    raise RuntimeError(
        "Kaggle credentials are missing. Save KAGGLE_USERNAME and KAGGLE_KEY "
        "on the Settings page (or create ~/.kaggle/kaggle.json)."
    )


def _dataset_exists(api: Any, ref: str) -> bool:
    try:
        api.dataset_status(ref)
        return True
    except Exception:
        return False


# How long to wait for a freshly uploaded dataset to finish processing before
# queueing a kernel that mounts it.  Kaggle's processing is usually seconds but
# can lag; a kernel pushed too early sees an empty /kaggle/input.
_DATASET_READY_TIMEOUT_S = 300


def _wait_dataset_ready(api: Any, ref: str) -> bool:
    """Block until the dataset reports status ``ready`` (or timeout)."""
    deadline = time.time() + _DATASET_READY_TIMEOUT_S
    while time.time() < deadline:
        try:
            status = str(api.dataset_status(ref)).lower()
        except Exception:
            status = ""
        if "ready" in status:
            return True
        time.sleep(5)
    return False


def _dataset_has_key_file(api: Any, ref: str, *, timeout_s: int = _DATASET_READY_TIMEOUT_S) -> bool:
    """True once the uploaded ``kaggle.env`` is actually listed on *ref*.

    ``dataset_status`` only ever returns the string ``"ready"`` -- it carries no
    version id -- so "the version I just uploaded is live" is not observable
    through it.  Listing files is the one signal that proves the new content
    landed: a kernel pushed against a stale mount finds no ``kaggle.env`` and
    exits, wasting a full round trip.  Listing also 404s while Kaggle indexes a
    fresh dataset, so a raising call is treated as "not yet" rather than fatal.
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            files = api.dataset_list_files(ref).files or []
        except Exception:
            files = []
        if any(f.name in (SECRETS_FILE, f"*/{SECRETS_FILE}") for f in files):
            return True
        time.sleep(5)
    return False


def _kernel_status(api: Any, kernel_ref: str) -> str:
    """Return the kernel's status as an upper-case string (e.g. ``RUNNING``)."""
    status = api.kernels_status(kernel_ref).status
    # The SDK returns a str-enum; ``str(...)`` may yield "KernelWorkerStatus.X"
    # so normalise to the bare name.
    name = getattr(status, "name", None) or str(status)
    return name.rsplit(".", 1)[-1].upper()


def _flush_kernel_log(api: Any, kernel_ref: str) -> None:
    """Print the kernel's log once (used at completion).  Best effort."""
    try:
        log = api.kernels_logs(kernel_ref)
    except Exception:
        return
    if not log:
        return
    print("----- Kaggle kernel log -----", flush=True)
    print(log, flush=True)
    print("----- end kernel log -----", flush=True)


def _stream_kernel_logs_sse(
    api: Any, kernel_ref: str, version: str | None = None
) -> Iterator[dict]:
    """Stream kernel logs via Kaggle's SSE endpoint.

    This uses the live log streaming endpoint:
    ``GET /api/v1/kernels/logs/stream/{owner}/{slug}?versionLabel=...``
    which pushes log lines as Server-Sent Events in real-time.
    Falls back to the standard ``kernels_logs`` endpoint if streaming
    is unavailable (e.g., kernel not running, network error).

    Args:
        api: Authenticated KaggleApi instance.
        kernel_ref: Kernel reference in format "owner/kernel-slug" or "owner/kernel-slug/version".
        version: Optional explicit version label. If omitted, extracted from kernel_ref.

    Yields:
        Dict with event data, compatible with the existing polling output.
        Each dict contains at least a "data" key with the log line.
    """
    from kaggle.api.kaggle_api_extended import KaggleApi

    # Parse kernel reference
    owner_slug, kernel_slug, version_label = api.parse_kernel_string(kernel_ref)
    if version is not None:
        version_label = version

    # Build SSE endpoint URL
    # This mirrors the internal logic in KaggleApi.kernels_logs_stream
    with api.build_kaggle_client() as kaggle:
        http = kaggle._http_client
        http._init_session()
        base = (
            http._endpoint
            if http._env == KaggleApi.kaggle_client.KaggleEnv.PROD
            else f"{http._endpoint}/api"
        )
        url = f"{base}/v1/kernels/logs/stream/{owner_slug}/{kernel_slug}"
        headers = dict(http._session.headers)
        headers["Accept"] = "text/event-stream, */*"
        headers.pop("Content-Type", None)

        params = {"versionLabel": version_label} if version_label else None

        try:
            response = http._session.get(
                url,
                stream=True,
                headers=headers,
                auth=http._session.auth,
                params=params,
                timeout=(10, 300),  # connect=10s, read=300s (long poll)
            )
            response.raise_for_status()
        except Exception:
            # Streaming unavailable; caller should fall back to polling
            return

        content_type = (response.headers.get("Content-Type") or "").lower()

        if content_type.startswith("text/event-stream"):
            # Live SSE stream - parse events
            for raw_line in response.iter_lines(decode_unicode=True):
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                payload = raw_line[len("data:") :].lstrip()
                # Sentinel marks end of stream
                if payload == "END_OF_LOG":
                    break
                try:
                    import json

                    event = json.loads(payload)
                except json.JSONDecodeError:
                    event = {"data": payload}
                yield event
        else:
            # Completed session - fallback returns JSON array of events
            try:
                import json

                body = response.text
                payload = json.loads(body)
                events = payload if isinstance(payload, list) else [payload]
                for event in events:
                    if isinstance(event, dict):
                        yield event
            except (json.JSONDecodeError, ValueError):
                # Fallback to line-by-line
                for line in response.text.splitlines():
                    if line:
                        yield {"data": line}


# Regex patterns that match main.py's log format (same as ProgressHandler)
_SUBSTAGE_START = re.compile(r"\[(\d+)/(\d+)\]\s+Running sub-stage\s+([\w.]+)")
_SUBSTAGE_DONE = re.compile(r"Sub-stage\s+([\w.]+)\s+completed in\s+([\d.]+)s")
_STEP_START = re.compile(r"Step\s+(\d+[a-z]?):\s*(.+)")


def _parse_log_line(line: str) -> tuple[str, dict] | None:
    """Parse a log line and return (event_type, fields) or None if no match."""
    # Check sub-stage start: [i/total] Running sub-stage X.Y.Z
    m = _SUBSTAGE_START.search(line)
    if m:
        return (
            "substage_start",
            {
                "stage": m.group(3),
                "index": int(m.group(1)),
                "total": int(m.group(2)),
                "message": line.strip(),
            },
        )

    # Check sub-stage done: Sub-stage X.Y.Z completed in N.Ns
    m = _SUBSTAGE_DONE.search(line)
    if m:
        return (
            "substage_done",
            {
                "stage": m.group(1),
                "elapsed": float(m.group(2)),
                "message": line.strip(),
            },
        )

    # Check step start: Step N: label
    m = _STEP_START.search(line)
    if m:
        return (
            "step_start",
            {
                "step": m.group(1),
                "label": m.group(2),
                "message": line.strip(),
            },
        )

    return None


def _poll_kernel(api: Any, kernel_ref: str, *, emit_done: bool) -> int:
    """Monitor *kernel_ref* until it reaches a terminal state.

    Streams log lines in real-time using Kaggle's SSE endpoint when available,
    falling back to polling the log file. Status polling continues for
    terminal state detection.

    Returns a process exit code (0 on success, 1 on failure).
    """
    LOCAL_LOG_DIR = Path("cache") / "kaggle" / kernel_ref.replace("/", "_") / "logs"
    LOCAL_LOG_DIR.mkdir(parents=True, exist_ok=True)
    LOCAL_LOG_FILE = LOCAL_LOG_DIR / "kernel_run.log"

    # SSE streaming state
    sse_stream = None
    sse_exhausted = False

    # Polling fallback state
    last_log_offset = 0
    last_status_check = 0
    last_log_check = 0
    STATUS_INTERVAL = 10  # seconds
    LOG_INTERVAL = 2  # seconds

    if emit_done:
        telemetry.emit("kaggle_status", stage="Kaggle", label="Queued on Kaggle...")

    deadline = time.time() + KERNEL_TIMEOUT_S
    failures = 0
    kernel_finished = False
    final_status = None

    while True:
        now = time.time()
        if now > deadline:
            telemetry.emit(
                "run_failed",
                message=f"Kaggle kernel did not finish within {KERNEL_TIMEOUT_S // 3600}h",
            )
            return 1

        # ── SLOW LOOP: Kernel status (10s) ──────────────────────
        if now - last_status_check >= STATUS_INTERVAL:
            last_status_check = now
            try:
                status = _kernel_status(api, kernel_ref)
                failures = 0
            except Exception as exc:  # transient API/network error
                failures += 1
                if failures >= _MAX_POLL_FAILURES:
                    telemetry.emit(
                        "run_failed",
                        message=f"Lost contact with Kaggle: {type(exc).__name__}: {exc}",
                    )
                    return 1
                time.sleep(_POLL_INTERVAL_S)
                continue

            if status == "COMPLETE":
                kernel_finished = True
                final_status = "COMPLETE"
            elif status in ("ERROR", "CANCEL_ACKNOWLEDGED", "CANCEL_REQUESTED"):
                kernel_finished = True
                final_status = status

        # ── FAST LOOP: Log streaming via SSE (preferred) ─────────
        # Try to establish SSE stream if not already done
        if sse_stream is None and not sse_exhausted:
            try:
                sse_stream = _stream_kernel_logs_sse(api, kernel_ref)
            except Exception:
                sse_stream = None
                sse_exhausted = True  # Fall back to polling

        # Consume SSE events if stream is active
        if sse_stream is not None:
            try:
                for event in sse_stream:
                    data = event.get("data")
                    if data is None:
                        continue
                    # Emit to dashboard log follower
                    telemetry.emit("kaggle_log_line", message=data)
                    # Parse for progress events
                    parsed = _parse_log_line(data)
                    if parsed:
                        event_type, fields = parsed
                        telemetry.emit(event_type, **fields)
                # Stream exhausted (kernel finished)
                sse_stream = None
                sse_exhausted = True
            except StopIteration:
                # Normal end of stream
                sse_stream = None
                sse_exhausted = True
            except Exception:
                # SSE error - fall back to polling
                sse_stream = None
                sse_exhausted = True

        # ── FALLBACK: Polling log file (2s) ──────────────────────
        if (sse_exhausted or sse_stream is None) and now - last_log_check >= LOG_INTERVAL:
            last_log_check = now
            # Fetch the entire log file from kernel output. It may not exist yet
            # (the kernel has not written a line), which is expected and retried.
            with contextlib.suppress(Exception):
                api.kernels_output(
                    kernel_ref,
                    path=str(LOCAL_LOG_DIR),
                    file_pattern="kernel_run.log",
                    force=True,
                    quiet=True,
                )

            # Read new lines from local copy
            if LOCAL_LOG_FILE.exists():
                try:
                    with open(LOCAL_LOG_FILE, encoding="utf-8") as f:
                        f.seek(last_log_offset)
                        new_lines = f.readlines()
                        last_log_offset = f.tell()

                    for line in new_lines:
                        line = line.rstrip("\n")
                        # Push to dashboard log follower via telemetry
                        telemetry.emit("kaggle_log_line", message=line)

                        # Parse for progress events (same as ProgressHandler)
                        parsed = _parse_log_line(line)
                        if parsed:
                            event_type, fields = parsed
                            telemetry.emit(event_type, **fields)
                except Exception as exc:
                    # Best-effort log forwarding: the dashboard loses these lines,
                    # which is invisible without naming the failure.
                    logger.debug("kaggle_runner: log tail read/parse failed: %s", exc)

        # ── TERMINAL CHECK ──────────────────────────────────────
        if kernel_finished:
            _flush_kernel_log(api, kernel_ref)

            # Pull final artifacts.
            artifacts_dir = Path("cache") / "kaggle" / kernel_ref.replace("/", "_")
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            try:
                # No file_pattern: it is a REGEX, and "*" is not a valid one
                # ("nothing to repeat"). Passing it made every pull raise
                # ValueError, which the handler below swallowed -- so the
                # artifacts never arrived and the failure was invisible. Omitting
                # the argument downloads everything, which is what is wanted.
                api.kernels_output(
                    kernel_ref,
                    path=str(artifacts_dir),
                    force=True,
                    quiet=True,
                )
            except Exception as exc:
                print(f"Warning: artifact pull failed: {exc}", flush=True)

            # Hand the finished run's outputs to the dashboard. Without this the
            # artifacts sit under cache/kaggle/... while the Report tab reads
            # cache/, so a Kaggle run looks like it produced nothing. Best-effort:
            # a publish failure must not turn a completed kernel into a failed run.
            with contextlib.suppress(Exception):
                published = _publish_artifacts(artifacts_dir)
                if published:
                    telemetry.emit(
                        "kaggle_status",
                        stage="Kaggle",
                        label="Published to cache/: " + ", ".join(published),
                    )

            if final_status == "COMPLETE":
                telemetry.emit(
                    "run_done",
                    message=f"Kaggle kernel completed; artifacts at {artifacts_dir}",
                    artifacts_path=str(artifacts_dir),
                )
                return 0
            else:
                failure = ""
                with contextlib.suppress(Exception):
                    failure = getattr(api.kernels_status(kernel_ref), "failure_message", "") or ""
                telemetry.emit(
                    "run_failed",
                    message=f"Kaggle kernel {final_status.lower()}: {failure}".strip(": "),
                )
                return 1

        time.sleep(_POLL_INTERVAL_S)


def push_job(job_path: Path) -> dict[str, Any]:
    """Build and push the dataset/kernel described by *job_path*."""
    job = json.loads(job_path.read_text(encoding="utf-8"))
    main_args = [str(a) for a in job.get("main_args", [])]
    market = str(job.get("market", ""))
    company = str(job.get("company", ""))
    # "probe" runs the model registry instead of the pipeline.
    probe_mode = str(job.get("mode", "")).strip().lower() == "probe"

    username, key = _credentials()
    os.environ["KAGGLE_USERNAME"] = username
    os.environ["KAGGLE_KEY"] = key

    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        return {"ok": False, "reason": f"kaggle package missing: {exc}"}

    api = KaggleApi()
    api.authenticate()

    dataset_ref = f"{username}/{DATASET_SLUG}"
    # A stable slug per (market, company) so a rerun updates the same kernel
    # instead of minting a new one each time. Previously this was the literal
    # "operator1-ca-sedar-aapl" for every job, so running any other market or
    # company pushed under AAPL's name while the job's own `company` was
    # ignored. For ca_sedar/AAPL the result is byte-identical to that literal.
    # An explicit job["kernel_slug"] overrides it.
    kernel_slug = (
        str(job.get("kernel_slug") or "").strip() or f"operator1-{_slug(market)}-{_slug(company)}"
    )
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    workdir = Path(tempfile.mkdtemp(prefix="op1-kaggle-"))
    try:
        dataset_dir = workdir / "dataset"
        kernel_dir = workdir / "kernel"
        dataset_dir.mkdir()
        kernel_dir.mkdir()

        _emit_stage(1, 4, "Packaging repository")
        build_repo_zip(dataset_dir / "operator1-src.zip")
        _write_dataset_metadata(dataset_dir, username)
        # A probe exercises models on synthetic inputs; it touches no market and
        # no API key. Shipping any secret there is pure exposure with no use.
        shipped_keys = [] if probe_mode else _write_key_files(dataset_dir, market)
        fingerprint = repo_fingerprint()
        secret_names = (
            # A model probe exercises the models, not the data sources, so it
            # needs no API keys. Requiring them made the first probe attempt fail
            # with "MISSING SECRET: ANTHROPIC_API_KEY" before running a single
            # model -- the secret gate exists for the pipeline, not for this.
            [] if probe_mode else required_secret_names(market, main_args)
        )
        kfp = kernel_fingerprint(main_args, secret_names, probe_mode=probe_mode)

        # Reuse the existing dataset when the packaged source is unchanged.
        # Re-uploading an identical repo every run wastes minutes and burns
        # Kaggle's dataset-version limit, so we only (re)create it when the
        # fingerprint differs from the last successful push (or it's missing).
        previous = {}
        last_push_path = KAGGLE_DIR / "last_push.json"
        if last_push_path.exists():
            try:
                previous = json.loads(last_push_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                previous = {}
        dataset_exists = _dataset_exists(api, dataset_ref)
        reuse = (
            dataset_exists
            and previous.get("fingerprint") == fingerprint
            # Keys are not part of the repo fingerprint, so a changed key set
            # must still force a re-upload or the kernel reads stale values.
            and previous.get("shipped_keys") == shipped_keys
        )

        if reuse:
            _emit_stage(2, 4, "Reusing dataset (source unchanged)")
        else:
            _emit_stage(2, 4, "Uploading private dataset")
            if dataset_exists:
                response = api.dataset_create_version(
                    str(dataset_dir),
                    version_notes=f"Dashboard snapshot {stamp}",
                    dir_mode="skip",
                    quiet=True,
                )
            else:
                response = api.dataset_create_new(
                    str(dataset_dir),
                    public=False,
                    dir_mode="skip",
                    quiet=True,
                )
            error = getattr(response, "error", None)
            if error:
                raise RuntimeError(f"Kaggle dataset upload failed: {error}")

        # A kernel pushed before Kaggle finishes processing the dataset mounts
        # an empty /kaggle/input and fails ("no main.py, no zip").  Wait until
        # the dataset reports ready before queueing the kernel.
        _emit_stage(2, 4, "Waiting for dataset to be ready")
        if not _wait_dataset_ready(api, dataset_ref):
            raise RuntimeError(f"Dataset {dataset_ref} did not become ready in time")

        # When we actually uploaded and shipped keys, also verify the key file
        # is visible on the dataset.  A stale mount wastes a full round trip,
        # so this gates the kernel push until the new version is actually live.
        if shipped_keys and not _dataset_has_key_file(api, dataset_ref):
            raise RuntimeError(f"{SECRETS_FILE} not visible on {dataset_ref} within timeout")

        _emit_stage(3, 4, "Pushing kernel")
        _write_kernel_metadata(
            kernel_dir, username, kernel_slug, main_args, secret_names, probe_mode=probe_mode
        )
        api.kernels_push(str(kernel_dir), timeout=str(KERNEL_TIMEOUT_S))

        kernel_url = f"https://www.kaggle.com/code/{username}/{kernel_slug}"
        result = {
            "ok": True,
            "dataset": dataset_ref,
            "kernel": f"{username}/{kernel_slug}",
            "kernel_url": kernel_url,
            "pushed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "main_args": main_args,
            "fingerprint": fingerprint,
            "kernel_fingerprint": kfp,
            "required_secrets": secret_names,
            "shipped_keys": shipped_keys,
        }
        KAGGLE_DIR.mkdir(parents=True, exist_ok=True)
        (KAGGLE_DIR / "last_push.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        # Do NOT emit run_done here: the kernel is only *queued*.  Hand off to
        # the poller, which keeps the run "running" in telemetry and emits the
        # single terminal event once Kaggle actually finishes the kernel.
        _emit_stage(4, 4, "Kernel queued on Kaggle")
        if shipped_keys:
            telemetry.emit(
                "kaggle_status",
                stage="Kaggle",
                label="Keys shipped with dataset: " + ", ".join(shipped_keys),
            )
        result["_poll_rc"] = _poll_kernel(api, result["kernel"], emit_done=True)
        return result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _resume(last_push: Path) -> int:
    """Re-attach to a previously pushed kernel and keep monitoring it.

    Used when the local poller died (dashboard closed, laptop slept) but the
    kernel is still running on Kaggle.  Reads the kernel ref from
    ``last_push.json`` and polls without re-pushing.
    """
    try:
        data = json.loads(last_push.read_text(encoding="utf-8"))
        kernel_ref = str(data.get("kernel") or "").strip()
    except (OSError, json.JSONDecodeError) as exc:
        telemetry.emit("run_failed", message=f"Cannot resume: {exc}")
        return 1
    if not kernel_ref:
        telemetry.emit("run_failed", message="Cannot resume: no kernel in last_push.json")
        return 1

    username, key = _credentials()
    os.environ["KAGGLE_USERNAME"] = username
    os.environ["KAGGLE_KEY"] = key
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        telemetry.emit("run_failed", message=f"kaggle package missing: {exc}")
        return 1

    api = KaggleApi()
    api.authenticate()
    print(f"Re-attached to Kaggle kernel: {kernel_ref}", flush=True)
    return _poll_kernel(api, kernel_ref, emit_done=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--job",
        help="JSON file with market, company and main.py arguments (push mode)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Re-attach to last pushed kernel without re-pushing",
    )
    args = parser.parse_args(argv)

    if args.resume:
        last_push = KAGGLE_DIR / "last_push.json"
        return _resume(last_push)

    if not args.job:
        parser.error("--job is required in push mode")
    job_path = Path(args.job)
    result = push_job(job_path)
    if not result.get("ok"):
        return 1
    return result.get("_poll_rc", 1)


if __name__ == "__main__":
    raise SystemExit(main())
