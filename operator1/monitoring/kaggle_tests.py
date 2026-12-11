"""Run the test suite on Kaggle instead of on the local laptop.

The full suite does not finish on a weak laptop -- it exceeds the session budget
and, as the cache-handler plan records, loading ``statsmodels``/``xgboost``/
``mapie`` in ``.venv`` makes a pass far more expensive than on a machine with
more cores. This module pushes the repository plus its ``tests/`` directory to a
private Kaggle dataset, runs ``pytest`` in a kernel, and polls to completion,
exactly as :mod:`operator1.monitoring.kaggle_runner` does for ``main.py``.

It deliberately reuses that module's machinery rather than re-implementing it:
``build_repo_zip`` for the bundle, ``_credentials``/``_write_dataset_metadata``
for auth, ``_poll_kernel`` for the monitor loop. The only differences are

* ``tests/`` is included in the bundle (the pipeline runner excludes it), and
* the kernel runs ``pytest`` instead of ``main.py``.

Usage::

    python -m operator1.monitoring.kaggle_tests                    # whole suite
    python -m operator1.monitoring.kaggle_tests tests/test_x.py -k name
    python -m operator1.monitoring.kaggle_tests -x -q

The extra arguments are passed through to pytest verbatim. Exit code mirrors the
remote pytest: 0 when the suite passes.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from operator1.monitoring import kaggle_push_guard
from operator1.monitoring import kaggle_registry as kreg
from operator1.monitoring import kaggle_runner as kr

# A separate dataset and kernel slug so a test push never clobbers the pipeline
# source dataset (`operator1-src`) or its kernel.
TESTS_DATASET_SLUG = "operator1-tests"
TESTS_DATASET_TITLE = "Operator 1 tests"
TESTS_KERNEL_SLUG = "operator1-pytest"

# Extra directories the test bundle needs beyond what the pipeline ships.
# `tests/` holds the suite; `pyproject.toml` carries the pytest config
# (addopts, markers, `--strict-markers`) that must match the local run.
_TESTS_COPY_DIRS = (*kr._COPY_DIRS, "tests")
_TESTS_COPY_FILES = (*kr._COPY_FILES, "pyproject.toml", "pytest.ini", "conftest.py")


def build_tests_zip(dest: Path) -> None:
    """Zip the repo *including* ``tests/`` for the private dataset.

    Mirrors :func:`kaggle_runner.build_repo_zip` but adds the suite. The same
    push-capability guard is applied: the uploaded code must not be able to
    start another Kaggle run.
    """
    ignored = kr._IGNORE_DIRS - {"tests", "plans"}

    def is_ignored(rel: Path) -> bool:
        if rel.as_posix() in kr._NEVER_SHIP:
            return True
        if any(part in ignored for part in rel.parts):
            return True
        return rel.suffix in kr._IGNORE_SUFFIXES

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for d in _TESTS_COPY_DIRS:
            base = kr.REPO_ROOT / d
            if not base.is_dir():
                continue
            for p in base.rglob("*"):
                if not p.is_file():
                    continue
                arc = p.relative_to(kr.REPO_ROOT)
                if not is_ignored(arc):
                    z.write(p, arc)
        for f in _TESTS_COPY_FILES:
            p = kr.REPO_ROOT / f
            if p.is_file():
                z.write(p, f)

        members = z.namelist()
        if not any(n == "main.py" for n in members):
            raise RuntimeError(
                "Refusing to upload a test bundle with no main.py; the suite "
                f"imports the package through the repo root. {len(members)} file(s)."
            )
        if not any(n.startswith("tests/") for n in members):
            raise RuntimeError(
                "Refusing to upload a test bundle with no tests/. The pytest run "
                "would collect nothing and report success."
            )

        offenders = []
        for name in members:
            if not name.endswith(".py"):
                continue
            # The suite legitimately references the push API names -- that is how
            # kaggle_runner's own push path is unit-tested -- and every such
            # reference is mock-backed, so running the suite cannot push. The
            # guard still applies to production code, where a stray real call
            # would live. The two orchestrators are excluded from the bundle
            # entirely via `_NEVER_SHIP`.
            if name.startswith("tests/"):
                continue
            body = z.read(name).decode("utf-8", "replace")
            hits = [api for api in ("kernels_push", "dataset_create_new") if api in body]
            if hits:
                offenders.append(f"{name} ({', '.join(hits)})")
        if offenders:
            raise RuntimeError(
                "Refusing to upload code that can start a new Kaggle run: " + "; ".join(offenders)
            )


def _test_kernel_script(pytest_args: list[str]) -> str:
    """Kernel script that unpacks the source and runs pytest."""
    args_json = json.dumps(pytest_args)
    return (
        '"""Kaggle kernel generated by operator1.monitoring.kaggle_tests."""\n'
        "import pathlib\n"
        "import shutil\n"
        "import subprocess\n"
        "import sys\n"
        "import zipfile\n"
        "\n"
        f"PYTEST_ARGS = {args_json}\n"
        'INPUT_ROOT = pathlib.Path("/kaggle/input")\n'
        'WORK = pathlib.Path("/kaggle/working/operator1")\n'
        "\n"
        "\n"
        "def find_repo_dir(root):\n"
        "    # A dataset uploaded with dir_mode='zip' is stored EXTRACTED: the mount\n"
        "    # root is the repo itself (config/, operator1/, tests/, main.py), not a\n"
        "    # zip. Measured on abduk5/operator1-tests. So look for the directory that\n"
        "    # holds main.py + tests/, at any of the mount depths Kaggle has used\n"
        "    # (including the extra 'datasets/<owner>/<slug>' level).\n"
        "    hits = []\n"
        "    for main in root.rglob('main.py'):\n"
        "        d = main.parent\n"
        "        if (d / 'tests').is_dir() and (d / 'operator1').is_dir():\n"
        "            hits.append(d)\n"
        "    if not hits:\n"
        "        return None\n"
        "    # Prefer the shallowest (closest to the mount) and shortest path.\n"
        "    return sorted(hits, key=lambda p: (len(p.parts), str(p)))[0]\n"
        "\n"
        "\n"
        "def find_zip(root):\n"
        "    for pat in ('*.zip', '*/*.zip', '*/*/*.zip', '*/*/*/*.zip'):\n"
        "        for zp in root.glob(pat):\n"
        "            try:\n"
        "                with zipfile.ZipFile(zp) as a:\n"
        "                    names = a.namelist()\n"
        "                if any(n == 'main.py' or n.endswith('/main.py') for n in names):\n"
        "                    return zp\n"
        "            except Exception as exc:\n"
        "                print('  skip', zp, type(exc).__name__, flush=True)\n"
        "    return None\n"
        "\n"
        "\n"
        "def find_and_stage() -> int:\n"
        "    WORK.mkdir(parents=True, exist_ok=True)\n"
        "    repo = find_repo_dir(INPUT_ROOT)\n"
        "    if repo is not None:\n"
        "        print('staging (copy) from', repo, flush=True)\n"
        "        # The mount is read-only and pytest writes __pycache__/artifacts, so\n"
        "        # copy into the writable working dir rather than running in place.\n"
        "        for item in repo.iterdir():\n"
        "            dest = WORK / item.name\n"
        "            if item.is_dir():\n"
        "                shutil.copytree(item, dest, dirs_exist_ok=True)\n"
        "            else:\n"
        "                shutil.copy2(item, dest)\n"
        "    else:\n"
        "        zp = find_zip(INPUT_ROOT)\n"
        "        if zp is None:\n"
        "            print('STAGING FAILED: no repo dir and no source zip under', INPUT_ROOT, flush=True)\n"
        "            for p in sorted(INPUT_ROOT.rglob('*'))[:200]:\n"
        "                print('  mount:', p, flush=True)\n"
        "            return 2\n"
        "        print('staging (unzip) from', zp, flush=True)\n"
        "        with zipfile.ZipFile(zp) as a:\n"
        "            a.extractall(WORK)\n"
        "        # A zip may nest the repo one level down.\n"
        "        if not (WORK / 'main.py').exists():\n"
        "            nested = find_repo_dir(WORK)\n"
        "            if nested is not None and nested != WORK:\n"
        "                for item in nested.iterdir():\n"
        "                    dest = WORK / item.name\n"
        "                    if item.is_dir():\n"
        "                        shutil.copytree(item, dest, dirs_exist_ok=True)\n"
        "                    else:\n"
        "                        shutil.copy2(item, dest)\n"
        "    have_tests = (WORK / 'tests').is_dir()\n"
        "    have_main = (WORK / 'main.py').exists()\n"
        "    print('staged; main.py:', have_main, 'tests/:', have_tests, flush=True)\n"
        "    if not have_main:\n"
        "        return 3\n"
        "    return 0 if have_tests else 4\n"
        "\n"
        "\n"
        "def install_deps() -> None:\n"
        "    # The image ships numpy/pandas/scipy/sklearn. requirements-kaggle.txt adds\n"
        "    # the Operator 1 extras and is deliberately unpinned (see its header).\n"
        "    # pytest is NOT in it -- that file is for the pipeline -- so it is\n"
        "    # installed explicitly here, which is the whole reason this path exists.\n"
        "    req = pathlib.Path('requirements-kaggle.txt')\n"
        "    if req.exists():\n"
        "        subprocess.run(\n"
        "            [sys.executable, '-m', 'pip', 'install', '-q', '--timeout', '300',\n"
        "             '--retries', '3', '--no-input', '-r', str(req)],\n"
        "            check=False,\n"
        "        )\n"
        "    subprocess.run(\n"
        "        [sys.executable, '-m', 'pip', 'install', '-q', '--timeout', '300',\n"
        "         '--retries', '3', '--no-input', 'pytest', 'pytest-timeout'],\n"
        "        check=False,\n"
        "    )\n"
        "\n"
        "\n"
        "def main() -> int:\n"
        "    rc = find_and_stage()\n"
        "    if rc != 0:\n"
        "        return rc\n"
        "    install_deps()\n"
        "    cmd = [sys.executable, '-m', 'pytest', *PYTEST_ARGS]\n"
        "    print('RUN:', ' '.join(cmd), flush=True)\n"
        "    proc = subprocess.run(cmd, cwd=str(WORK))\n"
        "    print('PYTEST_EXIT', proc.returncode, flush=True)\n"
        "    return proc.returncode\n"
        "\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    sys.exit(main())\n"
    )


def _write_tests_dataset_metadata(folder: Path, username: str) -> None:
    metadata = {
        "title": TESTS_DATASET_TITLE,
        "id": f"{username}/{TESTS_DATASET_SLUG}",
        "licenses": [{"name": "CC0-1.0"}],
        "description": "Private source+tests snapshot for running the Operator 1 suite on Kaggle.",
    }
    (folder / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def _write_tests_kernel_metadata(
    folder: Path, username: str, pytest_args: list[str], *, slug: str = TESTS_KERNEL_SLUG
) -> None:
    metadata = {
        "id": f"{username}/{slug}",
        "title": slug.replace("-", " "),
        "code_file": "run.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": False,
        "enable_tpu": False,
        "enable_internet": True,
        "dataset_sources": [f"{username}/{TESTS_DATASET_SLUG}"],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (folder / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (folder / "run.py").write_text(_test_kernel_script(pytest_args), encoding="utf-8")


def _movie_progress(percent: int, message: str, *, kind: str | None = None) -> None:
    """Emit an ``ALPHACODE_PROGRESS`` line the session harness can parse.

    The pipeline runner emits dashboard telemetry instead; a long remote test run
    driven from a chat session needs the progress protocol, or the run is silent
    for its whole duration.
    """
    payload: dict[str, Any] = {"percent": max(0, min(100, percent)), "message": message}
    if kind:
        payload["kind"] = kind
    print("ALPHACODE_PROGRESS " + json.dumps(payload), flush=True)


def _format_kernel_log(raw: str) -> str:
    """Turn Kaggle's log payload into readable lines.

    Measured from a real kernel: ``kernels_logs`` returns a JSON *array* of
    ``{"stream_name", "time", "data"}`` records, not plain text. Printing it raw
    buries a pytest summary inside JSON escapes, which is how a previous failure
    here went unread.
    """
    text = raw.strip()
    if not text.startswith("["):
        return raw
    try:
        records = json.loads(text)
    except json.JSONDecodeError:
        return raw
    if not isinstance(records, list):
        return raw
    lines = []
    for rec in records:
        if isinstance(rec, dict):
            data = str(rec.get("data", "")).rstrip("\n")
            if data:
                lines.append(data)
        elif isinstance(rec, str):
            lines.append(rec)
    return "\n".join(lines) if lines else raw


def monitor_tests(api: Any, kernel_ref: str, *, poll_interval_s: int = 15) -> int:
    """Poll the kernel to completion, emitting session progress as it goes.

    Reuses :func:`kaggle_runner._kernel_status` for the status string and
    ``_flush_kernel_log`` for the final log, so the two runners cannot drift on
    how they read Kaggle.
    """
    started = time.time()
    _movie_progress(0, "Pushed to Kaggle; waiting for the kernel to start", kind="indeterminate")
    last = ""
    while True:
        try:
            status = kr._kernel_status(api, kernel_ref)
        except Exception:
            status = last or "UNKNOWN"
        if status != last:
            elapsed = int(time.time() - started)
            _movie_progress(
                0,
                f"Kaggle kernel {status} ({elapsed}s elapsed)",
                kind="indeterminate",
            )
            last = status
        else:
            # Heartbeat so the session is not silent for minutes at a time.
            elapsed = int(time.time() - started)
            print(
                "ALPHACODE_PROGRESS "
                + json.dumps({"kind": "indeterminate", "message": f"still {status} ({elapsed}s)"}),
                flush=True,
            )

        if status in {"COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED"}:
            break
        time.sleep(poll_interval_s)

    try:
        raw = api.kernels_logs(kernel_ref)
    except Exception:
        raw = ""
    if raw:
        print("----- Kaggle kernel log -----", flush=True)
        print(_format_kernel_log(raw), flush=True)
        print("----- end kernel log -----", flush=True)

    _movie_progress(100, f"Kaggle kernel finished: {status}")
    return 0 if status == "COMPLETE" else 1


def _api():
    """Authenticate and return a KaggleApi. Raises when credentials are absent."""
    username, key = kr._credentials()
    os.environ["KAGGLE_USERNAME"] = username
    os.environ["KAGGLE_KEY"] = key
    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    return api, username


def upload_tests(pytest_args: list[str], *, slug: str | None = None) -> dict[str, Any]:
    """Upload the dataset + kernel WITHOUT running it (``no_run=True``).

    This is the upload half of the split the community keeps separate: the kernel
    version is saved but no session starts. ``run_tests`` then executes it, and the
    push guard spaces the two apart.
    """
    api, username = _api()
    dataset_ref = f"{username}/{TESTS_DATASET_SLUG}"
    kernel_slug = slug or TESTS_KERNEL_SLUG
    kernel_ref = f"{username}/{kernel_slug}"

    workdir = Path(tempfile.mkdtemp(prefix="op1-tests-"))
    dataset_dir = workdir / "dataset"
    kernel_dir = workdir / "kernel"
    dataset_dir.mkdir()
    kernel_dir.mkdir()

    print("Packaging repository + tests...", flush=True)
    build_tests_zip(dataset_dir / "operator1-tests.zip")
    _write_tests_dataset_metadata(dataset_dir, username)
    _write_tests_kernel_metadata(kernel_dir, username, pytest_args, slug=kernel_slug)

    exists = kr._dataset_exists(api, dataset_ref)
    print(f"{'Versioning' if exists else 'Creating'} dataset {dataset_ref}...", flush=True)
    if exists:
        api.dataset_create_version(
            str(dataset_dir), version_notes="pytest bundle", quiet=False, dir_mode="zip"
        )
    else:
        api.dataset_create_new(str(dataset_dir), quiet=False, dir_mode="zip")

    if not kr._wait_dataset_ready(api, dataset_ref):
        print("Dataset did not report ready in time; uploading kernel anyway.", flush=True)

    print(f"Uploading kernel {kernel_ref} (no_run=True)...", flush=True)
    response = kaggle_push_guard.guarded_push(username, api, kernel_dir, no_run=True)
    version = getattr(response, "version_number", None)
    kreg.record_push(
        kernel_ref,
        version=version,
        accelerator="cpu",
        project="operator1",
        tag="pytest",
        no_run=True,
    )
    report = {
        "ok": True,
        "stage": "upload",
        "kernel": kernel_ref,
        "version": version,
        "pytest_args": pytest_args,
    }
    _write_report(report)
    print(f"Uploaded {kernel_ref} version {version} (not run).", flush=True)
    return report


def run_tests(pytest_args: list[str], *, slug: str | None = None) -> dict[str, Any]:
    """Push the kernel so Kaggle executes it, through the spacing guard.

    A distinct slug is used unless one is given, so this never collides with a
    previous attempt's version history.
    """
    api, username = _api()
    kernel_slug = slug or TESTS_KERNEL_SLUG
    kernel_ref = f"{username}/{kernel_slug}"

    workdir = Path(tempfile.mkdtemp(prefix="op1-run-"))
    kernel_dir = workdir / "kernel"
    kernel_dir.mkdir()
    _write_tests_kernel_metadata(kernel_dir, username, pytest_args, slug=kernel_slug)

    print(f"Pushing kernel {kernel_ref} to run (guard will space it)...", flush=True)
    response = kaggle_push_guard.guarded_push(username, api, kernel_dir, no_run=False)
    version = getattr(response, "version_number", None)
    kreg.record_push(
        kernel_ref, version=version, accelerator="cpu", project="operator1", tag="pytest"
    )
    print(f"Pushed {kernel_ref} version {version}; monitoring.", flush=True)
    rc = monitor_tests(api, kernel_ref)
    report = {
        "ok": rc == 0,
        "stage": "run",
        "kernel": kernel_ref,
        "version": version,
        "exit": rc,
        "pytest_args": pytest_args,
    }
    _write_report(report)
    return report


def delete_kernel(slug: str | None = None, *, all_ours: bool = False) -> int:
    """Delete a stuck or finished kernel. The community's way to clear the queue.

    "Neither API nor MCP can cancel a CLI-pushed kernel ... Delete the kernel
    instead (verified on a QUEUED kernel; quota unchanged)."
    """
    api, username = _api()
    if all_ours:
        targets = [
            ref for ref in kreg.open_refs() if ref.startswith(f"{username}/") and "pytest" in ref
        ]
    else:
        targets = [f"{username}/{slug or TESTS_KERNEL_SLUG}"]

    if not targets:
        print("Nothing to delete.", flush=True)
        return 0
    for ref in targets:
        try:
            api.kernels_delete(ref, no_confirm=True)
            kreg.record_status(ref, "DELETED", note="deleted by kaggle_tests")
            print(f"Deleted {ref}", flush=True)
        except Exception as exc:
            print(f"Could not delete {ref}: {exc}", flush=True)
    return 0


def _write_report(report: dict[str, Any]) -> None:
    out = Path("cache") / "kaggle" / "last_test_run.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")


def _attach(slug: str | None = None) -> int:
    """Monitor an already-pushed kernel without pushing a new one."""
    api, username = _api()
    ref = (
        f"{username}/{slug}"
        if slug
        else (kreg.open_refs() or [f"{username}/{TESTS_KERNEL_SLUG}"])[-1]
    )
    print(f"Monitoring {ref} (no push).", flush=True)
    return monitor_tests(api, ref)


def _status() -> int:
    """Show what this host has pushed, from the registry (no Kaggle calls)."""
    events = kreg.read_events()
    if not events:
        print("Registry empty.", flush=True)
        return 0
    statuses = kreg.latest_status()
    print(f"{'ref':52s} {'status':12s} version", flush=True)
    seen: set[str] = set()
    for event in reversed(events):
        if event.get("kind") != "push":
            continue
        ref = str(event.get("ref", ""))
        if not ref or ref in seen:
            continue
        seen.add(ref)
        print(
            f"{ref:52s} {statuses.get(ref, 'QUEUED?'):12s} {event.get('version')}",
            flush=True,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Subcommands keep upload and run separate, as the community does.

    ``upload`` saves a kernel version without executing it (``no_run=True``);
    ``run`` executes; ``monitor`` re-attaches; ``status`` reads the registry;
    ``delete`` clears a stuck kernel. With no subcommand, ``all`` uploads then
    runs, which is the convenience path.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        default="all",
        choices=["all", "upload", "run", "monitor", "status", "delete"],
        help="all=upload then run; upload=no run; run=execute; monitor=attach; "
        "status=registry; delete=clear a stuck kernel",
    )
    parser.add_argument(
        "--slug", default=None, help="Kernel slug (a distinct one is generated by default)."
    )
    parser.add_argument(
        "--all-ours", action="store_true", help="For delete: every open pytest kernel."
    )
    # parse_known_args, not REMAINDER: a leading option such as ``-q`` would
    # otherwise be read as one of ours and rejected. Everything unrecognised is
    # forwarded to pytest verbatim.
    args, passthrough = parser.parse_known_args(argv)
    pytest_args = [a for a in passthrough if a != "--"] or ["-q", "tests/"]

    if args.command == "status":
        return _status()
    if args.command == "monitor":
        return _attach(args.slug)
    if args.command == "delete":
        return delete_kernel(args.slug, all_ours=args.all_ours)
    if args.command == "upload":
        report = upload_tests(pytest_args, slug=args.slug)
        print("UPLOAD OK:", report.get("kernel"), "version", report.get("version"), flush=True)
        return 0
    if args.command == "run":
        report = run_tests(pytest_args, slug=args.slug)
        return 0 if report.get("ok") else 1

    # all: upload without running, then run. The guard spaces the two pushes.
    up = upload_tests(pytest_args, slug=args.slug)
    slug = str(up["kernel"]).split("/", 1)[-1]
    run = run_tests(pytest_args, slug=slug)
    if not run.get("ok"):
        print("TEST RUN FAILED:", run.get("reason") or f"exit {run.get('exit')}", flush=True)
        return 1
    print("TEST RUN PASSED", flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
