"""Tests for Kaggle live monitoring (poller + resume).

These exercise the control flow with a fake Kaggle API so no network or real
credentials are needed.  The contract:

* A freshly pushed kernel is polled to completion and emits exactly one
  terminal event (run_done on COMPLETE, run_failed on ERROR).
* Transient status-query errors are tolerated up to a limit.
* ``--resume`` re-attaches using last_push.json without re-pushing.
"""

from __future__ import annotations

import ast
import json
import sys
import zipfile
from pathlib import Path
from typing import ClassVar

import pytest

from operator1.monitoring import kaggle_runner as kr
from operator1.monitoring import stage_events as telemetry


class _Status:
    def __init__(self, name: str, failure_message: str = "") -> None:
        self.status = name
        self.failure_message = failure_message


class _FakeSSEStream:
    """Fake SSE stream that yields log events."""

    def __init__(self, events):
        self._events = list(events)
        self._i = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self._i >= len(self._events):
            raise StopIteration
        event = self._events[self._i]
        self._i += 1
        return event


class _FakeApi:
    """Returns a scripted sequence of statuses, then repeats the last."""

    def __init__(self, statuses, *, fail_times=0, log="hello from kernel", sse_events=None):
        self._statuses = list(statuses)
        self._i = 0
        self._fail_times = fail_times
        self._log = log
        self._sse_events = sse_events
        self.logs_calls = 0
        self.sse_stream_calls = 0

    def kernels_status(self, kernel):
        if self._fail_times > 0:
            self._fail_times -= 1
            raise RuntimeError("transient network blip")
        status = self._statuses[min(self._i, len(self._statuses) - 1)]
        self._i += 1
        return _Status(status)

    def kernels_logs(self, kernel):
        self.logs_calls += 1
        return self._log

    def parse_kernel_string(self, kernel):
        """Parse kernel ref into (owner, slug, version)."""
        parts = kernel.split("/")
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
        return parts[0], parts[1], None

    def build_kaggle_client(self):
        """Return a fake client for SSE streaming."""
        if self._sse_events is not None:
            class FakeClient:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    pass
                class _http:
                    _endpoint = "https://www.kaggle.com"
                    _env = None
                    class _session:
                        headers: ClassVar[dict] = {}
                        auth = None
                _http_client = _http()
            return FakeClient()
        raise RuntimeError("SSE not available")

    def _stream_kernel_logs_sse(self, kernel_ref, version=None):
        """Fake SSE stream method for testing."""
        self.sse_stream_calls += 1
        if self._sse_events is not None:
            return iter(self._sse_events)
        raise RuntimeError("SSE not available")


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    # Fresh telemetry dir per test + no real sleeping between polls.
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(kr, "_POLL_INTERVAL_S", 0)
    monkeypatch.setattr(kr.time, "sleep", lambda *_: None)


def _events():
    return [e["event"] for e in telemetry.read_events(200)]


def test_complete_emits_single_run_done():
    api = _FakeApi(["QUEUED", "RUNNING", "COMPLETE"])
    rc = kr._poll_kernel(api, "user/kernel", emit_done=True)
    assert rc == 0
    events = _events()
    assert events.count("run_done") == 1
    assert "run_failed" not in events
    assert "kaggle_status" in events
    assert api.logs_calls >= 1  # log fetched once at completion


def test_error_emits_single_run_failed():
    api = _FakeApi(["RUNNING", "ERROR"])
    rc = kr._poll_kernel(api, "user/kernel", emit_done=True)
    assert rc == 1
    events = _events()
    assert events.count("run_failed") == 1
    assert "run_done" not in events


def test_transient_errors_are_tolerated():
    # Two blips, then COMPLETE: must not abort early.
    api = _FakeApi(["RUNNING", "COMPLETE"], fail_times=2)
    rc = kr._poll_kernel(api, "user/kernel", emit_done=False)
    assert rc == 0


def test_too_many_failures_fails():
    api = _FakeApi(["RUNNING"], fail_times=kr._MAX_POLL_FAILURES + 5)
    rc = kr._poll_kernel(api, "user/kernel", emit_done=False)
    assert rc == 1


