"""R355: hundred-and-twentieth contract -- `health_check.detect_latency_degradation`, and
a stale docstring that named the wrong statistic.

The function docstring stated the rule as: "Reads the JSONL history file and compares
recent latency to the historical median. Alerts when **p95** exceeds
threshold_multiplier * median."

**The measured divergence.** There is no p95 anywhere in the module (grep: zero hits in
code) -- since the function was first written the body has averaged the last 3 checks
(its own inline comment is `# last 3 checks`, and the returned message says
"recent avg"). Measured on 20 x 100ms plus one 1000ms spike: the code **alerts**
(recent avg 400ms vs median 100ms = 4.0x) while a **p95 rule would not** (the p95 of that
sample is still 100ms). `git log -S'p95'` confirms `p95` never appeared in this module's
code, so the docstring was simply wrong. **Corrected the wording, not the metric** --
which statistic alerts is a behaviour change and "recent avg" is what the function name
and its message promise.

Measured and pinned (with `_HISTORY_FILE` monkeypatched to a temp file):

* **no file -> `(False, "No history data")`**;
* **fewer than `min_history` (default 5) latency samples -> `(False, "Insufficient
  history (N/5)")`** (an empty file and an unknown market both give 0/5);
* a **normal** series returns `(False, "Latency normal: ...")`;
* a **degraded** series (last-3 average > 2x the median) returns `(True, "Latency
  degradation: ...")`;
* the rule is the **average of the last 3** checks, not a percentile.

**The discriminating case is that statistic.** A body using `p95` (the old docstring's
claim) returns the same two-tuple shape for every input and would **miss the alert** on
the 20x100ms-plus-one-spike series. The clause pins the alert.

NOT pinned here: the network probes (`_probe_*`, `run_health_check`), the report
save/load and the Kaggle test runner.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring import health_check
from operator1.monitoring.health_check import detect_latency_degradation


def _write_history(path: pathlib.Path, values: list[int], market: str = "m1") -> None:
    rows = [{"markets": {market: {"latency_ms": v}}} for v in values]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def _ensures_degradation(args, kwargs, result) -> bool:
    market_id = args[0]
    min_history = args[2] if len(args) > 2 else kwargs.get("min_history", 5)
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    degraded, message = result
    if not isinstance(degraded, bool) or not isinstance(message, str):
        return False
    history = health_check._HISTORY_FILE
    if not history.exists():
        return degraded is False and message == "No history data"
    latencies: list[int] = []
    for line in history.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        entry = json.loads(line)
        data = entry.get("markets", {}).get(market_id)
        if isinstance(data, dict):
            ms = data.get("latency_ms", 0)
            if ms > 0:
                latencies.append(ms)
    # THE RULE: fewer than min_history samples is insufficient
    if len(latencies) < min_history:
        return degraded is False and message.startswith("Insufficient history")
    import statistics

    median = statistics.median(latencies)
    recent_avg = sum(latencies[-3:]) / len(latencies[-3:])
    # THE RULE: the statistic is the LAST-3 AVERAGE, not a percentile
    should_flag = median > 0 and recent_avg > median * 2.0
    return degraded is should_flag


@pytest.fixture
def history_file(tmp_path, monkeypatch) -> pathlib.Path:
    path = tmp_path / "wrapper_health_history.jsonl"
    monkeypatch.setattr(health_check, "_HISTORY_FILE", path)
    return path


def test_the_degradation_contract_holds(history_file):
    _write_history(history_file, [100] * 20 + [1000])
    assert _ensures_degradation(("m1",), {}, detect_latency_degradation("m1"))
    _write_history(history_file, [100] * 8)
    assert _ensures_degradation(("m1",), {}, detect_latency_degradation("m1"))
    _write_history(history_file, [100] * 3)
    assert _ensures_degradation(("m1",), {}, detect_latency_degradation("m1"))


def test_no_history_data_when_the_file_is_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(health_check, "_HISTORY_FILE", tmp_path / "absent.jsonl")
    assert detect_latency_degradation("m1") == (False, "No history data")


def test_insufficient_history_and_an_unknown_market(history_file):
    _write_history(history_file, [100] * 3)
    degraded, message = detect_latency_degradation("m1")
    assert degraded is False
    assert message == "Insufficient history (3/5)"
    history_file.write_text("", encoding="utf-8")
    assert detect_latency_degradation("m1")[1] == "Insufficient history (0/5)"
    _write_history(history_file, [100] * 8, market="other")
    assert detect_latency_degradation("m1")[1] == "Insufficient history (0/5)"


def test_a_normal_series_is_not_degraded(history_file):
    _write_history(history_file, [100] * 8)
    degraded, message = detect_latency_degradation("m1")
    assert degraded is False
    assert message.startswith("Latency normal")


def test_a_degraded_series_alerts_on_the_last_three_average(history_file):
    _write_history(history_file, [100] * 20 + [1000])
    degraded, message = detect_latency_degradation("m1")
    assert degraded is True, message
    assert message.startswith("Latency degradation")
    assert "recent avg" in message


def test_the_contract_refuses_a_body_that_uses_p95_instead_of_the_recent_average(history_file):
    """The discriminating rule: the statistic is the last-3 average, not a percentile."""

    def p95_rule(market_id: str, threshold_multiplier: float = 2.0, min_history: int = 5):
        """The old docstring's claim: alert when the p95 exceeds the threshold."""
        latencies: list[int] = []
        for line in history_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                data = json.loads(line).get("markets", {}).get(market_id)
                if isinstance(data, dict) and data.get("latency_ms", 0) > 0:
                    latencies.append(data["latency_ms"])
        if len(latencies) < min_history:
            return False, f"Insufficient history ({len(latencies)}/{min_history})"
        import statistics

        ordered = sorted(latencies)
        p95 = ordered[int(0.95 * (len(ordered) - 1))]
        median = statistics.median(latencies)
        if median > 0 and p95 > median * threshold_multiplier:
            return True, "Latency degradation (p95)"
        return False, "Latency normal (p95)"

    # the series where the two statistics disagree: 20 x 100ms then one 1000ms spike.
    # the real function alerts (recent avg 400ms = 4.0x the median); the p95 is still
    # 100ms, so the p95 body does NOT.
    _write_history(history_file, [100] * 20 + [1000])
    assert detect_latency_degradation("m1")[0] is True
    assert p95_rule("m1")[0] is False, "the p95 body unexpectedly alerted"
    assert not _ensures_degradation(("m1",), {}, p95_rule("m1")), (
        "the clause accepted a p95 body for a series where only the recent average alerts"
    )
    p95_contract = Contract(
        name="detect_latency_degradation",
        requires=None,
        ensures=_ensures_degradation,
        cases=(("m1",),),
    )
    try:
        p95_contract.check(p95_rule)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the p95 body.
        pass
    else:
        raise AssertionError("the clause accepted a body that uses p95")
