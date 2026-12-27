"""HF sub-stage isolation: a non-critical failure must not block the sub-stages after it.

Why this file exists
--------------------
`plans/hf-sub-stage-split-plan.md` lists, as an explicit acceptance item:

    - [ ] Test: 7.5.2 failure doesn't block 7.5.3/7.5.4

That item had no test. The RUNNER behaviour it describes IS implemented — `runner.py` continues
past a failed sub-stage when it is not in `_CRITICAL_SUBSTAGES` and re-raises when it is — and
these tests verify it. A behaviour with no test is a behaviour that can regress silently.

**What these tests do NOT establish, and must not be read as establishing.** The plan's item 189
("split `run_hedge_fund_analysis()` into 4 functions") was NOT done: an AST call scan shows
`run_7_5_3_hf_multi_freq` and `run_7_5_4_hf_fusion` perform **no compute work** (reads and log
lines only), and their own comments say the work "is already called inside
`run_hedge_fund_analysis()` … This sub-stage exists for timeout isolation". So the HF sub-stages
are **observational wrappers**, and injecting a failure into 7.5.3/7.5.4 exercises a code path
that in production cannot fail from doing work. The gating is real and worth pinning; the
*independence of the underlying computation* is not something these tests can demonstrate, and
the plan file records that distinction rather than letting this file imply it.

The tests drive the REAL `run_stages` with the REAL registry, substituting only the sub-stage
*functions* it calls, so the gating logic under test is the production one rather than a
re-implementation of it. That distinction matters: `tests/test_mp_denoising_applicability.py`
held a guard test that re-implemented its own arithmetic and could not fail.

Design of the evidence
----------------------
* `7.5.1` (HF base) IS critical — its failure must still abort, or the split would have made the
  core HF output optional.
* `7.5.2`/`7.5.3`/`7.5.4` are NOT critical — a failure in one must leave the others running.
* The ordering claim is checked by recording the call order, not by assuming it.
"""

from __future__ import annotations

import pytest

from operator1.pipeline_state import PipelineState
from operator1.stages import runner as runner_mod

_HF_SUBSTAGES = ["7.5.1", "7.5.2", "7.5.3", "7.5.4"]


def _registry_substages() -> dict[str, object]:
    return dict(runner_mod._build_registry())


def _run_with_synthetic_functions(monkeypatch, failing: set[str], calls: list[str]) -> list[str]:
    """Run the real `run_stages` for 7.5.1-7.5.4 with synthetic bodies.

    Only the sub-stage *functions* are replaced; the gating, validation, checkpointing and skip
    bookkeeping all run as production does.
    """

    def _make(sub_id: str):
        def _fn(state) -> None:
            calls.append(sub_id)
            if sub_id in failing:
                raise RuntimeError(f"synthetic failure in {sub_id}")

        return _fn

    real = _registry_substages()
    for sub_id in _HF_SUBSTAGES:
        real[sub_id] = _make(sub_id)
    monkeypatch.setattr(runner_mod, "_build_registry", lambda: list(real.items()))

    state = PipelineState()
    # `7.5.x` declare `cache` as required, and the first sub-stage's dependency load would
    # otherwise try to read a checkpoint off disk.
    import pandas as pd

    state.cache = pd.DataFrame({"close": [1.0, 2.0, 3.0]})
    runner_mod.run_stages(state, "7.5", save_checkpoints=False, save_snapshots=False)
    return calls


def test_a_7_5_2_failure_does_not_block_7_5_3_or_7_5_4(monkeypatch) -> None:
    """The plan's acceptance item, stated exactly."""
    calls = _run_with_synthetic_functions(monkeypatch, failing={"7.5.2"}, calls=[])
    assert calls == _HF_SUBSTAGES, f"sub-stages ran in unexpected order/set: {calls}"


def test_every_non_critical_sub_stage_is_individually_tolerant(monkeypatch) -> None:
    """Each of 7.5.2/7.5.3/7.5.4 must be survivable, not just 7.5.2."""
    for failing_id in ("7.5.2", "7.5.3", "7.5.4"):
        calls = _run_with_synthetic_functions(monkeypatch, failing={failing_id}, calls=[])
        assert calls == _HF_SUBSTAGES, f"{failing_id} blocked a later sub-stage: {calls}"


def test_all_three_optional_sub_stages_failing_still_reaches_the_end(monkeypatch) -> None:
    """Worst case: every optional HF sub-stage fails and the run still completes."""
    calls = _run_with_synthetic_functions(
        monkeypatch, failing={"7.5.2", "7.5.3", "7.5.4"}, calls=[]
    )
    assert calls == _HF_SUBSTAGES


def test_the_critical_hf_sub_stage_still_aborts(monkeypatch) -> None:
    """7.5.1 is the HF base (scorecard + position signal), so its failure must NOT be tolerated.

    Without this, the isolation tests above would also pass if the runner tolerated everything.
    """
    calls: list[str] = []
    with pytest.raises(RuntimeError, match=r"synthetic failure in 7\.5\.1"):
        _run_with_synthetic_functions(monkeypatch, failing={"7.5.1"}, calls=calls)
    assert calls == ["7.5.1"], f"a critical failure let later sub-stages run: {calls}"


def test_the_critical_set_matches_the_plan_s_intent() -> None:
    """Pin the classification, so a sub-stage cannot silently change criticality.

    `7.5.1` critical + the other three not is what makes the split useful: the core HF output
    stays mandatory while the enrichment sub-stages degrade independently.
    """
    assert "7.5.1" in runner_mod._CRITICAL_SUBSTAGES
    for optional in ("7.5.2", "7.5.3", "7.5.4"):
        assert optional not in runner_mod._CRITICAL_SUBSTAGES, (
            f"{optional} is now critical, so its failure aborts the pipeline and the split's "
            "independence is lost"
        )


def test_the_four_hf_sub_stages_are_each_registered(monkeypatch) -> None:
    """The split exists only if all four are in the registry and each calls its own function."""
    registry = _registry_substages()
    missing = [s for s in _HF_SUBSTAGES if s not in registry]
    assert not missing, f"HF sub-stages missing from the registry: {missing}"

    # and the four functions must be distinct, or "split" would be a rename
    funcs = [registry[s] for s in _HF_SUBSTAGES]
    assert len({id(f) for f in funcs}) == len(funcs)