def test_resume_reads_last_push_without_pushing(tmp_path, monkeypatch):
    last_push = tmp_path / "last_push.json"
    last_push.write_text(json.dumps({"kernel": "user/kernel-slug"}))
    seen = {}

    def fake_poll(api, kernel_ref, *, emit_done):
        seen["kernel"] = kernel_ref
        seen["emit_done"] = emit_done
        return 0

    monkeypatch.setattr(kr, "_poll_kernel", fake_poll)
    monkeypatch.setattr(kr, "_credentials", lambda: ("u", "k"))
    # Avoid importing/authenticating a real KaggleApi.
    fake_mod = type(sys)("kaggle.api.kaggle_api_extended")
    fake_mod.KaggleApi = lambda: type("A", (), {"authenticate": lambda self: None})()
    monkeypatch.setitem(sys.modules, "kaggle.api.kaggle_api_extended", fake_mod)

    rc = kr._resume(last_push)
    assert rc == 0
    assert seen == {"kernel": "user/kernel-slug", "emit_done": False}


def test_push_phase_does_not_emit_run_done_at_queue():
    # push_job must hand off to the poller, not declare done at "queued".
    source = Path(kr.__file__).read_text(encoding="utf-8")
    assert "Kernel queued on Kaggle" in source
    assert "run_done\",\n        message=f\"Kaggle kernel queued" not in source
    assert "_poll_kernel(" in source


def test_repo_fingerprint_is_deterministic():
    a = kr.repo_fingerprint()
    b = kr.repo_fingerprint()
    assert a == b
    assert len(a) == 64  # sha256 hex


# ---------------------------------------------------------------------------
# Source must actually ship. Before this, the bundle contained two files
# (requirements.txt, README.md) and no code at all, because ignore-matching ran
# on the absolute path -- which contains the checkout directory's own name. Any
# checkout whose directory name appeared in _IGNORE_DIRS matched every path
# under the repo, so nothing was written to the zip.
# ---------------------------------------------------------------------------


def test_is_ignored_uses_relative_paths_not_absolute():
    """A path is judged by its repo-relative form, never by its absolute prefix."""
    # A normal source file must survive even when the checkout directory is
    # itself named something in _IGNORE_DIRS.
    assert kr._is_ignored(Path("operator1/models/forecasting.py")) is False
    assert kr._is_ignored(Path("main.py")) is False
    assert kr._is_ignored(Path("config/global_config.yml")) is False

    # A NESTED directory with an ignored name is still skipped -- that is the
    # real intent of the entry, and it only works with relative matching.
    assert kr._is_ignored(Path("some/nested/whatisyourname-main/x.py")) is True
    assert kr._is_ignored(Path("operator1/__pycache__/mod.pyc")) is True
    assert kr._is_ignored(Path("cache/company_profile.json")) is True


def test_build_repo_zip_ships_source(tmp_path):
    """The bundle contains the entry point, the package and the config."""
    dest = tmp_path / "src.zip"
    kr.build_repo_zip(dest)
    with zipfile.ZipFile(dest) as z:
        names = z.namelist()

    assert any(n == "main.py" for n in names), "main.py missing: kernel exits 2"
    assert any(n.startswith("operator1/") for n in names), "package missing"
    assert any(n.startswith("config/") for n in names), "config missing"
    assert "requirements-kaggle.txt" in names, "Kaggle install set missing"


def test_build_repo_zip_excludes_junk(tmp_path):
    """Byte-code, caches and the dashboard's own state never travel."""
    dest = tmp_path / "src.zip"
    kr.build_repo_zip(dest)
    with zipfile.ZipFile(dest) as z:
        names = z.namelist()

    assert not any(n.endswith(".pyc") for n in names)
    assert not any("__pycache__" in n for n in names)
    assert not any(n.startswith("cache/") for n in names)
    assert not any(n.startswith("tests/") for n in names)


def test_build_repo_zip_refuses_empty_bundle(tmp_path, monkeypatch):
    """A bundle with no main.py must fail loudly, not upload silently.

    This is the guard that turns a 40-minute silent no-op into an immediate,
    named error.
    """
    empty = tmp_path / "empty_repo"
    (empty / "operator1").mkdir(parents=True)
    (empty / "operator1" / "x.py").write_text("x = 1", encoding="utf-8")

    monkeypatch.setattr(kr, "REPO_ROOT", empty)
    monkeypatch.setattr(kr, "_COPY_DIRS", ("operator1",))
    monkeypatch.setattr(kr, "_COPY_FILES", ("main.py",))

    with pytest.raises(RuntimeError, match=r"no main\.py"):
        kr.build_repo_zip(tmp_path / "out.zip")


