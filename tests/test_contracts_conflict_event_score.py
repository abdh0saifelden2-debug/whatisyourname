"""R424: two-hundred-and-sixteenth contract -- `analysis.adaptive_model_params.
compute_conflict_event_score`, the Poisson-Z conflict-event scorer with an absolute
log-scaling fallback.

The docstring states the two branches and records two R149 corrections to its own wording:

    Uses a Poisson Z-score: z = (observed - expected) / sqrt(expected).
    Then applies sigmoid to map to [0, 1].
    R149: the docstring said the absolute fallback applies "if 0 or unknown", but the
    branch is `baseline > 1.0`: a baseline of exactly 1.0 takes the absolute path and
    1.001 takes the Poisson path, so the same `events_30d=10` scores **0.5207 vs 0.9999**
    (events=3: 0.3010 vs 0.8806) ... `baseline_monthly_events=None` raised TypeError ...
    Now coerced to 0.0.
    Returns: float in [0, 1].

The body: **`events_30d == 0` -> 0.0**; `None` baseline -> 0.0; **`baseline > 1.0`** ->
`z = (events - baseline)/sqrt(baseline)` and `1/(1+exp(-z))`; else
`min(log10(events+1)/2, 1.0)`; then `round(max(0.0, min(1.0, score)), 4)`.

Measured and pinned, exactly the docstring's own R149 numbers:

* **`events_30d=10` at baseline 1.0 -> 0.5207** (the absolute path) and **at 1.001 ->
  0.9999** (the Poisson path); **`events_30d=3` at 1.0 -> 0.301** and **at 1.001 ->
  0.8806** \u2014 the 1.0/1.001 boundary the R149 note documents;
* **`events_30d == 0` -> 0.0** (measured with any baseline);
* **a `None` baseline is coerced to 0.0 and takes the absolute path** (measured: 10 at
  None -> 0.5207, same as baseline 0.0), so the documented "unknown" input no longer raises;
* **the absolute path is `min(log10(events+1)/2, 1.0)`** \u2014 measured: 1 -> 0.1505, 10
  -> 0.5207, 100 -> clamps to 1.0;
* **the Poisson path** \u2014 measured: 10 at 5.0 -> 0.9034, 1 at 5.0 -> 0.1432;
* **the value is clamped to [0.0, 1.0] and rounded to 4 dp**.

**The discriminating case is the `> 1.0` boundary.** A body using `baseline > 0` returns the
Poisson path at baseline 0.5/1.0 (e.g. 10 at 0.5 -> a sigmoid of 13.4 -> 0.9999) where the
real body returns the absolute **0.5207**; the clause pins both sides of the boundary
(`1.0` absolute, `1.001` Poisson).

**The second discriminating case is the `None` coercion.** A body without it raises
`TypeError`, which the R149 note records as the pre-fix behaviour; the clause pins the
0.5207 answer for `None`.

**RECORDED NOTE (no edit):** the docstring itself states the `max(sqrt(b), 1.0)` guard in
the old z denominator was **unreachable** in the `> 1.0` branch and records that it was
dropped (R149). The clause pins the z formula without that guard.

NOT pinned here: `compute_confidence_bounds` (R423), `compute_transition_halflife` (R422),
`compute_garman_klass_factor` (R421), `compute_pid_gains` (R420) and the rest of the module.
"""

from __future__ import annotations

import math

from operator1.analysis.adaptive_model_params import compute_conflict_event_score
from operator1.contracts import Contract, ContractViolation


def _expected(events_30d: int, baseline_monthly_events: float | None = 0.0) -> float:
    if events_30d == 0:
        return 0.0
    if baseline_monthly_events is None:
        baseline_monthly_events = 0.0
    if baseline_monthly_events > 1.0:
        z = (events_30d - baseline_monthly_events) / math.sqrt(baseline_monthly_events)
        score = 1.0 / (1.0 + math.exp(-z))
    else:
        score = min(math.log10(events_30d + 1) / 2.0, 1.0)
    return round(max(0.0, min(1.0, score)), 4)


