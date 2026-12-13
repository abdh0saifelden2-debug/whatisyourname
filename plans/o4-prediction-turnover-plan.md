# Plan: O4 — prediction turnover, ported from Qlib's `_pred_turnover`

*2026-12-13. Research → list → plan → implement, per the standing rule.*

## PART 0 — Research (donor read at source)

**Donor: `microsoft/qlib` `contrib/report/analysis_model/analysis_model_performance.py:241`
`_pred_turnover(pred_label, N=5, lag=1)`.** Read verbatim:

```python
pred["score_last"] = pred.groupby(level="instrument", group_keys=False)["score"].shift(lag)
top = pred.groupby(level="datetime", group_keys=False).apply(
    lambda x: (
        1
        - x.nlargest(len(x) // N, columns="score")
        .index.isin(x.nlargest(len(x) // N, columns="score_last").index)
        .sum()
        / (len(x) // N)
    )
)
```

plus a `bottom` series with `nsmallest`, reported together as `{"Top": ..., "Bottom": ...}`.

**Algorithm, stated exactly:** `turnover_t = 1 − |Top_N(t) ∩ Top_N(t−lag)| / N`, where
`Top_N(t)` is the set of the N highest-scored instruments at time `t`. Interpretation:
0.0 = the recommendation did not change at all; 1.0 = it changed completely.

**Why it matters:** turnover is what a cost-aware backtest pays. A model can have a
fine IC and still be unusable if it reshuffles its entire ranking every period. Qlib
reports it as a first-class diagnostic, next to IC and autocorrelation.

**Google's `tf-quant-finance`:** no such analysis (it has no evaluation layer at all —
established in `plans/output-reporting-expert-research.md` PART 1). Qlib is the donor.

## PART 1 — Adaptation to our data model, and why it is not a copy

Qlib's frame is a **cross-section**: a MultiIndex of `(datetime, instrument)` with one
`score` column, so `Top_N` is a set of instruments on one day.

`prediction_ledger` is the opposite shape: a flat JSONL of per-record rows, one
**single company over time**, each row already carrying `horizon`. There is no
instrument axis to rank.

**[D] Therefore turnover is computed per `(variable)` across `as_of` dates on the
`point` forecast — i.e. "did this variable's forecast for a given horizon change
between consecutive observations".** That is the same question Qlib asks ("how much
of the recommendation churned"), with the ranking axis moved from instruments to the
only axis we have: time. The docstring must say this, because a reader who assumes a
cross-section will misread the number.

Consequence that must be stated rather than hidden: **with a single variable there is
no `Top_N` to intersect**, so the general `N`-of-many form degenerates. Two honest
options:
- (a) compute turnover on the **set of variables**, treating "the model's
  recommendation set" as the variables in the top N by forecast magnitude;
- (b) compute **per-variable relative change** between consecutive forecasts, which
  is what a single-series churn measure means.

**[D] Do (b), and name it accurately.** Qlib's `1 − overlap/N` on a single series
reduces to "did the value change", so the faithful single-series analogue is the
**relative change** `|x_t − x_{t−lag}| / (|x_{t−lag}| + eps)`, aggregated by median.
Calling a 1-element overlap ratio "turnover" would be a formula that always returns 0
or 1 — decoration, which is the failure mode the Monte Carlo review already
identified (`plans/model-quality-ledger.md`: *"structure without wiring is
decoration"*).

I will report BOTH, clearly separated:
- `relative_change`: the single-series churn measure (the primary number);
- `set_turnover`: Qlib's exact `1 − overlap/N` formula applied to the **horizon set**
  at a given `as_of` (which horizons survived into the top-N by magnitude). This keeps
  the donor formula present and testable rather than silently dropped, and it is
  genuinely meaningful: "how often does the horizon ranking reshuffle".

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `operator1/monitoring/prediction_ledger.py` | new `prediction_turnover(scored, *, lag=1, n_groups=5)`; `nan` never 0; mirrors `prediction_autocorrelation`'s shape and caveats |
| 2 | `operator1/monitoring/prediction_ledger.py` | wire into `summarise`: `report["prediction_turnover"] = ...` beside `prediction_autocorrelation` |
| 3 | `tests/test_prediction_turnover.py` | new; donor-formula test + degenerate-case tests |
| 4 | `plans/output-reporting-expert-research.md` | O4 marked done with the adaptation rationale |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — consumers of `summarise`.** `[V]` `score_runs.write_report`,
`dashboard.py` accuracy page, `render_report_markdown`. A new **key** is additive;
none of them enumerate keys.

**Pass 2 — does adding a key break the "not gated" contract?**
`n-real-obs-gating-plan.md` R3 lists three metrics deliberately NOT support-gated
(`size_stratified_coverage`, `prediction_autocorrelation`, `cross_sectional_ic`).
**New finding:** turnover is a property of the forecast *sequence*, like
autocorrelation, so it belongs in that same ungated list. Must be recorded in R3 or a
future reader will "fix" it by gating.

**Pass 3 — degenerate inputs.** `[V]` `prediction_autocorrelation` guards `size < 3`
→ `nan`, `n_distinct < 2` → `nan` with `constant=True`. Turnover needs the mirror:
fewer than 2 observations → `nan`; a constant series → relative change 0.0 (which is
**correct** here, unlike autocorrelation's `nan`: "did not change" is exactly 0), but
`constant` must still be flagged.

**Pass 4 — the zero-forecast division.** Relative change divides by `|x_{t−lag}|`.
A forecast of exactly 0 would explode. Use `eps` and report `p95` as well as median so
one explosion cannot masquerade as a typical value.

**Pass 5 — did anything new appear?** `[V]` `evaluation_charts.py` has
`build_charts`; turnover is a *series*, so a chart is possible. **Deferred, not
skipped**: the plan's ordering puts O6 (`metrics_registry`) before charting so the
chart consumes a registry rather than hand-rolling a fifth derivation. Recorded.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_prediction_turnover.py -q
.venv/bin/python -m pytest tests/test_prediction_ledger.py tests/test_ledger_ic_stability.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. Qlib's `1 − overlap/N` is reproduced exactly on a hand-built case where the
   expected value is known (e.g. 2 of 2 surviving → 0.0; 0 of 2 → 1.0; 1 of 2 → 0.5).
2. A single observation returns `nan`, not 0.
3. A constant forecast returns relative change 0.0 with `constant=True`.
4. The median is robust to one exploding ratio (`p95` reported separately).
5. `summarise` gains the key without changing any existing key.