def test_main_py_is_in_the_copy_list():
    """main.py is the entry point; leaving it out breaks the kernel silently."""
    assert "main.py" in kr._COPY_FILES
    assert "requirements-kaggle.txt" in kr._COPY_FILES


def test_kernel_script_installs_the_kaggle_set_not_the_staged_pins():
    """The kernel must use requirements-kaggle.txt and never the 3.12 stage pins.

    Installing stage3 (torch and friends) over the image's own build is the
    classic ABI break, so its absence from the script is the point.
    """
    script = kr._kernel_script(["--market", "us_sec_edgar"], ["SEC_API_IO_ID"])
    assert "requirements-kaggle.txt" in script
    assert "stage3-deeplearning" not in script
    # A hard failure when the numeric stack is unusable, instead of a partial run.
    assert "FATAL: core packages missing" in script
    compile(script, "<kernel>", "exec")  # must be valid Python


def test_kernel_slug_is_derived_per_market_and_company():
    """Different targets must not all push under one hardcoded name."""
    assert f"operator1-{kr._slug('ca_sedar')}-{kr._slug('AAPL')}" == "operator1-ca-sedar-aapl"
    assert f"operator1-{kr._slug('us_sec_edgar')}-{kr._slug('MSFT')}" == "operator1-us-sec-edgar-msft"
    # The old hardcoded literal produced different slugs for anything but AAPL,
    # so two distinct jobs collided on one kernel.
    assert kr._slug("us_sec_edgar") != kr._slug("ca_sedar")


def test_publish_artifacts_copies_only_the_allowlist(tmp_path):
    """A finished run publishes its results -- and nothing it should not.

    The kernel writes into /kaggle/working/cache and that tree is pulled back
    verbatim. Copying it wholesale into cache/ would let a remote run overwrite
    the dashboard's own state, so only allowlisted names may cross over.
    """
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "company_profile.json").write_text("{}", encoding="utf-8")
    (artifacts / "data_quality_report.json").write_text("{}", encoding="utf-8")
    (artifacts / "report").mkdir()
    (artifacts / "report" / "premium_report.md").write_text("# r", encoding="utf-8")

    # Must never be published, even though the kernel may leave them behind.
    (artifacts / "dashboard_state.json").write_text("secret", encoding="utf-8")
    (artifacts / "analysis_history.json").write_text("secret", encoding="utf-8")

    target = tmp_path / "cache"
    target.mkdir()

    published = kr._publish_artifacts(artifacts, target=target)

    assert set(published) == {"company_profile.json", "data_quality_report.json", "report"}
    assert (target / "company_profile.json").exists()
    assert (target / "report" / "premium_report.md").exists()
    # The dashboard's own state must be untouched.
    assert not (target / "dashboard_state.json").exists()
    assert not (target / "analysis_history.json").exists()


def test_publish_artifacts_tolerates_a_missing_artifact(tmp_path):
    """A run that produced fewer files still publishes what it has."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "company_profile.json").write_text("{}", encoding="utf-8")

    target = tmp_path / "cache"
    target.mkdir()

    assert kr._publish_artifacts(artifacts, target=target) == ["company_profile.json"]


def test_publish_artifacts_writes_an_audit_trail(tmp_path, monkeypatch):
    """Every publish leaves a record of where the results came from."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "company_profile.json").write_text("{}", encoding="utf-8")
    target = tmp_path / "cache"
    target.mkdir()
    kdir = tmp_path / "kaggle_dir"
    monkeypatch.setattr(kr, "KAGGLE_DIR", kdir)

    kr._publish_artifacts(artifacts, target=target)

    record = json.loads((kdir / "last_published.json").read_text(encoding="utf-8"))
    assert record["files"] == ["company_profile.json"]
    assert str(artifacts) in record["from"]


