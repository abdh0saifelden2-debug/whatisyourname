"""The spine against REAL data: byte-identical to the hand-written path (rung 4's gate).

Why this test exists
--------------------
Rung 4 (moving `main.py`'s 18 step call sites onto `run_steps`) was deferred for several turns
on the claim that it "needs a full pipeline run against real data, which no local cache
supports". That claim was **wrong** — re-measured, the repo has a real 502-row x 354-column
daily cache at
``cache/kaggle/AbduK5_operator1-ca-sedar-aapl/cache/AAPL_2024-12-31/mf/D_cache.parquet``.

With it, the gate can finally be answered the way it should be: run the same steps through
(a) the hand-written try/except shape `main.py` uses today and (b) the spine, and require the
resulting frames to be **exactly** equal.

What it proves
--------------
`run_steps(..., tolerate=PIPELINE_TOLERATED)` is behaviourally **inert** with respect to the
frame: same columns, same values, byte-for-byte, on production-shaped data. So the spine can
replace the hand-written sites without changing what the pipeline computes — which is the only
prerequisite rung 4 was waiting on.

What it does NOT prove
----------------------
The five I/O steps (`cross_asset_signals`, `options_signals`, `event_calendar`,
`six_proxies`, `news_sentiment`) are excluded: they would fetch, and a test must not. Their
frame behaviour is covered by the offline injection gate in `test_rung3_adoption_blockers.py`.

The cache is committed under `cache/kaggle/`, so this test needs no network and no fixture
invention. If it is ever removed, the test skips with a reason rather than silently passing —
a skip that hides a gate is the hole rule 9 forbids.
"""

from __future__ import annotations

import pathlib

import pandas as pd
import pytest

from operator1.features.processor import run_steps
from operator1.features.steps import PIPELINE_TOLERATED, build_steps, ordered_steps

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_REAL_CACHE = (
    _REPO_ROOT
    / "cache/kaggle/AbduK5_operator1-ca-sedar-aapl/cache/AAPL_2024-12-31/mf/D_cache.parquet"
)

#: The five steps that would fetch. Excluded so the test is offline; their frame behaviour is
#: covered by the injection gate in `test_rung3_adoption_blockers.py`.
_IO_STEPS = frozenset(
    {
        "compute_cross_asset_signals",
        "compute_options_signals",
        "compute_event_calendar_features",
        "compute_six_proxies",
        "compute_news_sentiment",
    }
)

#: Every declared input, supplied, so the run is FULL rather than degraded. Deliberately the
#: same values `main.py` passes in a real run's shape (empty dicts where the real object is a
#: per-run local).
_PROVIDE: dict[str, dict[str, object]] = {
    "compute_macro_quadrant": {"macro_data": {}},
    "compute_market_buying_power": {"macro_data": {}},
    "compute_peer_ranking": {"linked_caches": {}},
    "compute_product_metrics": {"segment_data": {}},
    "compute_geographic_metrics": {"geo_segments": {}, "subsidiaries": {}},
}


def _real_cache() -> pd.DataFrame:
    if not _REAL_CACHE.exists():
        pytest.skip(
            f"real daily cache not present at {_REAL_CACHE.relative_to(_REPO_ROOT)}; the "
            "byte-identical gate cannot run. This is a genuine environment limit, not a pass."
        )
    return pd.read_parquet(_REAL_CACHE)


def _frame_only_order() -> list[str]:
    return [s.name for s in ordered_steps() if s.name not in _IO_STEPS]


def test_the_real_cache_is_big_enough_to_be_meaningful() -> None:
    """Guard the fixture: a 14-row monthly cache would make this gate vacuous.

    The claim that "no local cache supports a real run" came from looking only at
    `cache/mf/M_cache.parquet` (14 monthly rows). This asserts the file actually used is the
    large one, so the gate cannot silently degrade into a smoke test.
    """
    cache = _real_cache()
    assert cache.shape[0] >= 400, f"only {cache.shape[0]} rows; too small to be a real run"
    assert cache.shape[1] >= 100, f"only {cache.shape[1]} columns; too narrow to be a real run"


