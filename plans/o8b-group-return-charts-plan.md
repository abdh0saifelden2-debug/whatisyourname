# Plan: O8b — per-date group means, so Qlib's cumulative-return chart is possible

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `microsoft/qlib` `contrib/report/analysis_model/analysis_model_performance.py:22`
`_group_return`**, continued past the spread formulas that O8 already ported:

```python
t_df = pd.DataFrame({
    "Group%d" % (i + 1): pred_label_drop.groupby(level="datetime")["label"].apply(
        lambda x: x[len(x) // N * i : len(x) // N * (i + 1)].mean())
    for i in range(N)
})
...
group_scatter_figure = ScatterGraph(t_df.cumsum(), layout=dict(title="Cumulative Return", ...))
```

**The structural requirement:** `t_df` is indexed by **datetime** with one row per date and one
column per group. `t_df.cumsum()` is therefore a *cumulative time series per group*, and the
chart is that series. A cumulative chart is only meaningful if it has a time axis.

## PART 0.5 — COMPARISON: donor vs our code at `733a8fd`

*`prediction_ledger.py::cross_sectional_ic` :938-1090 (the computation),
`evaluation_charts.py::quantile_spread` :515 (our chart).*

| Aspect | Qlib `_group_return` | Ours after O8 | Difference | Classification |
|---|---|---|---|---|
| Per-group **time series** | `t_df` = date × Group1..N | `quantile_spreads` is the **aggregate mean across all dates** | We keep only the collapsed mean. Measured: `quantile_spreads = {q1: 0.015, ..., q5: 0.175}` with no date axis anywhere. | **MISSING — the blocker for the cumulative chart** |
| Cumulative-by-group chart | `t_df.cumsum()` plotted | not possible with what we store | Cannot be derived from an aggregate; a running sum needs each period. | **BLOCKED by the row above** |
| Spread distribution | histogram of `long-short`/`long-average` across dates | we have **only the scalar** `long_short` / `long_average` | A histogram needs the per-date spread sample. | **BLOCKED by the same gap** |
| Per-date IC series | n/a (Qlib reports IC separately) | `rank_ic_by_date` **present** | We already keep per-date IC, so the pattern of retaining a per-date series exists in this module — the buckets simply never got the same treatment. | **Precedent exists — consistent to add** |
| Bucketing rule | positional slices | `pd.qcut` on ranks | Ours handles ties. **Do not port the slicing.** | **KEEP OURS** |

**So O8b is one data-shape change, and both deferred charts follow from it.** This is the honest
ordering: O8 added the aggregate spreads; without per-date groups the two remaining figures
cannot be drawn at all, so building a chart on absent data would be decoration.

## PART 1 — What is missing, measured

```
keys: [... 'long_average', 'long_short', 'quantile_spreads', 'rank_ic_by_date' ...]
quantile_spreads (AGGREGATE only): {'q1': 0.015, 'q2': 0.055, 'q3': 0.095, 'q4': 0.135, 'q5': 0.175}
per-date buckets available? ['rank_ic_by_date']   # IC only, not buckets
```

A cumulative chart needs `date -> {q1..qN}`. We have `{q1..qN}` and `date -> ic`. The two cannot
be combined into one.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `prediction_ledger.py::cross_sectional_ic` | Accumulate per-date bucket means into `quantile_spreads_by_date: {date: {qk: mean}}`, built from the same `qcut` pass. Add to the `empty` skeleton. |
| 2 | `prediction_ledger.py::cross_sectional_ic` | Derive `long_short_by_date` / `long_average_by_date` from it, following Qlib's formulas per date — the per-date sample the distribution chart needs. |
| 3 | `prediction_ledger.py::cross_sectional_ic` | Document the new fields and note that the aggregate `quantile_spreads` must remain (consumers use it) and must stay equal to the mean of the per-date values (a test pins that consistency). |
| 4 | `evaluation_charts.py` | `cumulative_group_returns(report, horizon)` — Qlib's cumulative-by-group figure from the per-date series. Returns `None` when the field is absent, matching every other chart's contract. |
| 5 | `evaluation_charts.py` | `group_spread_distribution(report, horizon)` — Qlib's histogram of `long-short` / `long-average` across dates. |
| 6 | `evaluation_charts.py::build_charts` | Register both so they appear in the dashboard like the others. |
| 7 | `tests/test_group_return_charts.py` (new) | Per-date series exists and is consistent with the aggregate; both charts render when data is present and return `None` when absent; a cumulative series is monotone for an informative panel. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — payload size.** `[V]` `quantile_spreads_by_date` adds one dict per date per horizon.
`summarise` calls `cross_sectional_ic` **once per horizon**. On the committed 114-record ledger
that is negligible; on a large multi-year panel it grows linearly. Acceptable, but noted — and
the field is only added when the bucket pass actually runs, so a sparse ledger adds `{}`.

**Pass 2 — consistency between aggregate and per-date.** `[V]` The aggregate is a **pooled** mean
(all bucket values across dates), while the mean of per-date means is an average-of-averages.
These differ when bucket sizes vary by date. So a test must assert the *relationship*, not
equality: both must agree when bucket counts are equal (my fixtures), and the aggregate remains
the definition of record. **Do not silently redefine the aggregate.**

**Pass 3 — chart contract.** `[V]` Every existing chart returns `go.Figure | None` and `None`
when data is missing; `build_charts` filters `None`. Both new charts follow that exactly, so the
dashboard cannot break on an old report file.

**Pass 4 — `pd.qcut` failure path.** `[V]` `except ValueError: pass` leaves `buckets` undefined
for that date. The per-date accumulator must be inside the same `try`, or a date with too few
distinct values would contribute a partial bucket set.

**Pass 5 — anything new?** `[V]` `build_charts` has a fixed list; adding two entries is additive.
No new dependencies: the charts use `plotly.graph_objects`, already imported.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_group_return_charts.py tests/test_group_returns.py -q
.venv/bin/python -m pytest tests/test_prediction_ledger.py tests/test_evaluation_charts.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. `quantile_spreads_by_date` has one entry per scored cross-section, each with the bucket keys.
2. `long_short_by_date[date] == top(date) - bottom(date)` for every date.
3. With equal bucket counts, the mean of per-date values equals the aggregate (documented
   relationship).
4. Both charts render for a populated report and return `None` for a report without the field.
5. The cumulative series is non-decreasing for a panel where the top bucket always outperforms.

## PART 5 — Not doing
- Not porting Qlib's positional slicing or its `SubplotsGraph`/`ScatterGraph` classes (we use
  `plotly.graph_objects` directly; porting the wrappers would add a layer for no gain).
- Not changing the aggregate `quantile_spreads` definition (Pass 2).
- Not re-deriving `long_short` from per-date values — the aggregate stays the scalar of record.