# Plan: O8 — add Qlib's `long-short` / `long-average` group returns

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `microsoft/qlib` `contrib/report/analysis_model/analysis_model_performance.py:22`
`_group_return(pred_label, reverse=False, N=5)`.** Read verbatim:

```python
pred_label = pred_label.sort_values("score", ascending=False)
pred_label_drop = pred_label.dropna(subset=["score"])
t_df = pd.DataFrame({
    "Group%d" % (i + 1): pred_label_drop.groupby(level="datetime")["label"].apply(
        lambda x: x[len(x) // N * i : len(x) // N * (i + 1)].mean())
    for i in range(N)
})
t_df["long-short"]   = t_df["Group1"] - t_df["Group%d" % N]
t_df["long-average"] = t_df["Group1"] - pred_label.groupby(level="datetime")["label"].mean()
# then cumulative by group, plus a long-short/long-average distribution
```

**Algorithm:** sort by score, cut each date's cross-section into `N` equal slices, take each
slice's mean label, then derive two **spreads**: top-minus-bottom (long-short) and
top-minus-everything (long-average). Qlib plots the cumulative series and a histogram of the
two spreads.

## PART 0.5 — COMPARISON: donor vs our code at `576200e`

*`prediction_ledger.py::cross_sectional_ic` :957-1054 (the computation),
`evaluation_charts.py::quantile_spread` :515 (the chart).*

| Aspect | Qlib `_group_return` | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Group means | `Group1..GroupN`, equal slices by rank | `quantile_spreads` = `{q1..qN: mean realised}`, via `pd.qcut` on ranks | Same quantity, different cutting rule (`qcut` picks cut points by value; Qlib slices by **position** `len(x)//N*i`). For equal counts the results agree; they diverge when ranks are heavily tied. | **EQUIVALENT in intent — keep ours** |
| **`long-short`** | `Group1 − GroupN` — the headline cross-sectional spread | **absent** | The single most-quoted group-return number. We compute the buckets and then do not form the spread. | **MISSING** |
| **`long-average`** | `Group1 − mean(all)` | **absent** | The "does the top bucket beat the average" number. | **MISSING** |
| Cumulative-by-group series | `t_df.cumsum()`, plotted | not computed | A chart concern; our chart plots per-bucket means instead. | **OUT OF SCOPE** (chart, see Part 5) |
| Distribution of the spreads | histogram of `long-short`/`long-average` | not computed | Same. | **OUT OF SCOPE** |
| Bucketing rule | positional slices, `N=5` default | `pd.qcut` with a configurable `n_buckets` | Ours is *more* general (ties handled, count configurable). Adopting Qlib's positional slicing would be a regression. | **KEEP OURS — do not port the slicing** |

**So O8 is a genuine gap of exactly two numbers**, both scalar and cheap. The bucketing engine
we have is better than the donor's, which is worth stating rather than silently replacing.

## PART 1 — What "missing" costs

`quantile_spreads` already exists, so a reader can eyeball the top and bottom buckets and
subtract them mentally. What is absent is the **computed** spread, which means:

* the report cannot state the cross-sectional spread as a number;
* `monotonic` is computed over the buckets, but the *magnitude* that monotonicity describes is
  never surfaced;
* a future consumer (dashboard, ledger history) has to re-derive it, which is how two
  divergent implementations start.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `prediction_ledger.py::cross_sectional_ic` | Compute `long_short` and `long_average` from the existing bucket means plus the per-date mean realised, following Qlib's two formulas. Add both to the result dict and the `empty` skeleton. |
| 2 | `prediction_ledger.py::cross_sectional_ic` | Document both fields in the Returns section, naming the donor and the formula. |
| 3 | `tests/test_group_returns.py` (new) | Qlib's two formulas reproduced by hand on a constructed cross-section; `long_short` sign is correct (top bucket better ⇒ positive); both are `nan`, never 0, when the buckets or means are unavailable. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — consumers of `cross_sectional_ic`.** `[V]` `summarise` (`report["cross_sectional"]`),
`evaluation_charts.quantile_spread`, and the ledger's markdown renderer. Adding keys is
additive; none enumerates the dict exhaustively.

**Pass 2 — does the per-date mean need the same record filter?** `[V]` Yes: `long_average` uses
the mean **realised** over the same cross-section. `realised` is already extracted per date at
:1014 and filtered for finiteness at :982, so the mean must be taken over `realised` (not over
`points`) — otherwise the spread mixes forecast and outcome scales. That is the trap in this
change and a test pins it.

**Pass 3 — degenerate cases.** `[V]` `qcut` can raise `ValueError` (too few distinct values);
that path already `pass`es and leaves buckets empty, so the spread must be `nan`, not 0. A single
bucket (`n_buckets=1`, or one instrument) makes `long_short = top - top = 0` — arithmetically
true but meaningless, so it must be `nan` when fewer than 2 buckets exist.

**Pass 4 — ordering.** `[V]` `quantile_spreads` is built from `sorted(bucket_values.items())`,
so `q1` is the **lowest** rank bucket. `long_short` must therefore be `qN − q1` (top minus
bottom) to be positive when forecasts are informative. Qlib sorts descending and uses
`Group1 − GroupN`; ours sorts ascending, so the sign convention flips. **Getting this backwards
would invert every reported spread** — a test asserts the sign.

**Pass 5 — anything new?** `[V]` `render_report_markdown` prints the cross-sectional block; adding
two fields needs no renderer change to be *available*, but surfacing them is one line and makes
the work visible. Included.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_group_returns.py -q
.venv/bin/python -m pytest tests/test_prediction_ledger.py tests/test_ledger_ic_stability.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. On a constructed panel where the top bucket outperforms, `long_short > 0`.
2. `long_short == mean(top bucket) − mean(bottom bucket)` exactly, and
   `long_average == mean(top bucket) − mean(all realised)` exactly.
3. With fewer than 2 buckets, both are `nan` — never 0.
4. `SUMMARISE` output keeps every existing key (non-regression).

## PART 5 — Not doing
- Not porting Qlib's positional slicing (ours handles ties; theirs does not).
- Not adding the cumulative series or the spread histogram — those are chart work that belongs
  with `evaluation_charts`, and the numeric fields come first so the chart has one source.
- Not renaming `quantile_spreads` to `Group1..N`: no consumer breakage for cosmetics.