def test_spine_is_byte_identical_to_the_handwritten_path_on_real_data() -> None:
    """rung 4's gate, answered on real data instead of deferred.

    The manual branch reproduces `main.py`'s shape exactly: one `try` per step, log-and-continue
    on failure. The spine branch uses `tolerate=PIPELINE_TOLERATED`. Same steps, same order,
    same inputs — so any difference is the spine's doing.
    """
    from dataclasses import replace

    cache = _real_cache()
    order = _frame_only_order()
    steps = build_steps()

    manual = cache.copy()
    for name in order:
        try:
            step = steps[name]
            if name in _PROVIDE:
                # the spine binds per-run values onto kwargs; mirror that here
                step = replace(step, kwargs={**step.kwargs, **_PROVIDE[name]})
            manual = step.apply(manual)
        # INTENTIONAL:  This branch deliberately reproduces main.py shape: one try per step,
        # on failure. Swallowing here is WHAT IS BEING COMPARED, not a convenience -- the test
        # asserts the spine reaches the same result under the same tolerance, so a stricter
        # branch here would invalidate the comparison.
        except Exception:
            continue

    driven, _results = run_steps(
        cache.copy(),
        [steps[name] for name in order],
        provide=_PROVIDE,
        tolerate=PIPELINE_TOLERATED,
    )

    assert manual.shape == driven.shape, f"shape differs: {manual.shape} vs {driven.shape}"
    differing = [
        c for c in manual.columns if c in driven.columns and not manual[c].equals(driven[c])
    ]
    assert manual.equals(driven), (
        f"the spine changed the frame on real data; differing columns: {differing[:6]} — rung 4 "
        "must not proceed"
    )


def test_a_full_run_on_real_data_reports_no_failure_and_no_degradation() -> None:
    """With every declared input supplied, nothing may be silently degraded.

    This is the both-directions half: the previous test proves the frame is unchanged; this one
    proves the *monitor* agrees the run was complete. If a step degraded here, either an input
    stopped being threaded or a declaration is wrong.
    """
    cache = _real_cache()
    order = _frame_only_order()
    steps = build_steps()

    _out, results = run_steps(
        cache.copy(), [steps[n] for n in order], provide=_PROVIDE, tolerate=PIPELINE_TOLERATED
    )
    counters = results["monitor"]["counters"]
    problem = [s["name"] for s in results["monitor"]["steps"] if not s["ok"] or s["degraded"]]
    assert not problem, f"a fully-supplied run reported problems in {problem}; counters={counters}"
    assert counters["steps_failed"] == 0
    assert counters["steps_degraded"] == 0
    assert counters["steps_run"] == len(order)


def test_the_monitor_reports_degradation_when_an_input_is_withheld() -> None:
    """The inverse: withhold one declared input and the run must SAY it degraded.

    Measured on real data before this test existed: withholding `macro_data`, `linked_caches`,
    `segment_data` and the geo inputs produced exactly **4 degraded + 1 failed** — invisible in
    the old hand-written path, where each site logged at DEBUG and moved on.
    """
    cache = _real_cache()
    order = _frame_only_order()
    steps = build_steps()

    withheld = {"compute_macro_quadrant", "compute_market_buying_power", "compute_peer_ranking"}
    provide = {k: v for k, v in _PROVIDE.items() if k not in withheld}

    _out, results = run_steps(
        cache.copy(), [steps[n] for n in order], provide=provide, tolerate=PIPELINE_TOLERATED
    )
    degraded = {s["name"] for s in results["monitor"]["steps"] if s["degraded"]}
    assert withheld <= degraded, (
        f"withholding inputs did not surface as degraded. Expected {sorted(withheld)} in "
        f"{sorted(degraded)}"
    )
    assert results["monitor"]["counters"]["steps_degraded"] >= len(withheld)