def test_publish_artifacts_returns_empty_when_nothing_matches(tmp_path):
    """No matching artifacts is not an error -- it just publishes nothing."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "unrelated.log").write_text("x", encoding="utf-8")
    target = tmp_path / "cache"
    target.mkdir()

    assert kr._publish_artifacts(artifacts, target=target) == []


def test_publish_artifacts_finds_the_kernels_cache_subdirectory(tmp_path):
    """The kernel writes to /kaggle/working/cache, so results sit one level down.

    Found by inspecting a real run: the pulled artifact tree contains
    ``cache/company_profile.json``, not ``company_profile.json``. A root-only
    lookup published nothing and looked like a working feature.
    """
    artifacts = tmp_path / "artifacts"
    nested = artifacts / "cache"
    nested.mkdir(parents=True)
    (nested / "company_profile.json").write_text("{}", encoding="utf-8")
    # The kernel also leaves its own copies at the artifact root; those must not
    # shadow the real results.
    (artifacts / "operator1").mkdir()
    (artifacts / "operator1" / "kernel_run.log").write_text("x", encoding="utf-8")

    target = tmp_path / "out"
    target.mkdir()

    published = kr._publish_artifacts(artifacts, target=target)

    assert published == ["company_profile.json"]
    assert (target / "company_profile.json").exists()


def test_publish_artifacts_still_accepts_root_level_output(tmp_path):
    """Older/other layouts that put results at the artifact root still work."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "company_profile.json").write_text("{}", encoding="utf-8")
    target = tmp_path / "out"
    target.mkdir()

    assert kr._publish_artifacts(artifacts, target=target) == ["company_profile.json"]


def test_artifact_pull_does_not_pass_an_invalid_regex():
    """`file_pattern` is a regex; '*' raises ValueError and nothing is pulled.

    That failure was swallowed by the surrounding try/except, so the artifacts
    silently never arrived. The call must omit the argument entirely.
    """
    source = Path(kr.__file__).read_text(encoding="utf-8")
    assert 'file_pattern="*"' not in source


def test_dataset_reuse_skips_upload_when_unchanged(tmp_path, monkeypatch):
    # When the dataset exists and the stored fingerprint matches the current
    # repo, push_job must NOT call dataset_create_version/_new.
    source = Path(kr.__file__).read_text(encoding="utf-8")
    assert "repo_fingerprint()" in source
    assert "previous.get(\"fingerprint\") == fingerprint" in source
    assert "Reusing dataset (source unchanged)" in source
    # The fingerprint must be persisted for the next run to compare against.
    assert '"fingerprint": fingerprint' in source


def test_required_secret_names_per_market_and_provider():
    # ca_sedar needs only an LLM key; provider pinned -> that key.
    assert kr.required_secret_names("ca_sedar", ["--llm-provider", "openrouter"]) == [
        "OPENROUTER_API_KEY"
    ]
    # us_sec_edgar also needs EDGAR_IDENTITY.
    assert kr.required_secret_names("us_sec_edgar", ["--llm-provider", "claude"]) == [
        "ANTHROPIC_API_KEY",
        "EDGAR_IDENTITY",
    ]
    # No provider pinned -> all LLM keys (any one suffices).
    names = kr.required_secret_names("ca_sedar", [])
    assert set(names) == {"GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"}


def test_kernel_fingerprint_changes_with_secret_set():
    a = kr.kernel_fingerprint(["--market", "x"], ["OPENROUTER_API_KEY"])
    b = kr.kernel_fingerprint(["--market", "x"], ["GEMINI_API_KEY"])
    c = kr.kernel_fingerprint(["--market", "x"], ["OPENROUTER_API_KEY"])
    assert a != b  # secret change -> re-push kernel
    assert a == c  # stable otherwise


def test_kernel_self_check_supports_multi_key():
    script = kr._kernel_script(["--market", "ca_sedar"], ["OPENROUTER_API_KEY"])
    compile(script, "<kernel>", "exec")
    assert 'REQUIRED_SECRETS = ["OPENROUTER_API_KEY"]' in script
    assert "MISSING SECRET" in script
    # Keys arrive as kaggle.env inside the private dataset.  Kaggle's secrets
    # sidecar is deliberately unused: it is only reachable when a secret is
    # attached to the exact kernel version that runs, which an API push cannot
    # arrange, so depending on it made every unattended run fail.
    assert "UserSecretsClient" not in script
    assert "kaggle.env" in script


