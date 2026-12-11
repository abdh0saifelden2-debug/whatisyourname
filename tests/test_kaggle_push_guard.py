"""The push guard must actually prevent the QUEUED pile-up it exists for.

Measured problem it addresses, from the community's operations log: repeated
pushes inside the spacing window on near-identical slugs end mostly QUEUED. Our
own kernel reproduced it -- pushed repeatedly in minutes, then stuck at QUEUED
with an empty log for hours.

These tests pin the guard's behaviour with a fake clock and a temporary lock
directory, so they assert the *policy* without waiting 600 real seconds.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from operator1.monitoring import kaggle_push_guard as g


class _FakeClock:
    """Monotonic clock + sleep recorder. Sleeping advances time instead of waiting."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch, tmp_path):
    fake = _FakeClock()
    monkeypatch.setattr(g.time, "monotonic", fake.monotonic)
    monkeypatch.setattr(g.time, "sleep", fake.sleep)
    monkeypatch.setattr(g, "LOCK_DIR", tmp_path / "locks")
    monkeypatch.setattr(g, "PAUSED_FILE", tmp_path / "locks" / "paused-accounts.txt")
    return fake


def _touch(folder: Path, **meta) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "kernel-metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


# ---------------------------------------------------------------------------
# The intervals themselves


def test_the_intervals_are_the_measured_community_values():
    assert g.PUSH_INTERVAL_S == 600
    assert g.GLOBAL_INTERVAL_S == 60
    assert g.CPU_INTERVAL_S == 10


def test_first_push_waits_nothing(clock):
    with g.push_slot("acct", quiet=True):
        pass
    assert clock.slept == []


def test_second_push_waits_the_account_interval(clock):
    with g.push_slot("acct", quiet=True):
        pass
    with g.push_slot("acct", quiet=True):
        pass
    # The account interval dominates the (shorter) global one.
    assert clock.slept
    assert max(clock.slept) == pytest.approx(g.PUSH_INTERVAL_S, abs=1.0)


def test_the_wait_shrinks_as_time_passes(clock):
    with g.push_slot("acct", quiet=True):
        pass
    clock.now += 590.0  # 590 of the 600s elapsed
    with g.push_slot("acct", quiet=True):
        pass
    last = clock.slept[-1]
    assert last < g.PUSH_INTERVAL_S
    assert last == pytest.approx(10.0, abs=1.5)


def test_no_wait_once_the_interval_has_fully_elapsed(clock):
    with g.push_slot("acct", quiet=True):
        pass
    clock.now += g.PUSH_INTERVAL_S + 5
    before = len(clock.slept)
    with g.push_slot("acct", quiet=True):
        pass
    assert len(clock.slept) == before, "waited even though the interval had passed"


# ---------------------------------------------------------------------------
# Cross-account spacing


def test_a_different_account_still_waits_the_global_interval(clock):
    with g.push_slot("acct_a", is_cpu=True, quiet=True):
        pass
    with g.push_slot("acct_b", is_cpu=True, quiet=True):
        pass
    # Two verified CPU pushes under different accounts use the short interval.
    assert clock.slept[-1] == pytest.approx(g.CPU_INTERVAL_S, abs=1.5)


def test_a_non_cpu_push_waits_the_full_global_interval(clock):
    with g.push_slot("acct_a", is_cpu=False, quiet=True):
        pass
    with g.push_slot("acct_b", is_cpu=False, quiet=True):
        pass
    assert clock.slept[-1] == pytest.approx(g.GLOBAL_INTERVAL_S, abs=1.5)


def test_same_account_never_gets_the_short_cpu_interval(clock):
    """The short interval is only for *different* accounts, as the community logs."""
    with g.push_slot("acct_a", is_cpu=True, quiet=True):
        pass
    with g.push_slot("acct_a", is_cpu=True, quiet=True):
        pass
    assert max(clock.slept) == pytest.approx(g.PUSH_INTERVAL_S, abs=1.0)


# ---------------------------------------------------------------------------
# Interrupted pushes


