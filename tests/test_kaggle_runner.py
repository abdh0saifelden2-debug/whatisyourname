"""Tests for Kaggle live monitoring (poller + resume).

These exercise the control flow with a fake Kaggle API so no network or real
credentials are needed.  The contract:

* A freshly pushed kernel is polled to completion and emits exactly one
  terminal event (run_done on COMPLETE, run_failed on ERROR).
* Transient status-query errors are tolerated up to a limit.
* ``--resume`` re-attaches using last_push.json without re-pushing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from operator1.monitoring import kaggle_runner as kr
from operator1.monitoring import stage_events as telemetry


class _Status:
    def __init__(self, name: str, failure_message: str = "") -> None:
        self.status = name
        self.failure_message = failure_message


class _FakeApi:
    """Returns a scripted sequence of statuses, then repeats the last."""

    def __init__(self, statuses, *, fail_times=0, log="hello from kernel"):
        self._statuses = list(statuses)
        self._i = 0
        self._fail_times = fail_times
        self._log = log
        self.logs_calls = 0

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