def test_sse_streaming_emits_log_lines(monkeypatch):
    """SSE streaming path should emit log lines and parse progress events."""
    # SSE events with log data that matches progress patterns
    sse_events = [
        {"data": "[1/3] Running sub-stage 1.1.1"},
        {"data": "Step 1: Fetching data"},
        {"data": "Sub-stage 1.1.1 completed in 5.2s"},
    ]
    api = _FakeApi(
        ["QUEUED", "RUNNING", "COMPLETE"],
        sse_events=sse_events,
    )
    # Monkeypatch the SSE streaming function to use our fake
    def fake_sse_stream(api_obj, kernel_ref, version=None):
        api_obj.sse_stream_calls += 1
        return iter(sse_events)
    monkeypatch.setattr(kr, "_stream_kernel_logs_sse", fake_sse_stream)
    
    rc = kr._poll_kernel(api, "user/kernel", emit_done=True)
    assert rc == 0
    events = _events()
    assert events.count("run_done") == 1
    assert "run_failed" not in events
    # SSE stream should have been called
    assert api.sse_stream_calls >= 1
    # Log lines should have been emitted via telemetry
    log_events = [e for e in telemetry.read_events(200) if e["event"] == "kaggle_log_line"]
    assert len(log_events) >= 3


def test_sse_streaming_fallback_to_polling(monkeypatch):
    """When SSE fails, should fall back to polling log file."""
    # No SSE events configured - will raise RuntimeError
    api = _FakeApi(
        ["QUEUED", "RUNNING", "COMPLETE"],
        log="[1/3] Running sub-stage 1.1.1\nSub-stage 1.1.1 completed in 5.2s",
    )
    # Monkeypatch the SSE streaming function to simulate failure
    def fake_sse_stream_fail(api_obj, kernel_ref, version=None):
        api_obj.sse_stream_calls += 1
        raise RuntimeError("SSE not available")
    monkeypatch.setattr(kr, "_stream_kernel_logs_sse", fake_sse_stream_fail)
    
    # Monkeypatch kernels_output to create a local log file
    from pathlib import Path
    
    def fake_kernels_output(kernel, path, file_pattern, force, quiet):
        log_dir = Path(path)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "kernel_run.log"
        log_file.write_text(
            "[1/3] Running sub-stage 1.1.1\nSub-stage 1.1.1 completed in 5.2s\n",
            encoding="utf-8"
        )
    
    api.kernels_output = fake_kernels_output
    
    rc = kr._poll_kernel(api, "user/kernel", emit_done=True)
    assert rc == 0
    events = _events()
    assert events.count("run_done") == 1
    # Should have fallen back to polling (SSE stream called but failed)
    assert api.sse_stream_calls >= 1


# ---------------------------------------------------------------------------
# Probe mode: run the model registry on Kaggle, where torch and the CPU exist.
#
# fit_lstm and fit_transformer need torch, which the laptop does not have, and
# Sobol/GA are too slow for it. Those models are the reason Kaggle is in this
# project at all, so the kernel must be able to run the registry rather than
# only the pipeline.
# ---------------------------------------------------------------------------


def _selected_command(script: str) -> tuple[str, str]:
    """Which command will this generated kernel actually run?

    Both branches are present in the template, so the presence of a string
    proves nothing. The placeholder is substituted into the condition, so
    reading ``if True:`` vs ``if False:`` is what distinguishes the two modes.

    Returns ``(mode, selected_body)``.
    """
    tree = ast.parse(script)
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Constant):
            # The True / False branch is body / orelse respectively. Reading
            # body for both branches silently returns the probe command twice.
            branch = node.body if node.test.value else node.orelse
            body = ast.get_source_segment(script, branch[0]) if branch else None
            if body and "command" in body:
                mode = "probe" if node.test.value else "pipeline"
                return mode, body
    raise AssertionError("no mode-selecting if-block found in the kernel")


def test_kernel_script_probe_mode_runs_the_registry():
    script = kr._kernel_script([], [], probe_mode=True)
    mode, body = _selected_command(script)
    assert mode == "probe"
    assert "operator1.model_probe" in body
    assert "main.py" not in body
    compile(script, "<probe>", "exec")


def test_kernel_script_default_mode_still_runs_the_pipeline():
    script = kr._kernel_script(["--market", "ca_sedar"], [])
    mode, body = _selected_command(script)
    assert mode == "pipeline"
    assert "main.py" in body
    assert "model_probe" not in body
    compile(script, "<pipeline>", "exec")


def test_probe_mode_changes_the_kernel_fingerprint():
    """Switching modes must force a re-push, not reuse the pipeline kernel."""
    a = kr.kernel_fingerprint(["--market", "ca_sedar"], ["X"])
    b = kr.kernel_fingerprint(["--market", "ca_sedar"], ["X"], probe_mode=True)
    assert a != b