def test_an_interrupted_push_waits_the_full_interval(clock):
    """A push that never finished must not be treated as completed.

    The guard writes "started" then "finished"; if the process dies between them,
    the state stays at "started" and the next push waits the whole interval
    rather than assuming success.
    """
    g.LOCK_DIR.mkdir(parents=True, exist_ok=True)
    (g.LOCK_DIR / "acct.state").write_text(f"local started {time.monotonic()}\n", encoding="utf-8")
    with g.push_slot("acct", quiet=True):
        pass
    assert max(clock.slept) == pytest.approx(g.PUSH_INTERVAL_S, abs=1.0)


def test_a_malformed_state_file_waits_the_full_interval(clock):
    g.LOCK_DIR.mkdir(parents=True, exist_ok=True)
    (g.LOCK_DIR / "acct.state").write_text("garbage", encoding="utf-8")
    with g.push_slot("acct", quiet=True):
        pass
    assert max(clock.slept) == pytest.approx(g.PUSH_INTERVAL_S, abs=1.0)


# ---------------------------------------------------------------------------
# Paused accounts and validation


def test_a_paused_account_is_refused(clock):
    g.PAUSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    g.PAUSED_FILE.write_text("acct # paused by owner\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="paused"):
        with g.push_slot("acct", quiet=True):
            pass


def test_the_paused_file_ignores_comments_and_blank_lines(clock):
    g.PAUSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    g.PAUSED_FILE.write_text("# a comment\n\nACCT\n", encoding="utf-8")
    assert g.paused_accounts() == {"acct"}


@pytest.mark.parametrize("bad", ["", "has space", "semi;colon", None])
def test_an_invalid_account_is_refused(clock, bad):
    with pytest.raises(ValueError):
        with g.push_slot(bad, quiet=True):
            pass


def test_the_account_is_case_folded(clock):
    with g.push_slot("AcCt", quiet=True):
        pass
    assert (g.LOCK_DIR / "acct.state").exists()


# ---------------------------------------------------------------------------
# CPU detection from the folder's own metadata


def test_cpu_detection_reads_the_folder_metadata(tmp_path):
    folder = _touch(tmp_path / "k", enable_gpu=False, enable_tpu=False)
    assert g.is_cpu_push(folder) is True


def test_gpu_folders_are_not_cpu(tmp_path):
    folder = _touch(tmp_path / "k", enable_gpu=True, enable_tpu=False)
    assert g.is_cpu_push(folder) is False


def test_a_machine_shape_disqualifies_cpu(tmp_path):
    folder = _touch(
        tmp_path / "k", enable_gpu=False, enable_tpu=False, machine_shape="NvidiaTeslaT4"
    )
    assert g.is_cpu_push(folder) is False


def test_missing_metadata_is_not_assumed_cpu(tmp_path):
    assert g.is_cpu_push(tmp_path / "nope") is False


# ---------------------------------------------------------------------------
# The wrapped push


class _FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool]] = []

    def kernels_push(self, folder, *, no_run: bool = False):
        self.calls.append((folder, no_run))
        return {"ref": "u/k", "version_number": 3}


def test_guarded_push_passes_no_run_through(clock, tmp_path):
    api = _FakeApi()
    folder = _touch(tmp_path / "k", enable_gpu=False, enable_tpu=False)
    result = g.guarded_push("acct", api, folder, no_run=True, quiet=True)
    assert api.calls == [(str(folder), True)]
    assert result["version_number"] == 3


def test_guarded_push_records_both_pushes_in_the_slot(clock, tmp_path):
    api = _FakeApi()
    folder = _touch(tmp_path / "k", enable_gpu=False, enable_tpu=False)
    g.guarded_push("acct", api, folder, quiet=True)
    g.guarded_push("acct", api, folder, quiet=True)
    assert len(api.calls) == 2
    assert api.calls[0][1] is False  # no_run default
    assert max(clock.slept) == pytest.approx(g.PUSH_INTERVAL_S, abs=1.0)