_CASES = (
    (0, 5.0),
    (10, 0.0),
    (10, None),
    (10, 1.0),
    (10, 1.001),
    (10, 5.0),
    (3, 1.0),
    (3, 1.001),
    (100, 5.0),
    (1, 0.0),
    (1, 5.0),
    (10, 0.5),
    (0,),
    (10,),
)

SCORE_CONTRACT = Contract(
    name="compute_conflict_event_score",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == _expected(args[0], args[1] if len(args) > 1 else 0.0)
    ),
    cases=_CASES,
)


def test_the_conflict_score_contract_holds():
    assert SCORE_CONTRACT.check(compute_conflict_event_score) == len(_CASES)


def test_the_one_point_zero_boundary_is_the_documented_r149_cases():
    assert compute_conflict_event_score(10, 1.0) == 0.5207
    assert compute_conflict_event_score(10, 1.001) == 0.9999
    assert compute_conflict_event_score(3, 1.0) == 0.301
    assert compute_conflict_event_score(3, 1.001) == 0.8806


def test_zero_events_is_zero_and_none_is_coerced():
    assert compute_conflict_event_score(0, 5.0) == 0.0
    assert compute_conflict_event_score(0, 0.0) == 0.0
    # R149: an unknown baseline is coerced, so it takes the absolute path
    assert compute_conflict_event_score(10, None) == 0.5207
    assert compute_conflict_event_score(10, None) == compute_conflict_event_score(10, 0.0)


def test_the_two_paths_and_the_clamps():
    assert compute_conflict_event_score(1, 0.0) == 0.1505
    assert compute_conflict_event_score(100, 0.0) == 1.0, "log10(101)/2 > 1 clamps"
    assert compute_conflict_event_score(10, 5.0) == 0.9034
    assert compute_conflict_event_score(1, 5.0) == 0.1432
    assert compute_conflict_event_score(100, 5.0) == 1.0


def test_the_contract_refuses_a_gt_zero_boundary():
    def gt_zero(events_30d: int, baseline_monthly_events: float | None = 0.0) -> float:
        """The broken shape: the Poisson path for any positive baseline."""
        if events_30d == 0:
            return 0.0
        if baseline_monthly_events is None:
            baseline_monthly_events = 0.0
        if baseline_monthly_events > 0:
            z = (events_30d - baseline_monthly_events) / math.sqrt(baseline_monthly_events)
            score = 1.0 / (1.0 + math.exp(-z))
        else:
            score = min(math.log10(events_30d + 1) / 2.0, 1.0)
        return round(max(0.0, min(1.0, score)), 4)

    got = gt_zero(10, 0.5)
    assert got != 0.5207, "the real body returns the absolute path here"
    assert compute_conflict_event_score(10, 0.5) == 0.5207
    try:
        SCORE_CONTRACT.check(gt_zero)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the > 0 boundary.
        pass
    else:
        raise AssertionError("the clause accepted a > 0 boundary")


def test_the_contract_refuses_a_body_w_o_the_none_coercion():
    def no_coercion(events_30d: int, baseline_monthly_events: float = 0.0) -> float:
        """The broken shape the R149 note records: None is not coerced, so it raises."""
        if events_30d == 0:
            return 0.0
        if baseline_monthly_events > 1.0:  # TypeError on None
            z = (events_30d - baseline_monthly_events) / math.sqrt(baseline_monthly_events)
            score = 1.0 / (1.0 + math.exp(-z))
        else:
            score = min(math.log10(events_30d + 1) / 2.0, 1.0)
        return round(max(0.0, min(1.0, score)), 4)

    try:
        no_coercion(10, None)
        raised = False
    except TypeError:
        raised = True
    assert raised, "the pre-R149 body really does raise on None"
    try:
        SCORE_CONTRACT.check(no_coercion)
    except (ContractViolation, TypeError):
        # INTENTIONAL: the clause must refuse the body that raises on None.
        pass
    else:
        raise AssertionError("the clause accepted a body without the None coercion")