def test_probe_mode_requires_no_secrets():
    """A model probe must not be gated on data-source API keys.

    The first live probe failed with "MISSING SECRET: ANTHROPIC_API_KEY" before
    running a single model. The secret gate protects the pipeline's data
    fetches; probe mode touches none of them.
    """
    source = Path(kr.__file__).read_text(encoding="utf-8")
    # The gate must be conditional on probe_mode.
    assert "if probe_mode" in source
    assert "else required_secret_names(market, main_args)" in source

    # And the pipeline path must still demand them.
    assert kr.required_secret_names("ca_sedar", ["--market", "ca_sedar"])


# ---------------------------------------------------------------------------
# Which secrets travel to Kaggle.
#
# The kernel already runs *as* the Kaggle account, so KAGGLE_USERNAME /
# KAGGLE_KEY are only useful when a wrapper downloads a Kaggle-hosted dataset
# from inside the run. Shipping them everywhere puts the account's own
# credentials into a dataset for no benefit -- and a real push record showed
# exactly that: 10 keys including both, for a model probe that needs none.
# ---------------------------------------------------------------------------


def _env_names(tmp_path, market: str) -> set[str]:
    (tmp_path / "kaggle.env").unlink(missing_ok=True)
    kr._write_key_files(tmp_path, market)
    f = tmp_path / "kaggle.env"
    if not f.exists():
        return set()
    return {
        line.split("=", 1)[0].strip()
        for line in f.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    }


def test_kaggle_credentials_are_not_shipped_for_ordinary_markets(tmp_path):
    for market in ("ca_sedar", "us_sec_edgar", ""):
        names = _env_names(tmp_path, market)
        assert "KAGGLE_USERNAME" not in names, f"{market} leaked the username"
        assert "KAGGLE_KEY" not in names, f"{market} leaked the API key"


def test_kaggle_credentials_are_shipped_only_where_a_kaggle_dataset_is_needed(tmp_path):
    """br_cvm downloads a Kaggle mirror dataset, so it genuinely needs them."""
    names = _env_names(tmp_path, "br_cvm")
    assert "KAGGLE_USERNAME" in names and "KAGGLE_KEY" in names


def test_probe_mode_ships_no_secrets_at_all():
    """A probe runs models on synthetic inputs and needs no credential."""
    source = Path(kr.__file__).read_text(encoding="utf-8")
    assert "shipped_keys = [] if probe_mode else _write_key_files" in source


# ---------------------------------------------------------------------------
# The uploaded code must not be able to start another Kaggle run.
#
# kaggle_runner.py is the orchestrator: it holds kernels_push and
# dataset_create_*. It used to ship inside the source bundle, which put
# "start a new Kaggle run" capability in the exact code Kaggle executes.
# Nothing remote imports it (the kernel calls main.py or model_probe directly),
# so excluding it costs nothing and removes the capability.
# ---------------------------------------------------------------------------


def test_kaggle_runner_is_never_shipped():
    assert kr._is_ignored(Path("operator1/monitoring/kaggle_runner.py")) is True


def test_shipped_bundle_contains_no_push_capable_code(tmp_path):
    """Scanned by content, not by filename -- re-adding a similar file fails too."""
    dest = tmp_path / "src.zip"
    kr.build_repo_zip(dest)
    with zipfile.ZipFile(dest) as z:
        offenders = []
        for name in z.namelist():
            if not name.endswith(".py"):
                continue
            body = z.read(name).decode("utf-8", "replace")
            if any(api in body for api in ("kernels_push", "dataset_create_new")):
                offenders.append(name)
        # main.py is present, so the bundle is otherwise valid.
        assert "main.py" in z.namelist()
    assert not offenders, f"push-capable code shipped: {offenders}"


def test_build_repo_zip_refuses_push_capable_code(tmp_path, monkeypatch):
    """The guard must fire, not just the ignore rule.

    Simulated by pointing the ignore rule at nothing, so the orchestrator would
    otherwise be included -- the guard is what has to catch it.
    """
    monkeypatch.setattr(kr, "_NEVER_SHIP", ())

    with pytest.raises(RuntimeError, match="start a new Kaggle run"):
        kr.build_repo_zip(tmp_path / "bad.zip")


def test_br_cvm_still_receives_kaggle_credentials(tmp_path):
    """Brazil downloads a Kaggle mirror dataset, so it genuinely needs them."""
    kr._write_key_files(tmp_path, "br_cvm")
    body = (tmp_path / "kaggle.env").read_text(encoding="utf-8")
    assert "KAGGLE_USERNAME=" in body and "KAGGLE_KEY=" in body
